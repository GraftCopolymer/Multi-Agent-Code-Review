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
from code_review.review.agents import AGENT_ORDER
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


class StreamingFindingsModel:
    """四类 Agent 各产出一条 Medium 意见；模型调用期间先流出思考与输出行。"""

    async def complete(self, request: ModelRequest, on_line: Any = None) -> ModelResult:
        joined = "\n".join(message.content for message in request.messages)
        if "ARBITRATION-MARKER" in joined:
            return ModelResult(text="")
        if on_line is not None:
            await on_line("thinking", "先核对入口与权限路径")
            await on_line("output", '{"findings": [')
            await on_line("output", "]}")
        payload = {
            "findings": [
                {
                    "location": {
                        "path": "input.txt",
                        "side": "new",
                        "start_line": 1,
                        "end_line": 1,
                    },
                    "kind": "demo",
                    "description": "finding",
                    "severity": "medium",
                    "suggestion": "fix",
                    "confidence": 0.7,
                    "trigger": "t",
                    "impact": "i",
                    "evidence": [],
                }
            ]
        }
        return ModelResult(
            text=json.dumps(payload, ensure_ascii=False), input_tokens=2, output_tokens=1
        )


def _prompt_library(tmp_path: Any) -> Any:
    from code_review.prompting.templates import PromptLibrary

    (tmp_path / "review_common.md").write_text("COMMON", encoding="utf-8")
    for role in AGENT_ORDER:
        (tmp_path / f"{role.value}.md").write_text(f"ROLE:{role.value}", encoding="utf-8")
    (tmp_path / "arbitration.md").write_text("ARBITRATION-MARKER", encoding="utf-8")
    return PromptLibrary(tmp_path)


async def test_sse_stream_replays_agent_process_events_from_real_worker(
    tmp_path: Any, sessionmaker: Any
) -> None:
    """真实 worker 跑通评审后：过程行事件已持久化，SSE 重放含 {agent,round,text}，终态最后。"""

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
        review_engine=ReviewEngine(StreamingFindingsModel(), prompts=_prompt_library(tmp_path)),
    )
    transport = httpx.ASGITransport(app=fastapi_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = await _make_user(client, "stream@example.com")
        submitted = await client.post(
            "/api/quick-reviews", json={"snippet": "VALUE = 1\n"}, headers=headers
        )
        assert submitted.status_code == 200
        task_id = submitted.json()["task_id"]
        assert await cast(Any, fastapi_app.state.review_worker).run_once() is True

        lines: list[str] = []

        async def consume() -> None:
            async with client.stream(
                "GET", f"/api/reviews/{task_id}/events", headers=headers
            ) as response:
                async for line in response.aiter_lines():
                    lines.append(line)

        await asyncio.wait_for(consume(), timeout=10.0)

        frames = _parse_frames(lines)
        kinds = [frame["event"] for frame in frames]
        assert "agent_thinking_line" in kinds
        assert "agent_output_line" in kinds
        assert "arbitration_started" in kinds

        def payloads(event: str) -> list[dict[str, Any]]:
            return [
                json.loads(frame["data"])["payload"]
                for frame in frames
                if frame["event"] == event
            ]

        thinking = payloads("agent_thinking_line")
        assert len(thinking) == len(list(AGENT_ORDER))
        assert all(set(payload) == {"agent", "round", "text"} for payload in thinking)
        assert all(payload["text"] == "先核对入口与权限路径" for payload in thinking)
        output = payloads("agent_output_line")
        assert len(output) == 2 * len(list(AGENT_ORDER))
        assert payloads("arbitration_started") == [{}]
        finished = payloads("agent_finished")
        assert any(payload.get("agent") == "arbitration" for payload in finished)

        # 过程事件全部在终态之前（终态关闭流）
        terminal_seq = int(frames[-1]["id"])
        assert frames[-1]["event"] in _TERMINAL
        assert all(
            int(frame["id"]) < terminal_seq
            for frame in frames
            if frame["event"].endswith("_line")
        )
