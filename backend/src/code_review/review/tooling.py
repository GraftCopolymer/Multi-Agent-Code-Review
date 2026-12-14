"""统一的工具抽象：定义（ToolSpec）、参数校验、执行与回包序列化内聚在 Tool 内。

ToolRegistry 负责登记去重、schema 列表、分发与 tool_call/tool_result 日志；
多轮编排（如仲裁循环）只面向注册表，不感知具体工具。
"""

import json
from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any, Protocol

import structlog
from pydantic import BaseModel, ValidationError

from code_review.review.contracts import ChatMessage, ToolCall, ToolSpec

logger = structlog.get_logger()


class Tool(Protocol):
    """一个工具 = 模型侧定义（spec）+ 执行侧实现（run）。"""

    name: str

    def spec(self) -> ToolSpec: ...

    async def run(self, call: ToolCall) -> ChatMessage: ...


class JsonTool[TModel: BaseModel](ABC):
    """JSON 参数工具模板：子类声明 name/description/input_model 并实现 invoke，
    参数校验、错误回包与 JSON 序列化由基类完成。"""

    name: str
    description: str
    input_model: type[TModel]

    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name,
            description=self.description,
            parameters=self.input_model.model_json_schema(),
        )

    async def run(self, call: ToolCall) -> ChatMessage:
        try:
            payload = self.input_model.model_validate_json(call.arguments)
        except ValidationError as exc:
            return self._invalid_params(call, exc)
        try:
            result = await self.invoke(payload)
        except (ValidationError, ValueError) as exc:
            reason = f"{self.name} 失败: {exc}"
            return ChatMessage(role="tool", content=reason, tool_call_id=call.id)
        content = json.dumps(result, ensure_ascii=False)
        return ChatMessage(role="tool", content=content, tool_call_id=call.id)

    def _invalid_params(self, call: ToolCall, exc: ValidationError) -> ChatMessage:
        reason = f"{self.name} 失败: {exc}"
        return ChatMessage(role="tool", content=reason, tool_call_id=call.id)

    @abstractmethod
    async def invoke(self, payload: TModel) -> dict[str, Any]: ...


class ToolRegistry:
    """按名登记工具，重复注册报错；分发未知工具时返回错误回包而非抛异常。"""

    def __init__(self, tools: Sequence[Tool], *, label: str) -> None:
        self._label = label
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            if tool.name in self._tools:
                raise ValueError(f"工具 {tool.name} 重复注册")
            self._tools[tool.name] = tool

    def knows(self, name: str) -> bool:
        return name in self._tools

    def specs(self) -> tuple[ToolSpec, ...]:
        return tuple(tool.spec() for tool in self._tools.values())

    async def dispatch(self, call: ToolCall) -> ChatMessage:
        logger.info("tool_call", label=self._label, tool=call.name, arguments=call.arguments)
        tool = self._tools.get(call.name)
        if tool is None:
            message = ChatMessage(
                role="tool", content=f"未知工具: {call.name}", tool_call_id=call.id
            )
        else:
            message = await tool.run(call)
        logger.info("tool_result", label=self._label, tool=call.name, result=message.content)
        return message
