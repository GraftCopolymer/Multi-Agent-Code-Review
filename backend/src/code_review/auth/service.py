"""账户、验证码与会话：验码、限频与口令哈希在服务层实现，API 只做协议转换。"""

import hashlib
import secrets
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, cast
from uuid import UUID

from pwdlib import PasswordHash
from pydantic import BaseModel, ConfigDict
from sqlalchemy import CursorResult, String, Uuid, delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from code_review.auth.mail import MailSender
from code_review.persistence.db import UtcDateTime, utcnow
from code_review.persistence.tasks import Base

_HASHER = PasswordHash.recommended()

_MIN_PASSWORD_LENGTH = 8


class CodePurpose(StrEnum):
    REGISTER = "register"
    RESET = "reset"


class User(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    email: str
    username: str
    created_at: datetime


class Session(BaseModel):
    model_config = ConfigDict(frozen=True)

    token: str
    user_id: UUID
    expires_at: datetime


class UserRecord(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class EmailCodeRecord(Base):
    __tablename__ = "email_codes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class UserSessionRecord(Base):
    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class AuthError(Exception):
    pass


class InvalidCodeError(AuthError):
    def __init__(self) -> None:
        super().__init__("验证码无效或已过期")


class CodeRequestTooFrequentError(AuthError):
    def __init__(self) -> None:
        super().__init__("验证码发送过于频繁，请稍后再试")


class InvalidCredentialsError(AuthError):
    pass


class EmailAlreadyRegisteredError(AuthError):
    def __init__(self) -> None:
        super().__init__("该邮箱已注册")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


class AuthService:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        mail: MailSender,
        clock: Callable[[], datetime] = utcnow,
        code_ttl_seconds: int = 600,
        code_resend_seconds: int = 60,
        code_max_attempts: int = 5,
        session_ttl_seconds: int = 14 * 24 * 3600,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._mail = mail
        self._clock = clock
        self._code_ttl = code_ttl_seconds
        self._code_resend = code_resend_seconds
        self._code_max_attempts = code_max_attempts
        self._session_ttl = session_ttl_seconds

    async def request_code(self, email: str, purpose: CodePurpose) -> None:
        """为邮箱签发验证码；重置用途对未知邮箱不出信但同样限频，响应不泄露账号存在性。"""
        now = self._clock()
        code = _new_code()
        async with self._sessionmaker() as session:
            recent = (
                await session.execute(
                    select(EmailCodeRecord)
                    .where(
                        EmailCodeRecord.email == email,
                        EmailCodeRecord.purpose == purpose.value,
                        EmailCodeRecord.consumed_at.is_(None),
                        EmailCodeRecord.created_at > now - _seconds(self._code_resend),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if recent is not None:
                raise CodeRequestTooFrequentError()
            exists = (
                await session.execute(
                    select(UserRecord.id).where(UserRecord.email == email).limit(1)
                )
            ).scalar_one_or_none()
            session.add(
                EmailCodeRecord(
                    id=uuid.uuid4(),
                    email=email,
                    purpose=purpose.value,
                    code_hash=_digest(code),
                    attempts=0,
                    created_at=now,
                    expires_at=now + _seconds(self._code_ttl),
                    consumed_at=None,
                )
            )
            await session.commit()
        deliverable = purpose is CodePurpose.REGISTER or exists is not None
        if deliverable:
            await self._mail.send_code(email, code, purpose.value)

    async def register(
        self, email: str, username: str, password: str, code: str
    ) -> Session:
        if len(password) < _MIN_PASSWORD_LENGTH:
            raise AuthError(f"密码至少 {_MIN_PASSWORD_LENGTH} 位")
        if not username.strip():
            raise AuthError("用户名不能为空")
        now = self._clock()
        async with self._sessionmaker() as session:
            # 验证码消费先行：无论邮箱是否已注册，每次注册尝试都消耗验证码
            await self._consume(session, email, CodePurpose.REGISTER, code, now)
            exists = (
                await session.execute(
                    select(UserRecord.id).where(UserRecord.email == email).limit(1)
                )
            ).scalar_one_or_none()
            if exists is not None:
                raise EmailAlreadyRegisteredError()
            user = UserRecord(
                id=uuid.uuid4(),
                email=email,
                username=username.strip(),
                password_hash=_HASHER.hash(password),
                created_at=now,
            )
            session.add(user)
            session_out = self._new_session(session, user.id, now)
            await session.commit()
        return session_out

    async def login(self, email: str, password: str) -> Session:
        now = self._clock()
        async with self._sessionmaker() as session:
            record = (
                await session.execute(
                    select(UserRecord).where(UserRecord.email == email).limit(1)
                )
            ).scalar_one_or_none()
            if record is None or not _HASHER.verify(password, record.password_hash):
                raise InvalidCredentialsError("邮箱或密码不正确")
            session_out = self._new_session(session, record.id, now)
            await session.commit()
        return session_out

    async def reset_password(self, email: str, code: str, new_password: str) -> None:
        if len(new_password) < _MIN_PASSWORD_LENGTH:
            raise AuthError(f"密码至少 {_MIN_PASSWORD_LENGTH} 位")
        now = self._clock()
        async with self._sessionmaker() as session:
            record = (
                await session.execute(
                    select(UserRecord).where(UserRecord.email == email).limit(1)
                )
            ).scalar_one_or_none()
            if record is None:
                raise InvalidCodeError()
            await self._consume(session, email, CodePurpose.RESET, code, now)
            record.password_hash = _HASHER.hash(new_password)
            await session.execute(
                delete(UserSessionRecord).where(UserSessionRecord.user_id == record.id)
            )
            await session.commit()

    async def logout(self, session_token: str) -> bool:
        """吊销当前会话；返回是否确实删除了一条有效会话。"""
        async with self._sessionmaker() as session:
            result = cast(
                "CursorResult[Any]",
                await session.execute(
                    delete(UserSessionRecord).where(
                        UserSessionRecord.token_hash == _digest(session_token)
                    )
                ),
            )
            await session.commit()
            return cast("int", result.rowcount) == 1

    async def require_user(self, session_token: str) -> User:
        now = self._clock()
        async with self._sessionmaker() as session:
            record = (
                await session.execute(
                    select(UserSessionRecord).where(
                        UserSessionRecord.token_hash == _digest(session_token),
                        UserSessionRecord.expires_at > now,
                    )
                )
            ).scalar_one_or_none()
            if record is None:
                raise InvalidCredentialsError("未登录或会话已过期")
            user = await session.get(UserRecord, record.user_id)
            if user is None:
                raise InvalidCredentialsError("未登录或会话已过期")
            return User(
                id=user.id, email=user.email, username=user.username, created_at=user.created_at
            )

    async def _consume(
        self,
        session: AsyncSession,
        email: str,
        purpose: CodePurpose,
        code: str,
        now: datetime,
    ) -> None:
        record = (
            await session.execute(
                select(EmailCodeRecord)
                .where(
                    EmailCodeRecord.email == email,
                    EmailCodeRecord.purpose == purpose.value,
                    EmailCodeRecord.consumed_at.is_(None),
                    EmailCodeRecord.expires_at > now,
                )
                .order_by(EmailCodeRecord.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if record is None or record.attempts >= self._code_max_attempts:
            raise InvalidCodeError()
        if record.code_hash != _digest(code):
            record.attempts += 1
            await session.commit()
            raise InvalidCodeError()
        record.consumed_at = now

    def _new_session(
        self, session: AsyncSession, user_id: UUID, now: datetime
    ) -> Session:
        token = secrets.token_urlsafe(32)
        expires_at = now + _seconds(self._session_ttl)
        session.add(
            UserSessionRecord(
                id=uuid.uuid4(),
                user_id=user_id,
                token_hash=_digest(token),
                created_at=now,
                expires_at=expires_at,
            )
        )
        return Session(token=token, user_id=user_id, expires_at=expires_at)


def _seconds(value: int) -> "timedelta":
    return timedelta(seconds=value)
