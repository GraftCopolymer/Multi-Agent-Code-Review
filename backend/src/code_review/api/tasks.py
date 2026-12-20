"""聚合任务流 API：我参与项目的任务与我的快速评审，统一倒序与筛选。"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from code_review.auth.service import User
from code_review.review.aggregates import AggregateStore

_Range = Literal["1d", "3d", "7d", "all"]
_Status = Literal["completed", "unfinished"]
_Verdict = Literal["green", "yellow", "red"]
_OptStatus = Literal["completed", "unfinished"] | None
_OptVerdict = Literal["green", "yellow", "red"] | None
_RANGE_DAYS = {"1d": 1, "3d": 3, "7d": 7}


def build_tasks_router(
    aggregate: AggregateStore,
    current_user: Callable[[None], Awaitable[User]],
) -> APIRouter:
    router = APIRouter(tags=["tasks"])

    @router.get("/api/tasks", summary="聚合任务流：跨项目任务与快速评审按时间倒序")
    async def list_tasks(
        user: Annotated[User, Depends(current_user)],
        range: Annotated[_Range, Query()] = "7d",
        status: Annotated[_OptStatus, Query()] = None,
        verdict: Annotated[_OptVerdict, Query()] = None,
        project_id: UUID | None = None,
        q: Annotated[str | None, Query(max_length=200)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict:
        page = await aggregate.list_user_tasks(
            user.id,
            days=_RANGE_DAYS.get(range),
            status=status,
            verdict=verdict,
            project_id=project_id,
            keyword=q,
            limit=limit,
            offset=offset,
            now=datetime.now(UTC),
        )
        return {
            "items": [item.model_dump(mode="json") for item in page.items],
            "total": page.total,
        }

    return router
