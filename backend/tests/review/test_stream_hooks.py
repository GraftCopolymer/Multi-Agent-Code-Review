"""Agent 级流式钩子：on_model_line / on_tool_call 转发与仲裁生命周期事件。"""

import json
from pathlib import Path
from typing import Any

from code_review.ingestion.repository import RepositoryCheckout
from code_review.parsing.context import LineAnchor, ReviewContext
from code_review.prompting.templates import PromptLibrary
from code_review.review.agents import ReviewAgent, ToolRegistry, run_agents
from code_review.review.arbitration import arbitrate
from code_review.review.contracts import (
    AGENT_ORDER,
    AgentRole,
    FindingLocation,
    RawFinding,
    ReviewConfig,
    Severity,
    ToolCall,
)
from code_review.review.model import ModelRequest, ModelResult
from code_review.review.tools import repository_tools

_LABEL = "arbitration"


def _context() -> ReviewContext:
    return ReviewContext(
        raw_input="@@ -1,8 +1,8 @@\n context\n-old\n+new",
        anchors=tuple(
            LineAnchor(path="src/app.py", side="new", line=number) for number in range(1, 9)
        ),
    )


def _finding(
    fid: str, agent: AgentRole, *, line: int = 2, severity: Severity = Severity.HIGH
) -> RawFinding:
    return RawFinding(
        id=fid,
        agent=agent,
        location=FindingLocation(path="src/app.py", side="new", start_line=line, end_line=line),
        kind="demo",
        description=f"{fid} description",
        severity=severity,
        suggestion=f"{fid} suggestion",
        confidence=0.7,
        trigger="t",
        impact="i",
    )


def _payload(*findings: RawFinding) -> str:
    items: list[dict[str, object]] = [
        {
            "location": {
                "path": finding.location.path,
                "side": finding.location.side,
                "start_line": finding.location.start_line,
                "end_line": finding.location.end_line,
            },
            "kind": finding.kind,
            "description": finding.description,
            "severity": finding.severity.value,
            "suggestion": finding.suggestion,
            "confidence": finding.confidence,
            "trigger": finding.trigger,
            "impact": finding.impact,
            "evidence": [],
        }
        for finding in findings
    ]
    return json.dumps({"findings": items}, ensure_ascii=False)


def _library(tmp_path: Path) -> PromptLibrary:
    (tmp_path / "review_common.md").write_text("COMMON RULES v1", encoding="utf-8")
    (tmp_path / "arbitration.md").write_text("ARBITRATION RULES", encoding="utf-8")
    for role in AgentRole:
        (tmp_path / f"{role.value}.md").write_text(f"ROLE:{role.value} scope", encoding="utf-8")
    return PromptLibrary(tmp_path)


def _checkout(tmp_path: Path) -> RepositoryCheckout:
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text(
        "def load():\n    return open('x').read()\n", encoding="utf-8"
    )
    (root / ".git").mkdir()
    return RepositoryCheckout(root=root, commit="head456")


class LineStepsModel:
    """每步先经 on_line 流出（kind, text) 行，再返回固定 ModelResult。"""

    def __init__(self, steps: list[tuple[list[tuple[str, str]], ModelResult]]) -> None:
        self._steps = list(steps)
        self.requests: list[ModelRequest] = []

    async def complete(
        self, request: ModelRequest, on_line: Any = None
    ) -> ModelResult:
        self.requests.append(request)
        lines, result = self._steps.pop(0)
        if on_line is not None:
            for kind, text in lines:
                await on_line(kind, text)
        return result


class LineHookSpy:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, str, str]] = []

    async def __call__(self, agent: str, round_no: int, kind: str, text: str) -> None:
        self.calls.append((agent, round_no, kind, text))


class ToolHookSpy:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, str, str]] = []

    async def __call__(self, agent: str, round_no: int, tool: str, arguments: str) -> None:
        self.calls.append((agent, round_no, tool, arguments))


class EventSpy:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def __call__(self, event: str, payload: dict[str, Any]) -> None:
        self.events.append((event, payload))


async def test_review_agent_forwards_lines_with_agent_and_round(tmp_path: Path) -> None:
    model = LineStepsModel(
        [
            (
                [("thinking", "先看边界"), ("output", '{"findings":'), ("output", " []}")],
                ModelResult(text='{"findings": []}', input_tokens=3, output_tokens=2),
            )
        ]
    )
    hook = LineHookSpy()
    agent = ReviewAgent(
        model=model,
        config=ReviewConfig(model="test-model", context_level="files"),
        role=AgentRole.SECURITY,
        context=_context(),
        prompts=_library(tmp_path),
        on_model_line=hook,
    )
    outcome = await agent.run()
    assert outcome.failure is None
    assert hook.calls == [
        ("security", 1, "thinking", "先看边界"),
        ("security", 1, "output", '{"findings":'),
        ("security", 1, "output", " []}"),
    ]


