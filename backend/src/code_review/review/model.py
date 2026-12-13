from typing import Any, Protocol

import structlog
from openai import APIConnectionError, APIStatusError, AsyncOpenAI
from pydantic import BaseModel, ConfigDict
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

from code_review.review.contracts import ChatMessage

logger = structlog.get_logger()


class ModelRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: str
    messages: tuple[ChatMessage, ...]
    temperature: float | None = None
    max_tokens: int | None = None
    seed: int | None = None
    label: str | None = None


class ModelResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class ModelClient(Protocol):
    async def complete(self, request: ModelRequest) -> ModelResult: ...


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

    async def complete(self, request: ModelRequest) -> ModelResult:
        retrying = AsyncRetrying(
            retry=retry_if_exception(_is_retryable),
            stop=stop_after_attempt(self._max_attempts),
            wait=wait_exponential(multiplier=self._wait_seconds, max=4),
            reraise=True,
        )
        return await retrying(self._complete_once, request)

    async def _complete_once(self, request: ModelRequest) -> ModelResult:
        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": [
                {"role": message.role, "content": message.content} for message in request.messages
            ],
        }
        if request.temperature is not None:
            kwargs["temperature"] = request.temperature
        if request.max_tokens is not None:
            kwargs["max_tokens"] = request.max_tokens
        if request.seed is not None:
            kwargs["seed"] = request.seed
        response = await self._client.chat.completions.create(**kwargs)
        if not response.choices:
            raise ValueError("模型响应缺少 choices")
        choice = response.choices[0]
        message = choice.message
        extra = message.model_extra or {}
        reasoning = extra.get("reasoning_content") if isinstance(extra, dict) else None
        usage = response.usage
        result = ModelResult(
            text=message.content or "",
            input_tokens=usage.prompt_tokens if usage is not None else None,
            output_tokens=usage.completion_tokens if usage is not None else None,
        )
        logger.info(
            "model_response",
            label=request.label,
            model=request.model,
            finish_reason=choice.finish_reason,
            reasoning=reasoning,
            content=result.text,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            tool_calls=[],
        )
        return result
