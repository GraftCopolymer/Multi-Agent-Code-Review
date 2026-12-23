import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from code_review.parsing.context import LineAnchor, ReviewContext
from code_review.prompting.templates import PromptLibrary
from code_review.review.arbitration import arbitrate
from code_review.review.contracts import (
    AGENT_ORDER,
    AgentRole,
    AgentRunFailure,
    Coverage,
    FinalFinding,
    FindingLocation,
    RawFinding,
    ReviewConfig,
    Severity,
    TokenUsage,
    ToolCall,
)
from code_review.review.engine import build_conclusion
from code_review.review.model import ModelRequest, ModelResult


def _finding(
    fid: str,
    agent: AgentRole,
    severity: Severity,
    *,
    line: int,
    path: str = "src/app.py",
    suggestion: str = "",
) -> RawFinding:
    return RawFinding(
        id=fid,
        agent=agent,
        location=FindingLocation(path=path, side="new", start_line=line, end_line=line),
        kind="demo",
        description=f"{fid} description",
        severity=severity,
        suggestion=suggestion or f"{fid} suggestion",
        confidence=0.7,
        trigger="t",
        impact="i",
    )


def _final(severity: Severity) -> FinalFinding:
    return FinalFinding(
        id="final-x",
        location=FindingLocation(path="src/app.py", side="new", start_line=1, end_line=1),
        kind="demo",
        description="d",
        severity=severity,
        suggestion="s",
        confidence=0.5,
        source_ids=("raw-1",),
        decision_ids=(),
    )


def _context() -> ReviewContext:
    return ReviewContext(
        raw_input="diff",
        anchors=tuple(LineAnchor(path="src/app.py", side="new", line=n) for n in range(1, 12)),
    )


def _library(tmp_path: Path) -> PromptLibrary:
    (tmp_path / "review_common.md").write_text("COMMON", encoding="utf-8")
    (tmp_path / "arbitration.md").write_text("ARBITRATION-MARKER", encoding="utf-8")
    for role in AgentRole:
        (tmp_path / f"{role.value}.md").write_text(f"ROLE:{role.value}", encoding="utf-8")
    return PromptLibrary(tmp_path)


class ScriptedModel:
    """按轮次返回脚本结果，未提供脚本时返回空响应。"""

    def __init__(self, steps: list[ModelResult]) -> None:
        self._steps = list(steps)
        self.requests: list[ModelRequest] = []

    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        self.requests.append(request)
        if not self._steps:
            return ModelResult(text="")
        return self._steps.pop(0)


def _step(*decisions: dict[str, object], usage: tuple[int, int] = (10, 5)) -> ModelResult:
    arguments = json.dumps({"decisions": list(decisions)}, ensure_ascii=False)
    return ModelResult(
        text="",
        input_tokens=usage[0],
        output_tokens=usage[1],
        tool_calls=(
            ToolCall(
                id=f"call-{abs(hash(arguments))}", name="submit_arbitration", arguments=arguments
            ),
        ),
    )


async def test_merge_and_resolve_via_tool_calls(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
        _finding(
            "performance-1",
            AgentRole.PERFORMANCE,
            Severity.MEDIUM,
            line=5,
            suggestion="改为批量查询",
        ),
        _finding(
            "conformance-1",
            AgentRole.CONFORMANCE,
            Severity.MEDIUM,
            line=5,
            suggestion="保持逐条查询",
        ),
        _finding("security-2", AgentRole.SECURITY, Severity.LOW, line=9),
    )
    steps = [
        _step(
            {
                "source_ids": ["security-1", "logic_boundary-1"],
                "action": "merge",
                "rationale": "同一根因",
                "final": {
                    "severity": "high",
                    "description": "合并后的描述",
                    "suggestion": "合并后的建议",
                    "confidence": 0.8,
                },
            },
            {
                "source_ids": ["performance-1", "conformance-1"],
                "action": "resolve",
                "rationale": "建议互斥，采用批量查询",
                "final": {
                    "severity": "medium",
                    "description": "裁决后的描述",
                    "suggestion": "改为批量查询",
                    "confidence": 0.6,
                },
            },
        ),
        ModelResult(text="仲裁完成", input_tokens=10, output_tokens=5),
    ]
    model = ScriptedModel(steps)
    outcome = await arbitrate(
        findings, _context(), ReviewConfig(model="test-model"), model, prompts=_library(tmp_path)
    )

    assert outcome.failures == ()
    assert [decision.id for decision in outcome.decisions] == ["arb-1", "arb-2"]
    assert outcome.decisions[0].kind == "merged"
    assert outcome.decisions[1].kind == "conflict_resolved"
    assert outcome.decisions[1].rationale == "建议互斥，采用批量查询"
    assert outcome.usage == TokenUsage(input_tokens=20, output_tokens=10)
    assert outcome.prompt_version is not None

    assert [finding.severity for finding in outcome.final_findings] == [
        Severity.HIGH,
        Severity.MEDIUM,
        Severity.LOW,
    ]
    first = outcome.final_findings[0]
    assert first.source_ids == ("security-1", "logic_boundary-1")
    assert first.decision_ids == ("arb-1",)
    assert first.description == "合并后的描述"
    second = outcome.final_findings[1]
    assert set(second.source_ids) == {"performance-1", "conformance-1"}
    assert second.suggestion == "改为批量查询"
    third = outcome.final_findings[2]
    assert third.source_ids == ("security-2",)
    assert third.decision_ids == ()

    tool_messages = [message for message in model.requests[1].messages if message.role == "tool"]
    assert tool_messages
    assert all(message.tool_call_id for message in tool_messages)


