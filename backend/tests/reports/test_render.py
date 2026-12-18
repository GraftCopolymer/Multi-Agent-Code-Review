import uuid
from datetime import UTC, datetime
from typing import Any

from code_review.reports.render import render_markdown
from code_review.review.contracts import (
    ArbitrationDecision,
    Conclusion,
    Coverage,
    FinalFinding,
    FindingLocation,
    ReviewResult,
    ReviewTarget,
    ReviewTask,
    TaskState,
)


def _task() -> ReviewTask:
    return ReviewTask(
        id=uuid.uuid4(),
        project_id=None,
        requested_by=uuid.uuid4(),
        trigger="manual",
        source="github_pr",
        target=ReviewTarget(
            kind="pull_request", object_key="https://github.com/o/r/pull/1", version="head456"
        ),
        config_snapshot={},
        state=TaskState.COMPLETED,
        started_at=datetime.now(UTC),
        ended_at=datetime.now(UTC),
    )


def _result(**overrides: Any) -> ReviewResult:
    base: dict[str, Any] = {
        "state": "completed",
        "version": "head456",
        "coverage": Coverage(complete=True, attempted=(), succeeded=(), failed=()),
        "conclusion": Conclusion(verdict="green", rationale="ok"),
    }
    base.update(overrides)
    return ReviewResult(**base)


def _finding(**overrides: Any) -> FinalFinding:
    base: dict[str, Any] = {
        "id": "final-1",
        "location": FindingLocation(path="src/app.py", side="new", start_line=2, end_line=2),
        "kind": "泄漏",
        "description": "描述",
        "severity": "high",
        "suggestion": "建议",
        "confidence": 0.8,
        "source_ids": ("security-1",),
        "decision_ids": (),
    }
    base.update(overrides)
    return FinalFinding(**base)


def test_old_side_location_is_marked() -> None:
    finding = _finding(
        location=FindingLocation(path="src/app.py", side="old", start_line=3, end_line=3)
    )
    report = render_markdown(_task(), _result(final_findings=(finding,)))
    assert "`src/app.py:3` (old)" in report


def test_arbitration_failures_are_rendered() -> None:
    report = render_markdown(_task(), _result(arbitration_failures=("仲裁模型调用超时",)))
    assert "仲裁失败记录" in report
    assert "仲裁模型调用超时" in report


def test_multiline_model_text_is_flattened() -> None:
    finding = _finding(description="第一行\n## 伪造标题\n第二行", suggestion="第一行\n第二行")
    report = render_markdown(_task(), _result(final_findings=(finding,)))
    assert "第一行 ## 伪造标题 第二行" in report
    assert all(not line.startswith("## 伪造标题") for line in report.splitlines())


def test_arbitration_decision_is_rendered() -> None:
    decision = ArbitrationDecision(
        id="arb-1",
        kind="dismissed",
        source_ids=("security-2",),
        rationale="误报\n与实际行为不符",
    )
    report = render_markdown(_task(), _result(arbitration=(decision,)))
    assert "arb-1" in report
    assert "误报 与实际行为不符" in report


def test_merge_base_is_rendered_when_present() -> None:
    report = render_markdown(_task(), _result(merge_base="merge789"))
    assert "- 评审基线 (merge base): merge789" in report

    plain = render_markdown(_task(), _result())
    assert "merge base" not in plain


def test_input_coverage_is_rendered() -> None:
    partial = _result(
        coverage=Coverage(
            complete=True,
            attempted=(),
            succeeded=(),
            failed=(),
            input_complete=False,
            input_files_declared=4,
            input_files_in_diff=2,
        )
    )
    report = render_markdown(_task(), partial)
    assert "输入完整性: 部分覆盖（diff 含 2 个文件，来源声明 4 个）" in report

    complete = _result(
        coverage=Coverage(
            complete=True,
            attempted=(),
            succeeded=(),
            failed=(),
            input_complete=True,
            input_files_declared=4,
            input_files_in_diff=4,
        )
    )
    assert "输入完整性: 完整（4 个变更文件）" in render_markdown(_task(), complete)

    non_pr = render_markdown(_task(), _result())
    assert "输入完整性" not in non_pr


def test_truncated_input_is_prominently_rendered() -> None:
    result = _result(
        input_truncated=True, input_bytes=65_000, input_budget=200_000, input_ratio=0.33
    )
    report = render_markdown(_task(), result)
    assert "输入已截断: 保留 33%（65000 字节 / 预算 200000 字节）" in report

    untouched = render_markdown(_task(), _result())
    assert "输入已截断" not in untouched
