"""项目、成员、邀请与仓库配置：权限检查与原子事务都在服务层完成。"""

import hashlib
import secrets
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, cast
from uuid import UUID

import httpx
import structlog
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    JSON,
    CursorResult,
    String,
    UniqueConstraint,
    Uuid,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from code_review.auth.service import User, UserRecord
from code_review.persistence.db import UtcDateTime, utcnow
from code_review.persistence.tasks import Base
from code_review.projects.access import (
    ProjectAccessError,
    ProjectRole,
    can_delete_project,
    can_invite,
    can_manage_members,
    can_read,
    can_write_config,
)
from code_review.projects.credentials import (
    RepoCredential,
    RepositoryAccessError,
    RepositoryConfigError,
    RepositoryCredentialError,
    RepositoryLink,
    RepositoryNotFoundError,
    RepositoryRef,
    RepositoryVerifier,
    encrypt_credential,
)

logger = structlog.get_logger()

_INVITE_TTL_DAYS = 7


class AgentName(StrEnum):
    SECURITY = "security"
    LOGIC_BOUNDARY = "logic_boundary"
    PERFORMANCE = "performance"
    CONFORMANCE = "conformance"


class ProjectConfig(BaseModel):
    enabled_agents: list[str] = Field(
        default_factory=lambda: [agent.value for agent in AgentName]
    )
    agent_prompts: dict[str, str] = Field(default_factory=dict)
    arbitration_prompt: str | None = None
    use_repository_context: bool = True


