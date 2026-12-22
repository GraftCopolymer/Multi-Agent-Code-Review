"""评审任务 API：提交、历史、详情、报告下载、取消、删除与上传。"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field

from code_review.auth.service import User
from code_review.ingestion.uploads import UploadStore, UploadTooLargeError
from code_review.review.aggregates import AggregateStore, ProgressInfo, progress_of
from code_review.review.contracts import ReviewResult, ReviewTask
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
    trigger: str
    requested_by: str | None
    target_kind: str
    target_object_key: str
    target_version: str
    created_at: str | None
    started_at: str | None
    ended_at: str | None
    has_result: bool
    conclusion: str | None
    progress: ProgressInfo | None = None
    report_url: str | None = None
    config_snapshot: dict

class TaskDetailOut(TaskOut):
    requested_by: str | None
    trigger: str
    project_id: str | None
    started_at: str | None
    ended_at: str | None
    target_kind: str
    target_object_key: str
    target_version: str

class FileSnapshotOut(BaseModel):
    path: str
    content: str
    status: str
    changed_lines: list[int]

class CancelResponse(BaseModel):
    state: str

class DeleteResponse(BaseModel):
    status: str

class UploadResponse(BaseModel):
    upload_id: str
    filename: str
    size: int

def _task_out(
    task: ReviewTask,
    *,
    conclusion: str | None,
    has_result: bool,
    progress: ProgressInfo | None = None,
    report_url: str | None = None,
) -> TaskOut:
    return TaskOut(
        task_id=str(task.id),
        state=task.state.value,
        source=task.source,
        trigger=task.trigger,
        requested_by=str(task.requested_by) if task.requested_by else None,
        target_kind=task.target.kind,
        target_object_key=task.target.object_key,
        target_version=task.target.version,
        created_at=task.created_at.isoformat() if task.created_at else None,
        started_at=task.started_at.isoformat() if task.started_at else None,
        ended_at=task.ended_at.isoformat() if task.ended_at else None,
        has_result=has_result,
        conclusion=conclusion,
        progress=progress,
        report_url=report_url,
        config_snapshot=task.config_snapshot,
    )

def _task_detail_out(
    task: ReviewTask, *, conclusion: str | None, has_result: bool
) -> TaskDetailOut:
    return TaskDetailOut(
        task_id=str(task.id),
        state=task.state.value,
        source=task.source,
        config_snapshot=task.config_snapshot,
        requested_by=str(task.requested_by) if task.requested_by else None,
        trigger=task.trigger,
        project_id=str(task.project_id) if task.project_id else None,
        created_at=task.created_at.isoformat() if task.created_at else None,
        started_at=task.started_at.isoformat() if task.started_at else None,
        ended_at=task.ended_at.isoformat() if task.ended_at else None,
        has_result=has_result,
        conclusion=conclusion,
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
    results: Any,
    aggregate: AggregateStore,
) -> APIRouter:
    router = APIRouter(tags=["reviews"])
    user_dep = Annotated[User, Depends(current_user)]

    @router.post(

        "/api/projects/{project_id}/reviews",

        response_model=TaskOut,

        summary="发起项目评审",

    )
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
        return _task_out(task, conclusion=None, has_result=False)

    @router.get(

        "/api/projects/{project_id}/reviews",

        summary="项目评审历史（分页）",

    )
    async def list_project_reviews(
        project_id: UUID,
        user: user_dep,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict:
        """项目评审历史：按创建时间倒序分页，附结论、进度与报告链接。"""
        try:
            tasks, total = await service.list_for_project(
                user, project_id, limit=limit, offset=offset
            )
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 403) from exc
        task_ids = [task.id for task in tasks]
        verdicts = await results.verdicts(task_ids)
        agent_done = await aggregate.agent_done_of(task_ids)
        return {
            "items": [
                _task_out(
                    task,
                    conclusion=verdicts.get(task.id),
                    has_result=task.id in verdicts,
                    progress=progress_of(
                        task.state.value, task.config_snapshot, agent_done.get(task.id, set())
                    ),
                    report_url=f"/reviews/{task.id}" if task.id in verdicts else None,
                )
                for task in tasks
            ],
            "total": total,
        }

    @router.post(

        "/api/quick-reviews",

        response_model=TaskOut,

        summary="发起个人快速评审",

    )
    async def submit_quick_review(payload: QuickReviewRequest, user: user_dep) -> TaskOut:
        try:
            task = await service.submit(user, _submit_request(payload))
        except (QuickReviewSourceError, ValueError) as exc:
            raise _translate(exc, 400) from exc
        return _task_out(task, conclusion=None, has_result=False)

    @router.get(

        "/api/quick-reviews",

        summary="个人快速评审历史（分页）",

    )
    async def list_quick_reviews(
        user: user_dep,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict:
        """个人快速评审历史：按创建时间倒序分页，附结论、进度与报告链接。"""
        tasks, total = await service.list_for_user(user, limit=limit, offset=offset)
        task_ids = [task.id for task in tasks]
        verdicts = await results.verdicts(task_ids)
        agent_done = await aggregate.agent_done_of(task_ids)
        return {
            "items": [
                _task_out(
                    task,
                    conclusion=verdicts.get(task.id),
                    has_result=task.id in verdicts,
                    progress=progress_of(
                        task.state.value, task.config_snapshot, agent_done.get(task.id, set())
                    ),
                    report_url=f"/reviews/{task.id}" if task.id in verdicts else None,
                )
                for task in tasks
            ],
            "total": total,
        }

    @router.get(

        "/api/reviews/{task_id}",

        response_model=TaskDetailOut,

        summary="任务详情",

    )
    async def get_review(task_id: UUID, user: user_dep) -> TaskDetailOut:
        """任务详情：目标、触发方式、时间线与结论摘要。"""
        try:
            task = await service.get(user, task_id)
        except TaskNotFoundError as exc:
            raise _translate(exc, 404) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 404) from exc
        verdicts = await results.verdicts([task.id])
        return _task_detail_out(
            task, conclusion=verdicts.get(task.id), has_result=task.id in verdicts
        )

    @router.get(

        "/api/reviews/{task_id}/result",

        response_model=ReviewResult,

        summary="结构化评审结果",

    )
    async def review_result(task_id: UUID, user: user_dep) -> ReviewResult:
        """结构化评审结果：最终问题、原始意见、仲裁记录与覆盖范围。

        文件正文与 diff 文本不随此接口返回，按需调用 `files` 与 `diff`。
        """
        try:
            result = await service.result_of(user, task_id)
        except TaskNotFoundError as exc:
            raise _translate(exc, 404) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 404) from exc
        if result is None:
            raise HTTPException(status_code=404, detail="评审结果尚未生成")
        # 正文与 diff 单独走 files/diff 接口，控制此载荷大小
        return result.model_copy(update={"file_bodies": {}, "input_diff": ""})

    @router.get(
        "/api/reviews/{task_id}/files",
        response_model=FileSnapshotOut,
        summary="按路径取变更文件快照",
    )
    async def review_file(task_id: UUID, path: str, user: user_dep) -> FileSnapshotOut:
        """按路径返回评审变更文件的内容与变更行号（来自持久化的文件快照）。"""
        try:
            result = await service.result_of(user, task_id)
        except TaskNotFoundError as exc:
            raise _translate(exc, 404) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 404) from exc
        if result is None or path not in result.file_bodies:
            raise HTTPException(status_code=404, detail="文件不在本次评审变更中")
        meta = next((item for item in result.file_snapshots if item.path == path), None)
        return FileSnapshotOut(
            path=path,
            content=result.file_bodies[path],
            status=meta.status if meta else "added",
            changed_lines=list(meta.changed_lines) if meta else [],
        )

    @router.get(

        "/api/reviews/{task_id}/diff",

        summary="评审实际使用的 diff 文本",

    )
    async def review_diff(task_id: UUID, user: user_dep) -> Response:
        """评审实际使用的 diff 文本（与报告截断标注一致，text/plain）。"""
        try:
            result = await service.result_of(user, task_id)
        except TaskNotFoundError as exc:
            raise _translate(exc, 404) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 404) from exc
        if result is None or not result.input_diff:
            raise HTTPException(status_code=404, detail="评审结果尚未生成")
        return Response(
            content=result.input_diff,
            media_type="text/plain",
            headers={"Content-Disposition": "inline"},
        )

    @router.get(

        "/api/reviews/{task_id}/report.md",

        summary="下载 Markdown 报告",

    )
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

    @router.post(

        "/api/reviews/{task_id}/cancel",

        response_model=CancelResponse,

        summary="取消评审任务",

    )
    async def cancel_review(task_id: UUID, user: user_dep) -> CancelResponse:
        try:
            task = await service.cancel(user, task_id)
        except TaskNotFoundError as exc:
            raise _translate(exc, 404) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 404) from exc
        return CancelResponse(state=task.state.value)

    @router.delete(

        "/api/reviews/{task_id}",

        response_model=DeleteResponse,

        summary="删除评审任务",

    )
    async def delete_review(task_id: UUID, user: user_dep) -> DeleteResponse:
        try:
            await service.delete(user, task_id)
        except TaskNotFoundError as exc:
            raise _translate(exc, 404) from exc
        except TaskAccessDeniedError as exc:
            raise _translate(exc, 403) from exc
        return DeleteResponse(status="deleted")

    @router.post(

        "/api/uploads",

        response_model=UploadResponse,

        summary="上传代码文件",

    )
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
