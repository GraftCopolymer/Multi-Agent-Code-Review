import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from structlog.testing import capture_logs

from code_review.api.app import create_app
from code_review.auth.service import AuthService, CodePurpose, User
from code_review.core.env import Settings
from code_review.persistence.tasks import Base
from code_review.projects.credentials import (
    RepoCredential,
    RepositoryLink,
    RepositoryNotFoundError,
    RepositoryRef,
)

SECRET_TOKEN = "ms-secret-token"


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


class FakeVerifier:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.fail_with: Exception | None = None

    async def verify(self, ref: RepositoryRef, credentials: RepoCredential) -> RepositoryLink:
        self.calls.append((ref.owner, ref.repo, credentials.token))
        if self.fail_with is not None:
            raise self.fail_with
        return RepositoryLink(owner=ref.owner, repo=ref.repo, default_branch="main")


@pytest.fixture
async def sessionmaker() -> AsyncIterator[Any]:
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    await engine.dispose()


@pytest.fixture
def verifier() -> FakeVerifier:
    return FakeVerifier()


@pytest.fixture
def fernet_key() -> str:
    from cryptography.fernet import Fernet

    return Fernet.generate_key().decode()


@pytest.fixture
def settings(fernet_key: str) -> Settings:
    return Settings(
        llm_api_key=SecretStr("test-secret-key"),
        llm_base_url="https://models.test/v1",
        llm_model_name="test-model",
        low_severity_green_limit=3,
        repo_credential_key=SecretStr(fernet_key),
    )


