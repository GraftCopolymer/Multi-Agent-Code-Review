"""事件存储：并发追加必须全部持久化（SQLite 单连接下事务交错会静默丢行）。"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.persistence.events import EventStore
from code_review.persistence.tasks import Base


async def test_concurrent_appends_all_persist() -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        events = EventStore(sessionmaker)
        task_id = uuid.uuid4()

        await asyncio.gather(
            *(events.append(task_id, f"event-{index}", {"index": index}) for index in range(8))
        )

        rows = await events.since(task_id, 0)
        assert sorted(row.event for row in rows) == [f"event-{i}" for i in range(8)]
    finally:
        await engine.dispose()
