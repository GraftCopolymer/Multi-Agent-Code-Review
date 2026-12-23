"""评审任务 API：输入互斥、配置快照、跨项目拒绝与删除权限。"""

from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.api.app import create_app
from code_review.core.env import Settings
from code_review.persistence.tasks import Base
from code_review.review.engine import ReviewEngine
from code_review.review.model import ModelRequest, ModelResult


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


class EmptyModel:
    """任务提交测试不运行引擎，模型不会被调用。"""

    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        return ModelResult(text="")


@pytest.fixture
async def sessionmaker() -> AsyncIterator[Any]:
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    await engine.dispose()


@pytest.fixture
async def client(sessionmaker: Any) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(
        llm_api_key=SecretStr("test-secret-key"),
        llm_base_url="https://models.test/v1",
        llm_model_name="test-model",
        low_severity_green_limit=3,
    )
    fastapi_app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(EmptyModel()),
    )
    transport = httpx.ASGITransport(app=fastapi_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def make_user(client: httpx.AsyncClient, email: str) -> dict[str, str]:
    await client.post("/api/auth/codes", json={"email": email, "purpose": "register"})
    code = _mail_code(client, email)
    registered = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "username": email.split("@")[0],
            "password": "password-8",
            "code": code,
        },
    )
    assert registered.status_code == 200, registered.text
    return {"Authorization": f"Bearer {registered.json()['token']}"}


def _mail_code(client: httpx.AsyncClient, email: str) -> str:
    app = cast(Any, client._transport).app
    sent = app.state.mail.sent
    matches = [entry for entry in sent if entry[0] == email]
    assert matches
    return str(matches[-1][1])


async def create_project(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    response = await client.post("/api/projects", json={"name": "演示项目"}, headers=headers)
    assert response.status_code == 200
    return str(response.json()["id"])


async def test_input_sources_are_exclusive(
    client: httpx.AsyncClient, sessionmaker: Any
) -> None:
    owner_headers = await make_user(client, "owner@example.com")
    project_id = await create_project(client, owner_headers)

    ok_snippet = await client.post(
        f"/api/projects/{project_id}/reviews",
        json={"snippet": "VALUE = 1\n"},
        headers=owner_headers,
    )
    assert ok_snippet.status_code == 200

    ok_pr = await client.post(
        f"/api/projects/{project_id}/reviews",
        json={"pull_request": "https://github.com/octocat/demo/pull/1"},
        headers=owner_headers,
    )
    assert ok_pr.status_code == 200

    both = await client.post(
        f"/api/projects/{project_id}/reviews",
        json={"snippet": "VALUE = 1\n", "pull_request": "https://github.com/octocat/demo/pull/1"},
        headers=owner_headers,
    )
    assert both.status_code == 400

    none_given = await client.post(
        f"/api/projects/{project_id}/reviews", json={}, headers=owner_headers
    )
    assert none_given.status_code == 400

    quick_with_pr = await client.post(
        "/api/quick-reviews",
        json={"pull_request": "https://github.com/octocat/demo/pull/1"},
        headers=owner_headers,
    )
    assert quick_with_pr.status_code == 400

    quick_snippet = await client.post(
        "/api/quick-reviews", json={"snippet": "VALUE = 1\n"}, headers=owner_headers
    )
    assert quick_snippet.status_code == 200


async def test_task_config_is_an_immutable_snapshot(
    client: httpx.AsyncClient, sessionmaker: Any
) -> None:
    owner_headers = await make_user(client, "owner@example.com")
    project_id = await create_project(client, owner_headers)

    submitted = await client.post(
        f"/api/projects/{project_id}/reviews",
        json={
            "snippet": "VALUE = 1\n",
            "enabled_agents": ["security"],
            "focus": "只看注入",
        },
        headers=owner_headers,
    )
    assert submitted.status_code == 200
    task_id = submitted.json()["task_id"]
    snapshot = submitted.json()["config_snapshot"]
    assert snapshot["enabled_agents"] == ["security"]
    assert snapshot["focus"] == "只看注入"

    patched = await client.patch(
        f"/api/projects/{project_id}/config",
        json={"use_repository_context": False},
        headers=owner_headers,
    )
    assert patched.status_code == 200

    detail = await client.get(f"/api/reviews/{task_id}", headers=owner_headers)
    assert detail.status_code == 200
    assert detail.json()["config_snapshot"]["enabled_agents"] == ["security"]
    assert detail.json()["config_snapshot"]["focus"] == "只看注入"


async def test_cross_project_report_events_and_download_are_denied(
    client: httpx.AsyncClient, sessionmaker: Any
) -> None:
    owner_headers = await make_user(client, "owner@example.com")
    project_id = await create_project(client, owner_headers)
    submitted = await client.post(
        f"/api/projects/{project_id}/reviews",
        json={"snippet": "VALUE = 1\n"},
        headers=owner_headers,
    )
    task_id = submitted.json()["task_id"]

    outsider_headers = await make_user(client, "outsider@example.com")
    detail = await client.get(f"/api/reviews/{task_id}", headers=outsider_headers)
    assert detail.status_code == 404
    report = await client.get(f"/api/reviews/{task_id}/report.md", headers=outsider_headers)
    assert report.status_code == 404
    events = await client.get(f"/api/reviews/{task_id}/events", headers=outsider_headers)
    assert events.status_code == 404


async def test_repository_level_requires_pull_request(client: httpx.AsyncClient) -> None:
    owner_headers = await make_user(client, "owner@example.com")
    project_id = await create_project(client, owner_headers)

    rejected = await client.post(
        f"/api/projects/{project_id}/reviews",
        json={"snippet": "VALUE = 1\n", "context_level": "repository"},
        headers=owner_headers,
    )
    assert rejected.status_code == 400
    assert "repository" in rejected.json()["detail"]


async def test_member_deletes_only_own_review(
    client: httpx.AsyncClient, sessionmaker: Any
) -> None:
    owner_headers = await make_user(client, "owner@example.com")
    member_a_headers = await make_user(client, "a@example.com")
    member_b_headers = await make_user(client, "b@example.com")
    project_id = await create_project(client, owner_headers)

    for _email, headers in (
        ("a", member_a_headers),
        ("b", member_b_headers),
    ):
        joined = await client.post(
            "/api/invites/redeem",
            json={"token": (
                await client.post(
                    f"/api/projects/{project_id}/invites",
                    json={"role": "member"},
                    headers=owner_headers,
                )
            ).json()["token"]},
            headers=headers,
        )
        assert joined.status_code == 200

    await client.post(
        f"/api/projects/{project_id}/reviews",
        json={"snippet": "A = 1\n"},
        headers=member_a_headers,
    )
    other = await client.post(
        f"/api/projects/{project_id}/reviews",
        json={"snippet": "B = 1\n"},
        headers=member_b_headers,
    )
    other_id = other.json()["task_id"]

    denied = await client.delete(
        f"/api/reviews/{other_id}", headers=member_a_headers
    )
    assert denied.status_code == 403

    allowed = await client.delete(
        f"/api/reviews/{other_id}", headers=owner_headers
    )
    assert allowed.status_code == 200

    mine_again = await client.post(
        f"/api/projects/{project_id}/reviews",
        json={"snippet": "A = 2\n"},
        headers=member_a_headers,
    )
    own_id = mine_again.json()["task_id"]
    deleted = await client.delete(f"/api/reviews/{own_id}", headers=member_a_headers)
    assert deleted.status_code == 200
