from collections.abc import Awaitable, Callable
from typing import Any, Literal, Protocol

import structlog
from openai import APIConnectionError, APIStatusError, AsyncOpenAI
from pydantic import BaseModel, ConfigDict
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

from code_review.review.contracts import ChatMessage, ToolCall, ToolSpec

logger = structlog.get_logger()

LineKind = Literal["thinking", "output"]
ModelLineCallback = Callable[["LineKind", str], Awaitable[None]]


class MidStreamError(Exception):
    """流式响应已开始后中断：不可安全重试（重试会重复输出已下发的行）。"""


class ModelRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: str
    messages: tuple[ChatMessage, ...]
    temperature: float | None = None
    max_tokens: int | None = None
    seed: int | None = None
    label: str | None = None
    tools: tuple[ToolSpec, ...] = ()


class ToolCallRecord(BaseModel):
    """日志用的一条工具调用摘要。"""

    model_config = ConfigDict(frozen=True)

    name: str
    arguments: str


class ModelResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    finish_reason: str | None = None


class ModelClient(Protocol):
    async def complete(
        self, request: ModelRequest, on_line: ModelLineCallback | None = None
    ) -> ModelResult: ...


_RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, APIConnectionError):
        return True
    return isinstance(exc, APIStatusError) and exc.status_code in _RETRYABLE_STATUS


class OpenAIModelClient:
    def __init__(
        self, client: AsyncOpenAI, *, max_attempts: int = 3, wait_seconds: float = 0.5
    ) -> None:
        # 关闭 SDK 内置重试，重试策略统一由 tenacity 控制
        client.max_retries = 0
        self._client = client
        self._max_attempts = max_attempts
        self._wait_seconds = wait_seconds

    async def complete(
        self, request: ModelRequest, on_line: ModelLineCallback | None = None
    ) -> ModelResult:
        retrying = AsyncRetrying(
            retry=retry_if_exception(_is_retryable),
            stop=stop_after_attempt(self._max_attempts),
            wait=wait_exponential(multiplier=self._wait_seconds, max=4),
            reraise=True,
        )
        return await retrying(self._complete_once, request, on_line)

    async def _complete_once(
        self, request: ModelRequest, on_line: ModelLineCallback | None = None
    ) -> ModelResult:
        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": [_serialize_message(message) for message in request.messages],
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if request.temperature is not None:
            kwargs["temperature"] = request.temperature
        if request.max_tokens is not None:
            kwargs["max_tokens"] = request.max_tokens
        if request.seed is not None:
            kwargs["seed"] = request.seed
        if request.tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in request.tools
            ]
        stream = await self._client.chat.completions.create(**kwargs)
        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        output_buffer: list[str] = []
        thinking_buffer: list[str] = []
        tool_acc: dict[int, dict[str, str]] = {}
        usage = None
        finish_reason: str | None = None
        received_any = False
        saw_choice = False
        try:
            async for chunk in stream:
                received_any = True
                if chunk.usage is not None:
                    usage = chunk.usage
                if not chunk.choices:
                    continue
                saw_choice = True
                choice = chunk.choices[0]
                if choice.finish_reason:
                    finish_reason = choice.finish_reason
                delta = choice.delta
                if delta is None:
                    continue
                extra = delta.model_extra or {}
                reasoning = extra.get("reasoning_content") if isinstance(extra, dict) else None
                if reasoning:
                    reasoning_parts.append(reasoning)
                    if on_line is not None:
                        await _emit_lines("thinking", reasoning, thinking_buffer, on_line)
                if delta.content:
                    text_parts.append(delta.content)
                    if on_line is not None:
                        await _emit_output_chunks(delta.content, output_buffer, on_line)
                for call in delta.tool_calls or []:
                    acc = tool_acc.setdefault(call.index, {"id": "", "name": "", "arguments": ""})
                    if call.id:
                        acc["id"] = call.id
                    if call.function is not None:
                        if call.function.name:
                            acc["name"] = call.function.name
                        if call.function.arguments:
                            acc["arguments"] += call.function.arguments
        except (APIConnectionError, APIStatusError) as exc:
            if received_any:
                # 流已开始：重试会导致已下发行重复，直接失败
                raise MidStreamError(f"流式响应中断: {type(exc).__name__}") from exc
            raise
        if on_line is not None:
            await _flush_buffer("thinking", thinking_buffer, on_line)
            await _flush_buffer("output", output_buffer, on_line)
        if not saw_choice:
            raise ValueError("模型流未返回任何 choice")
        tool_calls = tuple(
            ToolCall(id=acc["id"], name=acc["name"], arguments=acc["arguments"])
            for _, acc in sorted(tool_acc.items())
        )
        result = ModelResult(
            text="".join(text_parts),
            input_tokens=usage.prompt_tokens if usage is not None else None,
            output_tokens=usage.completion_tokens if usage is not None else None,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
        )
        logger.info(
            "model_response",
            label=request.label,
            model=request.model,
            finish_reason=result.finish_reason,
            reasoning="".join(reasoning_parts),
            content=result.text,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            tool_calls=[{"name": call.name, "arguments": call.arguments} for call in tool_calls],
        )
        return result


async def _emit_lines(
    kind: LineKind, delta: str, buffer: list[str], on_line: ModelLineCallback
) -> None:
    """增量入缓冲，凑满行即逐行回调（空行不回调）；残行留待流结束 flush。"""
    buffer.append(delta)
    joined = "".join(buffer)
    if "\n" not in joined:
        return
    buffer.clear()
    *complete_lines, remainder = joined.split("\n")
    for line in complete_lines:
        if line:
            await on_line(kind, line)
    if remainder:
        buffer.append(remainder)


_OUTPUT_SOFT_CAP = 240


def _find_output_boundary(text: str) -> int | None:
    """首个输出切分位置（边界字符之后）：换行或字符串外的结构收口（}/]）。"""
    in_string = False
    escaped = False
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if in_string:
            if char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "\n" or char in "}]":
            return index + 1
    return None


async def _emit_output_chunks(
    delta: str, buffer: list[str], on_line: ModelLineCallback
) -> None:
    """输出发射：换行 / JSON 结构收口 / 240 字符兜底处切分；分块保留原字符，
    前端按拼接顺序重组即可零损还原（意见对象在结构收口处逐个完整可见）。"""
    buffer.append(delta)
    while True:
        joined = "".join(buffer)
        if not joined:
            return
        boundary = _find_output_boundary(joined)
        if boundary is None:
            if len(joined) <= _OUTPUT_SOFT_CAP:
                return
            cut = _OUTPUT_SOFT_CAP
        else:
            cut = boundary
        chunk = joined[:cut]
        buffer.clear()
        buffer.append(joined[cut:])
        await on_line("output", chunk)


async def _flush_buffer(
    kind: LineKind, buffer: list[str], on_line: ModelLineCallback
) -> None:
    if buffer:
        remainder = "".join(buffer)
        buffer.clear()
        if remainder:
            await on_line(kind, remainder)


def _serialize_message(message: ChatMessage) -> dict[str, Any]:
    entry: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_call_id is not None:
        entry["tool_call_id"] = message.tool_call_id
    if message.tool_calls:
        entry["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    return entry
