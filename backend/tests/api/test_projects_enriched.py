"""项目列表扩充：仓库 / 规范版本 / 任务数 / 最近结论，支撑项目卡。"""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.api.app import create_app
from code_review.core.env import Settings
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import Base, TaskState, TaskStore
from code_review.projects.credentials import RepositoryLink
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


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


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


async def _seed_project_data(sessionmaker: Any, project_id: Any) -> None:
    from sqlalchemy import update

    from code_review.knowledge.store import _ProjectRulesPointer
    from code_review.projects.service import ProjectRecord

    async with sessionmaker() as session:
        await session.execute(
            update(ProjectRecord)
            .where(ProjectRecord.id == project_id)
            .values(
                repository_json=RepositoryLink(
                    owner="octocat", repo="demo", default_branch="main"
                ).model_dump()
            )
        )
        session.add(_ProjectRulesPointer(project_id=project_id, active_version=3))
        await session.commit()

    tasks = TaskStore(sessionmaker)
    result = ReviewResult(
        state="completed",
        version="local",
        coverage=Coverage(
            complete=True,
            attempted=(AgentRole.SECURITY,),
            succeeded=(AgentRole.SECURITY,),
            failed=(),
        ),
        conclusion=Conclusion(verdict="yellow", rationale="r"),
        final_findings=(
            FinalFinding(
                id="final-1",
                location=FindingLocation(path="input.txt", start_line=1, end_line=1),
                kind="demo",
                description="d",
                severity=Severity.MEDIUM,
                suggestion="s",
                confidence=0.7,
                source_ids=("security-1",),
                decision_ids=(),
            ),
        ),
    )
    for index in range(2):
        draft = ReviewDraft(
            project_id=project_id,
            trigger="manual",
            source="snippet",
            target=ReviewTarget(kind="snippet", object_key=f"seed-{index}", version="local"),
            config_snapshot={"model": "test-model"},
        )
        task = await tasks.create(draft)
        if index == 0:
            assert await tasks.transition(task.id, TaskState.QUEUED, TaskState.RUNNING)
            await ResultStore(sessionmaker).save(task.id, result)


async def test_project_list_carries_card_fields(
    tmp_path: Any, sessionmaker: Any, settings: Settings
) -> None:

    app = create_app(settings, sessionmaker=sessionmaker, mail=FakeMail())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        created = await client.post("/api/projects", json={"name": "演示项目"}, headers=owner)
        assert created.status_code == 200
        import uuid as uuid_mod

        project_id = created.json()["id"]
        await _seed_project_data(sessionmaker, uuid_mod.UUID(project_id))

        listed = await client.get("/api/projects", headers=owner)

        assert listed.status_code == 200, listed.text
        items = listed.json()
        assert len(items) == 1
        card = items[0]
        assert card["repository"] == {
            "owner": "octocat",
            "repo": "demo",
            "default_branch": "main",
        }
        assert card["rules_version"] == 3
        assert card["task_count"] == 2
        assert card["last_verdict"] == "yellow"

        # 无仓库 / 无规范 / 无任务的项目字段为空
        await client.post("/api/projects", json={"name": "空项目"}, headers=owner)
        listed_again = (await client.get("/api/projects", headers=owner)).json()
        empty_card = next(item for item in listed_again if item["name"] == "空项目")
        assert empty_card["repository"] is None
        assert empty_card["rules_version"] is None
        assert empty_card["task_count"] == 0
        assert empty_card["last_verdict"] is None


async def test_agent_prompt_catalog_and_effective_project_prompts(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(settings, sessionmaker=sessionmaker, mail=FakeMail())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "prompts@example.com")
        created = await client.post("/api/projects", json={"name": "提示词项目"}, headers=owner)
        assert created.status_code == 200
        effective = created.json()["effective_agent_prompts"]
        assert set(effective) == {"security", "logic_boundary", "performance", "conformance"}
        assert "输入校验" in effective["security"]

        catalog = await client.get("/api/projects/agent-prompts", headers=owner)
        assert catalog.status_code == 200
        entries = catalog.json()
        assert [entry["key"] for entry in entries] == [
            "security",
            "logic_boundary",
            "performance",
            "conformance",
        ]
        assert all(entry["description"] for entry in entries)
        assert all(entry["default_prompt"] for entry in entries)

        patched = await client.patch(
            f"/api/projects/{created.json()['id']}/config",
            json={"agent_prompts": {"security": "只检查登录鉴权"}},
            headers=owner,
        )
        assert patched.status_code == 200
        assert patched.json()["effective_agent_prompts"]["security"] == "只检查登录鉴权"
        assert "空值" in patched.json()["effective_agent_prompts"]["logic_boundary"]
