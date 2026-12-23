import json
import subprocess
import uuid
from pathlib import Path

import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.ingestion.github import GitHubClient, parse_pr_url, snapshot_from_pr
from code_review.ingestion.repository import prepare_repository
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import TaskStore
from code_review.prompting.templates import PromptLibrary
from code_review.reports.render import render_markdown
from code_review.review.contracts import (
    AGENT_ORDER,
    AgentRole,
    ReviewConfig,
    ReviewDraft,
    ReviewTarget,
    TaskState,
    ToolCall,
)
from code_review.review.engine import ReviewEngine
from code_review.review.model import ModelRequest, ModelResult

BACKEND_ROOT = Path(__file__).resolve().parents[2]
API_BASE = "https://api.github.test"


def _migrate(db_path: Path) -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(config, "head")


def _library(tmp_path: Path) -> PromptLibrary:
    (tmp_path / "review_common.md").write_text("COMMON", encoding="utf-8")
    for role in AgentRole:
        (tmp_path / f"{role.value}.md").write_text(f"ROLE:{role.value}", encoding="utf-8")
    (tmp_path / "arbitration.md").write_text("ARBITRATION-MARKER", encoding="utf-8")
    return PromptLibrary(tmp_path)


ARBITRATION_DECISIONS = {
    "decisions": [
        {
            "source_ids": ["security-1", "logic_boundary-1"],
            "action": "merge",
            "rationale": "同一资源泄漏根因，合并为一条",
            "final": {
                "severity": "high",
                "description": "合并后的描述",
                "suggestion": "用 with 语句管理资源",
                "confidence": 0.8,
            },
        }
    ]
}


class ScriptedModel:
    def __init__(self, responses: dict[str, list[ModelResult]]) -> None:
        self.requests: list[ModelRequest] = []
        self._responses = {key: list(steps) for key, steps in responses.items()}

    def _key(self, request: ModelRequest) -> str | None:
        joined = "\n".join(message.content for message in request.messages)
        if "ARBITRATION-MARKER" in joined:
            return "arbitration"
        for role in AgentRole:
            if f"ROLE:{role.value}" in joined:
                return role.value
        return None

    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        self.requests.append(request)
        steps = self._responses.get(self._key(request) or "", [])
        if steps:
            return steps.pop(0)
        return ModelResult(text="")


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


def _pr_repo(tmp_path: Path) -> tuple[Path, str, str]:
    """main 停在 base；PR 提交把 src/app.py 的裸 open 改为 with 语句。"""
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    (origin / "src").mkdir()
    (origin / "src" / "app.py").write_text(
        "def load(path):\n    data = open(path).read()\n    return data\n", encoding="utf-8"
    )
    base = _commit_all(origin, "base")
    _git(origin, "checkout", "-q", "--detach")
    (origin / "src" / "app.py").write_text(
        "def load(path):\n"
        "    with open(path) as handle:\n"
        "        data = handle.read()\n"
        "    return data\n",
        encoding="utf-8",
    )
    head = _commit_all(origin, "pr")
    _git(origin, "update-ref", "refs/pull/1347/head", head)
    _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    _git(origin, "config", "uploadpack.allowFilter", "true")
    return origin, base, head


