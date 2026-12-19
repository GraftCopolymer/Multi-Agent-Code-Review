import uuid
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import JSON, CursorResult, String, Uuid, delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from code_review.persistence.db import utcnow
from code_review.persistence.tasks import Base, apply_transition
from code_review.review.contracts import ReviewResult, TaskState


class ResultWriteError(RuntimeError):
    pass


class ReviewResultRecord(Base):
    __tablename__ = "review_results"

    task_id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    version: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class ResultStore:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._clock = clock

    async def delete(self, task_id: UUID) -> None:
        async with self._sessionmaker() as session:
            await session.execute(
                delete(ReviewResultRecord).where(ReviewResultRecord.task_id == task_id)
            )
            await session.commit()

    async def save(self, task_id: UUID, result: ReviewResult) -> None:
        async with self._sessionmaker() as session:
            # 先做终态 CAS，再写结果，两者在同一事务内提交
            outcome = cast(
                CursorResult[Any],
                await session.execute(
                    apply_transition(
                        task_id, TaskState.RUNNING, TaskState(result.state), now=self._clock()
                    )
                ),
            )
            if outcome.rowcount != 1:
                raise ResultWriteError(f"任务 {task_id} 不处于 running 状态，结果写入被拒绝")
            session.add(
                ReviewResultRecord(
                    task_id=task_id,
                    state=result.state,
                    version=result.version,
                    payload=result.model_dump(mode="json"),
                )
            )
            await session.commit()

    async def verdicts(self, task_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str | None]:
        """批量取完成态任务的结论 verdict，供列表展示；无结果的任务不在返回中。"""
        if not task_ids:
            return {}
        async with self._sessionmaker() as session:
            rows = (
                await session.execute(
                    select(
                        ReviewResultRecord.task_id,
                        ReviewResultRecord.payload["conclusion"]["verdict"].as_string(),
                    ).where(ReviewResultRecord.task_id.in_(task_ids))
                )
            ).all()
        return {row[0]: row[1] for row in rows}

    async def get(self, task_id: UUID) -> ReviewResult | None:
        async with self._sessionmaker() as session:
            record = await session.get(ReviewResultRecord, task_id)
            if record is None:
                return None
            return ReviewResult.model_validate(record.payload)
