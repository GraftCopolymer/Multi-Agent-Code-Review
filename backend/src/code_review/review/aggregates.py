"""聚合任务视图：我参与项目的任务 ∪ 我的快速评审，供主页与任务库使用。

只读查询服务；判定联结 review_results，未完成任务的进度按 agent_finished
事件去重计数（分母为任务配置快照中的启用 Agent 数）。
"""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from code_review.persistence.events import ReviewEventRecord
from code_review.persistence.results import ReviewResultRecord
from code_review.persistence.tasks import ReviewTaskRecord
from code_review.projects.service import ProjectMemberRecord, ProjectRecord

_SUCCESS_STATES = ("completed", "partial")
_UNFINISHED_STATES = ("queued", "running", "cancelling", "failed", "cancelled")
_PROGRESS_STATES = ("queued", "running", "cancelling")


class ProgressInfo(BaseModel):
    done: int
    total: int


class TaskViewItem(BaseModel):
    task_id: UUID
    project_id: UUID | None
    project_name: str | None
    is_quick: bool
    trigger: str
    source: str
    target_kind: str
    target_object_key: str
    target_version: str
    state: str
    conclusion: str | None
    created_at: datetime | None
    started_at: datetime | None
    ended_at: datetime | None
    progress: ProgressInfo | None


class AggregatePage(BaseModel):
    items: list[TaskViewItem]
    total: int


class AggregateStore:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    async def list_user_tasks(
        self,
        user_id: UUID,
        *,
        days: int | None,
        status: str | None,
        verdict: str | None,
        project_id: UUID | None,
        keyword: str | None,
        limit: int,
        offset: int,
        now: datetime,
    ) -> AggregatePage:
        member_projects = select(ProjectMemberRecord.project_id).where(
            ProjectMemberRecord.user_id == user_id
        )
        scope = or_(
            ReviewTaskRecord.project_id.in_(member_projects),
            and_(
                ReviewTaskRecord.requested_by == user_id,
                ReviewTaskRecord.project_id.is_(None),
            ),
        )
        conditions: list[Any] = [scope]
        if days is not None:
            conditions.append(ReviewTaskRecord.created_at >= now - timedelta(days=days))
        if status == "completed":
            conditions.append(ReviewTaskRecord.state.in_(_SUCCESS_STATES))
        elif status == "unfinished":
            conditions.append(ReviewTaskRecord.state.in_(_UNFINISHED_STATES))
        if project_id is not None:
            conditions.append(ReviewTaskRecord.project_id == project_id)
        if keyword:
            conditions.append(ReviewTaskRecord.target_object_key.like(f"%{keyword}%"))
        if verdict is not None:
            conditions.append(
                ReviewTaskRecord.id.in_(
                    select(ReviewResultRecord.task_id).where(
                        ReviewResultRecord.payload["conclusion"]["verdict"].as_string() == verdict
                    )
                )
            )
        where = and_(*conditions)

        async with self._sessionmaker() as session:
            total = (
                await session.execute(
                    select(func.count()).select_from(ReviewTaskRecord).where(where)
                )
            ).scalar_one()
            rows = (
                await session.execute(
                    select(ReviewTaskRecord, ProjectRecord.name)
                    .join(
                        ProjectRecord,
                        ProjectRecord.id == ReviewTaskRecord.project_id,
                        isouter=True,
                    )
                    .where(where)
                    .order_by(
                        ReviewTaskRecord.created_at.desc().nulls_last(),
                        ReviewTaskRecord.started_at.desc().nulls_last(),
                    )
                    .limit(limit)
                    .offset(offset)
                )
            ).all()

        task_ids = [record.id for record, _ in rows]
        verdicts = await self._verdicts_of(self._sessionmaker, task_ids)
        agent_done = await self._agent_done_of(self._sessionmaker, task_ids)
        items = [
            self._to_view(record, name, verdicts.get(record.id), agent_done.get(record.id, set()))
            for record, name in rows
        ]
        return AggregatePage(items=items, total=int(total))

    async def _verdicts_of(
        self, sessionmaker: async_sessionmaker[AsyncSession], task_ids: list[UUID]
    ) -> dict[UUID, str | None]:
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

    async def _agent_done_of(
        self, sessionmaker: async_sessionmaker[AsyncSession], task_ids: list[UUID]
    ) -> dict[UUID, set[str]]:
        if not task_ids:
            return {}
        async with self._sessionmaker() as session:
            rows = (
                await session.execute(
                    select(
                        ReviewEventRecord.task_id,
                        ReviewEventRecord.payload["agent"].as_string(),
                    ).where(
                        ReviewEventRecord.task_id.in_(task_ids),
                        ReviewEventRecord.event == "agent_finished",
                    )
                )
            ).all()
        done: dict[UUID, set[str]] = {}
        for task_id, agent in rows:
            done.setdefault(task_id, set()).add(agent)
        return done

    def _to_view(
        self,
        record: ReviewTaskRecord,
        name: str | None,
        verdict: str | None,
        agent_done: set[str],
    ) -> TaskViewItem:
        progress: ProgressInfo | None = None
        if record.state in _PROGRESS_STATES:
            snapshot = record.config_snapshot or {}
            enabled = snapshot.get("enabled_agents") or []
            if enabled:
                progress = ProgressInfo(done=len(agent_done), total=len(enabled))
        return TaskViewItem(
            task_id=record.id,
            project_id=record.project_id,
            project_name=name,
            is_quick=record.project_id is None,
            trigger=record.trigger,
            source=record.source,
            target_kind=record.target_kind,
            target_object_key=record.target_object_key,
            target_version=record.target_version,
            state=record.state,
            conclusion=verdict if record.state in _SUCCESS_STATES else None,
            created_at=record.created_at,
            started_at=record.started_at,
            ended_at=record.ended_at,
            progress=progress,
        )
