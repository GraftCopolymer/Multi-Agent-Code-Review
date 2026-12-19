"""定时评审计划 API：创建（默认停用）、启停、修改、删除与到期运行记录。"""

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from code_review.auth.service import User
from code_review.projects.access import ProjectAccessError, can_read, can_write_config
from code_review.projects.service import (
    ProjectConfig,
    ProjectNotFoundError,
    ProjectService,
)
from code_review.triggers.schedules import (
    Schedule,
    ScheduleCadence,
    ScheduleRun,
    ScheduleStore,
    ScheduleTarget,
)


class ScheduleCreateRequest(BaseModel):
    target: ScheduleTarget | None = None
    cadence: ScheduleCadence
    timezone: str = "Asia/Shanghai"
    follow_project_config: bool = True
    config: ProjectConfig | None = None

class SchedulePatchRequest(BaseModel):
    target: ScheduleTarget | None = None
    cadence: ScheduleCadence | None = None
    timezone: str | None = None
    follow_project_config: bool | None = None
    config: ProjectConfig | None = None
    enabled: bool | None = None

class ScheduleOut(BaseModel):
    id: str
    project_id: str
    target: ScheduleTarget
    cadence: ScheduleCadence
    timezone: str
    follow_project_config: bool
    config: ProjectConfig | None
    enabled: bool
    next_due_at: datetime | None
    created_at: datetime

class RunOut(BaseModel):
    due_at: datetime
    disposition: str
    task_id: str | None
    detail: str | None
    created_at: datetime

def _schedule_out(schedule: Schedule) -> ScheduleOut:
    return ScheduleOut(
        id=str(schedule.id),
        project_id=str(schedule.project_id),
        target=schedule.target,
        cadence=schedule.cadence,
        timezone=schedule.timezone,
        follow_project_config=schedule.follow_project_config,
        config=schedule.config,
        enabled=schedule.enabled,
        next_due_at=schedule.next_due_at,
        created_at=schedule.created_at,
    )


def _run_out(run: ScheduleRun) -> RunOut:
    return RunOut(
        due_at=run.due_at,
        disposition=run.disposition,
        task_id=str(run.task_id) if run.task_id else None,
        detail=run.detail,
        created_at=run.created_at,
    )


def build_schedules_router(
    schedules: ScheduleStore,
    projects: ProjectService,
    current_user: Callable[[None], Awaitable[User]],
) -> APIRouter:
    router = APIRouter(tags=["schedules"])
    user_dep = Annotated[User, Depends(current_user)]

    async def _require(project_id: UUID, user: User, write: bool) -> None:

        role = await projects.actor_role(user.id, project_id)
        if role is None:
            raise ProjectNotFoundError()
        allowed = can_write_config(role) if write else can_read(role)
        if not allowed:
            raise ProjectAccessError()

    async def _default_target(project_id: UUID) -> ScheduleTarget:
        link = await projects.read_repository(project_id)
        if link is None:
            raise HTTPException(
                status_code=422, detail="项目未关联仓库，无法缺省评审目标"
            )
        return ScheduleTarget(kind="branch", ref=link.default_branch)

    @router.post(
        "/api/projects/{project_id}/review-schedules",
        response_model=ScheduleOut,
        summary="创建定时评审计划",
    )
    async def create_schedule(
        project_id: UUID, payload: ScheduleCreateRequest, user: user_dep
    ) -> ScheduleOut:
        await _require(project_id, user, write=True)
        if payload.follow_project_config and payload.config is not None:
            raise HTTPException(
                status_code=422, detail="跟随项目配置时不能保存配置副本"
            )
        target = payload.target or await _default_target(project_id)
        schedule = await schedules.create(
            project_id,
            user.id,
            target=target,
            cadence=payload.cadence,
            timezone=payload.timezone,
            follow_project_config=payload.follow_project_config,
            config=payload.config,
        )
        return _schedule_out(schedule)

    @router.get(
        "/api/projects/{project_id}/review-schedules",
        response_model=list[ScheduleOut],
        summary="定时评审计划列表",
    )
    async def list_schedules(project_id: UUID, user: user_dep) -> list[ScheduleOut]:
        await _require(project_id, user, write=False)
        return [_schedule_out(item) for item in await schedules.list_by_project(project_id)]

    @router.get(

        "/api/projects/{project_id}/review-schedules/{schedule_id}",

        summary="定时评审计划详情",

    )
    async def get_schedule(project_id: UUID, schedule_id: UUID, user: user_dep) -> ScheduleOut:
        await _require(project_id, user, write=False)
        schedule = await schedules.get(schedule_id)
        if schedule is None or schedule.project_id != project_id:
            raise HTTPException(status_code=404, detail="评审计划不存在")
        return _schedule_out(schedule)

    @router.patch(

        "/api/projects/{project_id}/review-schedules/{schedule_id}",

        summary="更新定时评审计划",

    )
    async def patch_schedule(
        project_id: UUID, schedule_id: UUID, payload: SchedulePatchRequest, user: user_dep
    ) -> ScheduleOut:
        await _require(project_id, user, write=True)
        schedule = await schedules.get(schedule_id)
        if schedule is None or schedule.project_id != project_id:
            raise HTTPException(status_code=404, detail="评审计划不存在")
        if payload.follow_project_config is True and payload.config is not None:
            raise HTTPException(
                status_code=422, detail="跟随项目配置时不能保存配置副本"
            )
        updated = await schedules.update(
            schedule_id,
            enabled=payload.enabled,
            target=payload.target,
            cadence=payload.cadence,
            timezone=payload.timezone,
            follow_project_config=payload.follow_project_config,
            config=payload.config,
        )
        return _schedule_out(updated)

    @router.delete(

        "/api/projects/{project_id}/review-schedules/{schedule_id}",

        summary="删除定时评审计划",

    )
    async def delete_schedule(
        project_id: UUID, schedule_id: UUID, user: user_dep
    ) -> dict[str, str]:
        await _require(project_id, user, write=True)
        schedule = await schedules.get(schedule_id)
        if schedule is None or schedule.project_id != project_id:
            raise HTTPException(status_code=404, detail="评审计划不存在")
        await schedules.delete(schedule_id)
        return {"status": "deleted"}

    @router.get(
        "/api/projects/{project_id}/review-schedules/{schedule_id}/runs",
        summary="计划到期执行记录",
    )
    async def list_schedule_runs(
        project_id: UUID, schedule_id: UUID, user: user_dep
    ) -> list[RunOut]:
        await _require(project_id, user, write=False)
        schedule = await schedules.get(schedule_id)
        if schedule is None or schedule.project_id != project_id:
            raise HTTPException(status_code=404, detail="评审计划不存在")
        return [_run_out(run) for run in await schedules.list_runs(schedule_id)]

    return router
