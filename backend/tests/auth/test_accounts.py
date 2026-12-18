import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.api.app import create_app
from code_review.auth.service import (
    AuthError,
    AuthService,
    CodePurpose,
    CodeRequestTooFrequentError,
    InvalidCodeError,
    InvalidCredentialsError,
    User,
    UserRecord,
)
from code_review.core.env import Settings
from code_review.persistence.tasks import Base

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


class MutableClock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now = self.now + timedelta(seconds=seconds)


@pytest.fixture
def clock() -> MutableClock:
    return MutableClock()


@pytest.fixture
def mail() -> FakeMail:
    return FakeMail()


@pytest.fixture
async def sessionmaker() -> AsyncIterator[Any]:
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    await engine.dispose()


@pytest.fixture
def service(sessionmaker: Any, mail: FakeMail, clock: MutableClock) -> AuthService:
    return AuthService(
        sessionmaker,
        mail=mail,
        clock=clock,
        code_ttl_seconds=600,
        code_resend_seconds=60,
        code_max_attempts=3,
        session_ttl_seconds=14 * 24 * 3600,
    )


def _settings() -> Settings:
    return Settings(
        llm_api_key=SecretStr("test-secret-key"),
        llm_base_url="https://models.test/v1",
        llm_model_name="test-model",
        low_severity_green_limit=3,
        repo_credential_key=SecretStr(""),
    )


async def _request_code(service: AuthService, mail: FakeMail, email: str) -> str:
    await service.request_code(email, CodePurpose.REGISTER)
    assert mail.sent
    return mail.sent[-1][1]


async def _register_user(service: AuthService, mail: FakeMail, email: str) -> Any:
    code = await _request_code(service, mail, email)
    return await service.register(email, "测试用户", "password-8", code)


async def test_verified_registration_creates_session(
    service: AuthService, mail: FakeMail, sessionmaker: Any
) -> None:
    session = await _register_user(service, mail, "dev@example.com")

    user = await service.require_user(session.token)

    assert user.email == "dev@example.com"
    assert user.username == "测试用户"
    async with sessionmaker() as db:
        record = (
            await db.execute(select(UserRecord).where(UserRecord.email == "dev@example.com"))
        ).scalar_one()
    assert "password-8" not in record.password_hash
    assert record.password_hash.startswith("$argon2")


async def test_verification_codes_are_expiring_and_single_use(
    service: AuthService, mail: FakeMail, clock: MutableClock
) -> None:
    # 过期：签发后超过 ttl 才使用
    expired_code = await _request_code(service, mail, "a@example.com")
    clock.advance(601)
    with pytest.raises(InvalidCodeError):
        await service.register("a@example.com", "用户", "password-8", expired_code)

    # 用途不匹配：注册验证码不能用于重置
    register_code = await _request_code(service, mail, "b@example.com")
    with pytest.raises(InvalidCodeError):
        await service.reset_password("b@example.com", register_code, "password-9")

    # 单次使用：注册成功后同一验证码不能再用
    code = await _request_code(service, mail, "c@example.com")
    await service.register("c@example.com", "用户", "password-8", code)
    with pytest.raises(InvalidCodeError):
        await service.register("c@example.com", "用户二", "password-8", code)


async def test_request_code_is_rate_limited(
    service: AuthService, mail: FakeMail, clock: MutableClock
) -> None:
    await service.request_code("dev@example.com", CodePurpose.REGISTER)
    clock.advance(30)
    with pytest.raises(CodeRequestTooFrequentError):
        await service.request_code("dev@example.com", CodePurpose.REGISTER)
    clock.advance(61)
    await service.request_code("dev@example.com", CodePurpose.REGISTER)
    assert len(mail.sent) == 2


async def test_code_attempts_are_capped(
    service: AuthService, mail: FakeMail
) -> None:
    code = await _request_code(service, mail, "dev@example.com")
    for _ in range(3):
        with pytest.raises(InvalidCodeError):
            await service.register("dev@example.com", "用户", "password-8", "000000")
    with pytest.raises(InvalidCodeError):
        await service.register("dev@example.com", "用户", "password-8", code)


