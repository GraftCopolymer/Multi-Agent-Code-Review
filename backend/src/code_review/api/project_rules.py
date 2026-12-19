"""团队规范 API：上传（文件或录入）、列表、版本回退与删除。"""

from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from code_review.auth.service import User
from code_review.knowledge.documents import (
    UnsupportedDocumentError,
    convert_to_markdown,
)
from code_review.knowledge.store import RuleStore
from code_review.projects.access import ProjectAccessError
from code_review.projects.service import ProjectService


class RuleDocumentOut(BaseModel):
    id: str
    version: int
    name: str
    source_kind: str
    created_at: str


class RulesListOut(BaseModel):
    active_version: int | None
    documents: list[RuleDocumentOut]


class RulesUploadOut(BaseModel):
    version: int
    chunks: int


class ActiveVersionRequest(BaseModel):
    version: int


class StatusResponse(BaseModel):
    status: str


def _translate(exc: Exception, status: int) -> HTTPException:
    return HTTPException(status_code=status, detail=str(exc))


def build_rules_router(
    store: RuleStore,
    projects: ProjectService,
    current_user: Callable[[None], Awaitable[User]],
) -> APIRouter:
    router = APIRouter(prefix="/api/projects", tags=["rules"])
    user_dep = Annotated[User, Depends(current_user)]

    async def require_writer(user: User, project_id: UUID) -> None:
        from code_review.projects.access import ProjectRole

        role = await projects.actor_role(user.id, project_id)
        if role is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        if role is ProjectRole.MEMBER:
            raise HTTPException(status_code=403, detail="无权执行该操作")

    @router.put("/{project_id}/rules", response_model=RulesUploadOut, summary="上传团队规范文档")
    async def upload_rules(
        project_id: UUID,
        user: user_dep,
        file: Annotated[UploadFile | None, File()] = None,
        text: str | None = Form(default=None),
    ) -> RulesUploadOut:
        await require_writer(user, project_id)
        if file is None and text is None:
            raise HTTPException(status_code=400, detail="需要上传文件或直接录入文本")
        filename = file.filename if file is not None else "inline.md"
        filename = filename or "inline.md"
        payload = await file.read() if file is not None else None
        try:
            if filename and payload is not None:
                convert_to_markdown(filename, payload)
            version, chunks = await store.add_document(
                project_id,
                actor_id=user.id,
                filename=filename,
                payload=payload,
                text=text,
            )
        except UnsupportedDocumentError as exc:
            raise _translate(exc, 501) from exc
        except NotImplementedError as exc:
            raise HTTPException(status_code=501, detail="不支持的文件") from exc
        except ValueError as exc:
            raise _translate(exc, 400) from exc
        return RulesUploadOut(version=version, chunks=chunks)

    @router.get("/{project_id}/rules", response_model=RulesListOut, summary="团队规范文档列表")
    async def list_rules(project_id: UUID, user: user_dep) -> RulesListOut:
        role = await projects.actor_role(user.id, project_id)
        if role is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        documents = await store.list_documents(project_id)
        return RulesListOut(
            active_version=await store.active_version(project_id),
            documents=[
                RuleDocumentOut(
                    id=str(doc.id),
                    version=doc.version,
                    name=doc.name,
                    source_kind=doc.source_kind,
                    created_at=doc.created_at.isoformat(),
                )
                for doc in documents
            ],
        )

    @router.patch(
        "/{project_id}/rules/active",
        response_model=StatusResponse,
        summary="切换生效规范版本",
    )
    async def activate_rules(
        project_id: UUID, payload: ActiveVersionRequest, user: user_dep
    ) -> StatusResponse:
        await require_writer(user, project_id)
        activated = await store.activate_version(project_id, payload.version)
        if not activated:
            raise HTTPException(status_code=404, detail="规范版本不存在")
        return StatusResponse(status="activated")

    @router.delete(
        "/{project_id}/rules/{doc_id}",
        response_model=StatusResponse,
        summary="删除规范版本",
    )
    async def delete_rules(project_id: UUID, doc_id: UUID, user: user_dep) -> StatusResponse:
        try:
            await require_writer(user, project_id)
        except ProjectAccessError as exc:
            raise _translate(exc, 403) from exc
        deleted = await store.delete_document(project_id, doc_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="规范文档不存在")
        return StatusResponse(status="deleted")

    return router
