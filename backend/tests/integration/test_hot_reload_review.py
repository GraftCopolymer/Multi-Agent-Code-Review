"""热更新评审集成：运行中吸收新提交、溢出补建与排队改写的端到端链路。"""

import asyncio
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
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import Base, TaskState
from code_review.review.contracts import AgentRole, ToolCall
from code_review.review.engine import ReviewEngine
from code_review.review.model import ModelRequest, ModelResult


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={"GIT_CONFIG_GLOBAL": "/dev/null", "PATH": "/usr/bin:/bin"},
    )
    return str(result.stdout.strip())


def _commit(origin: Path, text: str) -> str:
    (origin / "src").mkdir(exist_ok=True)
    (origin / "src" / "app.py").write_text(text, encoding="utf-8")
    _git(origin, "add", "-A")
    _git(
        origin,
        "-c",
        "user.email=t@example.com",
        "-c",
        "user.name=t",
        "commit",
        "-q",
        "-m",
        text.strip().splitlines()[-1],
    )
    return _git(origin, "rev-parse", "HEAD")


def _pr_repo(tmp_path: Path) -> tuple[Path, str, str, str]:
    """main 停在 base；PR 两次提交 head_a、head_b，均挂在 refs/pull/7/head 上。"""
    origin = tmp_path / "octocat" / "demo.git"
    origin.mkdir(parents=True)
    _git(origin, "init", "-q", "-b", "main")
    base = _commit(origin, "def load():\n    return 1\n")
    _git(origin, "checkout", "-q", "--detach")
    head_a = _commit(origin, "MARK_A = 1\n")
    _git(origin, "update-ref", "refs/pull/7/head", head_a)
    head_b = _commit(origin, "MARK_A = 1\nMARK_B = 2\n")
    _git(origin, "update-ref", "refs/pull/7/head", head_b)
    _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    _git(origin, "config", "uploadpack.allowFilter", "true")
    return origin, base, head_a, head_b


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


class FakeVerifier:
    async def verify(self, ref: Any, credentials: Any) -> Any:
        from code_review.projects.credentials import RepositoryLink

        return RepositoryLink(owner=ref.owner, repo=ref.repo, default_branch="main")


class ReloadBlockingModel:
    """前 4 次调用（每 Agent 首轮）阻塞到 release；可选第二阶段阻塞支持两段投递。"""

    def __init__(
        self,
        release: asyncio.Event,
        findings_text: str,
        second_release: asyncio.Event | None = None,
    ) -> None:
        self._release = release
        self._second_release = second_release
        self._findings = findings_text
        self.calls = 0
        self.second_phase_started = asyncio.Event()
        self.requests: list[ModelRequest] = []

    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        self.requests.append(request)
        joined = "\n".join(message.content for message in request.messages)
        if "ARBITRATION-MARKER" in joined:
            return ModelResult(text="")
        self.calls += 1
        if self.calls <= 4:
            await self._release.wait()
            return ModelResult(
                text="",
                tool_calls=(
                    ToolCall(
                        id=f"call-{self.calls}",
                        name="read_lines",
                        arguments=json.dumps(
                            {"path": "src/app.py", "start_line": 1, "end_line": 10}
                        ),
                    ),
                ),
                input_tokens=5,
                output_tokens=4,
            )
        if self._second_release is not None:
            self.second_phase_started.set()
            await self._second_release.wait()
        return ModelResult(
            text=self._findings, input_tokens=11, output_tokens=7, finish_reason="stop"
        )


def _findings_payload() -> str:
    findings = []
    for index, role in enumerate(AgentRole):
        findings.append(
            {
                "location": {
                    "path": "src/app.py",
                    "side": "new",
                    "start_line": 2,
                    "end_line": 2,
                },
                "kind": "demo",
                "description": f"{role.value} finding",
                "severity": "medium" if index == 0 else "low",
                "suggestion": "fix",
                "confidence": 0.7,
                "trigger": "t",
                "impact": "i",
                "evidence": [
                    {"path": "src/app.py", "side": "new", "start_line": 2, "end_line": 2}
                ],
            }
        )
    return json.dumps({"findings": findings}, ensure_ascii=False)


def _library(tmp_path: Path) -> Any:
    from code_review.prompting.templates import PromptLibrary

    (tmp_path / "review_common.md").write_text("COMMON", encoding="utf-8")
    for role in AgentRole:
        (tmp_path / f"{role.value}.md").write_text(f"ROLE:{role.value}", encoding="utf-8")
    (tmp_path / "arbitration.md").write_text("ARBITRATION-MARKER", encoding="utf-8")
    return PromptLibrary(tmp_path)


