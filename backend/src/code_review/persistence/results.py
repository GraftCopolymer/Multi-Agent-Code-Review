import uuid
from typing import Any, cast
from uuid import UUID

from sqlalchemy import JSON, CursorResult, String, Uuid
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from code_review.persistence.tasks import Base, ReviewTaskRecord, apply_transition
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
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    async def save(self, task_id: UUID, result: ReviewResult) -> None:
        async with self._sessionmaker() as session:
            session.add(
                ReviewResultRecord(
                    task_id=task_id,
                    state=result.state,
                    version=result.version,
                    payload=result.model_dump(mode="json"),
                )
            )
            transition = apply_transition(
                ReviewTaskRecord, task_id, TaskState.RUNNING, TaskState(result.state)
            )
            outcome = cast(CursorResult[Any], await session.execute(transition))
            if outcome.rowcount != 1:
                await session.rollback()
                raise ResultWriteError(f"任务 {task_id} 不处于 running 状态，结果写入被拒绝")
            await session.commit()

    async def get(self, task_id: UUID) -> ReviewResult | None:
        async with self._sessionmaker() as session:
            record = await session.get(ReviewResultRecord, task_id)
            if record is None:
                return None
            return ReviewResult.model_validate(record.payload)