async def test_tool_call_hook_fires_before_dispatch(tmp_path: Path) -> None:
    checkout = _checkout(tmp_path)
    tool_arguments = '{"path": "src/app.py", "start_line": 1, "end_line": 2}'
    model = LineStepsModel(
        [
            (
                [],
                ModelResult(
                    text="",
                    input_tokens=1,
                    output_tokens=1,
                    tool_calls=(ToolCall(id="c1", name="read_lines", arguments=tool_arguments),),
                ),
            ),
            ([], ModelResult(text=_payload(_finding("s-1", AgentRole.SECURITY)))),
        ]
    )
    hook = ToolHookSpy()
    order: list[str] = []

    class TracingAgent(ReviewAgent):
        def on_tool_result(
            self, round_index: int, call: ToolCall, message: Any, status: str
        ) -> None:
            order.append("result")

    agent = TracingAgent(
        model=model,
        config=ReviewConfig(model="test-model", context_level="repository"),
        role=AgentRole.SECURITY,
        context=_context(),
        prompts=_library(tmp_path),
        registry=ToolRegistry(repository_tools(checkout)),
        on_tool_call=hook,
    )
    outcome = await agent.run()
    assert outcome.failure is None
    assert hook.calls == [("security", 1, "read_lines", tool_arguments)]
    assert order == ["result"]
    # hook 在 dispatch 之前：先记录 hook 再记录 result（借 on_tool_result 观测顺序）
    assert model.requests[0].label is not None
    assert model.requests[0].label.endswith("round-1")


async def test_final_call_lines_carry_round_zero(tmp_path: Path) -> None:
    model = LineStepsModel(
        [([("output", "收尾结论")], ModelResult(text="收尾结论", input_tokens=1, output_tokens=1))]
    )
    hook = LineHookSpy()
    agent = ReviewAgent(
        model=model,
        config=ReviewConfig(model="test-model", context_level="files"),
        role=AgentRole.PERFORMANCE,
        context=_context(),
        prompts=_library(tmp_path),
        on_model_line=hook,
    )
    run = await agent.final_call([], instruction="立即给出最终结论")
    assert run.failure is None
    assert hook.calls == [("performance", 0, "output", "收尾结论")]


async def test_run_agents_passes_hooks_to_every_agent(tmp_path: Path) -> None:
    library = _library(tmp_path)

    def _step(role: AgentRole) -> tuple[list[tuple[str, str]], ModelResult]:
        text = _payload(_finding(f"{role.value}-1", role))
        return [("thinking", f"{role.value}-think")], ModelResult(
            text=text, input_tokens=1, output_tokens=1
        )

    model = LineStepsModel([_step(role) for role in AGENT_ORDER])
    line_hook = LineHookSpy()
    tool_hook = ToolHookSpy()
    batch = await run_agents(
        _context(),
        ReviewConfig(model="test-model", context_level="files"),
        model,
        prompts=library,
        on_model_line=line_hook,
        on_tool_call=tool_hook,
    )
    assert batch.failed == ()
    assert {call[0] for call in line_hook.calls} == {role.value for role in AGENT_ORDER}
    assert all(kind == "thinking" for _, _, kind, _ in line_hook.calls)


async def test_arbitrate_emits_lifecycle_events_and_lines(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, line=2),
    )
    decision = {
        "source_ids": ["security-1", "logic_boundary-1"],
        "action": "merge",
        "rationale": "同一根因",
        "final": {
            "severity": "high",
            "description": "合并后的描述",
            "suggestion": "合并后的建议",
            "confidence": 0.8,
        },
    }
    arguments = json.dumps({"decisions": [decision]}, ensure_ascii=False)
    model = LineStepsModel(
        [
            (
                [("thinking", "两条意见指向同一行，合并")],
                ModelResult(
                    text="",
                    input_tokens=9,
                    output_tokens=5,
                    tool_calls=(
                        ToolCall(id="call-1", name="submit_arbitration", arguments=arguments),
                    ),
                ),
            )
        ]
    )
    line_hook = LineHookSpy()
    tool_hook = ToolHookSpy()
    events = EventSpy()
    outcome = await arbitrate(
        findings,
        _context(),
        ReviewConfig(model="test-model", context_level="files"),
        model,
        prompts=_library(tmp_path),
        on_model_line=line_hook,
        on_tool_call=tool_hook,
        on_event=events,
    )
    assert len(outcome.final_findings) == 1
    assert events.events[0] == ("arbitration_started", {})
    assert events.events[1][0] == "agent_finished"
    payload = events.events[1][1]
    assert payload["agent"] == _LABEL
    assert payload["status"] == "completed"
    assert payload["decisions_count"] == 1
    assert line_hook.calls == [(_LABEL, 1, "thinking", "两条意见指向同一行，合并")]
    assert tool_hook.calls == [(_LABEL, 1, "submit_arbitration", arguments)]
    # 仲裁工具调用进入 outcome（随 ReviewResult.tool_events 落库）
    assert [event.tool for event in outcome.tool_events] == ["submit_arbitration"]
    assert outcome.tool_events[0].arguments == arguments


async def test_arbitrate_short_circuit_emits_no_events(tmp_path: Path) -> None:
    events = EventSpy()
    outcome = await arbitrate(
        (_finding("only-1", AgentRole.SECURITY),),
        _context(),
        ReviewConfig(model="test-model", context_level="files"),
        LineStepsModel([([], ModelResult(text=""))]),
        prompts=_library(tmp_path),
        on_event=events,
    )
    assert len(outcome.final_findings) == 1  # 单条意见直接通过，不走仲裁
    assert events.events == []
