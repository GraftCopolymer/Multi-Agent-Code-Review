"""结构化结果、文件快照与 diff 数据接口：ResultPage 与代码定位的数据源。"""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.api.app import create_app
from code_review.core.env import Settings
from code_review.persistence.tasks import Base, TaskState
from code_review.review.contracts import AgentRole, ToolCall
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


def _findings_payload(role: AgentRole | None = None) -> str:
    roles = [role] if role is not None else list(AgentRole)
    findings: list[dict[str, object]] = [
        {
            "location": {
                "path": "input.txt",
                "side": "new",
                "start_line": index + 1,
                "end_line": index + 1,
            },
            "kind": "demo",
            "description": f"{item.value} finding",
            "severity": "medium" if index == 0 else "low",
            "suggestion": "fix",
            "confidence": 0.7,
            "trigger": "t",
            "impact": "i",
            "evidence": [],
        }
        for index, item in enumerate(roles)
    ]
    return json.dumps({"findings": findings}, ensure_ascii=False)


class ScriptedModel:
    """四类 Agent 各输出一条意见；仲裁提交合并决策。"""

    def __init__(self) -> None:
        self.requests: list[ModelRequest] = []

    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        self.requests.append(request)
        joined = "\n".join(message.content for message in request.messages)
        if "ARBITRATION-MARKER" in joined:
            if not any(message.role == "tool" for message in request.messages):
                arguments = json.dumps(
                    {
                        "decisions": [
                            {
                                "source_ids": ["security-1", "logic_boundary-1"],
                                "action": "merge",
                                "rationale": "同一根因，合并为一条",
                                "final": {
                                    "severity": "medium",
                                    "description": "合并后的描述",
                                    "suggestion": "统一处理",
                                    "confidence": 0.8,
                                },
                            }
                        ]
                    }
                )
                return ModelResult(
                    text="",
                    tool_calls=(
                        ToolCall(id="call-arb", name="submit_arbitration", arguments=arguments),
                    ),
                    input_tokens=9,
                    output_tokens=6,
                )
            return ModelResult(text="仲裁完成", input_tokens=3, output_tokens=2)
        role = next(
            (item for item in AgentRole if f"ROLE:{item.value}" in joined), None
        )
        return ModelResult(
            text=_findings_payload(role), input_tokens=11, output_tokens=7, finish_reason="stop"
        )


SNIPPET = "def load():\n    return open('x').read()\nVALUE = 1\nSECOND = 2\n"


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


async def _completed_task(
    client: httpx.AsyncClient,
    *,
    snippet: str = SNIPPET,
    headers: dict[str, str] | None = None,
) -> tuple[uuid.UUID, Any]:
    submitted = await client.post("/api/quick-reviews", json={"snippet": snippet}, headers=headers)
    assert submitted.status_code == 200
    task_id = uuid.UUID(submitted.json()["task_id"])
    app = client._transport.app  # type: ignore[attr-defined]
    worker = app.state.review_worker
    assert await worker.run_once() is True
    task = await client._transport.app.state.tasks.get(task_id)  # type: ignore[attr-defined]
    assert task is not None and task.state is TaskState.COMPLETED
    return task_id, task


