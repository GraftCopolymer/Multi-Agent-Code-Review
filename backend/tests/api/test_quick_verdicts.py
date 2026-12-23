"""快速评审历史必须携带结论与结果标记（契约口径与项目列表一致）。"""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.api.app import create_app
from code_review.core.env import Settings
from code_review.persistence.tasks import Base, TaskState
from code_review.review.contracts import AgentRole
from code_review.review.engine import ReviewEngine
from code_review.review.model import ModelRequest, ModelResult


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


class FindingsModel:
    """四类 Agent 各输出一条 Medium 意见（input.txt 行 1）；仲裁不合并。"""

    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        joined = "\n".join(message.content for message in request.messages)
        if "ARBITRATION-MARKER" in joined:
            return ModelResult(text="")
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
            text=json.dumps(payload, ensure_ascii=False), input_tokens=1, output_tokens=1
        )


def _library(tmp_path: Any) -> Any:
    from code_review.prompting.templates import PromptLibrary

    (tmp_path / "review_common.md").write_text("COMMON", encoding="utf-8")
    for role in AgentRole:
        (tmp_path / f"{role.value}.md").write_text(f"ROLE:{role.value}", encoding="utf-8")
    (tmp_path / "arbitration.md").write_text("ARBITRATION-MARKER", encoding="utf-8")
    return PromptLibrary(tmp_path)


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


async def test_quick_reviews_report_conclusions(
    tmp_path: Any, sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(FindingsModel(), prompts=_library(tmp_path)),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = await _register(client, "dev@example.com")
        submitted = await client.post(
            "/api/quick-reviews", json={"snippet": "VALUE = 1\n"}, headers=headers
        )
        assert submitted.status_code == 200
        task_id = submitted.json()["task_id"]

        assert await app.state.review_worker.run_once() is True

        page = await client.get("/api/quick-reviews", headers=headers)

        assert page.status_code == 200, page.text
        items = page.json()["items"]
        assert len(items) == 1
        assert items[0]["task_id"] == task_id
        assert items[0]["has_result"] is True
        assert items[0]["conclusion"] == "yellow"
        assert items[0]["state"] == TaskState.COMPLETED.value


async def test_quick_reviews_progress_and_report_link(
    tmp_path: Any, sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(FindingsModel(), prompts=_library(tmp_path)),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = await _register(client, "dev@example.com")
        submitted = await client.post(
            "/api/quick-reviews", json={"snippet": "VALUE = 1\n"}, headers=headers
        )
        assert submitted.status_code == 200
        task_id = submitted.json()["task_id"]

        # 排队中：进度 = 0 / 4 启用 Agent（规范：历史行带进度信息），尚无报告链接
        page = await client.get("/api/quick-reviews", headers=headers)
        assert page.status_code == 200, page.text
        items = page.json()["items"]
        assert items[0]["progress"] == {"done": 0, "total": 4, "percent": 0}
        assert items[0]["report_url"] is None

        assert await app.state.review_worker.run_once() is True

        # 完成后：进度退位，报告链接指向任务报告页
        page = await client.get("/api/quick-reviews", headers=headers)
        items = page.json()["items"]
        assert items[0]["progress"] is None
        assert items[0]["report_url"] == f"/reviews/{task_id}"
