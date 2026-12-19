"""单进程评审运行器：原子领取排队任务，共用评审引擎，终态拒绝迟到写入。"""

import asyncio
import shutil
import uuid
from pathlib import Path

import structlog

from code_review.knowledge.store import RuleStore
from code_review.persistence.events import EventStore
from code_review.persistence.results import ResultStore, ResultWriteError
from code_review.persistence.tasks import TaskState, TaskStore
from code_review.review.contracts import ReviewConfig
from code_review.review.engine import ReviewEngine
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
        checkout = None
        try:
            task = await self._tasks.get(task_id)
            if task is None:
                return
            await self._events.append(task_id, "running", {"source": task.source})
            try:
                snapshot, checkout = await self._service.build_snapshot(task)
            except Exception as exc:
                reason = f"{type(exc).__name__}: {str(exc)[:300]}"
                logger.error("snapshot_build_failed", label=f"task:{task_id}", reason=reason)
                await self._events.append(task_id, "failed", {"reason": reason})
                await self._tasks.transition(task_id, TaskState.RUNNING, TaskState.FAILED)
                return
            if snapshot.version and snapshot.version not in ("snippet", "files"):
                await self._tasks.update_target(task_id, version=snapshot.version)
            config = ReviewConfig.model_validate(task.config_snapshot)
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
            result = await engine.review(snapshot, config, rules=rules)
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
            self._service.release_snapshot(checkout)
            self._cancels.release(task_id)

    async def _report_of(self, task_id: uuid.UUID) -> str:
        from code_review.reports.render import render_markdown

        task = await self._tasks.get(task_id)
        result = await self._results.get(task_id)
        if task is None or result is None:
            return ""
        return render_markdown(task, result)