@pytest.fixture
def settings() -> Settings:
    from cryptography.fernet import Fernet

    return Settings(
        llm_api_key=SecretStr("test-secret-key"),
        llm_base_url="https://models.test/v1",
        llm_model_name="test-model",
        low_severity_green_limit=3,
        repo_credential_key=SecretStr(Fernet.generate_key().decode()),
        hot_reload_limit=2,
    )


@pytest.fixture
async def sessionmaker(tmp_path: Path) -> AsyncIterator[Any]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'hotreload.sqlite3'}")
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


async def _deliver(
    client: httpx.AsyncClient,
    project_id: str,
    secret: str,
    *,
    head: str,
    action: str = "synchronize",
) -> httpx.Response:
    body = json.dumps(
        {
            "action": action,
            "repository": {"id": 77000, "full_name": "octocat/demo"},
            "pull_request": {"number": 7, "head": {"sha": head}},
        }
    ).encode()
    import hashlib
    import hmac as hmac_module

    signature = "sha256=" + hmac_module.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return await client.post(
        f"/api/webhooks/github/{project_id}",
        content=body,
        headers={"X-Hub-Signature-256": signature, "X-GitHub-Event": "pull_request"},
    )


async def _wait_running(app: Any, task_id: uuid.UUID) -> None:
    for _ in range(200):
        task = await app.state.tasks.get(task_id)
        if task is not None and task.state is TaskState.RUNNING:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("任务未进入 running")


def _github_handler(heads: dict[str, str], base_sha: str) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/pulls/7"):
            return httpx.Response(
                200,
                json={
                    "number": 7,
                    "base": {"sha": base_sha, "ref": "main"},
                    "head": {"sha": heads["current"]},
                    "changed_files": 1,
                },
            )
        if "/compare/" in request.url.path:
            return httpx.Response(200, json={"merge_base_commit": {"sha": base_sha}})
        return httpx.Response(404)

    return handler


async def _setup_app(
    tmp_path: Path,
    sessionmaker: Any,
    settings: Settings,
    model: Any,
    origin: Path,
    base_sha: str,
    heads: dict[str, str],
) -> tuple[Any, httpx.AsyncClient]:
    from code_review.ingestion.github import GitHubClient

    def client_factory(token: str | None = None) -> GitHubClient:
        return GitHubClient(
            httpx.AsyncClient(transport=httpx.MockTransport(_github_handler(heads, base_sha)))
        )

    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        repository_verifier=FakeVerifier(),
        review_engine=ReviewEngine(model, prompts=_library(tmp_path)),
        snapshot_remote_base=f"file://{tmp_path}",
        github_client_factory=client_factory,
        checkout_root=tmp_path / "runtime" / "repos",
    )
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return app, client


async def _bootstrap(client: httpx.AsyncClient) -> tuple[dict[str, str], str, str]:
    owner = await _register(client, "owner@example.com")
    created = await client.post("/api/projects", json={"name": "演示项目"}, headers=owner)
    project_id = created.json()["id"]
    linked = await client.put(
        f"/api/projects/{project_id}/repository",
        json={"repository": {"owner": "octocat", "repo": "demo"}, "credentials": {}},
        headers=owner,
    )
    assert linked.status_code == 200, linked.text
    secret_response = await client.post(f"/api/projects/{project_id}/webhook/secret", headers=owner)
    secret = str(secret_response.json()["secret"])
    return owner, project_id, secret


