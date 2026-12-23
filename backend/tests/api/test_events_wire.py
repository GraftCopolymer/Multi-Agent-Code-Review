"""SSE wire-level：真实消费 /api/reviews/{id}/events 字节流，锁定帧格式与终态关闭。"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any, cast
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.api.app import create_app
from code_review.core.env import Settings
from code_review.persistence.tasks import Base
from code_review.review.engine import ReviewEngine
from code_review.review.model import ModelRequest, ModelResult

_TERMINAL = {"completed", "partial", "failed", "cancelled"}


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


class EmptyModel:
    """wire 测试不运行引擎，模型不会被调用。"""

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


async def _make_user(client: httpx.AsyncClient, email: str) -> dict[str, str]:
    await client.post("/api/auth/codes", json={"email": email, "purpose": "register"})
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
    assert registered.status_code == 200, registered.text
    return {"Authorization": f"Bearer {registered.json()['token']}"}


async def _create_task(client: httpx.AsyncClient, headers: dict[str, str]) -> UUID:
    created = await client.post("/api/projects", json={"name": "wire 项目"}, headers=headers)
    assert created.status_code in (200, 201), created.text
    project_id = created.json()["id"]
    submitted = await client.post(
        f"/api/projects/{project_id}/reviews",
        json={"snippet": "def main():\n    return 1\n"},
        headers=headers,
    )
    assert submitted.status_code in (200, 201), submitted.text
    return UUID(submitted.json()["task_id"])


def _parse_frames(lines: list[str]) -> list[dict[str, str]]:
    frames: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in lines:
        if line == "":
            if current:
                frames.append(current)
                current = {}
            continue
        if line.startswith("id: "):
            current["id"] = line[4:]
        elif line.startswith("event: "):
            current["event"] = line[7:]
        elif line.startswith("data: "):
            current["data"] = line[6:]
    if current:
        frames.append(current)
    return frames


async def test_sse_stream_frame_format_envelope_and_terminal_close(
    client: httpx.AsyncClient,
) -> None:
    """锁定 id/event/data 三行帧格式、{event,payload} envelope 与终态后关闭（验收 12）。"""
    headers = await _make_user(client, "wire@example.com")
    task_id = await _create_task(client, headers)
    app = cast(Any, client._transport).app
    await app.state.events.append(task_id, "running", {"source": "snippet"})
    await app.state.events.append(
        task_id,
        "agent_finished",
        {"agent": "security", "findings_count": 1, "status": "completed"},
    )
    await app.state.events.append(task_id, "report_chunk", {"text": "# 报告"})
    await app.state.events.append(task_id, "completed", {"conclusion": "green", "findings": 0})

    lines: list[str] = []

    async def consume() -> None:
        async with client.stream(
            "GET", f"/api/reviews/{task_id}/events", headers=headers
        ) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            async for line in response.aiter_lines():
                lines.append(line)

    await asyncio.wait_for(consume(), timeout=10.0)

    frames = _parse_frames(lines)
    assert [frame["event"] for frame in frames] == [
        "created",
        "running",
        "agent_finished",
        "report_chunk",
        "completed",
    ]
    ids = [int(frame["id"]) for frame in frames]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    for frame in frames:
        payload = json.loads(frame["data"])
        assert set(payload.keys()) == {"event", "payload"}
        assert payload["event"] == frame["event"]
    # 终态事件是最后一帧，其后服务端主动结束流
    assert frames[-1]["event"] == "completed"


async def test_sse_stream_stays_open_until_terminal_event(
    client: httpx.AsyncClient,
) -> None:
    """终态事件未写入时流保持打开；写入后立即关闭（验收 12 的时序面）。"""
    headers = await _make_user(client, "wire2@example.com")
    task_id = await _create_task(client, headers)
    app = cast(Any, client._transport).app
    await app.state.events.append(task_id, "running", {"source": "snippet"})

    async def feed_terminal() -> None:
        await asyncio.sleep(0.6)
        await app.state.events.append(task_id, "failed", {"reason": "boom"})

    feeder = asyncio.create_task(feed_terminal())
    events: list[str] = []

    async def consume() -> None:
        async with client.stream(
            "GET", f"/api/reviews/{task_id}/events", headers=headers
        ) as response:
            async for line in response.aiter_lines():
                if line.startswith("event: "):
                    events.append(line[7:])

    await asyncio.wait_for(asyncio.gather(consume(), feeder), timeout=10.0)

    assert events == ["created", "running", "failed"]
