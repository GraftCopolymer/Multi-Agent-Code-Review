"""评审生命周期集成：提交→运行→终态、取消拒绝迟到结果、重启恢复。"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.api.app import create_app
from code_review.core.env import Settings
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import Base, TaskState
from code_review.review.contracts import AgentRole
from code_review.review.engine import ReviewEngine
from code_review.review.model import ModelRequest, ModelResult


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


def _library(tmp_path: Path) -> Any:
    from code_review.prompting.templates import PromptLibrary

    (tmp_path / "review_common.md").write_text("COMMON", encoding="utf-8")
    for role in AgentRole:
        (tmp_path / f"{role.value}.md").write_text(f"ROLE:{role.value}", encoding="utf-8")
    (tmp_path / "arbitration.md").write_text("ARBITRATION-MARKER", encoding="utf-8")
    return PromptLibrary(tmp_path)


def _agent_result(line: int) -> ModelResult:
    payload = {
        "findings": [
            {
                "location": {
                    "path": "input.txt",
                    "side": "new",
                    "start_line": line,
                    "end_line": line,
                },
                "kind": "demo",
                "description": "finding",
                "severity": "low",
                "suggestion": "fix",
                "confidence": 0.7,
                "trigger": "t",
                "impact": "i",
                "evidence": [],
            }
        ]
    }
    return ModelResult(text=json.dumps(payload, ensure_ascii=False))


class ScriptedModel:
    """按标签返回脚本结果；可在调用前阻塞到事件释放。"""

    def __init__(self, block_until: asyncio.Event | None = None) -> None:
        self.requests: list[ModelRequest] = []
        self._block_until = block_until

    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        self.requests.append(request)
        event = self._block_until
        if event is not None:
            await event.wait()
        joined = "\n".join(message.content for message in request.messages)
        if "ARBITRATION-MARKER" in joined:
            return ModelResult(text="")
        return _agent_result(1)


class BlockingModel(ScriptedModel):
    """每个请求都等待释放事件，用于制造运行中的任务。"""

    def __init__(self, release: asyncio.Event) -> None:
        super().__init__(block_until=release)
        self._release = release
        self.completed_calls = 0

    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        self.requests.append(request)
        await self._release.wait()
        self.completed_calls += 1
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
def settings() -> Settings:
    return Settings(
        llm_api_key=SecretStr("test-secret-key"),
        llm_base_url="https://models.test/v1",
        llm_model_name="test-model",
        low_severity_green_limit=3,
    )


async def _make_user(client: httpx.AsyncClient, email: str) -> dict[str, str]:
    issued = await client.post("/api/auth/codes", json={"email": email, "purpose": "register"})
    assert issued.status_code == 200
    app = cast(Any, client._transport).app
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


async def test_submitted_task_moves_from_queued_to_terminal(
    tmp_path: Path, sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(ScriptedModel(), prompts=_library(tmp_path)),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = await _make_user(client, "dev@example.com")
        submitted = await client.post(
            "/api/quick-reviews", json={"snippet": "VALUE = 1\n"}, headers=headers
        )
        assert submitted.status_code == 200
        task_id = uuid.UUID(submitted.json()["task_id"])

        worker = app.state.review_worker
        assert await worker.run_once() is True

        tasks = app.state.tasks
        task = await tasks.get(task_id)
        assert task is not None
        assert task.state in (TaskState.COMPLETED, TaskState.PARTIAL, TaskState.FAILED)

        results = ResultStore(sessionmaker)
        result = await results.get(task_id)
        assert result is not None
        assert result.input_bytes > 0
        assert result.input_truncated is False

        events = app.state.events
        recorded = await events.since(task_id, 0)
        kinds = [event.event for event in recorded]
        assert "running" in kinds
        assert kinds[-1] in ("completed", "partial", "failed", "cancelled")

        report = await client.get(f"/api/reviews/{task_id}/report.md", headers=headers)
        assert report.status_code == 200
        assert "# 代码评审报告" in report.text
        assert report.headers["content-type"].startswith("text/markdown")


async def test_agent_finished_events_persisted(
    tmp_path: Path, sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(ScriptedModel(), prompts=_library(tmp_path)),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = await _make_user(client, "dev@example.com")
        submitted = await client.post(
            "/api/quick-reviews", json={"snippet": "VALUE = 1\n"}, headers=headers
        )
        assert submitted.status_code == 200
        task_id = uuid.UUID(submitted.json()["task_id"])

        assert await app.state.review_worker.run_once() is True

        events = await app.state.events.since(task_id, 0)
        finished = [event for event in events if event.event == "agent_finished"]
        # 四个评审 Agent 各恰好一条 + 仲裁验收后一条（agent="arbitration"）
        assert len(finished) == 5
        review_finished = [event for event in finished if event.payload["agent"] != "arbitration"]
        assert len(review_finished) == 4
        payload = review_finished[0].payload
        assert set(payload) == {"agent", "findings_count", "status"}
        assert payload["status"] == "completed"
        arbitration = [event for event in finished if event.payload["agent"] == "arbitration"]
        assert arbitration[0].payload["status"] == "completed"
        assert arbitration[0].payload["decisions_count"] >= 0


async def test_cancelled_task_cannot_be_overwritten_by_late_result(
    tmp_path: Path, sessionmaker: Any, settings: Settings
) -> None:
    release = asyncio.Event()
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(ScriptedModel(release), prompts=_library(tmp_path)),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = await _make_user(client, "dev@example.com")
        submitted = await client.post(
            "/api/quick-reviews", json={"snippet": "A = 1\n"}, headers=headers
        )
        task_id = uuid.UUID(submitted.json()["task_id"])

        worker = app.state.review_worker
        run_task = asyncio.create_task(worker.run_once())
        await asyncio.sleep(0.2)

        cancelled = await client.post(f"/api/reviews/{task_id}/cancel", headers=headers)
        assert cancelled.status_code == 200
        tasks = app.state.tasks
        intermediate = await tasks.get(task_id)
        assert intermediate is not None
        assert intermediate.state is TaskState.CANCELLING

        release.set()
        await run_task

        final = await tasks.get(task_id)
        assert final is not None
        assert final.state is TaskState.CANCELLED

        results = ResultStore(sessionmaker)
        assert await results.get(task_id) is None


async def test_restart_recovers_task_states(
    tmp_path: Path, sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(ScriptedModel(), prompts=_library(tmp_path)),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = await _make_user(client, "dev@example.com")
        queued = await client.post(
            "/api/quick-reviews", json={"snippet": "A = 1\n"}, headers=headers
        )
        interrupted = await client.post(
            "/api/quick-reviews", json={"snippet": "B = 1\n"}, headers=headers
        )

        tasks = app.state.tasks
        queued_id = uuid.UUID(queued.json()["task_id"])
        interrupted_id = uuid.UUID(interrupted.json()["task_id"])
        # 模拟上次进程中断：任务卡在 running
        assert await tasks.transition(interrupted_id, TaskState.QUEUED, TaskState.RUNNING)

        await app.state.review_worker.recover()

        recovered = await tasks.get(interrupted_id)
        assert recovered is not None
        assert recovered.state is TaskState.FAILED
        still_queued = await tasks.get(queued_id)
        assert still_queued is not None
        assert still_queued.state is TaskState.QUEUED

        assert await app.state.review_worker.run_once() is True
        finished = await tasks.get(queued_id)
        assert finished is not None
        assert finished.state in (TaskState.COMPLETED, TaskState.PARTIAL, TaskState.FAILED)