async def test_running_webhook_task_absorbs_new_head_end_to_end(
    tmp_path: Path, sessionmaker: Any, settings: Settings
) -> None:
    origin, base_sha, head_a, head_b = _pr_repo(tmp_path)
    release = asyncio.Event()
    model = ReloadBlockingModel(release, _findings_payload())
    heads = {"current": head_a}
    app, client = await _setup_app(
        tmp_path, sessionmaker, settings, model, origin, base_sha, heads
    )
    async with client:
        owner, project_id, secret = await _bootstrap(client)
        delivered = await _deliver(client, project_id, secret, head=head_a)
        assert delivered.status_code == 200 and delivered.json()["accepted"] is True
        task_id = uuid.UUID(delivered.json()["task_id"])

        run_task = asyncio.create_task(app.state.review_worker.run_once())
        await _wait_running(app, task_id)

        absorbed = await _deliver(client, project_id, secret, head=head_b)
        assert absorbed.status_code == 200
        assert absorbed.json()["deduplicated"] is False
        assert absorbed.json()["task_id"] == str(task_id)

        # fetch/switch 分离落地：应用后每个 Agent 有自己的 worktree（验收 1/2）
        # 轮询到检出文件本身（checkout 完成），避免撞上目录创建的中间态
        wt_file = tmp_path / "runtime" / "repos" / str(task_id) / "wt-security" / "src" / "app.py"
        for _ in range(200):
            if wt_file.exists():
                break
            await asyncio.sleep(0.05)
        assert wt_file.exists(), "per-agent worktree 未创建"
        assert wt_file.read_text(encoding="utf-8").startswith("MARK_A")

        release.set()
        await asyncio.wait_for(run_task, timeout=60)

        task = await app.state.tasks.get(task_id)
        assert task is not None and task.state in (TaskState.COMPLETED, TaskState.PARTIAL)
        assert task.target.version == head_b

        events = await app.state.events.since(task_id, 0)
        changed = [event for event in events if event.event == "target_version_changed"]
        assert changed and changed[0].payload["from"] == head_a
        assert changed[0].payload["to"] == head_b

        results = ResultStore(sessionmaker)
        result = await results.get(task_id)
        assert result is not None
        assert result.version == head_b
        assert len(result.reloads) == 1
        assert result.reloads[0].status == "applied"
        assert [finding.description for finding in result.raw_findings]

        report = await client.get(f"/api/reviews/{task_id}/report.md", headers=owner)
        assert report.status_code == 200
        assert head_b in report.text
        assert "热更新: 1 次" in report.text

        deliveries = (
            await client.get(
                f"/api/projects/{project_id}/webhook/deliveries", headers=owner
            )
        ).json()
        by_head = {item["head_sha"]: item for item in deliveries}
        assert by_head[head_a]["status"] == "accepted"
        assert by_head[head_b]["status"] == "accepted"
        assert by_head[head_a]["task_id"] == str(task_id)

        # 任务结束：整个工作区（blobless 主库 + per-agent worktree + reference）已清理
        checkout_root = tmp_path / "runtime" / "repos" / str(task_id)
        assert not checkout_root.exists() or not any(checkout_root.iterdir())

        tasks_page = await app.state.tasks.list_by_project(
            uuid.UUID(project_id), limit=200, offset=0
        )
        assert len(tasks_page[0]) == 1


async def test_overflow_head_creates_followup_after_success(
    tmp_path: Path, sessionmaker: Any, settings: Settings
) -> None:
    origin, base_sha, head_a, head_b = _pr_repo(tmp_path)
    _git(origin, "checkout", "-q", "-B", "pr-extra", head_b)
    head_c = _commit(origin, "MARK_A = 1\nMARK_B = 2\nMARK_C = 3\n")
    _git(origin, "update-ref", "refs/pull/7/head", head_c)
    release = asyncio.Event()
    second_release = asyncio.Event()
    model = ReloadBlockingModel(release, _findings_payload(), second_release=second_release)
    app, client = await _setup_app(
        tmp_path,
        sessionmaker,
        settings.model_copy(update={"hot_reload_limit": 1}),
        model,
        origin,
        base_sha,
        {"current": head_a},
    )
    async with client:
        _, project_id, secret = await _bootstrap(client)
        delivered = await _deliver(client, project_id, secret, head=head_a)
        task_id = uuid.UUID(delivered.json()["task_id"])
        run_task = asyncio.create_task(app.state.review_worker.run_once())
        await _wait_running(app, task_id)

        # B 应用于轮边界屏障；随后 C 到达，达上限 1 → 溢出
        absorbed_b = await _deliver(client, project_id, secret, head=head_b)
        assert absorbed_b.json()["deduplicated"] is False
        release.set()
        # 等待模型进入第二阶段阻塞点，确保 C 的投递落在 B 已应用之后
        for _ in range(200):
            if model.second_phase_started.is_set():
                break
            await asyncio.sleep(0.05)
        assert model.second_phase_started.is_set()
        overflow_delivery = await _deliver(client, project_id, secret, head=head_c)
        assert overflow_delivery.json()["accepted"] is True
        second_release.set()
        await asyncio.wait_for(run_task, timeout=60)

        task = await app.state.tasks.get(task_id)
        assert task is not None and task.state in (TaskState.COMPLETED, TaskState.PARTIAL)

        tasks = (
            await app.state.tasks.list_by_project(
                uuid.UUID(project_id), limit=200, offset=0
            )
        )[0]
        assert len(tasks) == 2
        followup = next(item for item in tasks if item.id != task_id)
        assert followup.trigger == "webhook"
        assert followup.state is TaskState.QUEUED
        assert followup.target.version == head_c
        assert followup.target.object_key == task.target.object_key


async def test_no_followup_after_failed_task(
    tmp_path: Path, sessionmaker: Any, settings: Settings
) -> None:
    class FailingModel:
        async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
            raise RuntimeError("model unavailable")

    origin, base_sha, head_a, head_b = _pr_repo(tmp_path)
    app, client = await _setup_app(
        tmp_path, sessionmaker, settings, FailingModel(), origin, base_sha, {"current": head_a}
    )
    async with client:
        _, project_id, secret = await _bootstrap(client)
        delivered = await _deliver(client, project_id, secret, head=head_a)
        task_id = uuid.UUID(delivered.json()["task_id"])
        run_task = asyncio.create_task(app.state.review_worker.run_once())
        await asyncio.wait_for(run_task, timeout=60)

        task = await app.state.tasks.get(task_id)
        assert task is not None and task.state is TaskState.FAILED

        # 相同 head 重投：失败任务不构成基线也不复用任务 → 新任务
        again = await _deliver(client, project_id, secret, head=head_a)
        assert again.json()["accepted"] is True
        assert again.json()["task_id"] != str(task_id)
        tasks_page = await app.state.tasks.list_by_project(
            uuid.UUID(project_id), limit=200, offset=0
        )
        assert len(tasks_page[0]) == 2