async def test_result_endpoint_returns_structured_findings_and_arbitration(
    tmp_path: Any, sessionmaker: Any, settings: Settings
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
        headers = await _register(client, "dev@example.com")
        task_id, _ = await _completed_task(client, headers=headers)

        response = await client.get(f"/api/reviews/{task_id}/result", headers=headers)

        assert response.status_code == 200, response.text
        result = response.json()
        assert result["state"] == "completed"
        assert result["conclusion"]["verdict"] in ("red", "yellow", "green")
        assert result["version"] == "snippet"
        # 最终问题：4 条原始意见合并为 3 条最终意见
        assert len(result["final_findings"]) == 3
        merged = result["final_findings"][0]
        assert merged["source_ids"] == ["security-1", "logic_boundary-1"]
        assert merged["decision_ids"] == ["arb-1"]
        # 原始意见与仲裁记录可追溯
        assert len(result["raw_findings"]) == 4
        assert result["arbitration"][0]["kind"] == "merged"
        assert result["arbitration"][0]["source_ids"] == ["security-1", "logic_boundary-1"]
        # 覆盖范围与用量
        assert result["coverage"]["succeeded"] == [role.value for role in AgentRole]
        assert result["usage"]["input_tokens"] > 0
        # 文件快照元数据在 result 中；正文与 diff 文本被剔除
        assert result["file_snapshots"]
        assert result["file_snapshots"][0]["path"] == "input.txt"
        assert result["file_snapshots"][0]["changed_lines"]
        assert result.get("file_bodies") in (None, {})
        assert result.get("input_diff") in (None, "")


async def test_task_detail_includes_trigger_project_and_times(
    tmp_path: Any, sessionmaker: Any, settings: Settings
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
        headers = await _register(client, "dev@example.com")
        task_id, _ = await _completed_task(client, headers=headers)

        response = await client.get(f"/api/reviews/{task_id}", headers=headers)

        assert response.status_code == 200
        detail = response.json()
        assert detail["trigger"] == "manual"
        assert detail["project_id"] is None
        assert detail["started_at"] is not None
        assert detail["ended_at"] is not None
        assert detail["target_version"] == "local"


async def test_result_without_review_returns_404(
    tmp_path: Any, sessionmaker: Any, settings: Settings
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
        headers = await _register(client, "dev@example.com")
        submitted = await client.post(
            "/api/quick-reviews", json={"snippet": "A = 1\n"}, headers=headers
        )
        task_id = submitted.json()["task_id"]

        missing = await client.get(f"/api/reviews/{task_id}/result", headers=headers)
        assert missing.status_code == 404

        unknown = await client.get(f"/api/reviews/{uuid.uuid4()}/result", headers=headers)
        assert unknown.status_code == 404


async def test_result_access_denied_for_outside_user(
    tmp_path: Any, sessionmaker: Any, settings: Settings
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
        owner = await _register(client, "owner@example.com")
        outside = await _register(client, "outside@example.com")
        task_id, _ = await _completed_task(client, headers=owner)

        denied = await client.get(f"/api/reviews/{task_id}/result", headers=outside)
        assert denied.status_code == 404


async def test_file_endpoint_returns_content_and_changed_lines(
    tmp_path: Any, sessionmaker: Any, settings: Settings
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
        headers = await _register(client, "dev@example.com")
        task_id, _ = await _completed_task(client, headers=headers)

        response = await client.get(
            f"/api/reviews/{task_id}/files", params={"path": "input.txt"}, headers=headers
        )

        assert response.status_code == 200, response.text
        file = response.json()
        assert file["path"] == "input.txt"
        assert "return open('x').read()" in file["content"]
        assert file["status"] == "added"
        assert file["changed_lines"] == [1, 2, 3, 4]
        # result 中元数据与文件接口的行号一致
        result = (await client.get(f"/api/reviews/{task_id}/result", headers=headers)).json()
        assert result["file_snapshots"][0]["changed_lines"] == [1, 2, 3, 4]

        missing = await client.get(
            f"/api/reviews/{task_id}/files", params={"path": "nope.py"}, headers=headers
        )
        assert missing.status_code == 404


async def test_diff_endpoint_returns_reviewed_input_text(
    tmp_path: Any, sessionmaker: Any, settings: Settings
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
        headers = await _register(client, "dev@example.com")
        task_id, _ = await _completed_task(client, headers=headers)

        response = await client.get(f"/api/reviews/{task_id}/diff", headers=headers)

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")
        assert "return open('x').read()" in response.text

        # 未评审任务没有 diff
        submitted = await client.post(
            "/api/quick-reviews", json={"snippet": "B = 1\n"}, headers=headers
        )
        none_diff = await client.get(
            f"/api/reviews/{submitted.json()['task_id']}/diff", headers=headers
        )
        assert none_diff.status_code == 404
