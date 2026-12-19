"""GitHub Webhook API：无鉴权投递入口（验签保护）与项目级 secret 管理。"""

from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from code_review.auth.service import User
from code_review.projects.access import ProjectAccessError, can_read, can_write_config
from code_review.projects.service import ProjectNotFoundError, ProjectService
from code_review.triggers.github_webhook import (
    WebhookResult,
    WebhookService,
    WebhookUnauthorizedError,
)


class WebhookResultOut(BaseModel):
    accepted: bool
    deduplicated: bool
    task_id: str | None

class WebhookInfoOut(BaseModel):
    enabled: bool
    callback_path: str

class WebhookSecretOut(BaseModel):
    secret: str

class StatusOut(BaseModel):
    status: str

def _result_out(result: WebhookResult) -> WebhookResultOut:
    return WebhookResultOut(
        accepted=result.accepted,
        deduplicated=result.deduplicated,
        task_id=str(result.task_id) if result.task_id else None,
    )


def build_webhooks_router(
    webhooks: WebhookService,
    projects: ProjectService,
    current_user: Callable[[None], Awaitable[User]],
) -> APIRouter:
    router = APIRouter(tags=["webhooks"])

    @router.post(

        "/api/webhooks/github/{project_id}",

        summary="GitHub Webhook 投递入口",

    )
    async def deliver(project_id: UUID, request: Request) -> Response:
        raw_body = await request.body()
        try:
            result = await webhooks.handle(
                project_id,
                raw_body,
                request.headers.get("X-Hub-Signature-256"),
                request.headers.get("X-GitHub-Event") or "",
                request.headers.get("X-GitHub-Delivery") or "",
            )
        except WebhookUnauthorizedError:
            return Response(status_code=403)
        return JSONResponse(status_code=200, content=_result_out(result).model_dump())

    user_dep = Annotated[User, Depends(current_user)]

    async def _require(project_id: UUID, user: User, write: bool) -> None:
        role = await projects.actor_role(user.id, project_id)
        if role is None:
            raise ProjectNotFoundError()
        allowed = can_write_config(role) if write else can_read(role)
        if not allowed:
            raise ProjectAccessError()

    @router.get(
        "/api/projects/{project_id}/webhook",
        response_model=WebhookInfoOut,
        summary="Webhook 状态与回调地址",
    )
    async def webhook_info(project_id: UUID, user: user_dep) -> WebhookInfoOut:
        await _require(project_id, user, write=False)
        return WebhookInfoOut(
            enabled=await webhooks.enabled(project_id),
            callback_path=f"/api/webhooks/github/{project_id}",
        )

    @router.post(
        "/api/projects/{project_id}/webhook/secret",
        response_model=WebhookSecretOut,
        summary="生成或重置 Webhook secret",
    )
    async def create_secret(project_id: UUID, user: user_dep) -> WebhookSecretOut:
        await _require(project_id, user, write=True)
        return WebhookSecretOut(secret=await webhooks.generate_secret(project_id, user.id))

    @router.delete(
        "/api/projects/{project_id}/webhook/secret",
        response_model=StatusOut,
        summary="停用 Webhook",
    )
    async def disable_webhook(project_id: UUID, user: user_dep) -> StatusOut:
        await _require(project_id, user, write=True)
        await webhooks.disable(project_id)
        return StatusOut(status="disabled")

    @router.get(

        "/api/projects/{project_id}/webhook/deliveries",

        summary="投递记录列表",

    )
    async def deliveries(project_id: UUID, user: user_dep) -> list[dict]:
        await _require(project_id, user, write=False)
        return await webhooks.list_deliveries(project_id)

    return router
