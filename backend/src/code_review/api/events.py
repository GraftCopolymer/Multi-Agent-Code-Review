"""评审进度 SSE：按任务读取事件流，终态事件后结束。"""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from code_review.auth.service import User
from code_review.persistence.events import EventStore
from code_review.review.service import ReviewService, TaskAccessDeniedError, TaskNotFoundError

_TERMINAL_EVENTS = {"completed", "partial", "failed", "cancelled"}
_POLL_SECONDS = 0.3


def build_events_router(
    service: ReviewService,
    events: EventStore,
    current_user: Callable[[None], Awaitable[User]],
) -> APIRouter:
    router = APIRouter(tags=["events"])
    user_dep = Annotated[User, Depends(current_user)]

    @router.get("/api/reviews/{task_id}/events", summary="评审进度事件流（SSE）")
    async def stream_events(task_id: UUID, user: user_dep) -> StreamingResponse:
        try:
            await service.get(user, task_id)
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except TaskAccessDeniedError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        async def stream() -> AsyncIterator[str]:
            last_seq = 0
            while True:
                records = await events.since(task_id, last_seq)
                for record in records:
                    data = json.dumps(
                        {"event": record.event, "payload": record.payload}, ensure_ascii=False
                    )
                    yield f"id: {record.seq}\nevent: {record.event}\ndata: {data}\n\n"
                    last_seq = record.seq
                    if record.event in _TERMINAL_EVENTS:
                        return
                await asyncio.sleep(_POLL_SECONDS)

        return StreamingResponse(stream(), media_type="text/event-stream")

    return router
