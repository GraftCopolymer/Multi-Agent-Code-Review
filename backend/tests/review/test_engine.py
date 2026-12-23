from typing import Any

from code_review.ingestion.diff import ChangedFile, DiffEntry, Hunk
from code_review.parsing.context import SourceSnapshot
from code_review.review.contracts import (
    AGENT_ORDER,
    AgentBatchResult,
    AgentRole,
    AgentRunFailure,
    Coverage,
    FinalFinding,
    FindingLocation,
    ReviewConfig,
    Severity,
)
from code_review.review.engine import build_conclusion, build_coverage
from code_review.review.model import ModelRequest, ModelResult


def _changed_file(path: str) -> ChangedFile:
    return ChangedFile(
        path=path,
        old_path=None,
        status="modified",
        is_binary=False,
        hunks=(
            Hunk(
                old_start=1,
                old_length=1,
                new_start=1,
                new_length=1,
                entries=(DiffEntry(kind="added", old_line=None, new_line=1, text="x"),),
            ),
        ),
    )


def _batch(**overrides: Any) -> AgentBatchResult:
    values: dict[str, Any] = {
        "attempted": AGENT_ORDER,
        "succeeded": AGENT_ORDER,
        "failed": (),
    }
    values.update(overrides)
    return AgentBatchResult(**values)


def _snapshot(**overrides: Any) -> SourceSnapshot:
    values: dict[str, Any] = {"source": "github_pr", "version": "head456", "raw_input": "diff"}
    values.update(overrides)
    return SourceSnapshot(**values)


def _final(severity: Severity) -> FinalFinding:
    return FinalFinding(
        id="final-1",
        location=FindingLocation(path="src/app.py", start_line=1, end_line=1),
        kind="demo",
        description="描述",
        severity=severity,
        suggestion="建议",
        confidence=0.8,
        source_ids=("security-1",),
        decision_ids=(),
    )


def test_build_coverage_flags_declared_vs_diff_mismatch() -> None:
    snapshot = _snapshot(
        declared_changed_files=4,
        changed_files=(_changed_file("a.py"), _changed_file("b.py")),
    )

    coverage = build_coverage(_batch(), snapshot)

    assert coverage.complete is True
    assert coverage.input_complete is False
    assert coverage.input_files_declared == 4
    assert coverage.input_files_in_diff == 2


async def test_engine_applies_input_budget_and_records_metrics() -> None:
    from code_review.review.engine import ReviewEngine

    class EmptyModel:
        async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
            return ModelResult(text="")

    big_raw = "diff --git a/f.py b/f.py\n" + "".join(f" ctx {n}\n" for n in range(3000))
    snapshot = _snapshot(raw_input=big_raw)
    config = ReviewConfig(model="test-model", max_input_bytes=2_000, use_tree_sitter=False)

    result = await ReviewEngine(EmptyModel()).review(snapshot, config)

    assert result.input_truncated is True
    assert result.input_bytes <= 2_000
    assert result.input_ratio < 1.0
    assert result.state == "failed"  # 无 Agent 产出时的既有行为，仅关注预算字段


def test_build_coverage_passes_when_counts_match() -> None:
    snapshot = _snapshot(
        declared_changed_files=2,
        changed_files=(_changed_file("a.py"), _changed_file("b.py")),
    )

    coverage = build_coverage(_batch(), snapshot)

    assert coverage.input_complete is True
    assert coverage.input_files_declared == 2
    assert coverage.input_files_in_diff == 2


def test_build_coverage_ignores_sources_without_declaration() -> None:
    coverage = build_coverage(_batch(), _snapshot())

    assert coverage.complete is True
    assert coverage.input_complete is True
    assert coverage.input_files_declared is None
    assert coverage.input_files_in_diff is None


def test_conclusion_blocks_green_on_partial_input() -> None:
    coverage = Coverage(
        complete=True,
        attempted=AGENT_ORDER,
        succeeded=AGENT_ORDER,
        failed=(),
        input_complete=False,
        input_files_declared=4,
        input_files_in_diff=2,
    )

    conclusion = build_conclusion((), coverage, 3)

    assert conclusion.verdict == "yellow"
    assert "输入" in conclusion.rationale
    assert "2" in conclusion.rationale and "4" in conclusion.rationale


def test_conclusion_severity_takes_precedence_over_partial_input() -> None:
    coverage = Coverage(
        complete=True,
        attempted=AGENT_ORDER,
        succeeded=AGENT_ORDER,
        failed=(),
        input_complete=False,
        input_files_declared=4,
        input_files_in_diff=2,
    )

    assert build_conclusion((_final(Severity.HIGH),), coverage, 3).verdict == "red"


def test_agent_failure_rationale_takes_precedence_over_partial_input() -> None:
    coverage = Coverage(
        complete=False,
        attempted=AGENT_ORDER,
        succeeded=AGENT_ORDER[:2],
        failed=(AgentRunFailure(agent=AgentRole.SECURITY, reason="timeout"),),
        input_complete=False,
        input_files_declared=4,
        input_files_in_diff=2,
    )

    conclusion = build_conclusion((), coverage, 3)

    assert conclusion.verdict == "yellow"
    assert "security" in conclusion.rationale
