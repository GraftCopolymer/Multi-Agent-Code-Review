"""评审任务 API：提交、历史、详情、报告下载、取消、删除与上传。"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from code_review.auth.service import User
from code_review.ingestion.uploads import UploadStore, UploadTooLargeError
from code_review.review.contracts import ReviewTask
from code_review.review.service import (
    QuickReviewSourceError,
    ReviewService,
    SubmitReview,
    TaskAccessDeniedError,
    TaskNotFoundError,
)

_AgentNames = Literal["security", "logic_boundary", "performance", "conformance"]


class SubmitReviewRequest(BaseModel):
    snippet: str | None = None
    upload_ids: list[str] = Field(default_factory=list)
    pull_request: str | None = None
    enabled_agents: list[_AgentNames] | None = None
    prompt_overrides: dict[str, str] = Field(default_factory=dict)
    context_level: Literal["diff", "files", "repository"] | None = None
    focus: str | None = None


class QuickReviewRequest(BaseModel):
    snippet: str | None = None
    upload_ids: list[str] = Field(default_factory=list)
    enabled_agents: list[_AgentNames] | None = None
    prompt_overrides: dict[str, str] = Field(default_factory=dict)
    focus: str | None = None


class TaskOut(BaseModel):
    task_id: str
    state: str
    source: str
    config_snapshot: dict


class TaskDetailOut(TaskOut):
    requested_by: str | None
    target_kind: str
    target_object_key: str
    target_version: str


class CancelResponse(BaseModel):
    state: str


class DeleteResponse(BaseModel):
    status: str


class UploadResponse(BaseModel):
    upload_id: str
    filename: str
    size: int


def _task_out(task: ReviewTask) -> TaskOut:
    return TaskOut(
        task_id=str(task.id),
        state=task.state.value,
        source=task.source,
        config_snapshot=task.config_snapshot,
    )


def _task_detail_out(task: ReviewTask) -> TaskDetailOut:
    return TaskDetailOut(
        task_id=str(task.id),
        state=task.state.value,
        source=task.source,
        config_snapshot=task.config_snapshot,
        requested_by=str(task.requested_by) if task.requested_by else None,
        target_kind=task.target.kind,
        target_object_key=task.target.object_key,
        target_version=task.target.version,
    )


def _translate(exc: Exception, status: int) -> HTTPException:
    return HTTPException(status_code=status, detail=str(exc))


def _submit_request(payload: SubmitReviewRequest | QuickReviewRequest) -> SubmitReview:
    from code_review.review.contracts import AgentRole

    return SubmitReview(
        snippet=payload.snippet,
        upload_ids=payload.upload_ids,
        pull_request=getattr(payload, "pull_request", None),
        enabled_agents=[AgentRole(name) for name in payload.enabled_agents]
        if payload.enabled_agents
        else None,
        prompt_overrides={
            AgentRole(name): text for name, text in payload.prompt_overrides.items()
        },
        context_level=getattr(payload, "context_level", None),
        focus=payload.focus,
    )


def build_reviews_router(
    service: ReviewService,
    current_user: Callable[[None], Awaitable[User]],
    uploads: UploadStore,
) -> APIRouter:
    router = APIRouter(tags=["reviews"])
    user_dep = Annotated[User, Depends(current_user)]

    @router.post("/api/projects/{project_id}/reviews", response_model=TaskOut)
    async def submit_project_review(
        project_id: UUID, payload: SubmitReviewRequest, user: user_dep
    ) -> TaskOut:
        try:
            task = await service.submit(user, _submit_request(payload), project_id=project_id)
        except QuickReviewSourceError as exc:
            raise _translate(exc, 400) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 403) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _task_out(task)

    @router.get("/api/projects/{project_id}/reviews", response_model=list[TaskOut])
    async def list_project_reviews(project_id: UUID, user: user_dep) -> list[TaskOut]:
        try:
            return [_task_out(task) for task in await service.list_for_project(user, project_id)]
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 403) from exc

    @router.post("/api/quick-reviews", response_model=TaskOut)
    async def submit_quick_review(payload: QuickReviewRequest, user: user_dep) -> TaskOut:
        try:
            task = await service.submit(user, _submit_request(payload))
        except (QuickReviewSourceError, ValueError) as exc:
            raise _translate(exc, 400) from exc
        return _task_out(task)

    @router.get("/api/quick-reviews", response_model=list[TaskOut])
    async def list_quick_reviews(user: user_dep) -> list[TaskOut]:
        return [_task_out(task) for task in await service.list_for_user(user)]

    @router.get("/api/reviews/{task_id}", response_model=TaskDetailOut)
    async def get_review(task_id: UUID, user: user_dep) -> TaskDetailOut:
        try:
            return _task_detail_out(await service.get(user, task_id))
        except TaskNotFoundError as exc:
            raise _translate(exc, 404) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 404) from exc

    @router.get("/api/reviews/{task_id}/report.md")
    async def download_report(task_id: UUID, user: user_dep) -> Response:
        try:
            report = await service.report_markdown(user, task_id)
        except TaskNotFoundError as exc:
            raise _translate(exc, 404) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 404) from exc
        return Response(
            content=report,
            media_type="text/markdown",
            headers={"Content-Disposition": "attachment"},
        )

    @router.post("/api/reviews/{task_id}/cancel", response_model=CancelResponse)
    async def cancel_review(task_id: UUID, user: user_dep) -> CancelResponse:
        try:
            task = await service.cancel(user, task_id)
        except TaskNotFoundError as exc:
            raise _translate(exc, 404) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 404) from exc
        return CancelResponse(state=task.state.value)

    @router.delete("/api/reviews/{task_id}", response_model=DeleteResponse)
    async def delete_review(task_id: UUID, user: user_dep) -> DeleteResponse:
        try:
            await service.delete(user, task_id)
        except TaskNotFoundError as exc:
            raise _translate(exc, 404) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 403) from exc
        return DeleteResponse(status="deleted")

    @router.post("/api/uploads", response_model=UploadResponse)
    async def upload_file(
        user: user_dep,
        file: Annotated[UploadFile, File(...)],
        project_id: UUID | None = None,
    ) -> UploadResponse:
        content = await file.read()
        try:
            ref = uploads.save(user.id, project_id, file.filename or "upload.txt", content)
        except UploadTooLargeError as exc:
            raise _translate(exc, 413) from exc
        return UploadResponse(upload_id=ref.upload_id, filename=ref.filename, size=ref.size)

    return router