async def test_pending_before_agents_start_is_applied_without_running_old_head(
    tmp_path: Path, sessionmaker: Any, settings: Settings
) -> None:
    origin, base_sha, head_a, head_b = _pr_repo(tmp_path)
    heads = {"current": head_b}

    class SimpleModel:
        def __init__(self) -> None:
            self.requests: list[ModelRequest] = []

        async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
            self.requests.append(request)
            joined = "\n".join(message.content for message in request.messages)
            if "ARBITRATION-MARKER" in joined:
                return ModelResult(text="")
            return ModelResult(text=_findings_payload(), input_tokens=11, output_tokens=7)

    model = SimpleModel()
    app, client = await _setup_app(
        tmp_path, sessionmaker, settings, model, origin, base_sha, heads
    )
    async with client:
        owner, project_id, secret = await _bootstrap(client)
        # 任务排队期间连续两次变更：head 改写两次，最终以 head_b 领取
        first = await _deliver(client, project_id, secret, head=head_a)
        task_id = first.json()["task_id"]
        mutated = await _deliver(client, project_id, secret, head=head_b)
        assert mutated.json()["task_id"] == task_id

        assert await app.state.review_worker.run_once() is True

        task = await app.state.tasks.get(uuid.UUID(task_id))
        assert task is not None
        assert task.target.version == head_b
        assert task.state in (TaskState.COMPLETED, TaskState.PARTIAL)

        # 快照构建使用钉住的 head：GitHub 元数据返回 head_b，任务正常完成
        events = await app.state.events.since(uuid.UUID(task_id), 0)
        changed = [event for event in events if event.event == "target_version_changed"]
        assert len(changed) == 1
        assert changed[0].payload["from"] == head_a and changed[0].payload["to"] == head_b

        deliveries = (
            await client.get(
                f"/api/projects/{project_id}/webhook/deliveries", headers=owner
            )
        ).json()
        by_head = {item["head_sha"]: item for item in deliveries}
        assert by_head[head_a]["status"] == "superseded"
        assert by_head[head_b]["status"] == "accepted"
        tasks_page = await app.state.tasks.list_by_project(
            uuid.UUID(project_id), limit=200, offset=0
        )
        assert len(tasks_page[0]) == 1


async def test_fetch_failure_keeps_applied_head_and_followup_for_skipped_head(
    tmp_path: Path, sessionmaker: Any, settings: Settings
) -> None:
    """未知 head 的投递：fetch 失败保旧版完成评审，skipped head 成功后补建（验收 9）。"""
    origin, base_sha, head_a, _ = _pr_repo(tmp_path)
    release = asyncio.Event()
    model = ReloadBlockingModel(release, _findings_payload())
    app, client = await _setup_app(
        tmp_path, sessionmaker, settings, model, origin, base_sha, {"current": head_a}
    )
    async with client:
        _, project_id, secret = await _bootstrap(client)
        delivered = await _deliver(client, project_id, secret, head=head_a)
        task_id = uuid.UUID(delivered.json()["task_id"])
        run_task = asyncio.create_task(app.state.review_worker.run_once())
        await _wait_running(app, task_id)

        bogus = "f" * 40
        absorbed = await _deliver(client, project_id, secret, head=bogus)
        assert absorbed.status_code == 200 and absorbed.json()["deduplicated"] is False

        release.set()
        await asyncio.wait_for(run_task, timeout=60)

        task = await app.state.tasks.get(task_id)
        assert task is not None and task.state in (TaskState.COMPLETED, TaskState.PARTIAL)
        assert task.target.version == head_a

        results = ResultStore(sessionmaker)
        result = await results.get(task_id)
        assert result is not None
        assert result.version == head_a  # 保 applied_head 继续
        assert len(result.reloads) == 1
        assert result.reloads[0].status == "failed"
        assert result.reloads[0].to_head == bogus

        tasks = (
            await app.state.tasks.list_by_project(uuid.UUID(project_id), limit=200, offset=0)
        )[0]
        assert len(tasks) == 2
        followup = next(item for item in tasks if item.id != task_id)
        assert followup.trigger == "webhook"
        assert followup.state is TaskState.QUEUED
        assert followup.target.version == bogus