async def test_dismiss_removes_finding(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
        _finding("security-2", AgentRole.SECURITY, Severity.LOW, line=9),
    )
    steps = [
        _step(
            {"source_ids": ["security-2"], "action": "dismiss", "rationale": "误报，与实际行为不符"}
        )
    ]
    model = ScriptedModel(steps)
    outcome = await arbitrate(
        findings, _context(), ReviewConfig(model="test-model"), model, prompts=_library(tmp_path)
    )

    assert outcome.decisions[0].kind == "dismissed"
    assert outcome.decisions[0].rationale == "误报，与实际行为不符"
    sources = {source for finding in outcome.final_findings for source in finding.source_ids}
    assert sources == {"security-1", "logic_boundary-1"}
    assert len(outcome.final_findings) == 2


async def test_invalid_reference_is_a_correction_not_a_failure(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
    )
    steps = [
        _step({"source_ids": ["ghost-1", "security-1"], "action": "merge", "rationale": "bad"}),
        ModelResult(text="done"),
    ]
    model = ScriptedModel(steps)
    outcome = await arbitrate(
        findings, _context(), ReviewConfig(model="test-model"), model, prompts=_library(tmp_path)
    )

    assert outcome.failures == ()
    assert [rejected.reason for rejected in outcome.rejected_decisions] == [
        "引用未知意见 ID: ghost-1"
    ]
    tool_messages = [message for message in model.requests[1].messages if message.role == "tool"]
    assert any("ghost-1" in message.content for message in tool_messages)
    sources = {source for finding in outcome.final_findings for source in finding.source_ids}
    assert sources == {"security-1", "logic_boundary-1"}


async def test_unknown_tool_and_bad_arguments_are_call_failures(tmp_path: Path) -> None:
    from structlog.testing import capture_logs

    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
    )
    steps = [
        ModelResult(
            text="",
            tool_calls=(
                ToolCall(id="call-1", name="not_a_tool", arguments="{}"),
                ToolCall(id="call-2", name="submit_arbitration", arguments="not json"),
            ),
        ),
        ModelResult(text="done"),
    ]
    model = ScriptedModel(steps)
    config = ReviewConfig(model="test-model")

    with capture_logs() as logs:
        outcome = await arbitrate(findings, _context(), config, model, prompts=_library(tmp_path))

    assert any("未知工具" in failure for failure in outcome.failures)
    assert any("工具参数不合法" in failure for failure in outcome.failures)
    tool_results = [event for event in logs if event.get("event") == "tool_result"]
    assert len(tool_results) == 2


async def test_truncated_final_output_is_recorded_as_failure(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
    )
    steps = [ModelResult(text="部分思考", finish_reason="length")]
    model = ScriptedModel(steps)

    outcome = await arbitrate(
        findings, _context(), ReviewConfig(model="test-model"), model, prompts=_library(tmp_path)
    )

    assert any("截断" in failure for failure in outcome.failures)
    assert len(model.requests) == 1


async def test_round_exhaustion_triggers_submit_only_wrap_up(tmp_path: Path) -> None:
    from code_review.ingestion.repository import RepositoryCheckout

    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    checkout = RepositoryCheckout(root=root, commit="head456")
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
    )
    browse = ModelResult(
        text="",
        tool_calls=(
            ToolCall(id="call-browse", name="search_text", arguments='{"query": "VALUE"}'),
        ),
    )
    submit = _step(
        {
            "source_ids": ["security-1", "logic_boundary-1"],
            "action": "merge",
            "rationale": "同一根因",
        }
    )
    steps = [browse, browse.model_copy(), submit]
    model = ScriptedModel(steps)
    config = ReviewConfig(model="test-model", arbitration_max_rounds=2, context_level="repository")

    outcome = await arbitrate(
        findings,
        _context(),
        config,
        model,
        prompts=_library(tmp_path),
        repository=checkout,
    )

    assert len(model.requests) == 3
    wrap_up = model.requests[2]
    assert [tool.name for tool in wrap_up.tools] == ["submit_arbitration"]
    assert "轮数已用尽" in wrap_up.messages[-1].content
    assert outcome.decisions[0].kind == "merged"
    assert outcome.failures == ()


