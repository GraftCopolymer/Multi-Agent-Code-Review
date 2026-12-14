import json
from typing import Any

import pytest
from pydantic import BaseModel, Field

from code_review.review.contracts import ToolCall, ToolSpec
from code_review.review.tooling import JsonTool, ToolRegistry


class EchoInput(BaseModel):
    text: str = Field(min_length=1)


class EchoTool(JsonTool[EchoInput]):
    name = "echo_tool"
    description = "原样返回输入文本"
    input_model = EchoInput

    async def invoke(self, payload: EchoInput) -> dict[str, Any]:
        return {"echo": payload.text}


class BoomTool(JsonTool[EchoInput]):
    name = "boom_tool"
    description = "总是失败"
    input_model = EchoInput

    async def invoke(self, payload: EchoInput) -> dict[str, Any]:
        raise ValueError("路径越界")


def _call(name: str, arguments: str, *, id_: str = "call-1") -> ToolCall:
    return ToolCall(id=id_, name=name, arguments=arguments)


def test_registry_rejects_duplicate_names() -> None:
    with pytest.raises(ValueError, match="echo_tool"):
        ToolRegistry((EchoTool(), EchoTool()), label="test")


def test_specs_follow_registration_order() -> None:
    registry = ToolRegistry((EchoTool(), BoomTool()), label="test")

    specs = registry.specs()

    assert [spec.name for spec in specs] == ["echo_tool", "boom_tool"]
    assert all(isinstance(spec, ToolSpec) for spec in specs)
    assert specs[0].description == "原样返回输入文本"
    assert specs[0].parameters["required"] == ["text"]


def test_registry_knows_registered_names() -> None:
    registry = ToolRegistry((EchoTool(),), label="test")

    assert registry.knows("echo_tool") is True
    assert registry.knows("other") is False


async def test_dispatch_routes_to_tool() -> None:
    registry = ToolRegistry((EchoTool(),), label="test")

    message = await registry.dispatch(_call("echo_tool", json.dumps({"text": "hi"})))

    assert message.role == "tool"
    assert message.tool_call_id == "call-1"
    assert json.loads(message.content) == {"echo": "hi"}


async def test_dispatch_unknown_tool_returns_error_message() -> None:
    registry = ToolRegistry((EchoTool(),), label="test")

    message = await registry.dispatch(_call("nope", "{}", id_="call-9"))

    assert "未知工具: nope" in message.content
    assert message.tool_call_id == "call-9"


async def test_json_tool_rejects_malformed_arguments() -> None:
    message = await EchoTool().run(_call("echo_tool", "not json"))

    assert message.role == "tool"
    assert message.content.startswith("echo_tool 失败")


async def test_json_tool_converts_invoke_errors_to_messages() -> None:
    message = await BoomTool().run(_call("boom_tool", json.dumps({"text": "x"})))

    assert "boom_tool 失败" in message.content
    assert "路径越界" in message.content


async def test_dispatch_logs_call_and_result_once() -> None:
    from structlog.testing import capture_logs

    registry = ToolRegistry((EchoTool(), BoomTool()), label="test")

    with capture_logs() as logs:
        await registry.dispatch(_call("echo_tool", json.dumps({"text": "hi"}), id_="call-a"))
        await registry.dispatch(_call("nope", "{}", id_="call-b"))

    tool_calls = [event for event in logs if event.get("event") == "tool_call"]
    tool_results = [event for event in logs if event.get("event") == "tool_result"]
    assert len(tool_calls) == 2
    assert len(tool_results) == 2
    assert tool_results[0]["result"] == json.dumps({"echo": "hi"}, ensure_ascii=False)
    assert "未知工具" in tool_results[1]["result"]
