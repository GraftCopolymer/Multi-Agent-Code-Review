import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import (
    JSON,
    CursorResult,
    String,
    Update,
    Uuid,
    and_,
    case,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from code_review.persistence.db import UtcDateTime, utcnow
from code_review.review.contracts import (
    TERMINAL_STATES,
    ReviewDraft,
    ReviewTarget,
    ReviewTask,
    TaskState,
)

_ALLOWED_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.QUEUED: frozenset({TaskState.RUNNING, TaskState.CANCELLED}),
    TaskState.RUNNING: frozenset(
        {TaskState.CANCELLING, TaskState.COMPLETED, TaskState.PARTIAL, TaskState.FAILED}
    ),
    TaskState.CANCELLING: frozenset({TaskState.CANCELLED, TaskState.FAILED}),
}


class Base(DeclarativeBase):
    pass


class ReviewTaskRecord(Base):
    __tablename__ = "review_tasks"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    target_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    target_object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    target_version: Mapped[str] = mapped_column(String(128), nullable=False)
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    input_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


def _to_record(task: ReviewTask) -> ReviewTaskRecord:
    return ReviewTaskRecord(
        id=task.id,
        project_id=task.project_id,
        requested_by=task.requested_by,
        trigger=task.trigger,
        source=task.source,
        target_kind=task.target.kind,
        target_object_key=task.target.object_key,
        target_version=task.target.version,
        config_snapshot=task.config_snapshot,
        input_json=task.input_json,
        state=task.state.value,
        created_at=task.created_at,
        started_at=task.started_at,
        ended_at=task.ended_at,
    )


def _to_model(record: ReviewTaskRecord) -> ReviewTask:
    return ReviewTask(
        id=record.id,
        project_id=record.project_id,
        requested_by=record.requested_by,
        trigger=record.trigger,
        source=record.source,
        target=ReviewTarget(
            kind=record.target_kind,
            object_key=record.target_object_key,
            version=record.target_version,
        ),
        config_snapshot=record.config_snapshot,
        input_json=record.input_json,
        state=TaskState(record.state),
        created_at=record.created_at,
        started_at=record.started_at,
        ended_at=record.ended_at,
    )


def build_record(draft: ReviewDraft) -> ReviewTaskRecord:
    """构造排队任务记录行；与外部数据（投递记录等）在同一事务内插入时使用。"""
    task = ReviewTask(
        id=uuid.uuid4(),
        project_id=draft.project_id,
        requested_by=draft.requested_by,
        trigger=draft.trigger,
        source=draft.source,
        target=draft.target,
        config_snapshot=draft.config_snapshot,
        input_json=draft.input_json,
        state=TaskState.QUEUED,
        started_at=None,
        ended_at=None,
    )
    return _to_record(task)


def apply_transition(
    task_id: UUID, expected: TaskState, next: TaskState, *, now: datetime
) -> Update:
    """构造带预期状态 CAS 的 UPDATE 语句，运行与终态时间在同一语句内写入。"""
    values: dict[str, Any] = {"state": next.value}
    if next is TaskState.RUNNING:
        values["started_at"] = case(
            (ReviewTaskRecord.started_at.is_(None), now), else_=ReviewTaskRecord.started_at
        )
    if next in TERMINAL_STATES:
        values["ended_at"] = now
    return (
        update(ReviewTaskRecord)
        .where(ReviewTaskRecord.id == task_id, ReviewTaskRecord.state == expected.value)
        .values(**values)
    )


