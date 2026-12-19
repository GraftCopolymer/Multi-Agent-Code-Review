"""评审任务服务：提交（项目/快速）、取消、历史、报告与快照构建。"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from code_review.auth.service import User
from code_review.ingestion.github import (
    GitHubClient,
    parse_pr_url,
    snapshot_from_diff,
    snapshot_from_pr,
)
from code_review.ingestion.repository import (
    RepositoryCheckout,
    cleanup_repository,
    prepare_repository,
)
from code_review.ingestion.uploads import UploadStore
from code_review.knowledge.store import RuleStore
from code_review.parsing.context import LineAnchor, SourceFile, SourceSnapshot
from code_review.persistence.events import EventStore
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import TaskState, TaskStore
from code_review.projects.access import ProjectRole
from code_review.projects.credentials import decrypt_credential
from code_review.projects.service import ProjectConfig, ProjectService, RepoCredentialRecord
from code_review.review.contracts import (
    AGENT_ORDER,
    AgentRole,
    ReviewConfig,
    ReviewDraft,
    ReviewResult,
    ReviewTarget,
    ReviewTask,
)


class SubmitReview(BaseModel):
    """评审输入与本次覆盖：snippet / upload_ids / pull_request 三选一。"""

    model_config = ConfigDict(frozen=True)

    snippet: str | None = None
    upload_ids: list[str] = Field(default_factory=list)
    pull_request: str | None = None
    enabled_agents: list[AgentRole] | None = None
    prompt_overrides: dict[AgentRole, str] = Field(default_factory=dict)
    context_level: Literal["diff", "files", "repository"] | None = None
    focus: str | None = None

    @model_validator(mode="after")
    def _validate_exclusive_source(self) -> "SubmitReview":
        sources = [bool(self.snippet), bool(self.upload_ids), bool(self.pull_request)]
        if sum(sources) != 1:
            raise ValueError("snippet、upload_ids、pull_request 三选一")
        return self


class CancelRegistry:
    """单进程内运行任务与取消请求之间的桥：任务运行时登记，取消时置位。"""

    def __init__(self) -> None:
        self._events: dict[UUID, asyncio.Event] = {}

    def register(self, task_id: UUID) -> asyncio.Event:
        event = asyncio.Event()
        self._events[task_id] = event
        return event

    def cancel(self, task_id: UUID) -> None:
        event = self._events.get(task_id)
        if event is not None:
            event.set()

    def release(self, task_id: UUID) -> None:
        self._events.pop(task_id, None)


class TaskNotFoundError(Exception):
    def __init__(self, message: str = "评审任务不存在") -> None:
        super().__init__(message)


class TaskAccessDeniedError(Exception):
    def __init__(self) -> None:
        super().__init__("无权访问该评审任务")


class QuickReviewSourceError(Exception):
    def __init__(self) -> None:
        super().__init__("快速评审只接受代码片段或上传文件")


class BranchInput(BaseModel):
    """定时分支评审的输入：owner/repo、目标分支与增量 diff 的两个端点。"""

    model_config = ConfigDict(frozen=True)

    branch: str
    repository: str
    base_sha: str
    head_sha: str


class SnapshotBuilder:
    """把任务输入还原为评审快照：PR/分支检出由 worker 负责，快照携带检出供工具读取。"""

    def __init__(
        self,
        *,
        uploads: UploadStore,
        github_client_factory: Callable[[str | None], GitHubClient],
        checkout_root: Path,
        remote_base: str = "https://github.com",
    ) -> None:
        self._uploads = uploads
        self._github_client_factory = github_client_factory
        self._checkout_root = checkout_root
        self._remote_base = remote_base.rstrip("/")

    async def prepare(
        self, task: ReviewTask, *, github_token: str | None = None
    ) -> tuple[SourceSnapshot, RepositoryCheckout | None]:
        if task.input_json and "branch" in task.input_json:
            branch = BranchInput.model_validate(task.input_json)
            return await self._from_branch(branch, task, github_token)
        request = SubmitReview.model_validate(task.input_json or {})
        if request.pull_request is not None:
            return await self._from_pr(request.pull_request, task, github_token)
        if request.upload_ids:
            return self._from_files(task, request.upload_ids), None
        return self._from_snippet(request.snippet or ""), None

    def dispose(self, checkout: RepositoryCheckout | None) -> None:
        if checkout is not None:
            cleanup_repository(checkout)

    async def _from_branch(
        self, branch: BranchInput, task: ReviewTask, github_token: str | None
    ) -> tuple[SourceSnapshot, RepositoryCheckout]:
        checkout = await prepare_repository(
            f"{self._remote_base}/{branch.repository}.git",
            commit=branch.head_sha,
            fetch_ref=branch.head_sha,
            workspace=self._checkout_root / str(task.id),
            token=github_token,
            base_ref=branch.base_sha,
            merge_base=branch.base_sha,
        )
        return (
            snapshot_from_diff(
                source="branch",
                version=branch.head_sha,
                checkout=checkout,
                merge_base_sha=branch.base_sha,
                declared_changed_files=None,
            ),
            checkout,
        )

    def _from_snippet(self, snippet: str) -> SourceSnapshot:
        return SourceSnapshot(
            source="snippet",
            version="snippet",
            raw_input=snippet,
            anchors=tuple(
                LineAnchor(path="input.txt", side="new", line=number)
                for number in range(1, len(snippet.splitlines()) + 1)
            ),
            source_files=(SourceFile(path="input.txt", content=snippet),),
        )

    def _from_files(self, task: ReviewTask, upload_ids: list[str]) -> SourceSnapshot:
        files: list[SourceFile] = []
        anchors: list[LineAnchor] = []
        raw_parts: list[str] = []
        owner_id = cast(UUID, task.requested_by)
        for upload_id in upload_ids:
            filename, content = self._uploads.read(owner_id, task.project_id, upload_id)
            files.append(SourceFile(path=filename, content=content))
            anchors.extend(
                LineAnchor(path=filename, side="new", line=number)
                for number in range(1, len(content.splitlines()) + 1)
            )
            raw_parts.append(f">>> file: {filename}\n{content}")
        return SourceSnapshot(
            source="files",
            version="files",
            raw_input="\n\n".join(raw_parts),
            anchors=tuple(anchors),
            source_files=tuple(files),
        )

    async def _from_pr(
        self, url: str, task: ReviewTask, github_token: str | None
    ) -> tuple[SourceSnapshot, RepositoryCheckout]:
        ref = parse_pr_url(url)
        client = self._github_client_factory(github_token)
        # 定时/Webhook 任务在创建时钉住版本：head 已变化时构建失败，不评审新版本
        expected = task.target.version if task.target.version != "pending" else None
        pr = await client.fetch_pr(ref, expected_head=expected)
        checkout = await prepare_repository(
            f"{self._remote_base}/{pr.repository_id}.git",
            commit=pr.head_sha,
            fetch_ref=f"refs/pull/{pr.number}/head",
            workspace=self._checkout_root / str(task.id),
            token=github_token,
            base_ref=pr.base_ref,
            merge_base=pr.merge_base_sha,
        )
        return snapshot_from_pr(pr, checkout), checkout


class ReviewService:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        tasks: TaskStore,
        results: ResultStore,
        events: EventStore,
        projects: ProjectService,
        uploads: UploadStore,
        snapshot_builder: SnapshotBuilder,
        model_name: str,
        rules_store: RuleStore | None = None,
        fernet_key: str = "",
        github_token: str | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._tasks = tasks
        self._results = results
        self._events = events
        self._projects = projects
        self._uploads = uploads
        self._snapshots = snapshot_builder
        self._model_name = model_name
        self._rules_store = rules_store
        self._fernet_key = fernet_key
        self._github_token = github_token
        self.cancels = CancelRegistry()

    def github_client_factory(self, token: str | None = None) -> GitHubClient:
        bearer = token or self._github_token
        headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
        client = httpx.AsyncClient(headers=headers, timeout=30.0, follow_redirects=True)
        return GitHubClient(client)

    async def build_snapshot(
        self, task: ReviewTask
    ) -> tuple[SourceSnapshot, RepositoryCheckout | None]:
        token = (
            await self.repository_token(task.project_id) if task.project_id is not None else None
        )
        return await self._snapshots.prepare(task, github_token=token)

    def release_snapshot(self, checkout: RepositoryCheckout | None) -> None:
        self._snapshots.dispose(checkout)

    async def repository_token(self, project_id: UUID) -> str | None:
        """解密项目私库凭证；未配置凭证或密钥时返回 None（公共仓库匿名访问）。"""
        async with self._sessionmaker() as session:
            record = await session.get(RepoCredentialRecord, project_id)
        if record is None or not self._fernet_key:
            return None
        return decrypt_credential(record.encrypted, self._fernet_key).token or None

    async def submit(
        self, actor: User, request: SubmitReview, *, project_id: UUID | None = None
    ) -> ReviewTask:
        if project_id is None and request.pull_request is not None:
            raise QuickReviewSourceError()
        if request.context_level == "repository" and request.pull_request is None:
            raise ValueError("仅 PR 评审支持 repository 上下文等级")
        if project_id is not None and await self._projects.actor_role(actor.id, project_id) is None:
            raise TaskAccessDeniedError()

        config = await self._build_config(actor, project_id, request)
        kind = _source_kind(request)
        draft = ReviewDraft(
            project_id=project_id,
            requested_by=actor.id,
            trigger="manual",
            source=kind,
            target=ReviewTarget(
                kind=kind,
                object_key=request.pull_request or _input_label(request),
                version="pending" if request.pull_request else "local",
            ),
            config_snapshot=config.model_dump(mode="json"),
            input_json=request.model_dump(mode="json"),
        )
        task = await self._tasks.create(draft)
        await self._events.append(task.id, "created", {"source": task.source})
        return task

    async def submit_system(
        self,
        project_id: UUID,
        *,
        trigger: str,
        source: str,
        target: ReviewTarget,
        input_json: dict[str, Any],
        config: ReviewConfig,
    ) -> ReviewTask:
        """定时/Webhook 创建的任务：无发起人，版本在创建时钉住。"""
        draft = ReviewDraft(
            project_id=project_id,
            requested_by=None,
            trigger=trigger,
            source=source,
            target=target,
            config_snapshot=config.model_dump(mode="json"),
            input_json=input_json,
        )
        task = await self._tasks.create(draft)
        await self._events.append(task.id, "created", {"source": task.source})
        return task

    async def system_config(
        self, project_id: UUID, *, project_config: ProjectConfig | None = None
    ) -> ReviewConfig:
        """系统触发的配置：跟随模式实时读项目配置，固定模式用计划快照；规范版本实时解析。"""
        detail_config = (
            project_config
            if project_config is not None
            else await self._projects.read_config(project_id)
        )
        enabled = detail_config.enabled_agents or [agent.value for agent in AGENT_ORDER]
        overrides = {
            AgentRole(name): prompt
            for name, prompt in detail_config.agent_prompts.items()
            if prompt
        }
        rules_active_version = (
            await self._rules_store.active_version(project_id)
            if self._rules_store is not None
            else None
        )
        return ReviewConfig(
            model=self._model_name,
            enabled_agents=frozenset(AgentRole(name) for name in enabled),
            context_level="repository" if detail_config.use_repository_context else "files",
            prompt_overrides=overrides,
            rules_active_version=rules_active_version,
        )

    async def _build_config(
        self, actor: User, project_id: UUID | None, request: SubmitReview
    ) -> ReviewConfig:
        enabled = [agent.value for agent in AGENT_ORDER]
        overrides: dict[AgentRole, str] = {}
        context_level: Literal["diff", "files", "repository"] = (
            "repository" if request.pull_request is not None else "files"
        )
        rules_active_version: int | None = None
        if project_id is not None:
            detail = await self._projects.get(actor.id, project_id)
            enabled = detail.config.enabled_agents
            if self._rules_store is not None:
                rules_active_version = await self._rules_store.active_version(project_id)
            overrides = {
                AgentRole(name): prompt
                for name, prompt in detail.config.agent_prompts.items()
                if prompt
            }
            context_level = "repository" if detail.config.use_repository_context else "files"
        if request.enabled_agents is not None:
            enabled = [agent.value for agent in request.enabled_agents]
        if request.prompt_overrides:
            overrides = {**overrides, **request.prompt_overrides}
        if request.context_level is not None:
            context_level = request.context_level
        if request.pull_request is None and context_level == "repository":
            context_level = "files"
        return ReviewConfig(
            model=self._model_name,
            enabled_agents=frozenset(AgentRole(name) for name in enabled),
            context_level=context_level,
            focus=request.focus,
            prompt_overrides=overrides,
            rules_active_version=rules_active_version,
        )

    async def cancel(self, actor: User, task_id: UUID) -> ReviewTask:
        task = await self._require_task(actor, task_id)
        if task.state is TaskState.QUEUED:
            if not await self._tasks.transition(task_id, TaskState.QUEUED, TaskState.CANCELLED):
                raise TaskNotFoundError()
            await self._events.append(task_id, "cancelled", {"stage": "queued"})
        elif task.state is TaskState.RUNNING:
            if not await self._tasks.transition(task_id, TaskState.RUNNING, TaskState.CANCELLING):
                raise TaskNotFoundError()
            self.cancels.cancel(task_id)
            await self._events.append(task_id, "cancelling", {})
        updated = await self._tasks.get(task_id)
        assert updated is not None
        return updated

    async def get(self, actor: User, task_id: UUID) -> ReviewTask:
        return await self._require_task(actor, task_id)

    async def list_for_project(
        self, actor: User, project_id: UUID, *, limit: int, offset: int
    ) -> tuple[list[ReviewTask], int]:
        if await self._projects.actor_role(actor.id, project_id) is None:
            raise TaskAccessDeniedError()
        return await self._tasks.list_by_project(project_id, limit=limit, offset=offset)

    async def list_for_user(
        self, actor: User, *, limit: int, offset: int
    ) -> tuple[list[ReviewTask], int]:
        return await self._tasks.list_by_user(actor.id, limit=limit, offset=offset)

    async def result_of(self, actor: User, task_id: UUID) -> ReviewResult | None:
        """结构化评审结果；无权限按详情口径抛错，未生成返回 None。"""
        await self._require_task(actor, task_id)
        return await self._results.get(task_id)

    async def report_markdown(self, actor: User, task_id: UUID) -> str:
        task = await self._require_task(actor, task_id)
        from code_review.reports.render import render_markdown

        result = await self._results.get(task_id)
        if result is None:
            raise TaskNotFoundError("评审结果尚未生成")
        return render_markdown(task, result)

    async def delete(self, actor: User, task_id: UUID) -> None:
        task = await self._require_task(actor, task_id)
        if task.project_id is not None:
            role = await self._projects.actor_role(actor.id, task.project_id)
            initiator = task.requested_by == actor.id
            # Member 只能删除本人发起的结果，Admin/Owner 可删除项目内任意结果
            if role is ProjectRole.MEMBER and not initiator:
                raise TaskAccessDeniedError()
        elif task.requested_by != actor.id:
            raise TaskAccessDeniedError()
        await self._results.delete(task_id)
        await self._events.delete(task_id)
        await self._tasks.delete(task_id)

    async def _require_task(self, actor: User, task_id: UUID) -> ReviewTask:
        task = await self._tasks.get(task_id)
        if task is None:
            raise TaskNotFoundError()
        if task.project_id is None:
            if task.requested_by != actor.id:
                raise TaskAccessDeniedError()
            return task
        if await self._projects.actor_role(actor.id, task.project_id) is None:
            raise TaskAccessDeniedError()
        return task


def _source_kind(request: SubmitReview) -> str:
    if request.pull_request is not None:
        return "pull_request"
    if request.upload_ids:
        return "files"
    return "snippet"


def _input_label(request: SubmitReview) -> str:
    if request.snippet is not None:
        return request.snippet[:120]
    return ",".join(request.upload_ids)
