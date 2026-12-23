from collections.abc import Awaitable, Callable
from typing import Any, Literal
from uuid import UUID

from code_review.ingestion.diff import truncate_diff
from code_review.knowledge.rules_tool import SearchRulesTool
from code_review.knowledge.store import RuleStore
from code_review.parsing.context import SourceSnapshot, build_context
from code_review.prompting.templates import PromptLibrary
from code_review.review.agents import AgentLineHook, AgentToolHook, run_agents
from code_review.review.arbitration import arbitrate
from code_review.review.contracts import (
    AgentBatchResult,
    AgentRole,
    Conclusion,
    Coverage,
    FileSnapshotMeta,
    FinalFinding,
    RawFinding,
    ReloadRecord,
    ReviewConfig,
    ReviewResult,
    Severity,
    TokenUsage,
)
from code_review.review.model import ModelClient
from code_review.review.reload import ReloadSession
from code_review.review.tooling import Tool


class ReviewEngine:
    """产品与实验共用的评审入口：上下文构建 → 四类 Agent → 汇总仲裁 → 报告数据。"""

    def __init__(self, model: ModelClient, *, prompts: PromptLibrary | None = None) -> None:
        self._model = model
        self._prompts = prompts

    async def review(
        self,
        snapshot: SourceSnapshot,
        config: ReviewConfig,
        *,
        rules: tuple[UUID, int, RuleStore] | None = None,
        reload: ReloadSession | None = None,
        on_agent_done: Callable[[AgentRole, int, str], Awaitable[None]] | None = None,
        on_model_line: AgentLineHook | None = None,
        on_tool_call: AgentToolHook | None = None,
        on_event: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None,
    ) -> ReviewResult:
        if config.context_level == "repository" and snapshot.repository is None:
            raise ValueError("repository 上下文等级需要仓库检出")
        rules_used: list[str] = []
        rules_tools: tuple[Tool, ...] = ()
        if rules is not None:
            bound_project_id, bound_version, bound_store = rules
            rules_tools = (
                SearchRulesTool(
                    store=bound_store,
                    project_id=bound_project_id,
                    version=bound_version,
                    on_chunks=lambda chunks: rules_used.extend(chunk.id for chunk in chunks),
                ),
            )
        budgeted, truncated = truncate_diff(
            snapshot.raw_input,
            max_bytes=config.max_input_bytes,
            context_lines=config.input_context_lines,
        )
        original_bytes = len(snapshot.raw_input.encode())
        actual_bytes = len(budgeted.encode())
        if truncated:
            snapshot = snapshot.model_copy(update={"raw_input": budgeted})
        context = build_context(
            snapshot,
            use_tree_sitter=config.use_tree_sitter,
            max_context_bytes=config.max_context_bytes,
            context_level=config.context_level,
        )
        batch = await run_agents(
            context,
            config,
            self._model,
            prompts=self._prompts,
            repository=snapshot.repository,
            rules_tools=rules_tools,
            reload_session=reload,
            on_agent_done=on_agent_done,
            on_model_line=on_model_line,
            on_tool_call=on_tool_call,
        )
        final_snapshot = snapshot
        final_context = context
        superseded: tuple[RawFinding, ...] = ()
        reload_records: tuple[ReloadRecord, ...] = ()
        if reload is not None:
            if reload.applied_head is not None and reload.snapshot is not None:
                final_snapshot = reload.snapshot
                final_context = reload.context if reload.context is not None else context
            superseded = tuple(
                finding
                for outcome_item in reload.superseded_outcomes
                for finding in outcome_item.findings
            )
            reload_records = tuple(reload.reload_log)
        outcome = await arbitrate(
            batch.raw_findings,
            final_context,
            config,
            self._model,
            prompts=self._prompts,
            repository=final_snapshot.repository,
            on_model_line=on_model_line,
            on_tool_call=on_tool_call,
            on_event=on_event,
        )
        coverage = build_coverage(batch, final_snapshot)
        conclusion = build_conclusion(
            outcome.final_findings, coverage, config.low_severity_green_limit
        )
        file_snapshots, file_bodies = _file_snapshots(final_snapshot)
        voided_usage = TokenUsage()
        for outcome_item in reload.superseded_outcomes if reload is not None else []:
            voided_usage = voided_usage + outcome_item.usage
        return ReviewResult(
            state=_result_state(batch),
            version=final_snapshot.version,
            merge_base=final_snapshot.merge_base_sha,
            input_bytes=actual_bytes,
            input_budget=config.max_input_bytes,
            input_truncated=truncated,
            input_ratio=round(actual_bytes / original_bytes, 4) if original_bytes else 1.0,
            rules_used=tuple(dict.fromkeys(rules_used)),
            tool_events=(*batch.tool_events, *outcome.tool_events),
            raw_findings=batch.raw_findings,
            superseded_findings=superseded,
            reloads=reload_records,
            input_diff=budgeted,
            file_snapshots=tuple(file_snapshots),
            file_bodies=file_bodies,
            arbitration=outcome.decisions,
            arbitration_failures=outcome.failures,
            final_findings=outcome.final_findings,
            coverage=coverage,
            conclusion=conclusion,
            usage=batch.usage + voided_usage + outcome.usage,
            prompt_versions={
                **batch.prompt_versions,
                **({"arbitration": outcome.prompt_version} if outcome.prompt_version else {}),
            },
        )


