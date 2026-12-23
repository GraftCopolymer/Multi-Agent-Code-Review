"""模型层流式：逐行回调（output/thinking）、usage 提取、工具调用增量聚合、重试边界。"""

from collections.abc import AsyncIterator
from types import SimpleNamespace

import httpx2
import pytest
from openai import APIConnectionError

from code_review.review.contracts import ChatMessage, ToolCall
from code_review.review.model import MidStreamError, ModelRequest, OpenAIModelClient

_REQUEST_URL = "https://models.test/v1/chat/completions"


def _connection_error() -> APIConnectionError:
    return APIConnectionError(request=httpx2.Request("POST", _REQUEST_URL))


def _request() -> ModelRequest:
    return ModelRequest(
        model="test-model",
        messages=(ChatMessage(role="user", content="评审这段代码"),),
    )


def _delta(
    content: object = None, reasoning: object = None, tool_calls: object = None
) -> SimpleNamespace:
    extra: dict = {}
    if reasoning is not None:
        extra["reasoning_content"] = reasoning
    return SimpleNamespace(
        content=content, model_extra=extra, tool_calls=tool_calls or None
    )


def _chunk(
    content: object = None,
    reasoning: object = None,
    tool_calls: object = None,
    finish: object = None,
    usage: object = None,
) -> SimpleNamespace:
    choice = SimpleNamespace(delta=_delta(content, reasoning, tool_calls), finish_reason=finish)
    return SimpleNamespace(choices=[choice], usage=usage)