async def test_pr_to_persisted_markdown(tmp_path: Path) -> None:
    origin, base_sha, head_sha = _pr_repo(tmp_path)
    requests: list[httpx.Request] = []

    def github_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path.endswith("/pulls/1347"):
            return httpx.Response(
                200,
                json={
                    "number": 1347,
                    "base": {"sha": base_sha, "ref": "main"},
                    "head": {"sha": head_sha},
                    "changed_files": 1,
                },
            )
        if "/compare/" in request.url.path:
            return httpx.Response(200, json={"merge_base_commit": {"sha": base_sha}})
        return httpx.Response(404)

    db_path = tmp_path / "review.sqlite3"
    _migrate(db_path)
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    tasks = TaskStore(sessionmaker)
    results = ResultStore(sessionmaker)

    async with httpx.AsyncClient(transport=httpx.MockTransport(github_handler)) as http:
        client = GitHubClient(http, api_base=API_BASE)
        pr = await client.fetch_pr(parse_pr_url("https://github.com/octocat/demo/pull/1347"))
    checkout = await prepare_repository(
        str(origin),
        commit=head_sha,
        fetch_ref="refs/pull/1347/head",
        workspace=tmp_path / "repos",
        base_ref="main",
        merge_base=pr.merge_base_sha,
    )
    snapshot = snapshot_from_pr(pr, checkout)
    # 只请求 PR 元数据与 merge base，不再逐文件拉取内容或请求 diff 文本
    request_paths = [request.url.path for request in requests]
    assert all("/contents/" not in path for path in request_paths)
    assert all(
        request.headers.get("accept") != "application/vnd.github.diff" for request in requests
    )

    def _agent_result(agent: str, line: int) -> ModelResult:
        severity = "high" if agent in ("security", "logic_boundary") else "low"
        payload = {
            "findings": [
                {
                    "location": {
                        "path": "src/app.py",
                        "side": "new",
                        "start_line": line,
                        "end_line": line,
                    },
                    "kind": "demo",
                    "description": f"{agent} finding",
                    "severity": severity,
                    "suggestion": f"{agent} suggestion",
                    "confidence": 0.7,
                    "trigger": "t",
                    "impact": "i",
                    "evidence": [],
                }
            ]
        }
        return ModelResult(text=json.dumps(payload, ensure_ascii=False))

    def _arbitration_result() -> ModelResult:
        arguments = json.dumps(ARBITRATION_DECISIONS, ensure_ascii=False)
        return ModelResult(
            text="",
            tool_calls=(ToolCall(id="call-arb-1", name="submit_arbitration", arguments=arguments),),
        )

    model = ScriptedModel(
        {
            "security": [_agent_result("security", 2)],
            "logic_boundary": [_agent_result("logic_boundary", 2)],
            "performance": [_agent_result("performance", 4)],
            "conformance": [_agent_result("conformance", 4)],
            "arbitration": [_arbitration_result(), ModelResult(text="仲裁完成")],
        }
    )
    review_engine = ReviewEngine(model, prompts=_library(tmp_path))
    config = ReviewConfig(model="test-model", max_context_bytes=4000)

    draft = ReviewDraft(
        project_id=uuid.uuid4(),
        trigger="manual",
        source="github_pr",
        target=ReviewTarget(
            kind="pull_request",
            object_key="https://github.com/octocat/demo/pull/1347",
            version=pr.head_sha,
        ),
        config_snapshot=config.model_dump(mode="json"),
    )
    task = await tasks.create(draft)
    assert await tasks.transition(task.id, TaskState.QUEUED, TaskState.RUNNING) is True

    result = await review_engine.review(snapshot, config)
    await results.save(task.id, result)

    assert result.state == "completed"
    assert result.version == head_sha
    assert result.merge_base == base_sha
    assert set(result.prompt_versions) == {role.value for role in AGENT_ORDER} | {"arbitration"}
    assert len(result.raw_findings) == 4
    assert len(result.arbitration) == 1
    assert result.arbitration[0].kind == "merged"
    assert len(result.final_findings) == 3
    assert result.final_findings[0].source_ids == ("security-1", "logic_boundary-1")
    assert result.final_findings[0].decision_ids == ("arb-1",)
    assert result.coverage.input_complete is True
    assert result.coverage.input_files_declared == 1
    assert result.coverage.input_files_in_diff == 1

    loaded_task = await tasks.get(task.id)
    assert loaded_task is not None
    assert loaded_task.state is TaskState.COMPLETED
    report = render_markdown(loaded_task, result)
    assert head_sha in report
    assert f"- 评审基线 (merge base): {base_sha}" in report
    assert "src/app.py:2" in report
    assert "输入完整性: 完整（1 个变更文件）" in report

    await engine.dispose()
    reloaded_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    reloaded = await ResultStore(async_sessionmaker(reloaded_engine, expire_on_commit=False)).get(
        task.id
    )
    await reloaded_engine.dispose()

    assert reloaded is not None
    assert reloaded.merge_base == base_sha
    assert len(reloaded.raw_findings) == 4
    assert reloaded.arbitration[0].source_ids == ("security-1", "logic_boundary-1")
    assert reloaded.final_findings[0].source_ids == ("security-1", "logic_boundary-1")
