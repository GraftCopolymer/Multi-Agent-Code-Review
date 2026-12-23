import json

import httpx2
import pytest
from openai import AsyncOpenAI, BadRequestError
from structlog.testing import capture_logs

from code_review.review.model import ChatMessage, ModelRequest, OpenAIModelClient


def _sse_chunk(
    *,
    content: str | None = None,
    reasoning: str | None = None,
    finish_reason: str | None = None,
    usage: dict[str, int] | None = None,
) -> bytes:
    delta: dict[str, object] = {}
    if content is not None:
        delta["content"] = content
    if reasoning is not None:
        delta["reasoning_content"] = reasoning
    payload: dict[str, object] = {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "test-model",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }
    if usage is not None:
        payload["usage"] = usage
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()


def _sse_response(*chunks: bytes) -> httpx2.Response:
    body = b"".join(chunks) + b"data: [DONE]\n\n"
    return httpx2.Response(200, content=body, headers={"content-type": "text/event-stream"})


def _client(http_client: httpx2.AsyncClient) -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key="test-key",
        base_url="https://models.test/v1",
        http_client=http_client,
    )


_REQUEST = ModelRequest(model="test-model", messages=(ChatMessage(role="user", content="hi"),))


async def test_sdk_retries_are_disabled_in_favour_of_tenacity() -> None:
    transport = httpx2.MockTransport(
        lambda request: _sse_response(_sse_chunk(content="ok", finish_reason="stop"))
    )
    async with httpx2.AsyncClient(transport=transport) as http_client:
        client = _client(http_client)
        OpenAIModelClient(client)
        assert client.max_retries == 0


async def test_retryable_status_is_retried_by_tenacity() -> None:
    calls = {"count": 0}

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls["count"] += 1
        if calls["count"] < 3:
            return httpx2.Response(503, json={"error": {"message": "upstream"}})
        return _sse_response(_sse_chunk(content="ok", finish_reason="stop"))

    transport = httpx2.MockTransport(handler)
    async with httpx2.AsyncClient(transport=transport) as http_client:
        model = OpenAIModelClient(_client(http_client), wait_seconds=0.0)
        result = await model.complete(_REQUEST)

    assert result.text == "ok"
    assert calls["count"] == 3


async def test_non_retryable_status_fails_immediately() -> None:
    calls = {"count": 0}

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls["count"] += 1
        return httpx2.Response(400, json={"error": {"message": "bad request"}})

    transport = httpx2.MockTransport(handler)
    async with httpx2.AsyncClient(transport=transport) as http_client:
        model = OpenAIModelClient(_client(http_client))
        with pytest.raises(BadRequestError):
            await model.complete(_REQUEST)

    assert calls["count"] == 1


async def test_model_response_is_logged_with_reasoning_and_content() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        assert body["seed"] == 7
        assert body["stream"] is True
        return _sse_response(
            _sse_chunk(reasoning="思考过程"),
            _sse_chunk(content="评审结论", finish_reason="stop"),
            _sse_chunk(usage={"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}),
        )

    transport = httpx2.MockTransport(handler)
    async with httpx2.AsyncClient(transport=transport) as http_client:
        model = OpenAIModelClient(_client(http_client))
        request = ModelRequest(
            model="test-model",
            messages=(ChatMessage(role="user", content="hi"),),
            label="agent:security",
            seed=7,
        )
        with capture_logs() as logs:
            await model.complete(request)

    events = [event for event in logs if event.get("event") == "model_response"]
    assert len(events) == 1
    event = events[0]
    assert event["label"] == "agent:security"
    assert event["finish_reason"] == "stop"
    assert event["reasoning"] == "思考过程"
    assert event["content"] == "评审结论"
    assert event["input_tokens"] == 5
    assert event["output_tokens"] == 3
    assert event["tool_calls"] == []


async def test_empty_choices_fail_with_clear_reason() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        # 流式响应一条 choice 都没有（病态响应）：必须显式报错而不是静默空结果
        return _sse_response()

    transport = httpx2.MockTransport(handler)
    async with httpx2.AsyncClient(transport=transport) as http_client:
        model = OpenAIModelClient(_client(http_client))
        with pytest.raises(ValueError, match="choice"):
            await model.complete(_REQUEST)
