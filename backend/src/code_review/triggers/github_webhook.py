"""GitHub Webhook：验签、投递簿记（只追加）、排队改写与幂等去重。

验签（HMAC-SHA256）通过后按 PR 的未结束任务分流：排队中的 webhook 任务改写
评审版本；运行中的登记热更新；否则按统一基线做完成比较，同 head 已成功评审
则返回去重，不同则创建版本钉住的 webhook 任务。投递记录与任务在同一事务写入。
"""

import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any, cast
from uuid import UUID

import structlog
from cryptography.fernet import InvalidToken
from pydantic import BaseModel, ConfigDict
from sqlalchemy import CursorResult, Index, String, Uuid, delete, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from code_review.ingestion.github import canonical_pr_url, parse_pr_url
from code_review.persistence.db import UtcDateTime, utcnow
from code_review.persistence.tasks import Base, ReviewTaskRecord, build_record
from code_review.projects.credentials import RepoCredential, decrypt_credential, encrypt_credential
from code_review.projects.service import ProjectService
from code_review.review.contracts import TERMINAL_STATES, ReviewDraft, ReviewTarget, TaskState
from code_review.review.reload import HotReloadRegistry

logger = structlog.get_logger()

_ACTION_GUARD = frozenset({"opened", "reopened", "synchronize"})


class WebhookResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    accepted: bool
    deduplicated: bool = False
    task_id: UUID | None = None


class WebhookUnauthorizedError(Exception):
    def __init__(self, reason: str = "webhook 投递未通过校验") -> None:
        super().__init__(reason)