async def test_wrap_up_without_submission_is_recorded_as_failure(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
    )
    ghost = _step({"source_ids": ["ghost-1"], "action": "dismiss", "rationale": "bad"})
    steps = [ghost, ghost.model_copy(), ModelResult(text="无法裁决")]
    model = ScriptedModel(steps)
    config = ReviewConfig(model="test-model", arbitration_max_rounds=2)

    outcome = await arbitrate(
        findings, _context(), config, model, prompts=_library(tmp_path)
    )

    assert len(model.requests) == 3
    assert [tool.name for tool in model.requests[2].tools] == ["submit_arbitration"]
    assert outcome.decisions == ()
    assert any("未提交任何裁决" in failure for failure in outcome.failures)
    assert len(outcome.final_findings) == 2


async def test_review_config_requires_positive_rounds() -> None:
    with pytest.raises(ValidationError):
        ReviewConfig(model="test-model", arbitration_max_rounds=0)


async def test_resolve_without_final_needs_review(tmp_path: Path) -> None:
    findings = (
        _finding(
            "performance-1",
            AgentRole.PERFORMANCE,
            Severity.MEDIUM,
            line=5,
            suggestion="改为批量查询",
        ),
        _finding(
            "conformance-1",
            AgentRole.CONFORMANCE,
            Severity.MEDIUM,
            line=5,
            suggestion="保持逐条查询",
        ),
    )
    steps = [
        _step(
            {
                "source_ids": ["performance-1", "conformance-1"],
                "action": "resolve",
                "rationale": "证据不足，无法裁决",
            }
        )
    ]
    outcome = await arbitrate(
        findings,
        _context(),
        ReviewConfig(model="test-model"),
        ScriptedModel(steps),
        prompts=_library(tmp_path),
    )

    assert outcome.decisions[0].kind == "needs_review"
    assert len(outcome.final_findings) == 2
    assert all(finding.decision_ids == ("arb-1",) for finding in outcome.final_findings)


async def test_duplicate_claim_is_rejected(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
        _finding("security-2", AgentRole.SECURITY, Severity.LOW, line=9),
    )
    steps = [
        _step(
            {
                "source_ids": ["security-1", "logic_boundary-1"],
                "action": "merge",
                "rationale": "ok",
            },
            {
                "source_ids": ["logic_boundary-1", "security-2"],
                "action": "merge",
                "rationale": "again",
            },
        )
    ]
    outcome = await arbitrate(
        findings,
        _context(),
        ReviewConfig(model="test-model"),
        ScriptedModel(steps),
        prompts=_library(tmp_path),
    )

    assert len(outcome.decisions) == 1
    assert outcome.failures == ()
    assert [rejected.reason for rejected in outcome.rejected_decisions] == [
        "意见已被其他裁决处理: logic_boundary-1"
    ]
    assert len(outcome.final_findings) == 2


async def test_single_finding_skips_model(tmp_path: Path) -> None:
    findings = (_finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),)
    model = ScriptedModel([])

    outcome = await arbitrate(
        findings, _context(), ReviewConfig(model="test-model"), model, prompts=_library(tmp_path)
    )

    assert model.requests == []
    assert len(outcome.final_findings) == 1


async def test_merge_disabled_rejects_merge(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
    )
    steps = [
        _step(
            {"source_ids": ["security-1", "logic_boundary-1"], "action": "merge", "rationale": "x"}
        )
    ]
    config = ReviewConfig(model="test-model", dedup_enabled=False)

    outcome = await arbitrate(
        findings, _context(), config, ScriptedModel(steps), prompts=_library(tmp_path)
    )

    assert any("语义去重已关闭" in rejected.reason for rejected in outcome.rejected_decisions)
    assert len(outcome.final_findings) == 2


async def test_max_rounds_stops_loop(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
    )
    steps = [
        _step(
            {"source_ids": ["security-1", "logic_boundary-1"], "action": "merge", "rationale": "ok"}
        ),
        _step(
            {
                "source_ids": ["security-1", "logic_boundary-1"],
                "action": "keep",
                "rationale": "again",
            }
        ),
        _step({"source_ids": ["security-1"], "action": "keep", "rationale": "third"}),
    ]
    config = ReviewConfig(model="test-model", arbitration_max_rounds=1)
    model = ScriptedModel(steps)

    outcome = await arbitrate(findings, _context(), config, model, prompts=_library(tmp_path))

    assert len(model.requests) == 1
    assert len(outcome.decisions) == 1