class TaskStore:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._clock = clock

    async def create(self, draft: ReviewDraft) -> ReviewTask:
        task = ReviewTask(
            id=uuid.uuid4(),
            project_id=draft.project_id,
            requested_by=draft.requested_by,
            trigger=draft.trigger,
            source=draft.source,
            target=draft.target,
            config_snapshot=draft.config_snapshot,
            input_json=draft.input_json,
            state=TaskState.QUEUED,
            created_at=self._clock(),
            started_at=None,
            ended_at=None,
        )
        async with self._sessionmaker() as session:
            session.add(_to_record(task))
            await session.commit()
        return task

    async def get(self, task_id: UUID) -> ReviewTask | None:
        async with self._sessionmaker() as session:
            record = await session.get(ReviewTaskRecord, task_id)
            if record is None:
                return None
            return _to_model(record)

    async def update_target(self, task_id: UUID, *, version: str) -> None:
        async with self._sessionmaker() as session:
            await session.execute(
                update(ReviewTaskRecord)
                .where(ReviewTaskRecord.id == task_id)
                .values(target_version=version)
            )
            await session.commit()

    async def list_by_project(
        self, project_id: UUID, *, limit: int, offset: int
    ) -> tuple[list[ReviewTask], int]:
        async with self._sessionmaker() as session:
            total = (
                await session.execute(
                    select(func.count())
                    .select_from(ReviewTaskRecord)
                    .where(ReviewTaskRecord.project_id == project_id)
                )
            ).scalar_one()
            records = (
                (
                    await session.execute(
                        select(ReviewTaskRecord)
                        .where(ReviewTaskRecord.project_id == project_id)
                        .order_by(
                            ReviewTaskRecord.created_at.desc().nulls_last(),
                            ReviewTaskRecord.started_at.desc().nulls_last(),
                        )
                        .limit(limit)
                        .offset(offset)
                    )
                )
                .scalars()
                .all()
            )
        return [_to_model(record) for record in records], int(total)

    async def list_by_user(
        self, user_id: UUID, *, limit: int, offset: int
    ) -> tuple[list[ReviewTask], int]:
        scope = and_(
            ReviewTaskRecord.requested_by == user_id,
            ReviewTaskRecord.project_id.is_(None),
        )
        async with self._sessionmaker() as session:
            total = (
                await session.execute(
                    select(func.count()).select_from(ReviewTaskRecord).where(scope)
                )
            ).scalar_one()
            records = (
                (
                    await session.execute(
                        select(ReviewTaskRecord)
                        .where(scope)
                        .order_by(
                            ReviewTaskRecord.created_at.desc().nulls_last(),
                            ReviewTaskRecord.started_at.desc().nulls_last(),
                        )
                        .limit(limit)
                        .offset(offset)
                    )
                )
                .scalars()
                .all()
            )
        return [_to_model(record) for record in records], int(total)

    async def latest_successful_review(
        self, project_id: UUID, object_key: str
    ) -> tuple[str, UUID] | None:
        """同项目同目标最近一次成功评审（completed/partial）的版本与任务，作为变更比较基线。"""
        async with self._sessionmaker() as session:
            row = (
                await session.execute(
                    select(ReviewTaskRecord.target_version, ReviewTaskRecord.id)
                    .where(
                        ReviewTaskRecord.project_id == project_id,
                        ReviewTaskRecord.target_object_key == object_key,
                        ReviewTaskRecord.state.in_(
                            (TaskState.COMPLETED.value, TaskState.PARTIAL.value)
                        ),
                    )
                    .order_by(ReviewTaskRecord.ended_at.desc())
                    .limit(1)
                )
            ).first()
        return (row[0], row[1]) if row is not None else None

    async def find_open_webhook_task(
        self, project_id: UUID, object_key: str
    ) -> ReviewTask | None:
        """同一 PR 在项目下未结束的 webhook 任务：排队则改写版本，运行中则热更新。"""
        async with self._sessionmaker() as session:
            record = (
                await session.execute(
                    select(ReviewTaskRecord)
                    .where(
                        ReviewTaskRecord.project_id == project_id,
                        ReviewTaskRecord.target_object_key == object_key,
                        ReviewTaskRecord.trigger == "webhook",
                        ReviewTaskRecord.state.in_(
                            (
                                TaskState.QUEUED.value,
                                TaskState.RUNNING.value,
                                TaskState.CANCELLING.value,
                            )
                        ),
                    )
                    .order_by(ReviewTaskRecord.ended_at.desc().nulls_last())
                    .limit(1)
                )
            ).scalar_one_or_none()
        return _to_model(record) if record is not None else None

    async def next_queued(self) -> ReviewTask | None:
        async with self._sessionmaker() as session:
            record = (
                await session.execute(
                    select(ReviewTaskRecord)
                    .where(ReviewTaskRecord.state == TaskState.QUEUED.value)
                    .order_by(ReviewTaskRecord.id)
                    .limit(1)
                )
            ).scalar_one_or_none()
        return _to_model(record) if record is not None else None

    async def mark_interrupted(self) -> int:
        """进程重启恢复：运行中的任务标记为中断失败。"""
        async with self._sessionmaker() as session:
            result = cast(
                "CursorResult[Any]",
                await session.execute(
                    update(ReviewTaskRecord)
                    .where(ReviewTaskRecord.state == TaskState.RUNNING.value)
                    .values(state=TaskState.FAILED.value, ended_at=utcnow())
                ),
            )
            await session.commit()
            return cast("int", result.rowcount)

    async def delete(self, task_id: UUID) -> None:
        async with self._sessionmaker() as session:
            await session.execute(delete(ReviewTaskRecord).where(ReviewTaskRecord.id == task_id))
            await session.commit()

    async def transition(self, task_id: UUID, expected: TaskState, next: TaskState) -> bool:
        if expected in TERMINAL_STATES:
            return False
        if next not in _ALLOWED_TRANSITIONS.get(expected, frozenset()):
            return False
        async with self._sessionmaker() as session:
            result = cast(
                CursorResult[Any],
                await session.execute(apply_transition(task_id, expected, next, now=self._clock())),
            )
            await session.commit()
            return result.rowcount == 1