def _tool_delta(
    index: int, call_id: str | None = None, name: str | None = None, arguments: str | None = None
) -> SimpleNamespace:
    return SimpleNamespace(
        index=index,
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


class FakeCompletions:
    """每次 create() 弹出一段 chunk 序列；可配置第 N 次调用在创建或中途抛错。"""

    def __init__(
        self, batches: list[list[object]], create_failures: list[int] | None = None
    ) -> None:
        self._batches = batches
        self._create_failures = create_failures or []
        self.calls = 0
        self.kwargs_history: list[dict] = []

    async def create(self, **kwargs: object) -> AsyncIterator[object]:
        self.calls += 1
        self.kwargs_history.append(kwargs)
        if self.calls in self._create_failures:
            raise _connection_error()
        batches = self._batches
        chunks = batches[self.calls - 1] if self.calls <= len(batches) else batches[-1]

        async def _gen() -> AsyncIterator[object]:
            for chunk in chunks:
                if isinstance(chunk, Exception):
                    raise chunk
                yield chunk

        return _gen()


def _client(completions: FakeCompletions) -> OpenAIModelClient:
    raw = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return OpenAIModelClient(raw)  # type: ignore[arg-type]


async def test_output_chunks_split_at_newlines_and_reassembled() -> None:
    completions = FakeCompletions(
        [[_chunk(content="第一行\n第二"), _chunk(content="行\n第三行")]]
    )
    chunks: list[str] = []

    async def on_line(kind: str, text: str) -> None:
        chunks.append(text)

    result = await _client(completions).complete(_request(), on_line=on_line)
    assert chunks == ["第一行\n", "第二行\n", "第三行"]
    assert result.text == "第一行\n第二行\n第三行"


async def test_output_chunks_split_at_json_object_boundaries() -> None:
    payload = '{"findings": [{"a": 1}, {"b": 2}]}\n注: 完'
    completions = FakeCompletions([[_chunk(content=payload)]])
    chunks: list[str] = []

    async def on_line(kind: str, text: str) -> None:
        chunks.append(text)

    result = await _client(completions).complete(_request(), on_line=on_line)
    assert chunks == ['{"findings": [{"a": 1}', ", {\"b\": 2}", "]", "}", "\n", "注: 完"]
    assert result.text == payload


async def test_output_boundaries_ignore_braces_inside_strings() -> None:
    payload = '{"a": "brace } inside \\" still", "b": 2}'
    completions = FakeCompletions([[_chunk(content=payload)]])
    chunks: list[str] = []

    async def on_line(kind: str, text: str) -> None:
        chunks.append(text)

    result = await _client(completions).complete(_request(), on_line=on_line)
    assert chunks == [payload]
    assert result.text == payload


async def test_output_soft_cap_splits_long_boundaryless_text() -> None:
    payload = "x" * 500
    completions = FakeCompletions([[_chunk(content=payload)]])
    chunks: list[str] = []

    async def on_line(kind: str, text: str) -> None:
        chunks.append(text)

    model_result = await _client(completions).complete(_request(), on_line=on_line)
    assert model_result.text == payload
    assert "".join(chunks) == payload
    assert all(len(chunk) <= 240 for chunk in chunks)
    assert len(chunks) >= 3


async def test_thinking_lines_stream_independently_of_output() -> None:
    completions = FakeCompletions(
        [
            [
                _chunk(reasoning="先看边界\n再看"),
                _chunk(content="结论：存在越界"),
                _chunk(reasoning="异常路径"),
            ]
        ]
    )
    lines: list[tuple[str, str]] = []

    async def on_line(kind: str, text: str) -> None:
        lines.append((kind, text))

    result = await _client(completions).complete(_request(), on_line=on_line)
    assert lines == [
        ("thinking", "先看边界"),
        ("thinking", "再看异常路径"),
        ("output", "结论：存在越界"),
    ]
    assert result.text == "结论：存在越界"


async def test_output_chunks_preserve_blank_lines_exactly() -> None:
    completions = FakeCompletions([[_chunk(content="a\n\nb\n")]])
    chunks: list[str] = []

    async def on_line(kind: str, text: str) -> None:
        chunks.append(text)

    result = await _client(completions).complete(_request(), on_line=on_line)
    assert chunks == ["a\n", "\n", "b\n"]
    assert result.text == "a\n\nb\n"


async def test_no_callback_still_returns_result() -> None:
    completions = FakeCompletions([[_chunk(content="ok", finish="stop")]])
    result = await _client(completions).complete(_request())
    assert result.text == "ok"
    assert result.finish_reason == "stop"


async def test_usage_taken_from_final_chunk() -> None:
    final_usage = SimpleNamespace(prompt_tokens=40, completion_tokens=275)
    completions = FakeCompletions([[_chunk(content="x"), _chunk(usage=final_usage)]])
    result = await _client(completions).complete(_request())
    assert result.input_tokens == 40
    assert result.output_tokens == 275


async def test_tool_calls_aggregated_from_incremental_deltas() -> None:
    completions = FakeCompletions(
        [
            [
                _chunk(tool_calls=[_tool_delta(0, "call_1", "read_lines", '{"pa')]),
                _chunk(tool_calls=[_tool_delta(0, arguments='th": "a.py"}')]),
                _chunk(tool_calls=[_tool_delta(1, "call_2", "search_text", '{"q": 1}')]),
                _chunk(finish="tool_calls"),
            ]
        ]
    )
    result = await _client(completions).complete(_request())
    assert result.tool_calls == (
        ToolCall(id="call_1", name="read_lines", arguments='{"path": "a.py"}'),
        ToolCall(id="call_2", name="search_text", arguments='{"q": 1}'),
    )
    assert result.finish_reason == "tool_calls"


async def test_mid_stream_error_is_not_retried() -> None:
    completions = FakeCompletions([[_chunk(content="部分"), _connection_error()]])
    lines: list[tuple[str, str]] = []

    async def on_line(kind: str, text: str) -> None:
        lines.append((kind, text))

    with pytest.raises(MidStreamError):
        await _client(completions).complete(_request(), on_line=on_line)
    assert completions.calls == 1


async def test_retry_still_happens_before_stream_starts() -> None:
    completions = FakeCompletions([[_chunk(content="ok")]], create_failures=[1])
    result = await _client(completions).complete(_request())
    assert result.text == "ok"
    assert completions.calls == 2


async def test_stream_request_carries_stream_and_usage_options() -> None:
    completions = FakeCompletions([[_chunk(content="ok")]])
    await _client(completions).complete(_request())
    kwargs = completions.kwargs_history[0]
    assert kwargs["stream"] is True
    assert kwargs["stream_options"] == {"include_usage": True}