def _file_snapshots(
    snapshot: SourceSnapshot,
) -> tuple[list[FileSnapshotMeta], dict[str, str]]:
    """变更文件的元数据与正文：PR 按 diff 变更行，上传/粘贴按锚点行。"""
    snapshots: list[FileSnapshotMeta] = []
    bodies: dict[str, str] = {}
    for file in snapshot.source_files:
        changed = next(
            (item for item in snapshot.changed_files if item.path == file.path), None
        )
        if changed is not None:
            lines = [
                entry.new_line
                for hunk in changed.hunks
                for entry in hunk.entries
                if entry.kind == "added" and entry.new_line is not None
            ]
            status = changed.status
        else:
            lines = sorted(
                anchor.line
                for anchor in snapshot.anchors
                if anchor.path == file.path and anchor.side == "new"
            )
            status = "added"
        snapshots.append(
            FileSnapshotMeta(path=file.path, status=status, changed_lines=tuple(lines))
        )
        bodies[file.path] = file.content
    return snapshots, bodies


def _result_state(batch: AgentBatchResult) -> Literal["completed", "partial", "failed"]:
    if not batch.succeeded:
        return "failed"
    if batch.failed:
        return "partial"
    return "completed"


def build_coverage(batch: AgentBatchResult, snapshot: SourceSnapshot) -> Coverage:
    """Agent 维度的完成情况，外加输入完整性（PR 声明的变更文件数 vs 实际 diff 文件数）。"""
    declared = snapshot.declared_changed_files
    in_diff = len(snapshot.changed_files) if declared is not None else None
    return Coverage(
        complete=not batch.failed,
        attempted=batch.attempted,
        succeeded=batch.succeeded,
        failed=batch.failed,
        input_complete=declared is None or in_diff == declared,
        input_files_declared=declared,
        input_files_in_diff=in_diff,
    )


def build_conclusion(
    final_findings: tuple[FinalFinding, ...], coverage: Coverage, low_limit: int
) -> Conclusion:
    if any(finding.severity in (Severity.CRITICAL, Severity.HIGH) for finding in final_findings):
        return Conclusion(verdict="red", rationale="存在 high 或 critical 问题，需要处理后才能合并")
    if any(finding.severity is Severity.MEDIUM for finding in final_findings):
        return Conclusion(verdict="yellow", rationale="存在 medium 问题，建议评估后处理")
    low_count = sum(1 for finding in final_findings if finding.severity is Severity.LOW)
    if not coverage.complete:
        missing = ", ".join(failure.agent.value for failure in coverage.failed) or "未知"
        reason = f"评审未完整覆盖（{missing} 失败），不给出 green 结论"
        return Conclusion(verdict="yellow", rationale=reason)
    if not coverage.input_complete:
        reason = (
            "输入不完整（diff 含 "
            f"{coverage.input_files_in_diff} 个文件，来源声明 {coverage.input_files_declared}"
            " 个），不给出 green 结论"
        )
        return Conclusion(verdict="yellow", rationale=reason)
    if low_count > low_limit:
        reason = f"low 问题数量 {low_count} 超过阈值 {low_limit}"
        return Conclusion(verdict="yellow", rationale=reason)
    return Conclusion(verdict="green", rationale="评审完整且未发现需要处理的问题")