class Project(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    created_at: datetime


class ProjectSummary(Project):
    role: ProjectRole
    repository: RepositoryLink | None = None
    rules_version: int | None = None
    task_count: int = 0
    last_verdict: str | None = None


class ProjectDetail(ProjectSummary):
    config: ProjectConfig
    repository: RepositoryLink | None = None


class MemberInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: UUID
    username: str
    email: str
    role: ProjectRole


class Membership(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_id: UUID
    role: ProjectRole


class UserPublic(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    email: str
    username: str


class InviteInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    role: ProjectRole
    created_at: datetime
    expires_at: datetime
    status: Literal["pending", "redeemed"]
    consumed_at: datetime | None = None
    redeemed_by: UserPublic | None = None


class ProjectRecord(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    repository_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class ProjectMemberRecord(Base):
    __tablename__ = "project_members"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), index=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(), index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)

    __table_args__ = (UniqueConstraint("project_id", "user_id"),)


class InviteRecord(Base):
    __tablename__ = "project_invites"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    consumed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(), nullable=True)


class RepoCredentialRecord(Base):
    __tablename__ = "repo_credentials"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    encrypted: Mapped[str] = mapped_column(String(1024), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class ProjectNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("项目不存在")


class InviteInvalidError(Exception):
    def __init__(self) -> None:
        super().__init__("邀请链接无效或已过期")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class ProjectService:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        clock: Callable[[], datetime] = utcnow,
        fernet_key: str = "",
        verifier: RepositoryVerifier | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._clock = clock
        self._fernet_key = fernet_key
        self._verifier = verifier
        self._delete_cleanups: list[Callable[[UUID], Any]] = []

    def register_delete_cleanup(self, cleanup: Callable[[UUID], Any]) -> None:
        """项目删除时同步清理附属数据（计划、投递等）；清理失败不阻断删除。"""
        self._delete_cleanups.append(cleanup)

    async def create(self, owner: User, name: str) -> Project:
        if not name.strip():
            raise ValueError("项目名称不能为空")
        now = self._clock()
        project = Project(
            id=uuid.uuid4(), name=name.strip(), created_at=now
        )
        async with self._sessionmaker() as session:
            session.add(_project_record(project, config=ProjectConfig()))
            session.add(
                ProjectMemberRecord(
                    id=uuid.uuid4(),
                    project_id=project.id,
                    user_id=owner.id,
                    role=ProjectRole.OWNER.value,
                    created_at=now,
                )
            )
            await session.commit()
        logger.info("project_created", project_id=str(project.id), owner=str(owner.id))
        return project

    async def actor_role(self, user_id: UUID, project_id: UUID) -> ProjectRole | None:
        async with self._sessionmaker() as session:
            record = (
                await session.execute(
                    select(ProjectMemberRecord.role).where(
                        ProjectMemberRecord.project_id == project_id,
                        ProjectMemberRecord.user_id == user_id,
                    )
                )
            ).scalar_one_or_none()
        return ProjectRole(record) if record is not None else None

    async def list_for_user(self, user_id: UUID) -> list[ProjectSummary]:
        from code_review.knowledge.store import _ProjectRulesPointer
        from code_review.persistence.results import ReviewResultRecord
        from code_review.persistence.tasks import ReviewTaskRecord

        counts: dict[UUID, int] = {}
        last_verdicts: dict[UUID, str] = {}
        async with self._sessionmaker() as session:
            rows = (
                await session.execute(
                    select(ProjectRecord, ProjectMemberRecord.role)
                    .join(ProjectMemberRecord, ProjectMemberRecord.project_id == ProjectRecord.id)
                    .where(ProjectMemberRecord.user_id == user_id)
                    .order_by(ProjectRecord.created_at.desc())
                )
            ).all()
            ids = [project.id for project, _ in rows]
            pointers = {
                row[0]: row[1]
                for row in (
                    await session.execute(
                        select(_ProjectRulesPointer.project_id, _ProjectRulesPointer.active_version)
                        .where(_ProjectRulesPointer.project_id.in_(ids))
                    )
                ).all()
            } if ids else {}
            if ids:
                for pid, count in (
                    await session.execute(
                        select(ReviewTaskRecord.project_id, func.count())
                        .where(ReviewTaskRecord.project_id.in_(ids))
                        .group_by(ReviewTaskRecord.project_id)
                    )
                ).all():
                    if pid is not None:
                        counts[pid] = int(count)
                verdict_rows = (
                    await session.execute(
                        select(
                            ReviewTaskRecord.project_id,
                            ReviewResultRecord.payload["conclusion"]["verdict"].as_string(),
                        )
                        .join(
                            ReviewResultRecord,
                            ReviewResultRecord.task_id == ReviewTaskRecord.id,
                        )
                        .where(
                            ReviewTaskRecord.project_id.in_(ids),
                            ReviewTaskRecord.state.in_(("completed", "partial")),
                        )
                        .order_by(ReviewTaskRecord.ended_at.desc())
                    )
                ).all()
                seen: set[UUID] = set()
                for pid, verdict in verdict_rows:
                    if pid is not None and pid not in seen:
                        seen.add(pid)
                        last_verdicts[pid] = verdict
        return [
            ProjectSummary(
                id=project.id,
                name=project.name,
                created_at=project.created_at,
                role=ProjectRole(role),
                repository=RepositoryLink.model_validate(project.repository_json)
                if project.repository_json is not None
                else None,
                rules_version=pointers.get(project.id),
                task_count=counts.get(project.id, 0),
                last_verdict=last_verdicts.get(project.id),
            )
            for project, role in rows
        ]

    async def get(self, actor_id: UUID, project_id: UUID) -> ProjectDetail:
        async with self._sessionmaker() as session:
            role = await self._require_role(session, actor_id, project_id, can_read)
            record = cast("ProjectRecord | None", await session.get(ProjectRecord, project_id))
            if record is None:
                raise ProjectNotFoundError()
            return ProjectDetail(
                id=record.id,
                name=record.name,
                created_at=record.created_at,
                role=role,
                config=ProjectConfig.model_validate(record.config_json),
                repository=RepositoryLink.model_validate(record.repository_json)
                if record.repository_json is not None
                else None,
            )

    async def read_config(self, project_id: UUID) -> ProjectConfig:
        """系统触发（定时/Webhook）读取项目配置；不经角色检查，仅供服务内部使用。"""
        async with self._sessionmaker() as session:
            record = cast("ProjectRecord | None", await session.get(ProjectRecord, project_id))
            if record is None:
                raise ProjectNotFoundError()
            return ProjectConfig.model_validate(record.config_json)

    async def read_repository(self, project_id: UUID) -> RepositoryLink | None:
        async with self._sessionmaker() as session:
            record = cast("ProjectRecord | None", await session.get(ProjectRecord, project_id))
            if record is None:
                raise ProjectNotFoundError()
            return (
                RepositoryLink.model_validate(record.repository_json)
                if record.repository_json is not None
                else None
            )

    async def update_config(
        self, actor_id: UUID, project_id: UUID, config: ProjectConfig
    ) -> ProjectConfig:
        async with self._sessionmaker() as session:
            await self._require_role(session, actor_id, project_id, can_write_config)
            record = cast("ProjectRecord | None", await session.get(ProjectRecord, project_id))
            if record is None:
                raise ProjectNotFoundError()
            record.config_json = config.model_dump()
            await session.commit()
        logger.info("project_config_updated", project_id=str(project_id), actor=str(actor_id))
        return config

    async def verify_repository(
        self, actor_id: UUID, project_id: UUID, ref: RepositoryRef, credentials: RepoCredential
    ) -> RepositoryLink:
        async with self._sessionmaker() as session:
            await self._require_role(session, actor_id, project_id, can_write_config)
        return await self._verify(ref, credentials)

    async def save_repository(
        self, actor_id: UUID, project_id: UUID, ref: RepositoryRef, credentials: RepoCredential
    ) -> RepositoryLink:
        async with self._sessionmaker() as session:
            await self._require_role(session, actor_id, project_id, can_write_config)
            record = cast("ProjectRecord | None", await session.get(ProjectRecord, project_id))
            if record is None:
                raise ProjectNotFoundError()
            link = await self._verify(ref, credentials)
            record.repository_json = link.model_dump()
            encrypted = encrypt_credential(credentials, self._fernet_key)
            existing = await session.get(RepoCredentialRecord, project_id)
            if existing is None:
                session.add(
                    RepoCredentialRecord(
                        project_id=project_id, encrypted=encrypted, updated_at=self._clock()
                    )
                )
            else:
                existing.encrypted = encrypted
                existing.updated_at = self._clock()
            await session.commit()
        logger.info("project_repository_saved", project_id=str(project_id), actor=str(actor_id))
        return link

    async def create_invite(
        self, actor_id: UUID, project_id: UUID, role: ProjectRole, ttl_days: int = _INVITE_TTL_DAYS
    ) -> tuple[UUID, str]:
        """创建一次性邀请；返回 (invite_id, token)，token 摘要落库。"""
        if role is ProjectRole.OWNER:
            raise ProjectAccessError("邀请角色不能是 owner")
        now = self._clock()
        token = secrets.token_urlsafe(24)
        invite_id = uuid.uuid4()
        async with self._sessionmaker() as session:
            await self._require_role(session, actor_id, project_id, can_invite)
            session.add(
                InviteRecord(
                    id=invite_id,
                    project_id=project_id,
                    token_hash=_digest(token),
                    role=role.value,
                    created_by=actor_id,
                    created_at=now,
                    expires_at=now + timedelta(days=ttl_days),
                    consumed_at=None,
                    consumed_by=None,
                )
            )
            await session.commit()
        return invite_id, token

    async def list_invites(self, actor_id: UUID, project_id: UUID) -> list[InviteInfo]:
        """邀请列表：pending 与已兑换（含兑换人）都返回，按创建时间倒序。"""
        async with self._sessionmaker() as session:
            await self._require_role(session, actor_id, project_id, can_read)
            rows = (
                await session.execute(
                    select(InviteRecord, UserRecord)
                    .join(UserRecord, UserRecord.id == InviteRecord.consumed_by, isouter=True)
                    .where(InviteRecord.project_id == project_id)
                    .order_by(InviteRecord.created_at.desc())
                )
            ).all()
        return [
            InviteInfo(
                id=invite.id,
                role=ProjectRole(invite.role),
                created_at=invite.created_at,
                expires_at=invite.expires_at,
                status="redeemed" if invite.consumed_at is not None else "pending",
                consumed_at=invite.consumed_at,
                redeemed_by=UserPublic(id=user.id, email=user.email, username=user.username)
                if user is not None
                else None,
            )
            for invite, user in rows
        ]

    async def revoke_invite(self, actor_id: UUID, project_id: UUID, invite_id: UUID) -> None:
        """撤销未兑换的邀请；已兑换的返回拒绝。"""
        async with self._sessionmaker() as session:
            await self._require_role(session, actor_id, project_id, can_invite)
            invite = cast("InviteRecord | None", await session.get(InviteRecord, invite_id))
            if invite is None or invite.project_id != project_id:
                raise InviteInvalidError()
            if invite.consumed_at is not None:
                raise ProjectAccessError("该邀请已被兑换，不能撤销")
            await session.execute(delete(InviteRecord).where(InviteRecord.id == invite_id))
            await session.commit()
        logger.info("invite_revoked", project_id=str(project_id), invite=str(invite_id))

    async def redeem_invite(self, token: str, user: User) -> Membership:
        now = self._clock()
        async with self._sessionmaker() as session:
            invite = (
                await session.execute(
                    select(InviteRecord).where(InviteRecord.token_hash == _digest(token)).limit(1)
                )
            ).scalar_one_or_none()
            if invite is None:
                raise InviteInvalidError()
            claimed = cast(
                "CursorResult[Any]",
                await session.execute(
                    update(InviteRecord)
                    .where(
                        InviteRecord.id == invite.id,
                        InviteRecord.consumed_at.is_(None),
                        InviteRecord.expires_at > now,
                    )
                    .values(consumed_at=now, consumed_by=user.id)
                ),
            )
            if claimed.rowcount != 1:
                raise InviteInvalidError()
            existing = (
                await session.execute(
                    select(ProjectMemberRecord).where(
                        ProjectMemberRecord.project_id == invite.project_id,
                        ProjectMemberRecord.user_id == user.id,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                session.add(
                    ProjectMemberRecord(
                        id=uuid.uuid4(),
                        project_id=invite.project_id,
                        user_id=user.id,
                        role=invite.role,
                        created_at=now,
                    )
                )
                membership = Membership(
                    project_id=invite.project_id, role=ProjectRole(invite.role)
                )
            else:
                membership = Membership(
                    project_id=invite.project_id, role=ProjectRole(existing.role)
                )
            await session.commit()
        logger.info(
            "invite_redeemed",
            project_id=str(invite.project_id),
            user=str(user.id),
            role=membership.role.value,
        )
        return membership

    async def list_members(self, actor_id: UUID, project_id: UUID) -> list[MemberInfo]:
        async with self._sessionmaker() as session:
            await self._require_role(session, actor_id, project_id, can_read)
            rows = (
                await session.execute(
                    select(ProjectMemberRecord, UserRecord)
                    .join(UserRecord, UserRecord.id == ProjectMemberRecord.user_id)
                    .where(ProjectMemberRecord.project_id == project_id)
                    .order_by(ProjectMemberRecord.created_at)
                )
            )
            members = [
                MemberInfo(
                    user_id=member.user_id,
                    username=user.username,
                    email=user.email,
                    role=ProjectRole(member.role),
                )
                for member, user in rows
            ]
        return members

    async def remove_member(self, actor_id: UUID, project_id: UUID, target_user_id: UUID) -> None:
        async with self._sessionmaker() as session:
            actor = await self._require_role(session, actor_id, project_id, None)
            target_record = (
                await session.execute(
                    select(ProjectMemberRecord).where(
                        ProjectMemberRecord.project_id == project_id,
                        ProjectMemberRecord.user_id == target_user_id,
                    )
                )
            ).scalar_one_or_none()
            if target_record is None:
                raise ProjectNotFoundError()
            if not can_manage_members(actor, ProjectRole(target_record.role)):
                raise ProjectAccessError()
            await session.execute(
                delete(ProjectMemberRecord)
                .where(
                    ProjectMemberRecord.project_id == project_id,
                    ProjectMemberRecord.user_id == target_user_id,
                )
            )
            await session.commit()
        logger.info(
            "project_member_removed",
            project_id=str(project_id),
            actor=str(actor_id),
            target=str(target_user_id),
        )

    async def change_role(
        self, actor_id: UUID, project_id: UUID, target_user_id: UUID, role: ProjectRole
    ) -> None:
        if role is ProjectRole.OWNER:
            raise ProjectAccessError("项目只能有一个 Owner")
        async with self._sessionmaker() as session:
            actor = await self._require_role(session, actor_id, project_id, None)
            target_record = (
                await session.execute(
                    select(ProjectMemberRecord).where(
                        ProjectMemberRecord.project_id == project_id,
                        ProjectMemberRecord.user_id == target_user_id,
                    )
                )
            ).scalar_one_or_none()
            if target_record is None:
                raise ProjectNotFoundError()
            if not can_manage_members(actor, ProjectRole(target_record.role)):
                raise ProjectAccessError()
            target_record.role = role.value
            await session.commit()
        logger.info(
            "project_member_role_changed",
            project_id=str(project_id),
            actor=str(actor_id),
            target=str(target_user_id),
            role=role.value,
        )

    async def delete_project(self, actor_id: UUID, project_id: UUID) -> None:
        async with self._sessionmaker() as session:
            await self._require_role(session, actor_id, project_id, can_delete_project)
            await session.execute(delete(ProjectRecord).where(ProjectRecord.id == project_id))
            await session.execute(
                delete(ProjectMemberRecord).where(ProjectMemberRecord.project_id == project_id)
            )
            await session.execute(
                delete(InviteRecord).where(InviteRecord.project_id == project_id)
            )
            await session.execute(
                delete(RepoCredentialRecord).where(RepoCredentialRecord.project_id == project_id)
            )
            await session.commit()
        for cleanup in self._delete_cleanups:
            await cleanup(project_id)
        logger.info("project_deleted", project_id=str(project_id), actor=str(actor_id))

    async def _verify(self, ref: RepositoryRef, credentials: RepoCredential) -> RepositoryLink:
        if self._verifier is None:
            raise RepositoryConfigError()
        return await self._verifier.verify(ref, credentials)

    async def _require_role(
        self,
        session: AsyncSession,
        actor_id: UUID,
        project_id: UUID,
        rule: Callable[[ProjectRole | None], bool] | None,
    ) -> ProjectRole:
        record = (
            await session.execute(
                select(ProjectMemberRecord.role).where(
                    ProjectMemberRecord.project_id == project_id,
                    ProjectMemberRecord.user_id == actor_id,
                )
            )
        ).scalar_one_or_none()
        if record is None:
            raise ProjectNotFoundError()
        role = ProjectRole(record)
        if rule is not None and not rule(role):
            raise ProjectAccessError()
        return role


class HttpxRepositoryVerifier:
    """通过 GitHub REST 校验仓库可达性与凭证，返回默认分支。"""

    def __init__(self, client: httpx.AsyncClient, *, api_base: str = "https://api.github.com"):
        self._client = client
        self._api_base = api_base.rstrip("/")

    async def close(self) -> None:
        await self._client.aclose()

    async def verify(
        self, ref: RepositoryRef, credentials: RepoCredential
    ) -> RepositoryLink:
        headers = {"Authorization": f"Bearer {credentials.token}"} if credentials.token else {}
        response = await self._client.get(
            f"{self._api_base}/repos/{ref.owner}/{ref.repo}", headers=headers
        )
        if response.status_code == 200:
            payload = response.json()
            return RepositoryLink(
                owner=ref.owner,
                repo=ref.repo,
                default_branch=payload.get("default_branch", "main"),
            )
        if response.status_code in (401, 403):
            raise RepositoryCredentialError()
        if response.status_code == 404:
            raise RepositoryNotFoundError()
        raise RepositoryAccessError(f"仓库验证失败：HTTP {response.status_code}")


def _project_record(project: Project, *, config: ProjectConfig) -> ProjectRecord:
    return ProjectRecord(
        id=project.id,
        name=project.name,
        config_json=config.model_dump(),
        repository_json=None,
        created_at=project.created_at,
    )
