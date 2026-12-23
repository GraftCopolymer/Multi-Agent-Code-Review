"""repository 上下文评审集成：本地检出 → 跨文件证据 → 工具事件持久化。"""

import json
import subprocess
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.api.app import create_app
from code_review.core.env import Settings
from code_review.ingestion.github import GitHubClient
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import Base, TaskState
from code_review.review.contracts import AgentRole, ToolCall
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


def _tool_call(name: str, arguments: dict[str, Any]) -> ToolCall:
    return ToolCall(id=f"call-{name}", name=name, arguments=json.dumps(arguments))


class ScriptedModel:
    """security 先读取调用方文件再输出带跨文件证据的意见；其余 Agent 返回空发现。"""

    def __init__(self) -> None:
        self.requests: list[ModelRequest] = []

    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        self.requests.append(request)
        joined = "\n".join(message.content for message in request.messages)
        if "ARBITRATION-MARKER" in joined:
            return ModelResult(text="")
        if "ROLE:security" in joined:
            has_tool_result = any(message.role == "tool" for message in request.messages)
            if not has_tool_result:
                return ModelResult(
                    text="",
                    tool_calls=(
                        _tool_call(
                            "read_lines", {"path": "src/main.py", "start_line": 1, "end_line": 3}
                        ),
                    ),
                    input_tokens=9,
                    output_tokens=5,
                )
            finding = {
                "location": {"path": "src/util.py", "side": "new", "start_line": 1, "end_line": 1},
                "kind": "签名变更",
                "description": "helper 新增必填参数 level，调用方 src/main.py:2 未同步",
                "severity": "high",
                "suggestion": "同步更新调用方",
                "confidence": 0.9,
                "trigger": "调用 helper()",
                "impact": "TypeError",
                "evidence": [
                    {"path": "src/main.py", "side": "new", "start_line": 2, "end_line": 2}
                ],
            }
            return ModelResult(
                text=json.dumps({"findings": [finding]}, ensure_ascii=False),
                input_tokens=12,
                output_tokens=8,
            )
        return ModelResult(
            text=json.dumps({"findings": []}, ensure_ascii=False),
            input_tokens=8,
            output_tokens=4,
        )


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={"GIT_CONFIG_GLOBAL": "/dev/null", "PATH": "/usr/bin:/bin"},
    )
    return result.stdout.strip()


def _commit_all(cwd: Path, message: str) -> str:
    _git(cwd, "add", "-A")
    _git(
        cwd,
        "-c",
        "user.email=t@example.com",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        message,
    )
    return _git(cwd, "rev-parse", "HEAD")


@pytest.fixture
async def sessionmaker(tmp_path: Path) -> AsyncIterator[Any]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'review.sqlite3'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    await engine.dispose()


async def test_pr_review_with_repository_context_cites_cross_file_evidence(
    tmp_path: Path, sessionmaker: Any
) -> None:
    origin = tmp_path / "octocat" / "demo.git"
    origin.mkdir(parents=True)
    _git(origin, "init", "-q", "-b", "main")
    (origin / "src").mkdir()
    (origin / "src" / "util.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    (origin / "src" / "main.py").write_text(
        "from util import helper\n\nprint(helper())\n", encoding="utf-8"
    )
    base_sha = _commit_all(origin, "base")
    _git(origin, "checkout", "-q", "--detach")
    (origin / "src" / "util.py").write_text(
        "def helper(level):\n    return level\n", encoding="utf-8"
    )
    head_sha = _commit_all(origin, "pr")
    _git(origin, "update-ref", "refs/pull/7/head", head_sha)
    _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    _git(origin, "config", "uploadpack.allowFilter", "true")

    settings = Settings(
        llm_api_key=SecretStr("test-secret-key"),
        llm_base_url="https://models.test/v1",
        llm_model_name="test-model",
        low_severity_green_limit=3,
    )
    metadata_requests: list[httpx.Request] = []

    def github_handler(request: httpx.Request) -> httpx.Response:
        metadata_requests.append(request)
        if request.url.path.endswith("/pulls/7"):
            return httpx.Response(
                200,
                json={
                    "number": 7,
                    "base": {"sha": base_sha, "ref": "main"},
                    "head": {"sha": head_sha},
                    "changed_files": 1,
                },
            )
        if "/compare/" in request.url.path:
            return httpx.Response(200, json={"merge_base_commit": {"sha": base_sha}})
        return httpx.Response(404)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(github_handler))

    def client_factory(token: str | None = None) -> GitHubClient:
        return GitHubClient(http_client)

    fastapi_app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        review_engine=ReviewEngine(ScriptedModel(), prompts=_library(tmp_path)),
        snapshot_remote_base=f"file://{tmp_path}",
        github_client_factory=client_factory,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=fastapi_app), base_url="http://test"
    ) as client:
        issued = await client.post(
            "/api/auth/codes", json={"email": "dev@example.com", "purpose": "register"}
        )
        assert issued.status_code == 200
        code = str(fastapi_app.state.mail.sent[-1][1])
        registered = await client.post(
            "/api/auth/register",
            json={
                "email": "dev@example.com",
                "username": "dev",
                "password": "password-8",
                "code": code,
            },
        )
        assert registered.status_code == 200
        headers = {"Authorization": f"Bearer {registered.json()['token']}"}

        created = await client.post("/api/projects", json={"name": "演示项目"}, headers=headers)
        assert created.status_code == 200
        project_id = created.json()["id"]

        submitted = await client.post(
            f"/api/projects/{project_id}/reviews",
            json={"pull_request": "https://github.com/octocat/demo/pull/7"},
            headers=headers,
        )
        assert submitted.status_code == 200, submitted.text
        task_id = uuid.UUID(submitted.json()["task_id"])

        worker = fastapi_app.state.review_worker
        assert await worker.run_once() is True

        tasks = fastapi_app.state.tasks
        task = await tasks.get(task_id)
        assert task is not None
        assert task.state in (TaskState.COMPLETED, TaskState.PARTIAL)
        assert task.target.version == head_sha

        report_response = await client.get(f"/api/reviews/{task_id}/report.md", headers=headers)
        assert report_response.status_code == 200
        assert "src/main.py:2" in report_response.text
        assert "查证次数:" in report_response.text

    results = ResultStore(sessionmaker)
    result = await results.get(task_id)
    assert result is not None
    assert result.merge_base == base_sha
    assert result.tool_events
    read_events = [event for event in result.tool_events if event.tool == "read_lines"]
    assert read_events and read_events[0].status == "ok" and read_events[0].round == 1
    cross_file = [
        finding
        for finding in result.raw_findings
        if any(ref.path == "src/main.py" for ref in finding.evidence)
    ]
    assert cross_file, "跨文件证据必须保留"

    metadata_paths = [
        request.url.path
        for request in metadata_requests
        if "/pulls/" in request.url.path or "/compare/" in request.url.path
    ]
    assert metadata_paths == [
        "/repos/octocat/demo/pulls/7",
        f"/repos/octocat/demo/compare/{base_sha}...{head_sha}",
    ]
    assert not any("/contents/" in request.url.path for request in metadata_requests)
