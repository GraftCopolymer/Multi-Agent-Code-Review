"""任务列表分页与字段扩展：created_at 排序基准、limit/offset、结论与触发方式。"""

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
from code_review.core.env import Settings
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import Base, ReviewTaskRecord, TaskState, TaskStore
from code_review.review.contracts import (
    AgentRole,
    Conclusion,
    Coverage,
    FinalFinding,
    FindingLocation,
    ReviewDraft,
    ReviewResult,
    ReviewTarget,
    Severity,
)
from code_review.review.engine import ReviewEngine
from code_review.review.model import ModelRequest, ModelResult


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


def _library(tmp_path: Any) -> Any:
    from code_review.prompting.templates import PromptLibrary

    (tmp_path / "review_common.md").write_text("COMMON", encoding="utf-8")
    for role in AgentRole:
        (tmp_path / f"{role.value}.md").write_text(f"ROLE:{role.value}", encoding="utf-8")
    (tmp_path / "arbitration.md").write_text("ARBITRATION-MARKER", encoding="utf-8")
    return PromptLibrary(tmp_path)


class EmptyModel:
    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        return ModelResult(text="", input_tokens=1, output_tokens=1)


def _completed_result() -> ReviewResult:
    finding = FinalFinding(
        id="final-1",
        location=FindingLocation(path="input.txt", start_line=1, end_line=1),
        kind="demo",
        description="d",
        severity=Severity.MEDIUM,
        suggestion="s",
        confidence=0.7,
        source_ids=("security-1",),
        decision_ids=(),
    )
    return ReviewResult(
        state="completed",
        version="local",
        coverage=Coverage(
            complete=True,
            attempted=(AgentRole.SECURITY,),
            succeeded=(AgentRole.SECURITY,),
            failed=(),
        ),
        conclusion=Conclusion(verdict="yellow", rationale="存在 medium 问题"),
        final_findings=(finding,),
    )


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


async def _owner_id(sessionmaker: Any, email: str) -> uuid.UUID:
    from code_review.auth.service import UserRecord

    async with sessionmaker() as session:
        record = (
            await session.execute(select(UserRecord).where(UserRecord.email == email))
        ).scalar_one()
    return uuid.UUID(str(record.id))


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


async def _seed_tasks(
    sessionmaker: Any,
    project_id: uuid.UUID,
    owner_id: uuid.UUID,
    *,
    count: int,
    base: datetime,
) -> None:
    """count 条种子任务：index 0/3 完成（带结果），trigger 按 index 交替。"""
    store = TaskStore(sessionmaker)
    for index in range(count):
        draft = ReviewDraft(
            project_id=project_id,
            requested_by=None if index % 2 else owner_id,
            trigger="scheduled" if index % 2 else "manual",
            source="snippet",
            target=ReviewTarget(kind="snippet", object_key=f"seed-{index}", version="local"),
            config_snapshot={"model": "test-model"},
        )
        task = await store.create(draft)
        async with sessionmaker() as session:
            record = (
                await session.execute(
                    select(ReviewTaskRecord).where(ReviewTaskRecord.id == task.id)
                )
            ).scalar_one()
            record.created_at = base - timedelta(minutes=index)
            await session.commit()
        if index % 3 == 0:
            assert await store.transition(task.id, TaskState.QUEUED, TaskState.RUNNING)
            # save 内部完成 RUNNING → completed 的终态写入与结果落库（同事务）
            await ResultStore(sessionmaker).save(task.id, _completed_result())


async def _project(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    created = await client.post("/api/projects", json={"name": "演示项目"}, headers=headers)
    assert created.status_code == 200
    return str(created.json()["id"])


async def test_project_tasks_paginated_with_fields(
    tmp_path: Any, sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(EmptyModel(), prompts=_library(tmp_path)),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        project_id = await _project(client, owner)
        await _seed_tasks(
            sessionmaker,
            uuid.UUID(project_id),
            await _owner_id(sessionmaker, "owner@example.com"),
            count=5,
            base=datetime.now(UTC),
        )

        page = await client.get(
            f"/api/projects/{project_id}/reviews",
            params={"limit": 2, "offset": 0},
            headers=owner,
        )

        assert page.status_code == 200, page.text
        payload = page.json()
        assert payload["total"] == 5
        assert len(payload["items"]) == 2
        first, second = payload["items"]
        # 按创建时间倒序：seed-0 最新
        assert first["target_object_key"] == "seed-0"
        assert second["target_object_key"] == "seed-1"
        assert first["created_at"] > second["created_at"]

        second_page = await client.get(
            f"/api/projects/{project_id}/reviews",
            params={"limit": 2, "offset": 2},
            headers=owner,
        )
        items = second_page.json()["items"]
        assert [item["target_object_key"] for item in items] == ["seed-2", "seed-3"]

        fields = payload["items"][0]
        assert fields["trigger"] == "manual"
        assert fields["requested_by"] is not None
        assert fields["has_result"] is True
        assert fields["conclusion"] == "yellow"


async def test_task_list_exposes_conclusion_and_trigger(
    tmp_path: Any, sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(EmptyModel(), prompts=_library(tmp_path)),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        project_id = await _project(client, owner)
        await _seed_tasks(
            sessionmaker,
            uuid.UUID(project_id),
            await _owner_id(sessionmaker, "owner@example.com"),
            count=3,
            base=datetime.now(UTC),
        )

        payload = (
            await client.get(f"/api/projects/{project_id}/reviews", headers=owner)
        ).json()

        by_key = {item["target_object_key"]: item for item in payload["items"]}
        assert by_key["seed-0"]["has_result"] is True
        assert by_key["seed-0"]["conclusion"] == "yellow"
        assert by_key["seed-0"]["state"] == "completed"
        assert by_key["seed-0"]["trigger"] == "manual"
        assert by_key["seed-1"]["has_result"] is False
        assert by_key["seed-1"]["trigger"] == "scheduled"
        assert by_key["seed-1"]["conclusion"] is None


async def test_quick_reviews_paginated(
    tmp_path: Any, sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(EmptyModel(), prompts=_library(tmp_path)),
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

        page = await client.get(
            "/api/quick-reviews", params={"limit": 2, "offset": 0}, headers=headers
        )

        assert page.status_code == 200
        payload = page.json()
        assert payload["total"] == 3
        assert len(payload["items"]) == 2
        assert payload["items"][0]["has_result"] is False
        assert payload["items"][0]["trigger"] == "manual"


async def test_invalid_limit_is_rejected(
    tmp_path: Any, sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(EmptyModel(), prompts=_library(tmp_path)),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        project_id = await _project(client, owner)

        rejected = await client.get(
            f"/api/projects/{project_id}/reviews",
            params={"limit": 0, "offset": -1},
            headers=owner,
        )
        assert rejected.status_code == 422

        over = await client.get(
            f"/api/projects/{project_id}/reviews", params={"limit": 500}, headers=owner
        )
        assert over.status_code == 422
