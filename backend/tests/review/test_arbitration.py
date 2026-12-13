import json
from pathlib import Path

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
    for role in AgentRole:
        (tmp_path / f"{role.value}.md").write_text(f"ROLE:{role.value}", encoding="utf-8")
    (tmp_path / "arbitration.md").write_text("ARBITRATION-MARKER", encoding="utf-8")
    return PromptLibrary(tmp_path)


class FixedModel:
    def __init__(self, text: str) -> None:
        self._text = text
        self.requests: list[ModelRequest] = []

    async def complete(self, request: ModelRequest) -> ModelResult:
        self.requests.append(request)
        return ModelResult(text=self._text)


async def test_final_finding_has_source_ids_and_decision(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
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
    text = json.dumps(
        {
            "groups": [
                {
                    "source_ids": ["security-1", "logic-1"],
                    "verdict": "duplicate",
                    "rationale": "同一根因的重复意见",
                    "final": {
                        "severity": "high",
                        "description": "合并后的描述",
                        "suggestion": "合并后的建议",
                        "confidence": 0.8,
                    },
                },
                {
                    "source_ids": ["performance-1", "conformance-1"],
                    "verdict": "conflict",
                    "rationale": "两个建议互斥，采用批量查询",
                    "final": {
                        "severity": "medium",
                        "description": "裁决后的描述",
                        "suggestion": "改为批量查询",
                        "confidence": 0.6,
                    },
                },
            ]
        },
        ensure_ascii=False,
    )
    model = FixedModel(text)
    config = ReviewConfig(model="test-model")
    outcome = await arbitrate(findings, _context(), config, model, prompts=_library(tmp_path))

    assert outcome.failures == ()
    assert [decision.id for decision in outcome.decisions] == ["arb-1", "arb-2"]
    assert outcome.decisions[0].kind == "merged"
    assert set(outcome.decisions[0].source_ids) == {"security-1", "logic-1"}
    assert outcome.decisions[0].rationale == "同一根因的重复意见"
    assert outcome.decisions[1].kind == "conflict_resolved"
    assert outcome.decisions[1].rationale == "两个建议互斥，采用批量查询"

    assert [finding.severity for finding in outcome.final_findings] == [
        Severity.HIGH,
        Severity.MEDIUM,
        Severity.LOW,
    ]
    first = outcome.final_findings[0]
    assert first.source_ids == ("security-1", "logic-1")
    assert first.decision_ids == ("arb-1",)
    assert first.description == "合并后的描述"
    second = outcome.final_findings[1]
    assert set(second.source_ids) == {"performance-1", "conformance-1"}
    assert second.decision_ids == ("arb-2",)
    assert second.suggestion == "改为批量查询"
    third = outcome.final_findings[2]
    assert third.source_ids == ("security-2",)
    assert third.decision_ids == ()


async def test_invalid_arbitration_reference_preserves_findings(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
        _finding("performance-1", AgentRole.PERFORMANCE, Severity.MEDIUM, line=5),
    )
    text = json.dumps(
        {
            "groups": [
                {
                    "source_ids": ["ghost-1", "security-1"],
                    "verdict": "duplicate",
                    "rationale": "bad",
                },
                {
                    "source_ids": ["logic-1", "performance-1"],
                    "verdict": "duplicate",
                    "rationale": "ok",
                },
            ]
        }
    )
    model = FixedModel(text)
    config = ReviewConfig(model="test-model")
    outcome = await arbitrate(findings, _context(), config, model, prompts=_library(tmp_path))

    assert any("ghost-1" in failure for failure in outcome.failures)
    sources = {source for finding in outcome.final_findings for source in finding.source_ids}
    assert sources == {"security-1", "logic-1", "performance-1"}
    merged = [finding for finding in outcome.final_findings if finding.decision_ids]
    assert len(merged) == 1
    assert set(merged[0].source_ids) == {"logic-1", "performance-1"}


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


async def test_disabled_arbitration_keeps_raw_findings(tmp_path: Path) -> None:
    findings = (
        _finding("security-1", AgentRole.SECURITY, Severity.HIGH, line=2),
        _finding("logic-1", AgentRole.LOGIC_BOUNDARY, Severity.HIGH, line=2),
    )
    model = FixedModel('{"groups": []}')
    config = ReviewConfig(model="test-model", dedup_enabled=False, arbitration_enabled=False)

    outcome = await arbitrate(findings, _context(), config, model, prompts=_library(tmp_path))

    assert model.requests == []
    assert outcome.decisions == ()
    assert len(outcome.final_findings) == 2
    sources = {finding.source_ids[0] for finding in outcome.final_findings}
    assert sources == {"security-1", "logic-1"}
