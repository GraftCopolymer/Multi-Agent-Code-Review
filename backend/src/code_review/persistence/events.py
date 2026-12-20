"""评审进度事件：worker 顺序写入，SSE 按 id 增量读取。"""

import asyncio
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import INTEGER, JSON, String, Uuid, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from code_review.persistence.db import UtcDateTime, utcnow
from code_review.persistence.tasks import Base


class ReviewEventRecord(Base):
    __tablename__ = "review_events"

    seq: Mapped[int] = mapped_column(INTEGER, primary_key=True, autoincrement=True)
    task_id: Mapped[uuid.UUID] = mapped_column(Uuid(), index=True, nullable=False)
    event: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class EventStore:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._clock = clock
        # SQLite 单写者：并发追加（如逐 Agent 完成回调）在单连接上事务交错会静默丢行
        self._append_lock = asyncio.Lock()

    async def append(self, task_id: uuid.UUID, event: str, payload: dict[str, Any]) -> None:
        async with self._append_lock:
            async with self._sessionmaker() as session:
                session.add(
                    ReviewEventRecord(
                        task_id=task_id, event=event, payload=payload, created_at=self._clock()
                    )
                )
                await session.commit()

    async def since(self, task_id: uuid.UUID, last_seq: int) -> list[ReviewEventRecord]:
        async with self._sessionmaker() as session:
            records = (
                await session.execute(
                    select(ReviewEventRecord)
                    .where(ReviewEventRecord.task_id == task_id, ReviewEventRecord.seq > last_seq)
                    .order_by(ReviewEventRecord.seq)
                )
            ).scalars().all()
        return list(records)

    async def delete(self, task_id: uuid.UUID) -> None:
        from sqlalchemy import delete

        async with self._sessionmaker() as session:
            await session.execute(
                delete(ReviewEventRecord).where(ReviewEventRecord.task_id == task_id)
            )
            await session.commit()
