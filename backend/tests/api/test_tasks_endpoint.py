"""聚合任务流端点：鉴权、筛选参数与响应结构。"""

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


class EmptyModel:
    async def complete(self, request: Any, on_line: object = None) -> Any:
        from code_review.review.model import ModelResult

        return ModelResult(text="")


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


async def test_tasks_endpoint_requires_auth(sessionmaker: Any, settings: Settings) -> None:
    app = create_app(settings, sessionmaker=sessionmaker, mail=FakeMail(), review_engine=None)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/api/tasks")).status_code == 401


async def test_tasks_endpoint_returns_paginated_items(
    tmp_path: Any, sessionmaker: Any, settings: Settings
) -> None:
    from code_review.prompting.templates import PromptLibrary
    from code_review.review.contracts import AgentRole
    from code_review.review.engine import ReviewEngine

    def library(dir: Any) -> Any:
        (dir / "review_common.md").write_text("COMMON", encoding="utf-8")
        for role in AgentRole:
            (dir / f"{role.value}.md").write_text(f"ROLE:{role.value}", encoding="utf-8")
        (dir / "arbitration.md").write_text("ARBITRATION-MARKER", encoding="utf-8")

        return PromptLibrary(dir)

    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(EmptyModel(), prompts=library(tmp_path)),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = await _register(client, "dev@example.com")
        for index in range(3):
            submitted = await client.post(
                "/api/quick-reviews", json={"snippet": f"A{index} = {index}\n"}, headers=headers
            )
            assert submitted.status_code == 200

        page = await client.get("/api/tasks", headers=headers)

        assert page.status_code == 200, page.text
        payload = page.json()
        assert payload["total"] == 3
        assert len(payload["items"]) == 3
        item = payload["items"][0]
        assert item["is_quick"] is True
        assert item["project_name"] is None
        assert item["trigger"] == "manual"
        assert item["state"] == "queued"

        limited = await client.get(
            "/api/tasks", params={"limit": 2, "offset": 1}, headers=headers
        )
        assert limited.json()["total"] == 3 and len(limited.json()["items"]) == 2

        over = await client.get("/api/tasks", params={"limit": 500}, headers=headers)
        assert over.status_code == 422
