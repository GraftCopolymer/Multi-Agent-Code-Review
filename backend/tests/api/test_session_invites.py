"""会话自省、登出与邀请管理：me/logout/邀请列表/撤销。"""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.api.app import create_app
from code_review.core.env import Settings
from code_review.persistence.tasks import Base


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


class FakeVerifier:
    async def verify(self, ref: Any, credentials: Any) -> Any:
        from code_review.projects.credentials import RepositoryLink

        return RepositoryLink(owner=ref.owner, repo=ref.repo, default_branch="main")


@pytest.fixture
def settings() -> Settings:
    return Settings(
        llm_api_key=SecretStr("test-secret-key"),
        llm_base_url="https://models.test/v1",
        llm_model_name="test-model",
        low_severity_green_limit=3,
    )


@pytest.fixture
async def sessionmaker() -> AsyncIterator[Any]:
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    await engine.dispose()


async def _register(client: httpx.AsyncClient, email: str) -> dict[str, str]:
    issued = await client.post("/api/auth/codes", json={"email": email, "purpose": "register"})
    assert issued.status_code == 200
    app = client._transport.app  # type: ignore[attr-defined]
    code = str(app.state.mail.sent[-1][1])
    registered = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "username": email.split("@")[0],
            "password": "password-8",
            "code": code,
        },
    )
    assert registered.status_code == 200
    return {"Authorization": f"Bearer {registered.json()['token']}"}


async def _project(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    created = await client.post("/api/projects", json={"name": "演示项目"}, headers=headers)
    assert created.status_code == 200
    return str(created.json()["id"])


async def test_me_returns_current_session_user(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(settings, sessionmaker=sessionmaker, mail=FakeMail())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = await _register(client, "dev@example.com")

        response = await client.get("/api/auth/me", headers=headers)

        assert response.status_code == 200, response.text
        me = response.json()
        assert me["email"] == "dev@example.com"
        assert me["username"] == "dev"
        assert me["id"]

        unauthorized = await client.get("/api/auth/me")
        assert unauthorized.status_code == 401


async def test_logout_revokes_only_current_session(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(settings, sessionmaker=sessionmaker, mail=FakeMail())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        first = await _register(client, "dev@example.com")
        logged_in = await client.post(
            "/api/auth/login", json={"email": "dev@example.com", "password": "password-8"}
        )
        assert logged_in.status_code == 200
        second = {"Authorization": f"Bearer {logged_in.json()['token']}"}

        logged_out = await client.post("/api/auth/logout", headers=first)
        assert logged_out.status_code == 200

        revoked = await client.get("/api/auth/me", headers=first)
        assert revoked.status_code == 401

        alive = await client.get("/api/auth/me", headers=second)
        assert alive.status_code == 200


async def test_invite_list_shows_pending_and_redeemed(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings, sessionmaker=sessionmaker, mail=FakeMail(), repository_verifier=FakeVerifier()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        member = await _register(client, "member@example.com")
        project_id = await _project(client, owner)

        invited = await client.post(
            f"/api/projects/{project_id}/invites", json={"role": "member"}, headers=owner
        )
        invite_token = invited.json()["token"]
        assert invite_token

        listed = await client.get(f"/api/projects/{project_id}/invites", headers=owner)

        assert listed.status_code == 200, listed.text
        invites = listed.json()
        assert len(invites) == 1
        pending = invites[0]
        assert pending["role"] == "member"
        assert pending["status"] == "pending"
        assert pending["expires_at"]
        assert pending["token_prefix"] and len(pending["token_prefix"]) < len(invite_token)

        redeemed = await client.post(
            "/api/invites/redeem", json={"token": invite_token}, headers=member
        )
        assert redeemed.status_code == 200

        after = (await client.get(f"/api/projects/{project_id}/invites", headers=owner)).json()
        assert after[0]["status"] == "redeemed"
        assert after[0]["redeemed_by"]["username"] == "member"


async def test_pending_invite_can_be_revoked(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings, sessionmaker=sessionmaker, mail=FakeMail(), repository_verifier=FakeVerifier()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        outsider = await _register(client, "outsider@example.com")
        project_id = await _project(client, owner)
        invited = await client.post(
            f"/api/projects/{project_id}/invites", json={"role": "admin"}, headers=owner
        )
        invite_id = invited.json().get("invite_id") or invited.json().get("token")

        listed = (await client.get(f"/api/projects/{project_id}/invites", headers=owner)).json()
        invite_id = listed[0]["id"]

        denied = await client.delete(
            f"/api/projects/{project_id}/invites/{invite_id}", headers=outsider
        )
        assert denied.status_code == 404

        revoked = await client.delete(
            f"/api/projects/{project_id}/invites/{invite_id}", headers=owner
        )
        assert revoked.status_code == 200

        consumed = await client.post(
            "/api/invites/redeem", json={"token": invited.json()["token"]}, headers=outsider
        )
        assert consumed.status_code == 400

        assert (
            await client.get(f"/api/projects/{project_id}/invites", headers=owner)
        ).json() == []


async def test_redeemed_invite_cannot_be_revoked_again(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings, sessionmaker=sessionmaker, mail=FakeMail(), repository_verifier=FakeVerifier()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        member = await _register(client, "member@example.com")
        project_id = await _project(client, owner)
        invited = await client.post(
            f"/api/projects/{project_id}/invites", json={"role": "member"}, headers=owner
        )
        token = invited.json()["token"]
        joined = await client.post(
            "/api/invites/redeem", json={"token": token}, headers=member
        )
        assert joined.status_code == 200

        listed = (await client.get(f"/api/projects/{project_id}/invites", headers=owner)).json()
        invite_id = listed[0]["id"]

        revoked = await client.delete(
            f"/api/projects/{project_id}/invites/{invite_id}", headers=owner
        )
        assert revoked.status_code == 400