async def test_password_reset_invalidates_old_sessions(
    service: AuthService, mail: FakeMail
) -> None:
    user_session = await _register_user(service, mail, "dev@example.com")
    old_login = await service.login("dev@example.com", "password-8")

    reset_code = await _reset_code(service, mail, "dev@example.com")
    await service.reset_password("dev@example.com", reset_code, "password-new")

    with pytest.raises(InvalidCredentialsError):
        await service.require_user(user_session.token)
    with pytest.raises(InvalidCredentialsError):
        await service.require_user(old_login.token)
    with pytest.raises(InvalidCredentialsError):
        await service.login("dev@example.com", "password-8")
    fresh = await service.login("dev@example.com", "password-new")
    assert (await service.require_user(fresh.token)).email == "dev@example.com"


async def _reset_code(service: AuthService, mail: FakeMail, email: str) -> str:
    await service.request_code(email, CodePurpose.RESET)
    assert mail.sent
    return mail.sent[-1][1]


async def test_unknown_reset_email_stays_silent(service: AuthService, mail: FakeMail) -> None:
    await service.request_code("ghost@example.com", CodePurpose.RESET)
    assert mail.sent == []
    with pytest.raises(InvalidCodeError):
        await service.reset_password("ghost@example.com", "123456", "password-9")


async def _app(mail: FakeMail, sessionmaker: Any) -> httpx.AsyncClient:
    app = create_app(_settings(), sessionmaker=sessionmaker, mail=mail)
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def test_code_response_does_not_reveal_account_existence(
    sessionmaker: Any, mail: FakeMail, clock: MutableClock
) -> None:
    service = AuthService(
        sessionmaker, mail=mail, clock=clock, code_resend_seconds=60, code_max_attempts=3
    )
    await _register_user(service, mail, "known@example.com")
    clock.now = NOW
    mail.sent.clear()
    async with await _app(mail, sessionmaker) as client:
        known = await client.post(
            "/api/auth/codes", json={"email": "known@example.com", "purpose": "reset"}
        )
        clock.advance(120)
        unknown = await client.post(
            "/api/auth/codes", json={"email": "ghost@example.com", "purpose": "reset"}
        )
        assert known.status_code == unknown.status_code
        assert known.json() == unknown.json()

        login_known = await client.post(
            "/api/auth/login", json={"email": "known@example.com", "password": "wrong-pass"}
        )
        login_unknown = await client.post(
            "/api/auth/login", json={"email": "ghost@example.com", "password": "wrong-pass"}
        )
        assert login_known.status_code == login_unknown.status_code == 401
        assert login_known.json() == login_unknown.json()


async def test_auth_endpoints_register_login_and_reset(
    sessionmaker: Any, mail: FakeMail, clock: MutableClock
) -> None:
    service = AuthService(sessionmaker, mail=mail, clock=clock, code_resend_seconds=60)
    async with await _app(mail, sessionmaker) as client:
        issued = await client.post(
            "/api/auth/codes", json={"email": "dev@example.com", "purpose": "register"}
        )
        assert issued.status_code == 200
        code = mail.sent[-1][1]
        registered = await client.post(
            "/api/auth/register",
            json={
                "email": "dev@example.com",
                "username": "测试用户",
                "password": "password-8",
                "code": code,
            },
        )
        assert registered.status_code == 200
        token = registered.json()["token"]
        assert await service.require_user(token) is not None

        logged = await client.post(
            "/api/auth/login", json={"email": "dev@example.com", "password": "password-8"}
        )
        assert logged.status_code == 200
        assert logged.json()["token"]

        rejected = await client.post(
            "/api/auth/register",
            json={
                "email": "other@example.com",
                "username": "用户",
                "password": "password-8",
                "code": "000000",
            },
        )
        assert rejected.status_code == 400


async def test_short_password_is_rejected(
    service: AuthService, mail: FakeMail
) -> None:
    code = await _request_code(service, mail, "dev@example.com")
    with pytest.raises(AuthError, match="8"):
        await service.register("dev@example.com", "用户", "short", code)


def test_user_model_holds_identity() -> None:
    user = User(
        id=uuid.uuid4(), email="dev@example.com", username="测试用户", created_at=NOW
    )
    assert user.email.endswith("@example.com")
