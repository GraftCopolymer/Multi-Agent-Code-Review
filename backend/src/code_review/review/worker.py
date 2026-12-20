"""单进程评审运行器：原子领取排队任务，共用评审引擎，终态拒绝迟到写入。"""

import asyncio
import shutil
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import structlog

from code_review.ingestion.diff import parse_diff, truncate_diff
from code_review.ingestion.github import parse_pr_url, snapshot_from_diff
from code_review.ingestion.repository import (
    RepositoryCheckout,
    cleanup_repository,
    diff_between,
    prepare_repository,
)
from code_review.knowledge.store import RuleStore
from code_review.parsing.context import build_context
from code_review.persistence.events import EventStore
from code_review.persistence.results import ResultStore, ResultWriteError
from code_review.persistence.tasks import TaskState, TaskStore
from code_review.review.contracts import ReviewConfig
from code_review.review.engine import ReviewEngine
from code_review.review.reload import PreparedReload, ReloadSession, render_reload_notice
from code_review.review.service import CancelRegistry, ReviewService

logger = structlog.get_logger()

_REPORT_CHUNK_BYTES = 4_000


class ReviewWorker:
    def __init__(
        self,
        *,
        tasks: TaskStore,
        results: ResultStore,
        events: EventStore,
        service: ReviewService,
        engine: ReviewEngine | None,
        canceller: CancelRegistry,
        checkout_root: Path,
        rules_store: RuleStore | None = None,
        poll_seconds: float = 0.5,
        reloads: Any = None,
        followup: Callable[[Any, str], Awaitable[None]] | None = None,
        hot_reload_limit: int = 2,
        remote_base: str = "https://github.com",
    ) -> None:
        self._tasks = tasks
        self._results = results
        self._events = events
        self._service = service
        self._engine = engine
        self._cancels = canceller
        self._checkout_root = checkout_root
        self._rules_store = rules_store
        self._poll_seconds = poll_seconds
        self._reloads = reloads
        self._followup = followup
        self._hot_reload_limit = hot_reload_limit
        self._remote_base = remote_base.rstrip("/")

    async def recover(self) -> int:
        """进程启动恢复：运行中的任务标记为中断失败，排队任务保留待领。"""
        count = await self._tasks.mark_interrupted()
        if self._checkout_root.exists():
            for child in self._checkout_root.iterdir():
                shutil.rmtree(child, ignore_errors=True)
        if count:
            logger.warning("interrupted_tasks_marked_failed", count=count)
        return count

    async def run_once(self) -> bool:
        if self._engine is None:
            raise RuntimeError("评审引擎未配置")
        task = await self._tasks.next_queued()
        if task is None:
            return False
        if not await self._tasks.transition(task.id, TaskState.QUEUED, TaskState.RUNNING):
            return await self.run_once()
        await self._run_claimed(task.id)
        return True

    async def run_forever(self) -> None:
        await self.recover()
        while True:
            ran = await self.run_once()
            if not ran:
                await asyncio.sleep(self._poll_seconds)

    async def _run_claimed(self, task_id: uuid.UUID) -> None:
        engine = self._engine
        if engine is None:
            raise RuntimeError("评审引擎未配置")
        self._cancels.register(task_id)
        # 热更新会话期间的最新检出；初始检出在首次应用时释放
        checkout_holder: dict[str, RepositoryCheckout | None] = {"current": None}
        session: ReloadSession | None = None
        final_state: str | None = None
        try:
            task = await self._tasks.get(task_id)
            if task is None:
                return
            if task.trigger == "webhook" and self._reloads is not None:
                # 领取即注册：快照构建与检出期间到达的投递同样能登记热更新
                self._reloads.register(task_id)
            await self._events.append(task_id, "running", {"source": task.source})
            try:
                snapshot, checkout = await self._service.build_snapshot(task)
            except Exception as exc:
                reason = f"{type(exc).__name__}: {str(exc)[:300]}"
                logger.error("snapshot_build_failed", label=f"task:{task_id}", reason=reason)
                await self._events.append(task_id, "failed", {"reason": reason})
                await self._tasks.transition(task_id, TaskState.RUNNING, TaskState.FAILED)
                return
            checkout_holder["current"] = checkout
            if snapshot.version and snapshot.version not in ("snippet", "files"):
                await self._tasks.update_target(task_id, version=snapshot.version)
            config = ReviewConfig.model_validate(task.config_snapshot)
            if (
                task.trigger == "webhook"
                and task.project_id is not None
                and snapshot.source == "github_pr"
                and self._reloads is not None
            ):
                session = ReloadSession(
                    slot=self._reloads.register(task_id),
                    max_reloads=self._hot_reload_limit,
                    applier=self._reload_applier(task, snapshot, config, checkout_holder),
                    initial_head=snapshot.version,
                    on_applied=self._reload_trace(task),
                )
            await self._events.append(
                task_id, "agents_started", {"agents": sorted(config.enabled_agents)}
            )
            rules: tuple[uuid.UUID, int, RuleStore] | None = None
            if (
                config.rules_active_version is not None
                and task.project_id is not None
                and self._rules_store is not None
            ):
                rules = (task.project_id, config.rules_active_version, self._rules_store)
            async def on_agent_done(role: Any, findings_count: int, status: str) -> None:
                await self._events.append(
                    task_id,
                    "agent_finished",
                    {
                        "agent": role.value if hasattr(role, "value") else str(role),
                        "findings_count": findings_count,
                        "status": status,
                    },
                )

            result = await engine.review(
                snapshot, config, rules=rules, reload=session, on_agent_done=on_agent_done
            )
            final_state = result.state
            await self._events.append(
                task_id,
                "review_finished",
                {"state": result.state, "findings": len(result.final_findings)},
            )
            try:
                await self._results.save(task_id, result)
            except ResultWriteError:
                # 任务已进入 cancelling：迟到的结果不能改写终态
                if await self._tasks.transition(task_id, TaskState.CANCELLING, TaskState.CANCELLED):
                    await self._events.append(task_id, "cancelled", {"stage": "late-result"})
                    return
                raise
            report = await self._report_of(task_id)
            for index in range(0, len(report), _REPORT_CHUNK_BYTES):
                await self._events.append(
                    task_id, "report_chunk", {"text": report[index : index + _REPORT_CHUNK_BYTES]}
                )
            # 终态事件必须最后写入，SSE 流以其结束
            await self._events.append(
                task_id,
                result.state,
                {"conclusion": result.conclusion.verdict, "findings": len(result.final_findings)},
            )
        finally:
            if session is not None:
                await session.finish()
            if self._reloads is not None:
                self._reloads.release(task_id)
            current = checkout_holder.get("current")
            if current is not None:
                cleanup_repository(current)
            self._cancels.release(task_id)
        if (
            session is not None
            and final_state in ("completed", "partial")
            and task.project_id is not None
            and self._followup is not None
        ):
            overflow = session.overflow_head
            if overflow is not None:
                await self._followup(task, overflow)

    def _reload_applier(
        self,
        task: Any,
        snapshot: Any,
        config: ReviewConfig,
        checkout_holder: dict[str, RepositoryCheckout | None],
    ) -> Any:
        """热更新应用：检出新 head、计算增量 diff、组装通知并释放旧检出。"""

        async def applier(*, from_head: str, to_head: str) -> PreparedReload:
            ref = parse_pr_url(task.target.object_key)
            remote = f"{self._remote_base}/{ref.owner}/{ref.repo}.git"
            token = await self._service.repository_token(task.project_id)
            merge_base = snapshot.merge_base_sha
            new_checkout = await prepare_repository(
                remote,
                commit=to_head,
                fetch_ref=to_head,
                workspace=self._checkout_root / str(task.id),
                token=token,
                base_ref=merge_base,
                merge_base=merge_base,
            )
            incremental = await diff_between(new_checkout, from_head, to_head)
            new_snapshot = snapshot_from_diff(
                source=snapshot.source,
                version=to_head,
                checkout=new_checkout,
                merge_base_sha=snapshot.merge_base_sha,
                declared_changed_files=snapshot.declared_changed_files,
            )
            context = build_context(
                new_snapshot,
                use_tree_sitter=config.use_tree_sitter,
                max_context_bytes=config.max_context_bytes,
                context_level=config.context_level,
            )
            budgeted, truncated = truncate_diff(
                incremental,
                max_bytes=config.max_input_bytes,
                context_lines=config.input_context_lines,
            )
            changed_paths = tuple(changed.path for changed in parse_diff(incremental))
            previous = checkout_holder["current"]
            if previous is not None:
                cleanup_repository(previous)
            checkout_holder["current"] = new_checkout
            notice = render_reload_notice(
                from_head=from_head, to_head=to_head, diff_text=budgeted, truncated=truncated
            )
            return PreparedReload(
                snapshot=new_snapshot,
                context=context,
                notice=notice,
                from_head=from_head,
                checkout=new_checkout,
                changed_paths=changed_paths,
            )

        return applier

    def _reload_trace(self, task: Any) -> Callable[[str, str], Awaitable[None]]:
        """应用成功后的追溯记录：更新任务评审版本并追加事件。"""

        async def on_applied(previous: str, applied: str) -> None:
            await self._tasks.update_target(task.id, version=applied)
            await self._events.append(
                task.id, "target_version_changed", {"from": previous, "to": applied}
            )

        return on_applied

    async def _report_of(self, task_id: uuid.UUID) -> str:
        from code_review.reports.render import render_markdown

        task = await self._tasks.get(task_id)
        result = await self._results.get(task_id)
        if task is None or result is None:
            return ""
        return render_markdown(task, result)
