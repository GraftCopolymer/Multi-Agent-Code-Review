"""定时评审：计划存储、周期计算与到期运行器。

到期处理顺序：本计划上次任务未结束 → skipped_running；解析目标版本失败 →
baseline_error；版本与上次成功评审一致 → skipped_unchanged；否则创建任务。
以 (schedule_id, next_due_at) 的 CAS 推进保证并发轮询只处理一次。
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast
from uuid import UUID

import structlog
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import JSON, Boolean, CursorResult, String, Uuid, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from code_review.ingestion.github import GitHubClient, canonical_pr_url, parse_pr_url
from code_review.persistence.db import UtcDateTime, utcnow
from code_review.persistence.tasks import TERMINAL_STATES, Base, TaskStore
from code_review.projects.credentials import RepositoryRef
from code_review.projects.service import ProjectConfig, ProjectNotFoundError, ProjectService
from code_review.review.contracts import ReviewTarget
from code_review.review.service import ReviewService

logger = structlog.get_logger()

_MIN_INTERVAL_MINUTES = 120
_TIME_FORMAT = "%H:%M"
_WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class ScheduleTarget(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["branch", "pull_request"]
    ref: str = Field(min_length=1, max_length=512)


class ScheduleCadence(BaseModel):
    """周期：interval 分钟间隔（至少 120），daily/weekly 为时区内的固定时刻。"""

    model_config = ConfigDict(frozen=True)

    type: Literal["interval", "daily", "weekly"]
    interval_minutes: int | None = Field(default=None, ge=_MIN_INTERVAL_MINUTES)
    time: str | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)

    @model_validator(mode="after")
    def _validate_fields(self) -> "ScheduleCadence":
        if self.type == "interval":
            if self.interval_minutes is None or self.time is not None or self.weekday is not None:
                raise ValueError("interval 周期只能包含不少于 120 的 interval_minutes")
        else:
            if self.time is None or self.interval_minutes is not None:
                raise ValueError(f"{self.type} 周期必须提供 HH:MM 时刻且不携带 interval_minutes")
            try:
                parsed = datetime.strptime(self.time, _TIME_FORMAT)
            except ValueError as exc:
                raise ValueError("time 必须是 HH:MM 格式") from exc
            if self.type == "weekly" and self.weekday is None:
                raise ValueError("weekly 周期必须提供 0-6 的 weekday（0 为周一）")
            if self.type == "daily" and self.weekday is not None:
                raise ValueError("daily 周期不能携带 weekday")
            del parsed
        return self

    def next_due(self, *, after: datetime, now: datetime, timezone: str) -> datetime:
        """下一次到期：interval 从 after 滚动并顺延到未来；daily/weekly 取时区内下一个时刻。"""
        if self.type == "interval":
            assert self.interval_minutes is not None
            candidate = after + timedelta(minutes=self.interval_minutes)
            while candidate <= now:
                candidate += timedelta(minutes=self.interval_minutes)
            return candidate
        assert self.time is not None
        hour, minute = int(self.time[:2]), int(self.time[3:5])
        zone = UTC if timezone == "UTC" else _zone(timezone)
        local_now = now.astimezone(zone)
        candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if self.type == "weekly":
            assert self.weekday is not None
            candidate += timedelta(days=(self.weekday - candidate.weekday()) % 7)
        floor = max(after, now)
        if candidate.astimezone(UTC) <= floor:
            candidate += timedelta(days=7 if self.type == "weekly" else 1)
        return candidate.astimezone(UTC)


def _zone(name: str) -> Any:
    from zoneinfo import ZoneInfo

    return ZoneInfo(name)


class Schedule(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    project_id: UUID
    created_by: UUID
    target: ScheduleTarget
    cadence: ScheduleCadence
    timezone: str
    follow_project_config: bool
    config: ProjectConfig | None
    enabled: bool
    next_due_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ScheduleRun(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    schedule_id: UUID
    due_at: datetime
    disposition: str
    task_id: UUID | None
    detail: str | None
    created_at: datetime


class ScheduleResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    schedule_id: UUID
    due_at: datetime
    disposition: str
    task_id: UUID | None = None
    detail: str | None = None


class ScheduleRecord(Base):
    __tablename__ = "review_schedules"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), index=True, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(), nullable=False)
    target_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    target_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    cadence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    follow_project_config: Mapped[bool] = mapped_column(Boolean, nullable=False)
    config_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    next_due_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class ScheduleRunRecord(Base):
    __tablename__ = "schedule_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    schedule_id: Mapped[uuid.UUID] = mapped_column(Uuid(), index=True, nullable=False)
    due_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    disposition: Mapped[str] = mapped_column(String(32), nullable=False)
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)
    detail: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


_UNSET = object()


class ScheduleStore:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._clock = clock

    async def create(
        self,
        project_id: UUID,
        created_by: UUID,
        *,
        target: ScheduleTarget,
        cadence: ScheduleCadence,
        timezone: str = "Asia/Shanghai",
        follow_project_config: bool = True,
        config: ProjectConfig | None = None,
    ) -> Schedule:
        now = self._clock()
        record = ScheduleRecord(
            id=uuid.uuid4(),
            project_id=project_id,
            created_by=created_by,
            target_kind=target.kind,
            target_ref=target.ref,
            cadence_json=cadence.model_dump(),
            timezone=timezone,
            follow_project_config=follow_project_config,
            config_json=config.model_dump() if config is not None else None,
            enabled=False,
            next_due_at=None,
            created_at=now,
            updated_at=now,
        )
        async with self._sessionmaker() as session:
            session.add(record)
            await session.commit()
        return self._to_model(record)

    async def get(self, schedule_id: UUID) -> Schedule | None:
        async with self._sessionmaker() as session:
            record = await session.get(ScheduleRecord, schedule_id)
        return self._to_model(record) if record is not None else None

    async def list_by_project(self, project_id: UUID) -> list[Schedule]:
        async with self._sessionmaker() as session:
            records = (
                (
                    await session.execute(
                        select(ScheduleRecord)
                        .where(ScheduleRecord.project_id == project_id)
                        .order_by(ScheduleRecord.created_at)
                    )
                )
                .scalars()
                .all()
            )
        return [self._to_model(record) for record in records]

    async def update(
        self,
        schedule_id: UUID,
        *,
        enabled: bool | None = None,
        target: ScheduleTarget | None = None,
        cadence: ScheduleCadence | None = None,
        timezone: str | None = None,
        follow_project_config: bool | None = None,
        config: ProjectConfig | None | object = _UNSET,
    ) -> Schedule:
        async with self._sessionmaker() as session:
            record = await session.get(ScheduleRecord, schedule_id)
            if record is None:
                raise ProjectNotFoundError()
            cadence_model = cadence or ScheduleCadence.model_validate(record.cadence_json)
            zone = timezone or record.timezone
            was_enabled = record.enabled
            if enabled is not None:
                record.enabled = enabled
            if target is not None:
                record.target_kind, record.target_ref = target.kind, target.ref
            if cadence is not None:
                record.cadence_json = cadence.model_dump()
            if timezone is not None:
                record.timezone = timezone
            if follow_project_config is not None:
                record.follow_project_config = follow_project_config
            if config is not _UNSET:
                value = cast("ProjectConfig | None", config)
                record.config_json = value.model_dump() if value is not None else None
            record.updated_at = self._clock()
            if not record.enabled:
                record.next_due_at = None
            elif not was_enabled or cadence is not None or timezone is not None:
                record.next_due_at = cadence_model.next_due(
                    after=record.updated_at, now=record.updated_at, timezone=zone
                )
            elif not record.enabled:
                record.next_due_at = None
            await session.commit()
            return self._to_model(record)

    async def delete(self, schedule_id: UUID) -> None:
        from sqlalchemy import delete

        async with self._sessionmaker() as session:
            await session.execute(
                delete(ScheduleRunRecord).where(ScheduleRunRecord.schedule_id == schedule_id)
            )
            await session.execute(
                delete(ScheduleRecord).where(ScheduleRecord.id == schedule_id)
            )
            await session.commit()

    async def due(self, now: datetime) -> list[Schedule]:
        async with self._sessionmaker() as session:
            records = (
                (
                    await session.execute(
                        select(ScheduleRecord)
                        .where(
                            ScheduleRecord.enabled.is_(True),
                            ScheduleRecord.next_due_at.is_not(None),
                            ScheduleRecord.next_due_at <= now,
                        )
                        .order_by(ScheduleRecord.next_due_at)
                    )
                )
                .scalars()
                .all()
            )
        return [self._to_model(record) for record in records]

    async def claim(self, schedule_id: UUID, due_at: datetime, now: datetime) -> bool:
        """CAS 推进 next_due_at：并发轮询同一时点只有一个调用方拿到 True。"""
        schedule = await self.get(schedule_id)
        if schedule is None:
            return False
        next_due = schedule.cadence.next_due(
            after=due_at, now=now, timezone=schedule.timezone
        )
        async with self._sessionmaker() as session:
            result = cast(
                "CursorResult[Any]",
                await session.execute(
                    update(ScheduleRecord)
                    .where(
                        ScheduleRecord.id == schedule_id,
                        ScheduleRecord.next_due_at == due_at,
                        ScheduleRecord.enabled.is_(True),
                    )
                    .values(next_due_at=next_due, updated_at=now)
                ),
            )
            await session.commit()
            return cast("int", result.rowcount) == 1

    async def record(
        self,
        schedule_id: UUID,
        due_at: datetime,
        *,
        disposition: str,
        task_id: UUID | None,
        detail: str | None,
    ) -> None:
        async with self._sessionmaker() as session:
            session.add(
                ScheduleRunRecord(
                    id=uuid.uuid4(),
                    schedule_id=schedule_id,
                    due_at=due_at,
                    disposition=disposition,
                    task_id=task_id,
                    detail=detail,
                    created_at=self._clock(),
                )
            )
            await session.commit()

    async def list_runs(self, schedule_id: UUID) -> list[ScheduleRun]:
        async with self._sessionmaker() as session:
            records = (
                (
                    await session.execute(
                        select(ScheduleRunRecord)
                        .where(ScheduleRunRecord.schedule_id == schedule_id)
                        .order_by(ScheduleRunRecord.created_at, ScheduleRunRecord.due_at)
                    )
                )
                .scalars()
                .all()
            )
        return [
            ScheduleRun(
                id=record.id,
                schedule_id=record.schedule_id,
                due_at=record.due_at,
                disposition=record.disposition,
                task_id=record.task_id,
                detail=record.detail,
                created_at=record.created_at,
            )
            for record in records
        ]

    async def last_task_id(self, schedule_id: UUID) -> UUID | None:
        runs = await self.list_runs(schedule_id)
        for run in reversed(runs):
            if run.task_id is not None:
                return run.task_id
        return None

    async def delete_project_data(self, project_id: UUID) -> None:
        from sqlalchemy import delete

        async with self._sessionmaker() as session:
            schedule_ids = (
                (
                    await session.execute(
                        select(ScheduleRecord.id).where(ScheduleRecord.project_id == project_id)
                    )
                )
                .scalars()
                .all()
            )
            if schedule_ids:
                await session.execute(
                    delete(ScheduleRunRecord).where(
                        ScheduleRunRecord.schedule_id.in_(schedule_ids)
                    )
                )
            await session.execute(
                delete(ScheduleRecord).where(ScheduleRecord.project_id == project_id)
            )
            await session.commit()

    def _to_model(self, record: ScheduleRecord) -> Schedule:
        return Schedule(
            id=record.id,
            project_id=record.project_id,
            created_by=record.created_by,
            target=ScheduleTarget(
                kind=cast("Literal['branch', 'pull_request']", record.target_kind),
                ref=record.target_ref,
            ),
            cadence=ScheduleCadence.model_validate(record.cadence_json),
            timezone=record.timezone,
            follow_project_config=record.follow_project_config,
            config=ProjectConfig.model_validate(record.config_json)
            if record.config_json is not None
            else None,
            enabled=record.enabled,
            next_due_at=record.next_due_at,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class ScheduleRunner:
    """到期扫描：认领时点 → 判定处置 → 记录运行结果（与建任务同事务路径）。"""

    def __init__(
        self,
        *,
        schedules: ScheduleStore,
        tasks: TaskStore,
        events: Any,
        projects: ProjectService,
        reviews: ReviewService,
        github_client_factory: Callable[[str | None], GitHubClient],
    ) -> None:
        self._schedules = schedules
        self._tasks = tasks
        self._events = events
        self._projects = projects
        self._reviews = reviews
        self._github_client_factory = github_client_factory

    async def tick(self, now: datetime) -> list[ScheduleResult]:
        results: list[ScheduleResult] = []
        for schedule in await self._schedules.due(now):
            due_at = schedule.next_due_at
            assert due_at is not None
            if not await self._schedules.claim(schedule.id, due_at, now):
                continue
            try:
                result = await self._process(schedule, due_at)
            except Exception as exc:  # noqa: BLE001 — 单个计划的失败不阻断其他计划
                reason = f"{type(exc).__name__}: {str(exc)[:200]}"
                logger.error(
                    "schedule_run_failed", schedule_id=str(schedule.id), reason=reason
                )
                result = ScheduleResult(
                    schedule_id=schedule.id,
                    due_at=due_at,
                    disposition="baseline_error",
                    detail=reason,
                )
            await self._schedules.record(
                schedule.id,
                due_at,
                disposition=result.disposition,
                task_id=result.task_id,
                detail=result.detail,
            )
            results.append(result)
        return results

    async def run_forever(self, tick_seconds: float) -> None:
        import asyncio

        while True:
            await self.tick(utcnow())
            await asyncio.sleep(tick_seconds)

    async def _process(self, schedule: Schedule, due_at: datetime) -> ScheduleResult:
        blocked = await self._running_task(schedule)
        if blocked is not None:
            task_id, state = blocked
            reason = f"上一次评审任务尚未结束（{state.value}），本轮不启动新评审"
            logger.warning(
                "schedule_run_skipped",
                schedule_id=str(schedule.id),
                disposition="skipped_running",
                reason=reason,
            )
            return ScheduleResult(
                schedule_id=schedule.id,
                due_at=due_at,
                disposition="skipped_running",
                task_id=task_id,
                detail=reason,
            )
        resolved = await self._resolve_target(schedule, due_at)
        if isinstance(resolved, ScheduleResult):
            return resolved
        version, source, object_key, input_json = resolved
        baseline_row = await self._tasks.latest_successful_review(
            schedule.project_id, object_key
        )
        baseline = baseline_row[0] if baseline_row is not None else None
        if baseline is not None and baseline == version:
            detail = f"目标版本与上次评审一致（{version[:12]}），跳过本次评审"
            return ScheduleResult(
                schedule_id=schedule.id,
                due_at=due_at,
                disposition="skipped_unchanged",
                detail=detail,
            )
        config = await self._reviews.system_config(
            schedule.project_id,
            project_config=None if schedule.follow_project_config else schedule.config,
        )
        task = await self._reviews.submit_system(
            schedule.project_id,
            trigger="scheduled",
            source=source,
            target=ReviewTarget(kind=source, object_key=object_key, version=version),
            input_json=input_json,
            config=config,
        )
        return ScheduleResult(
            schedule_id=schedule.id,
            due_at=due_at,
            disposition="created",
            task_id=task.id,
        )

    async def _running_task(self, schedule: Schedule) -> tuple[UUID, Any] | None:
        task_id = await self._schedules.last_task_id(schedule.id)
        if task_id is None:
            return None
        task = await self._tasks.get(task_id)
        if task is None or task.state in TERMINAL_STATES:
            return None
        return task_id, task.state

    async def _resolve_target(
        self, schedule: Schedule, due_at: datetime
    ) -> ScheduleResult | tuple[str, str, str, dict[str, Any]]:
        link = await self._projects.read_repository(schedule.project_id)
        if link is None:
            return self._error(schedule, due_at, "项目未关联仓库，无法解析评审目标")
        if schedule.target.kind == "pull_request":
            return await self._resolve_pr(schedule, due_at, link.owner, link.repo)
        return await self._resolve_branch(schedule, due_at, link.owner, link.repo)

    async def _resolve_branch(
        self, schedule: Schedule, due_at: datetime, owner: str, repo: str
    ) -> ScheduleResult | tuple[str, str, str, dict[str, Any]]:
        token = await self._reviews.repository_token(schedule.project_id)
        client = self._github_client_factory(token)
        try:
            ref = RepositoryRef(owner=owner, repo=repo)
            head = await client.fetch_branch_head(ref, schedule.target.ref)
            object_key = f"{owner}/{repo}@{schedule.target.ref}"
            baseline_row = await self._tasks.latest_successful_review(
                schedule.project_id, object_key
            )
            baseline = baseline_row[0] if baseline_row is not None else None
            if baseline is not None:
                if baseline == head.head_sha:
                    return self._unchanged(schedule, due_at, baseline)
                base_sha = await client.fetch_merge_base(ref, baseline, head.head_sha)
            else:
                if head.parent_sha is None:
                    return self._error(
                        schedule,
                        due_at,
                        f"分支 {schedule.target.ref} 只有一个提交，无法确定评审基线",
                    )
                base_sha = head.parent_sha
        finally:
            await client.close_http()
        input_json = {
            "branch": schedule.target.ref,
            "repository": f"{owner}/{repo}",
            "base_sha": base_sha,
            "head_sha": head.head_sha,
        }
        return head.head_sha, "branch", object_key, input_json

    async def _resolve_pr(
        self, schedule: Schedule, due_at: datetime, owner: str, repo: str
    ) -> ScheduleResult | tuple[str, str, str, dict[str, Any]]:
        token = await self._reviews.repository_token(schedule.project_id)
        client = self._github_client_factory(token)
        try:
            pr_url = schedule.target.ref
            parsed = parse_pr_url(pr_url)
            pr = await client.fetch_pr(parsed)
            object_key = canonical_pr_url(pr_url)
            baseline_row = await self._tasks.latest_successful_review(
                schedule.project_id, object_key
            )
            baseline = baseline_row[0] if baseline_row is not None else None
            if baseline is not None and baseline == pr.head_sha:
                return self._unchanged(schedule, due_at, baseline)
        finally:
            await client.close_http()
        input_json = {"pull_request": pr_url}
        return pr.head_sha, "pull_request", object_key, input_json

    def _unchanged(self, schedule: Schedule, due_at: datetime, baseline: str) -> ScheduleResult:
        return ScheduleResult(
            schedule_id=schedule.id,
            due_at=due_at,
            disposition="skipped_unchanged",
            detail=f"目标版本与上次评审一致（{baseline[:12]}），跳过本次评审",
        )

    def _error(self, schedule: Schedule, due_at: datetime, reason: str) -> ScheduleResult:
        return ScheduleResult(
            schedule_id=schedule.id,
            due_at=due_at,
            disposition="baseline_error",
            detail=reason,
        )