async def test_final_ids_follow_sort_order(tmp_path: Path) -> None:
    findings = (
        _finding("a-1", AgentRole.SECURITY, Severity.LOW, line=1, path="src/a.py"),
        _finding("b-1", AgentRole.SECURITY, Severity.HIGH, line=3, path="src/b.py"),
    )
    outcome = await arbitrate(
        findings,
        _context(),
        ReviewConfig(model="test-model"),
        ScriptedModel([]),
        prompts=_library(tmp_path),
    )

    assert [finding.id for finding in outcome.final_findings] == ["final-1", "final-2"]
    assert [finding.severity for finding in outcome.final_findings] == [
        Severity.HIGH,
        Severity.LOW,
    ]


async def test_findings_grouped_by_file_and_severity(tmp_path: Path) -> None:
    findings = (
        _finding("b-1", AgentRole.SECURITY, Severity.LOW, line=1, path="src/b.py"),
        _finding("b-2", AgentRole.SECURITY, Severity.HIGH, line=3, path="src/b.py"),
        _finding("a-1", AgentRole.SECURITY, Severity.MEDIUM, line=2, path="src/a.py"),
    )
    model = ScriptedModel([])

    await arbitrate(
        findings, _context(), ReviewConfig(model="test-model"), model, prompts=_library(tmp_path)
    )

    user = model.requests[0].messages[-1].content
    b_group = user.index("- 文件 src/b.py")
    a_group = user.index("- 文件 src/a.py")
    assert b_group < a_group
    assert user.index("b-2", b_group) < user.index("b-1", b_group)
    assert "位置(new)" in user
    assert "证据:" in user


async def test_repository_tools_available_when_provided(tmp_path: Path) -> None:
    from code_review.ingestion.repository import RepositoryCheckout

    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text(
        "def load():\n    return open('x').read()\n", encoding="utf-8"
    )
    checkout = RepositoryCheckout(root=root, commit="head456")
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
    )
    steps = [
        ModelResult(
            text="",
            tool_calls=(
                ToolCall(
                    id="call-search",
                    name="search_text",
                    arguments=json.dumps({"query": "open"}),
                ),
            ),
        ),
        _step(
            {
                "source_ids": ["security-1", "logic_boundary-1"],
                "action": "merge",
                "rationale": "查证代码后确认同一根因",
            }
        ),
        ModelResult(text="仲裁完成"),
    ]
    model = ScriptedModel(steps)
    config = ReviewConfig(model="test-model", context_level="repository")

    outcome = await arbitrate(
        findings,
        _context(),
        config,
        model,
        prompts=_library(tmp_path),
        repository=checkout,
    )

    tool_names = [tool.name for tool in model.requests[0].tools]
    assert {"submit_arbitration", "search_text", "locate_symbol", "read_lines"} == set(tool_names)
    tool_messages = [message for message in model.requests[1].messages if message.role == "tool"]
    assert any("src/app.py" in message.content for message in tool_messages)
    assert outcome.decisions[0].kind == "merged"


async def test_repository_tools_absent_without_checkout(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic_boundary-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
    )
    model = ScriptedModel([])

    await arbitrate(
        findings, _context(), ReviewConfig(model="test-model"), model, prompts=_library(tmp_path)
    )

    assert [tool.name for tool in model.requests[0].tools] == ["submit_arbitration"]


def test_conclusion_order_and_partial_coverage() -> None:
    complete = Coverage(complete=True, attempted=AGENT_ORDER, succeeded=AGENT_ORDER, failed=())
    partial = Coverage(
        complete=False,
        attempted=AGENT_ORDER,
        succeeded=AGENT_ORDER[:2],
        failed=(AgentRunFailure(agent=AgentRole.SECURITY, reason="timeout"),),
    )

    red = build_conclusion((_final(Severity.HIGH), _final(Severity.MEDIUM)), complete, 3)
    assert red.verdict == "red"
    assert build_conclusion((_final(Severity.MEDIUM),), complete, 3).verdict == "yellow"
    assert build_conclusion((), complete, 3).verdict == "green"
    two_low = build_conclusion((_final(Severity.LOW), _final(Severity.LOW)), complete, 3)
    assert two_low.verdict == "green"
    five_low = build_conclusion(tuple(_final(Severity.LOW) for _ in range(5)), complete, 3)
    assert five_low.verdict == "yellow"
    assert build_conclusion((), partial, 3).verdict == "yellow"
    assert build_conclusion((_final(Severity.LOW),), partial, 3).verdict == "yellow"


def test_decision_input_requires_rationale() -> None:
    with pytest.raises(ValidationError):
        from code_review.review.arbitration import DecisionInput

        DecisionInput(source_ids=("a",), action="merge", rationale="")