@pytest.fixture
async def app(
    sessionmaker: Any, settings: Settings, verifier: FakeVerifier
) -> AsyncIterator[httpx.AsyncClient]:
    mail = FakeMail()
    fastapi_app = create_app(
        settings, sessionmaker=sessionmaker, mail=mail, repository_verifier=verifier
    )
    transport = httpx.ASGITransport(app=fastapi_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
def auth_mail() -> FakeMail:
    return FakeMail()


@pytest.fixture
def auth(sessionmaker: Any, auth_mail: FakeMail) -> AuthService:
    return AuthService(sessionmaker, mail=auth_mail)


async def make_user(auth: AuthService, auth_mail: FakeMail, email: str) -> User:
    await auth.request_code(email, CodePurpose.REGISTER)
    code = auth_mail_code(auth_mail, email)
    session = await auth.register(email, email.split("@")[0], "password-8", code)
    return await auth.require_user(session.token)


def auth_mail_code(mail: FakeMail, email: str) -> str:
    matches = [entry for entry in mail.sent if entry[0] == email]
    assert matches
    return matches[-1][1]


def bearer(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer token-{user.id}"}


async def login_token(client: httpx.AsyncClient, user: User) -> str:
    response = await client.post(
        "/api/auth/login", json={"email": user.email, "password": "password-8"}
    )
    assert response.status_code == 200
    return str(response.json()["token"])


async def headers_for(client: httpx.AsyncClient, user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {await login_token(client, user)}"}


async def create_project(client: httpx.AsyncClient, user: User, name: str = "演示项目") -> str:
    response = await client.post(
        "/api/projects", json={"name": name}, headers=await headers_for(client, user)
    )
    assert response.status_code == 200, response.text
    return str(response.json()["id"])


async def invite_and_join(
    client: httpx.AsyncClient, owner: User, project_id: str, invitee: User, role: str
) -> None:
    invited = await client.post(
        f"/api/projects/{project_id}/invites",
        json={"role": role},
        headers=await headers_for(client, owner),
    )
    assert invited.status_code == 200, invited.text
    redeemed = await client.post(
        "/api/invites/redeem",
        json={"token": invited.json()["token"]},
        headers=await headers_for(client, invitee),
    )
    assert redeemed.status_code == 200, redeemed.text


async def test_member_can_read_but_not_write_project_config(
    app: httpx.AsyncClient, auth: AuthService, auth_mail: FakeMail
) -> None:
    owner = await make_user(auth, auth_mail, "owner@example.com")
    member = await make_user(auth, auth_mail, "member@example.com")
    project_id = await create_project(app, owner)
    await invite_and_join(app, owner, project_id, member, "member")

    member_headers = await headers_for(app, member)
    detail = await app.get(f"/api/projects/{project_id}", headers=member_headers)
    assert detail.status_code == 200

    denied = await app.patch(
        f"/api/projects/{project_id}/config",
        json={"use_repository_context": False},
        headers=member_headers,
    )
    assert denied.status_code == 403


async def test_admin_cannot_change_owners_or_admins(
    app: httpx.AsyncClient, auth: AuthService, auth_mail: FakeMail
) -> None:
    owner = await make_user(auth, auth_mail, "owner@example.com")
    admin = await make_user(auth, auth_mail, "admin@example.com")
    admin2 = await make_user(auth, auth_mail, "admin2@example.com")
    member = await make_user(auth, auth_mail, "member@example.com")
    project_id = await create_project(app, owner)
    await invite_and_join(app, owner, project_id, admin, "admin")
    await invite_and_join(app, owner, project_id, admin2, "admin")
    await invite_and_join(app, owner, project_id, member, "member")

    admin_headers = await headers_for(app, admin)
    removed = await app.delete(
        f"/api/projects/{project_id}/members/{member.id}", headers=admin_headers
    )
    assert removed.status_code == 200

    denied_admin = await app.delete(
        f"/api/projects/{project_id}/members/{admin2.id}", headers=admin_headers
    )
    assert denied_admin.status_code == 403

    denied_owner = await app.patch(
        f"/api/projects/{project_id}/members/{owner.id}",
        json={"role": "member"},
        headers=admin_headers,
    )
    assert denied_owner.status_code == 403

    demoted_admin = await app.patch(
        f"/api/projects/{project_id}/members/{admin2.id}",
        json={"role": "member"},
        headers=admin_headers,
    )
    assert demoted_admin.status_code == 403


async def test_invite_can_only_be_redeemed_once(
    app: httpx.AsyncClient, auth: AuthService, auth_mail: FakeMail
) -> None:
    owner = await make_user(auth, auth_mail, "owner@example.com")
    first = await make_user(auth, auth_mail, "first@example.com")
    second = await make_user(auth, auth_mail, "second@example.com")
    project_id = await create_project(app, owner)

    invited = await app.post(
        f"/api/projects/{project_id}/invites",
        json={"role": "member"},
        headers=await headers_for(app, owner),
    )
    token = invited.json()["token"]

    async def redeem(user: User) -> httpx.Response:
        return await app.post(
            "/api/invites/redeem", json={"token": token}, headers=await headers_for(app, user)
        )

    outcomes = await asyncio.gather(redeem(first), redeem(second))
    statuses = sorted(response.status_code for response in outcomes)
    assert statuses[0] == 200
    assert statuses[1] == 400

    members = await app.get(
        f"/api/projects/{project_id}/members", headers=await headers_for(app, owner)
    )
    assert members.status_code == 200
    assert len(members.json()) == 2


async def test_repository_validation_precedes_save_and_redacts_token(
    app: httpx.AsyncClient,
    auth: AuthService,
    auth_mail: FakeMail,
    sessionmaker: Any,
    verifier: FakeVerifier,
) -> None:
    owner = await make_user(auth, auth_mail, "owner@example.com")
    project_id = await create_project(app, owner)
    headers = await headers_for(app, owner)
    payload = {
        "repository": {"owner": "octocat", "repo": "demo"},
        "credentials": {"token": SECRET_TOKEN},
    }

    verifier.fail_with = RepositoryNotFoundError()
    with capture_logs() as logs:
        failed = await app.put(
            f"/api/projects/{project_id}/repository", json=payload, headers=headers
        )
    assert failed.status_code == 400
    detail = await app.get(f"/api/projects/{project_id}", headers=headers)
    assert detail.json()["repository"] is None

    verifier.fail_with = None
    saved = await app.put(
        f"/api/projects/{project_id}/repository", json=payload, headers=headers
    )
    assert saved.status_code == 200
    assert saved.json()["default_branch"] == "main"
    assert verifier.calls[-1] == ("octocat", "demo", SECRET_TOKEN)

    detail = await app.get(f"/api/projects/{project_id}", headers=headers)
    assert detail.json()["repository"]["owner"] == "octocat"
    assert SECRET_TOKEN not in detail.text
    assert SECRET_TOKEN not in "".join(str(event) for event in logs)

    from code_review.projects.service import RepoCredentialRecord

    async with sessionmaker() as db:
        record = (
            await db.execute(
                select(RepoCredentialRecord).where(
                    RepoCredentialRecord.project_id == uuid.UUID(project_id)
                )
            )
        ).scalar_one()
    assert SECRET_TOKEN not in record.encrypted


async def test_only_owner_can_invite_and_delete(
    app: httpx.AsyncClient, auth: AuthService, auth_mail: FakeMail
) -> None:
    owner = await make_user(auth, auth_mail, "owner@example.com")
    admin = await make_user(auth, auth_mail, "admin@example.com")
    project_id = await create_project(app, owner)
    await invite_and_join(app, owner, project_id, admin, "admin")
    admin_headers = await headers_for(app, admin)

    denied_invite = await app.post(
        f"/api/projects/{project_id}/invites", json={"role": "member"}, headers=admin_headers
    )
    assert denied_invite.status_code == 403

    denied_delete = await app.delete(f"/api/projects/{project_id}", headers=admin_headers)
    assert denied_delete.status_code == 403

    deleted = await app.delete(f"/api/projects/{project_id}", headers=await headers_for(app, owner))
    assert deleted.status_code == 200
    gone = await app.get(f"/api/projects/{project_id}", headers=admin_headers)
    assert gone.status_code == 404


async def test_create_project_assigns_owner_role(
    app: httpx.AsyncClient, auth: AuthService, auth_mail: FakeMail
) -> None:
    owner = await make_user(auth, auth_mail, "owner@example.com")
    project_id = await create_project(app, owner)

    listed = await app.get("/api/projects", headers=await headers_for(app, owner))
    assert listed.status_code == 200
    assert listed.json() == [
        {
            "id": project_id,
            "name": "演示项目",
            "role": "owner",
            "created_at": listed.json()[0]["created_at"],
            "repository": None,
            "rules_version": None,
            "task_count": 0,
            "last_verdict": None,
        }
    ]

    outsider = await make_user(auth, auth_mail, "outsider@example.com")
    denied = await app.get(
        f"/api/projects/{project_id}", headers=await headers_for(app, outsider)
    )
    assert denied.status_code == 404
