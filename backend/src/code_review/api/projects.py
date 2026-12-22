"""项目 API：项目列表与设置、成员管理、邀请与仓库配置。"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from code_review.auth.service import User
from code_review.projects.access import ProjectRole
from code_review.projects.credentials import RepoCredential, RepositoryRef
from code_review.projects.service import (
    ProjectAccessError,
    ProjectConfig,
    ProjectDetail,
    ProjectNotFoundError,
    ProjectService,
)
from code_review.prompting.templates import agent_catalog
from code_review.review.contracts import AgentRole


class RepositoryOut(BaseModel):
    owner: str
    repo: str
    default_branch: str


class ProjectOut(BaseModel):
    id: str
    name: str
    role: str
    created_at: str
    repository: RepositoryOut | None
    rules_version: int | None
    task_count: int
    last_verdict: str | None

class ProjectDetailOut(BaseModel):
    id: str
    name: str
    role: str
    created_at: str
    config: ProjectConfig
    repository: RepositoryOut | None
    effective_agent_prompts: dict[str, str]

class AgentPromptOut(BaseModel):
    key: str
    label: str
    description: str
    default_prompt: str

class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)

class ProjectConfigRequest(ProjectConfig):
    pass

class RepositoryRefRequest(BaseModel):
    owner: str = Field(min_length=1, max_length=255)
    repo: str = Field(min_length=1, max_length=255)

class RepositoryCredentialsRequest(BaseModel):
    token: str = Field(default="", max_length=512)

class SaveRepositoryRequest(BaseModel):
    repository: RepositoryRefRequest
    credentials: RepositoryCredentialsRequest

class InviteRequest(BaseModel):
    role: Literal["admin", "member"]
    ttl_days: int = Field(default=7, ge=1, le=30)

class InviteCreatedResponse(BaseModel):
    invite_id: str
    token: str

class RedeemedByOut(BaseModel):
    id: str
    email: str
    username: str

class InviteOut(BaseModel):
    id: str
    role: str
    status: str
    created_at: str
    expires_at: str
    consumed_at: str | None
    token_prefix: str
    redeemed_by: RedeemedByOut | None

class RedeemRequest(BaseModel):
    token: str = Field(min_length=8, max_length=128)

class RoleChangeRequest(BaseModel):
    role: Literal["admin", "member"]

class StatusResponse(BaseModel):
    status: str

def _project_out(detail: ProjectDetail) -> ProjectDetailOut:
    defaults = {item.key: item.default_prompt for item in agent_catalog()}
    effective = {
        role.value: detail.config.agent_prompts.get(role.value) or defaults[role.value]
        for role in AgentRole
    }
    return ProjectDetailOut(
        id=str(detail.id),
        name=detail.name,
        role=detail.role.value,
        created_at=detail.created_at.isoformat(),
        config=detail.config,
        repository=RepositoryOut(
            owner=detail.repository.owner,
            repo=detail.repository.repo,
            default_branch=detail.repository.default_branch,
        )
        if detail.repository is not None
        else None,
        effective_agent_prompts=effective,
    )

def build_projects_router(
    projects: ProjectService,
    current_user: Callable[[None], Awaitable[User]],
) -> APIRouter:
    user_dep = Annotated[User, Depends(current_user)]
    router = APIRouter(prefix="/api/projects", tags=["projects"])

    @router.get(
        "/agent-prompts",
        response_model=list[AgentPromptOut],
        summary="读取评审 Agent 说明与系统默认提示词",
    )
    async def list_agent_prompts(user: user_dep) -> list[AgentPromptOut]:
        del user
        return [AgentPromptOut.model_validate(item.model_dump()) for item in agent_catalog()]

    @router.post(

        "",

        response_model=ProjectDetailOut,

        summary="创建项目",

    )
    async def create_project(
        payload: CreateProjectRequest, user: user_dep
    ) -> ProjectDetailOut:
        project = await projects.create(user, payload.name)
        detail = await projects.get(user.id, project.id)
        return _project_out(detail)

    @router.get(

        "",

        response_model=list[ProjectOut],

        summary="当前用户的项目列表",

    )
    async def list_projects(user: user_dep) -> list[ProjectOut]:
        summaries = await projects.list_for_user(user.id)
        return [
            ProjectOut(
                id=str(summary.id),
                name=summary.name,
                role=summary.role.value,
                created_at=summary.created_at.isoformat(),
                repository=RepositoryOut(
                    owner=summary.repository.owner,
                    repo=summary.repository.repo,
                    default_branch=summary.repository.default_branch,
                )
                if summary.repository is not None
                else None,
                rules_version=summary.rules_version,
                task_count=summary.task_count,
                last_verdict=summary.last_verdict,
            )
            for summary in summaries
        ]

    @router.get(

        "/{project_id}",

        response_model=ProjectDetailOut,

        summary="项目详情（含配置与仓库）",

    )
    async def get_project(project_id: UUID, user: user_dep) -> ProjectDetailOut:
        return _project_out(await projects.get(user.id, project_id))

    @router.patch(

        "/{project_id}/config",

        response_model=ProjectDetailOut,

        summary="更新项目评审配置",

    )
    async def update_config(
        project_id: UUID,
        payload: ProjectConfigRequest,
        user: user_dep,
    ) -> ProjectDetailOut:
        await projects.update_config(
            user.id, project_id, ProjectConfig.model_validate(payload.model_dump())
        )
        return _project_out(await projects.get(user.id, project_id))

    @router.post(
        "/{project_id}/repository/verify",
        response_model=RepositoryOut,
        summary="验证 GitHub 仓库可访问",
    )
    async def verify_repository(
        project_id: UUID,
        payload: SaveRepositoryRequest,
        user: user_dep,
    ) -> RepositoryOut:
        link = await projects.verify_repository(
            user.id,
            project_id,
            RepositoryRef.model_validate(payload.repository.model_dump()),
            RepoCredential.model_validate(payload.credentials.model_dump()),
        )
        return RepositoryOut(
            owner=link.owner, repo=link.repo, default_branch=link.default_branch
        )

    @router.put(
        "/{project_id}/repository",
        response_model=RepositoryOut,
        summary="保存仓库配置并加密凭证",
    )
    async def save_repository(
        project_id: UUID,
        payload: SaveRepositoryRequest,
        user: user_dep,
    ) -> RepositoryOut:
        link = await projects.save_repository(
            user.id,
            project_id,
            RepositoryRef.model_validate(payload.repository.model_dump()),
            RepoCredential.model_validate(payload.credentials.model_dump()),
        )
        return RepositoryOut(
            owner=link.owner, repo=link.repo, default_branch=link.default_branch
        )

    @router.get(

        "/{project_id}/members",

        summary="项目成员列表",

    )
    async def list_members(project_id: UUID, user: user_dep) -> list[dict]:
        members = await projects.list_members(user.id, project_id)
        return [
            {
                "user_id": str(member.user_id),
                "username": member.username,
                "email": member.email,
                "role": member.role.value,
            }
            for member in members
        ]

    @router.delete(
        "/{project_id}/members/{user_id}",
        response_model=StatusResponse,
        summary="移除项目成员",
    )
    async def remove_member(
        project_id: UUID, user_id: UUID, user: user_dep
    ) -> StatusResponse:
        await projects.remove_member(user.id, project_id, user_id)
        return StatusResponse(status="removed")

    @router.patch(
        "/{project_id}/members/{user_id}",
        response_model=StatusResponse,
        summary="调整成员角色",
    )
    async def change_role(
        project_id: UUID,
        user_id: UUID,
        payload: RoleChangeRequest,
        user: user_dep,
    ) -> StatusResponse:
        await projects.change_role(user.id, project_id, user_id, ProjectRole(payload.role))
        return StatusResponse(status="updated")

    @router.post(

        "/{project_id}/invites",

        response_model=InviteCreatedResponse,

        summary="生成一次性邀请链接",

    )
    async def create_invite(
        project_id: UUID, payload: InviteRequest, user: user_dep
    ) -> InviteCreatedResponse:
        """生成一次性邀请链接；令牌原文仅创建时返回一次。"""
        invite_id, token = await projects.create_invite(
            user.id, project_id, ProjectRole(payload.role), ttl_days=payload.ttl_days
        )
        return InviteCreatedResponse(invite_id=str(invite_id), token=token)

    @router.get(

        "/{project_id}/invites",

        response_model=list[InviteOut],

        summary="邀请列表",

    )
    async def list_invites(project_id: UUID, user: user_dep) -> list[InviteOut]:
        """邀请列表：未兑换与已兑换（含兑换人）按创建时间倒序。"""
        invites = await projects.list_invites(user.id, project_id)
        return [
            InviteOut(
                id=str(item.id),
                role=item.role.value,
                status=item.status,
                created_at=item.created_at.isoformat(),
                expires_at=item.expires_at.isoformat(),
                consumed_at=item.consumed_at.isoformat() if item.consumed_at else None,
                token_prefix="……",
                redeemed_by=RedeemedByOut(
                    id=str(item.redeemed_by.id),
                    email=item.redeemed_by.email,
                    username=item.redeemed_by.username,
                )
                if item.redeemed_by
                else None,
            )
            for item in invites
        ]

    @router.delete(
        "/{project_id}/invites/{invite_id}",
        response_model=StatusResponse,
        summary="撤销未兑换邀请",
    )
    async def revoke_invite(
        project_id: UUID, invite_id: UUID, user: user_dep
    ) -> StatusResponse:
        """撤销未兑换的邀请；已兑换的返回 400。"""
        try:
            await projects.revoke_invite(user.id, project_id, invite_id)
        except ProjectNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ProjectAccessError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return StatusResponse(status="revoked")

    @router.delete(

        "/{project_id}",

        response_model=StatusResponse,

        summary="删除项目",

    )
    async def delete_project(project_id: UUID, user: user_dep) -> StatusResponse:
        await projects.delete_project(user.id, project_id)
        return StatusResponse(status="deleted")

    return router

def build_invites_router(
    projects: ProjectService,
    current_user: Callable[[None], Awaitable[User]],
) -> APIRouter:
    router = APIRouter(prefix="/api/invites", tags=["invites"])
    user_dep = Annotated[User, Depends(current_user)]

    @router.post("/redeem")
    async def redeem(
        payload: RedeemRequest, user: user_dep
    ) -> dict[str, str]:
        membership = await projects.redeem_invite(payload.token, user)
        return {"project_id": str(membership.project_id), "role": membership.role.value}

    return router