class WebhookSecretRecord(Base):
    __tablename__ = "webhook_secrets"

    project_id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True)
    encrypted: Mapped[str] = mapped_column(String(1024), nullable=False)
    created_by: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class WebhookDeliveryRecord(Base):
    __tablename__ = "webhook_deliveries"

    id: Mapped[UUID] = mapped_column(Uuid(), primary_key=True)
    project_id: Mapped[UUID] = mapped_column(Uuid(), nullable=False)
    repo_id: Mapped[int] = mapped_column(nullable=False)
    pr_number: Mapped[int] = mapped_column(nullable=False)
    head_sha: Mapped[str] = mapped_column(String(128), nullable=False)
    delivery_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    task_id: Mapped[UUID | None] = mapped_column(Uuid(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)

    __table_args__ = (
        Index(
            "uq_webhook_deliveries_accepted",
            "project_id",
            "repo_id",
            "pr_number",
            "head_sha",
            unique=True,
            sqlite_where=text("status = 'accepted'"),
        ),
    )


def verify_signature(secret: str, raw_body: bytes, signature: str | None) -> bool:
    """X-Hub-Signature-256 校验：sha256=<hex>，与原始请求体比对，常量时间比较。"""
    if not signature:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


class WebhookService:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        tasks: Any,
        events: Any,
        projects: ProjectService,
        reviews: Any,
        reloads: HotReloadRegistry,
        fernet_key: str,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._tasks = tasks
        self._events = events
        self._projects = projects
        self._reviews = reviews
        self._reloads = reloads
        self._fernet_key = fernet_key
        self._clock = clock

    async def generate_secret(self, project_id: UUID, actor_id: UUID) -> str:
        """生成并加密落库；旧 secret 立即失效。明文仅此一次返回。"""
        if self._fernet_key == "":
            raise RuntimeError("未配置仓库凭证加密密钥（REPO_CREDENTIAL_KEY）")
        token = secrets.token_hex(32)
        encrypted = encrypt_credential(RepoCredential(token=token), self._fernet_key)
        async with self._sessionmaker() as session:
            record = await session.get(WebhookSecretRecord, project_id)
            if record is None:
                session.add(
                    WebhookSecretRecord(
                        project_id=project_id,
                        encrypted=encrypted,
                        created_by=actor_id,
                        updated_at=self._clock(),
                    )
                )
            else:
                record.encrypted = encrypted
                record.updated_at = self._clock()
            await session.commit()
        logger.info("webhook_secret_rotated", project_id=str(project_id))
        return token

    async def disable(self, project_id: UUID) -> None:
        async with self._sessionmaker() as session:
            await session.execute(
                delete(WebhookSecretRecord).where(WebhookSecretRecord.project_id == project_id)
            )
            await session.commit()
        logger.info("webhook_disabled", project_id=str(project_id))

    async def enabled(self, project_id: UUID) -> bool:
        return await self._secret_of(project_id) is not None

    async def list_deliveries(self, project_id: UUID) -> list[dict[str, Any]]:
        async with self._sessionmaker() as session:
            records = (
                (
                    await session.execute(
                        select(WebhookDeliveryRecord)
                        .where(WebhookDeliveryRecord.project_id == project_id)
                        .order_by(WebhookDeliveryRecord.created_at)
                    )
                )
                .scalars()
                .all()
            )
        return [
            {
                "id": str(record.id),
                "repo_id": record.repo_id,
                "pr_number": record.pr_number,
                "head_sha": record.head_sha,
                "delivery_id": record.delivery_id,
                "action": record.action,
                "status": record.status,
                "task_id": str(record.task_id) if record.task_id else None,
                "created_at": record.created_at.isoformat(),
            }
            for record in records
        ]

    async def handle(
        self,
        project_id: UUID,
        raw_body: bytes,
        signature: str | None,
        event: str,
        delivery_id: str,
    ) -> WebhookResult:
        secret = await self._secret_of(project_id)
        if secret is None or not verify_signature(secret, raw_body, signature):
            raise WebhookUnauthorizedError()
        try:
            payload = json.loads(raw_body)
            repo = payload.get("repository") or {}
            repo_id = int(str(repo.get("id")))
            full_name = str(repo.get("full_name") or "")
            action = str(payload.get("action") or "")
            pr = payload.get("pull_request") or {}
            pr_number = int(str(pr.get("number")))
            head = str((pr.get("head") or {}).get("sha") or "")
        except (ValueError, TypeError, AttributeError) as exc:
            logger.warning(
                "webhook_payload_unreadable", project_id=str(project_id), reason=str(exc)
            )
            return WebhookResult(accepted=False)
        link = await self._projects.read_repository(project_id)
        if link is None or full_name.lower() != f"{link.owner}/{link.repo}".lower():
            raise WebhookUnauthorizedError("webhook 仓库与项目配置不匹配")
        if event != "pull_request" or action not in _ACTION_GUARD or not head:
            return WebhookResult(accepted=False)

        pr_url = f"https://github.com/{link.owner}/{link.repo}/pull/{pr_number}"
        object_key = canonical_pr_url(pr_url)
        live = await self._tasks.find_open_webhook_task(project_id, object_key)
        if live is not None and live.state.value == "queued":
            mutated = await self._mutate_queued(
                project_id, live.id, repo_id, pr_number, head, action, delivery_id
            )
            if mutated:
                return WebhookResult(accepted=True, task_id=live.id)
            live = None
        if live is not None and live.state.value == "running":
            pending = self._reloads.peek(live.id)
            if head == live.target.version and pending in (None, head):
                # 同 head 已在评审中：幂等去重，不重复登记
                await self._record_delivery(
                    project_id,
                    repo_id,
                    pr_number,
                    head,
                    action,
                    delivery_id,
                    status="deduplicated",
                    task_id=live.id,
                )
                return WebhookResult(accepted=True, deduplicated=True, task_id=live.id)
            if self._reloads.push(live.id, head):
                try:
                    await self._record_delivery(
                        project_id,
                        repo_id,
                        pr_number,
                        head,
                        action,
                        delivery_id,
                        status="accepted",
                        task_id=live.id,
                    )
                except IntegrityError:
                    existing = await self._accepted_task(project_id, repo_id, pr_number, head)
                    await self._record_delivery(
                        project_id,
                        repo_id,
                        pr_number,
                        head,
                        action,
                        delivery_id,
                        status="deduplicated",
                        task_id=existing or live.id,
                    )
                    return WebhookResult(accepted=True, deduplicated=True, task_id=existing)
                return WebhookResult(accepted=True, task_id=live.id)
        # 同 head 已有未结束任务的投递 → 去重；终态失败/取消的旧行转 superseded
        existing = await self._accepted_task(project_id, repo_id, pr_number, head)
        if existing is not None:
            existing_task = await self._tasks.get(existing)
            if existing_task is not None and existing_task.state not in TERMINAL_STATES:
                await self._record_delivery(
                    project_id,
                    repo_id,
                    pr_number,
                    head,
                    action,
                    delivery_id,
                    status="deduplicated",
                    task_id=existing,
                )
                return WebhookResult(accepted=True, deduplicated=True, task_id=existing)
            if existing_task is not None and existing_task.state in (
                TaskState.FAILED,
                TaskState.CANCELLED,
            ):
                await self._supersede_accepted(project_id, repo_id, pr_number, head)
        # 完成比较：同 head 已成功评审（任意触发来源）→ 去重
        reviewed = await self._tasks.latest_successful_review(project_id, object_key)
        if reviewed is not None and reviewed[0] == head:
            await self._record_delivery(
                project_id,
                repo_id,
                pr_number,
                head,
                action,
                delivery_id,
                status="deduplicated",
                task_id=reviewed[1],
            )
            return WebhookResult(accepted=True, deduplicated=True, task_id=reviewed[1])
        task_id, deduplicated = await self._create_task(
            project_id, repo_id, pr_number, pr_url, object_key, head, action, delivery_id
        )
        return WebhookResult(accepted=True, deduplicated=deduplicated, task_id=task_id)

    async def _secret_of(self, project_id: UUID) -> str | None:
        if not self._fernet_key:
            return None
        async with self._sessionmaker() as session:
            record = await session.get(WebhookSecretRecord, project_id)
        if record is None:
            return None
        try:
            credential = decrypt_credential(record.encrypted, self._fernet_key)
        except (InvalidToken, ValueError):
            return None
        return credential.token or None

    async def _supersede_task_deliveries(self, project_id: UUID, task_id: UUID) -> None:
        async with self._sessionmaker() as session:
            await session.execute(
                update(WebhookDeliveryRecord)
                .where(
                    WebhookDeliveryRecord.project_id == project_id,
                    WebhookDeliveryRecord.task_id == task_id,
                    WebhookDeliveryRecord.status == "accepted",
                )
                .values(status="superseded")
            )
            await session.commit()

    async def _supersede_accepted(
        self, project_id: UUID, repo_id: int, pr_number: int, head: str
    ) -> None:
        """终态失败/取消任务的 accepted 行转 superseded：同 head 重投可再建任务。"""
        async with self._sessionmaker() as session:
            await session.execute(
                update(WebhookDeliveryRecord)
                .where(
                    WebhookDeliveryRecord.project_id == project_id,
                    WebhookDeliveryRecord.repo_id == repo_id,
                    WebhookDeliveryRecord.pr_number == pr_number,
                    WebhookDeliveryRecord.head_sha == head,
                    WebhookDeliveryRecord.status == "accepted",
                )
                .values(status="superseded")
            )
            await session.commit()

    async def _accepted_task(
        self, project_id: UUID, repo_id: int, pr_number: int, head: str
    ) -> UUID | None:
        async with self._sessionmaker() as session:
            row = (
                await session.execute(
                    select(WebhookDeliveryRecord.task_id)
                    .where(
                        WebhookDeliveryRecord.project_id == project_id,
                        WebhookDeliveryRecord.repo_id == repo_id,
                        WebhookDeliveryRecord.pr_number == pr_number,
                        WebhookDeliveryRecord.head_sha == head,
                        WebhookDeliveryRecord.status == "accepted",
                    )
                    .order_by(WebhookDeliveryRecord.created_at.desc())
                    .limit(1)
                )
            ).first()
        return row[0] if row is not None else None

    async def _mutate_queued(
        self,
        project_id: UUID,
        task_id: UUID,
        repo_id: int,
        pr_number: int,
        head: str,
        action: str,
        delivery_id: str,
    ) -> bool:
        """改写排队任务的评审版本：任务 CAS + 旧投递 superseded + 新投递 accepted 同事务。"""
        previous: str | None = None
        async with self._sessionmaker() as session, session.begin():
            previous = (
                await session.execute(
                    select(WebhookDeliveryRecord.head_sha)
                    .where(
                        WebhookDeliveryRecord.project_id == project_id,
                        WebhookDeliveryRecord.repo_id == repo_id,
                        WebhookDeliveryRecord.pr_number == pr_number,
                        WebhookDeliveryRecord.status == "accepted",
                    )
                    .order_by(WebhookDeliveryRecord.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            result = cast(
                "CursorResult[Any]",
                await session.execute(
                    update(ReviewTaskRecord)
                    .where(
                        ReviewTaskRecord.id == task_id,
                        ReviewTaskRecord.state == "queued",
                    )
                    .values(target_version=head)
                ),
            )
            if cast("int", result.rowcount) != 1:
                return False
            await session.execute(
                update(WebhookDeliveryRecord)
                .where(
                    WebhookDeliveryRecord.project_id == project_id,
                    WebhookDeliveryRecord.repo_id == repo_id,
                    WebhookDeliveryRecord.pr_number == pr_number,
                    WebhookDeliveryRecord.status == "accepted",
                )
                .values(status="superseded")
            )
            session.add(
                self._delivery_row(
                    project_id,
                    repo_id,
                    pr_number,
                    head,
                    action,
                    delivery_id,
                    status="accepted",
                    task_id=task_id,
                )
            )
        await self._events.append(
            task_id, "target_version_changed", {"from": previous, "to": head}
        )
        return True

    async def _create_task(
        self,
        project_id: UUID,
        repo_id: int,
        pr_number: int,
        pr_url: str,
        object_key: str,
        head: str,
        action: str,
        delivery_id: str,
    ) -> tuple[UUID, bool]:
        config = await self._reviews.system_config(project_id)
        draft = ReviewDraft(
            project_id=project_id,
            requested_by=None,
            trigger="webhook",
            source="pull_request",
            target=ReviewTarget(kind="pull_request", object_key=object_key, version=head),
            config_snapshot=config.model_dump(mode="json"),
            input_json={"pull_request": pr_url},
        )
        try:
            async with self._sessionmaker() as session, session.begin():
                task_row = build_record(draft)
                task_row.target_version = head
                session.add(task_row)
                session.add(
                    self._delivery_row(
                        project_id,
                        repo_id,
                        pr_number,
                        head,
                        action,
                        delivery_id,
                        status="accepted",
                        task_id=task_row.id,
                    )
                )
        except IntegrityError:
            # 并发同 head 投递：唯一索引只允许一方创建任务
            logger.info("webhook_task_race_lost", project_id=str(project_id), head=head[:12])
            existing = await self._accepted_task(project_id, repo_id, pr_number, head)
            if existing is not None:
                return existing, True
            raise
        await self._events.append(task_row.id, "created", {"source": "pull_request"})
        return task_row.id, False

    async def _record_delivery(
        self,
        project_id: UUID,
        repo_id: int,
        pr_number: int,
        head: str,
        action: str,
        delivery_id: str,
        *,
        status: str,
        task_id: UUID | None,
    ) -> None:
        async with self._sessionmaker() as session:
            session.add(
                self._delivery_row(
                    project_id,
                    repo_id,
                    pr_number,
                    head,
                    action,
                    delivery_id,
                    status=status,
                    task_id=task_id,
                )
            )
            await session.commit()

    def _delivery_row(
        self,
        project_id: UUID,
        repo_id: int,
        pr_number: int,
        head: str,
        action: str,
        delivery_id: str,
        *,
        status: str,
        task_id: UUID | None,
    ) -> WebhookDeliveryRecord:
        return WebhookDeliveryRecord(
            id=uuid.uuid4(),
            project_id=project_id,
            repo_id=repo_id,
            pr_number=pr_number,
            head_sha=head,
            delivery_id=delivery_id,
            action=action,
            status=status,
            task_id=task_id,
            created_at=self._clock(),
        )

    async def followup_task(
        self,
        project_id: UUID,
        object_key: str,
        head: str,
        *,
        source_task_id: UUID | None = None,
    ) -> UUID | None:
        """溢出 head 的补建：完成比较后仍不同才创建新任务。"""
        reviewed = await self._tasks.latest_successful_review(project_id, object_key)
        if reviewed is not None and reviewed[0] == head:
            return None
        identity = await self._delivery_identity(project_id, object_key)
        if identity is None:
            return None
        repo_id, pr_number = identity
        if source_task_id is not None:
            # 原任务的 accepted 行代表的评审已完成：转移后释放该 head 的唯一槽
            await self._supersede_task_deliveries(project_id, source_task_id)
        task_id, _ = await self._create_task(
            project_id,
            repo_id,
            pr_number,
            object_key,
            object_key,
            head,
            "synchronize",
            f"overflow-{uuid.uuid4().hex[:8]}",
        )
        return task_id

    async def _delivery_identity(
        self, project_id: UUID, object_key: str
    ) -> tuple[int, int] | None:
        ref = parse_pr_url(object_key)
        async with self._sessionmaker() as session:
            row = (
                await session.execute(
                    select(WebhookDeliveryRecord.repo_id, WebhookDeliveryRecord.pr_number)
                    .where(
                        WebhookDeliveryRecord.project_id == project_id,
                        WebhookDeliveryRecord.pr_number == ref.number,
                    )
                    .limit(1)
                )
            ).first()
        return (row[0], row[1]) if row is not None else None

    async def delete_project_data(self, project_id: UUID) -> None:
        async with self._sessionmaker() as session:
            await session.execute(
                delete(WebhookSecretRecord).where(WebhookSecretRecord.project_id == project_id)
            )
            await session.execute(
                delete(WebhookDeliveryRecord).where(WebhookDeliveryRecord.project_id == project_id)
            )
            await session.commit()
