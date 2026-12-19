"""GitHub Webhook：验签、去重幂等、排队任务改写与 secret 管理。"""

import asyncio
import hashlib
import hmac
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
from code_review.ingestion.github import canonical_pr_url
from code_review.persistence.tasks import Base, TaskState, TaskStore
from code_review.review.contracts import ReviewDraft, ReviewTarget

HEAD_A = "a" * 40
HEAD_B = "b" * 40
REPO_ID = 77000
PR_NUMBER = 1347
PR_URL = f"https://github.com/octocat/demo/pull/{PR_NUMBER}"


def _sign(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _payload(
    *,
    action: str = "opened",
    head: str = HEAD_A,
    pr_number: int = PR_NUMBER,
    full_name: str = "octocat/demo",
    repo_id: int = REPO_ID,
) -> bytes:
    return json.dumps(
        {
            "action": action,
            "repository": {"id": repo_id, "full_name": full_name},
            "pull_request": {"number": pr_number, "head": {"sha": head}},
        }
    ).encode()


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


class FakeVerifier:
    async def verify(self, ref: Any, credentials: Any) -> Any:
        from code_review.projects.credentials import RepositoryLink

        return RepositoryLink(owner=ref.owner, repo=ref.repo, default_branch="main")


@pytest.fixture
def fernet_key() -> str:
    from cryptography.fernet import Fernet

    return Fernet.generate_key().decode()


@pytest.fixture
def settings(fernet_key: str) -> Settings:
    return Settings(
        llm_api_key=SecretStr("test-secret-key"),
        llm_base_url="https://models.test/v1",
        llm_model_name="test-model",
        low_severity_green_limit=3,
        repo_credential_key=SecretStr(fernet_key),
    )


@pytest.fixture
async def sessionmaker() -> AsyncIterator[Any]:
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    await engine.dispose()


@pytest.fixture
async def sessionmaker_file(tmp_path: Any) -> AsyncIterator[Any]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'webhook.sqlite3'}")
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


async def _project_with_repo(client: httpx.AsyncClient, owner_headers: dict[str, str]) -> str:
    created = await client.post("/api/projects", json={"name": "演示项目"}, headers=owner_headers)
    project_id: str = str(created.json()["id"])
    linked = await client.put(
        f"/api/projects/{project_id}/repository",
        json={"repository": {"owner": "octocat", "repo": "demo"}, "credentials": {}},
        headers=owner_headers,
    )
    assert linked.status_code == 200, linked.text
    return project_id


async def _enable_webhook(
    client: httpx.AsyncClient, project_id: str, owner_headers: dict[str, str]
) -> str:
    response = await client.post(
        f"/api/projects/{project_id}/webhook/secret", headers=owner_headers
    )
    assert response.status_code == 200, response.text
    secret: str = str(response.json()["secret"])
    return secret


async def _deliver(
    client: httpx.AsyncClient,
    project_id: str,
    *,
    secret: str | None,
    body: bytes | None = None,
    event: str = "pull_request",
) -> httpx.Response:
    body = _payload() if body is None else body
    headers = {"X-GitHub-Event": event, "X-GitHub-Delivery": "delivery-1"}
    if secret is not None:
        headers["X-Hub-Signature-256"] = _sign(secret, body)
    return await client.post(f"/api/webhooks/github/{project_id}", content=body, headers=headers)


async def _manual_completed_review(sessionmaker: Any, project_id: Any, head: str) -> Any:
    tasks = TaskStore(sessionmaker)
    draft = ReviewDraft(
        project_id=project_id,
        requested_by=None,
        trigger="manual",
        source="pull_request",
        target=ReviewTarget(kind="pull_request", object_key=canonical_pr_url(PR_URL), version=head),
        config_snapshot={"model": "test-model"},
    )
    task = await tasks.create(draft)
    assert await tasks.transition(task.id, TaskState.QUEUED, TaskState.RUNNING)
    assert await tasks.transition(task.id, TaskState.RUNNING, TaskState.COMPLETED)
    return task.id


async def test_valid_pr_event_enqueues_pinned_review(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings, sessionmaker=sessionmaker, mail=FakeMail(), repository_verifier=FakeVerifier()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        project_id = await _project_with_repo(client, owner)
        secret = await _enable_webhook(client, project_id, owner)

        response = await _deliver(client, project_id, secret=secret)

        assert response.status_code == 200, response.text
        result = response.json()
        assert result == {
            "accepted": True,
            "deduplicated": False,
            "task_id": result["task_id"],
        }
        assert result["task_id"] is not None
        task = await app.state.tasks.get(__import__("uuid").UUID(result["task_id"]))
        assert task is not None
        assert task.trigger == "webhook"
        assert task.source == "pull_request"
        assert task.requested_by is None
        assert task.project_id is not None
        assert task.state is TaskState.QUEUED
        assert task.target.version == HEAD_A
        assert task.target.object_key == canonical_pr_url(PR_URL)
        assert task.input_json == {"pull_request": PR_URL}

        # secret 管理接口：明文只在生成时返回一次，列表只给投递记录
        info = await client.get(f"/api/projects/{project_id}/webhook", headers=owner)
        assert info.status_code == 200
        assert info.json()["enabled"] is True
        assert info.json()["callback_path"] == f"/api/webhooks/github/{project_id}"
        deliveries = await client.get(
            f"/api/projects/{project_id}/webhook/deliveries", headers=owner
        )
        assert deliveries.status_code == 200
        assert len(deliveries.json()) == 1
        record = deliveries.json()[0]
        assert record["status"] == "accepted"
        assert record["head_sha"] == HEAD_A
        assert record["task_id"] == result["task_id"]


async def test_untrusted_delivery_cannot_create_task(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings, sessionmaker=sessionmaker, mail=FakeMail(), repository_verifier=FakeVerifier()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        project_id = await _project_with_repo(client, owner)
        secret = await _enable_webhook(client, project_id, owner)

        bad_signature = await client.post(
            f"/api/webhooks/github/{project_id}",
            content=_payload(),
            headers={"X-Hub-Signature-256": "sha256=" + "0" * 64},
        )
        assert bad_signature.status_code == 403

        missing_signature = await client.post(
            f"/api/webhooks/github/{project_id}", content=_payload()
        )
        assert missing_signature.status_code == 403

        mismatched = await _deliver(
            client,
            project_id,
            secret=secret,
            body=_payload(full_name="octocat/other"),
        )
        assert mismatched.status_code == 403

        # 重置 secret 后旧 secret 立即失效
        rotated = await client.post(
            f"/api/projects/{project_id}/webhook/secret", headers=owner
        )
        assert rotated.status_code == 200
        stale = await _deliver(client, project_id, secret=secret)
        assert stale.status_code == 403
        fresh = await _deliver(client, project_id, secret=str(rotated.json()["secret"]))
        assert fresh.status_code == 200 and fresh.json()["accepted"] is True

        # 停用（删除 secret）后不再创建任务
        disabled = await client.delete(
            f"/api/projects/{project_id}/webhook/secret", headers=owner
        )
        assert disabled.status_code == 200
        after = await _deliver(client, project_id, secret=str(rotated.json()["secret"]))
        assert after.status_code == 403
        info = await client.get(f"/api/projects/{project_id}/webhook", headers=owner)
        assert info.json()["enabled"] is False

        assert len((await app.state.tasks.list_by_project(
            uuid.UUID(project_id), limit=200, offset=0
        ))[0]) == 1


async def test_duplicate_delivery_and_same_pr_commit_are_idempotent(
    tmp_path: Any, sessionmaker_file: Any, settings: Settings
) -> None:
    app = create_app(
        settings,
        sessionmaker=sessionmaker_file,
        mail=FakeMail(),
        repository_verifier=FakeVerifier(),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        project_id = await _project_with_repo(client, owner)
        secret = await _enable_webhook(client, project_id, owner)

        first, second = await asyncio.gather(
            _deliver(client, project_id, secret=secret),
            _deliver(client, project_id, secret=secret),
        )

        assert first.status_code == 200 and second.status_code == 200
        results = [first.json(), second.json()]
        created = [item for item in results if not item["deduplicated"]]
        deduplicated = [item for item in results if item["deduplicated"]]
        assert len(created) == 1 and len(deduplicated) == 1
        assert created[0]["task_id"] == deduplicated[0]["task_id"]
        assert len((await app.state.tasks.list_by_project(
            uuid.UUID(project_id), limit=200, offset=0
        ))[0]) == 1

        # 新提交且任务仍在排队 → 改写排队任务的评审版本（决策 Q11），不新建
        new_head = await _deliver(
            client,
            project_id,
            secret=secret,
            body=_payload(action="synchronize", head=HEAD_B),
        )
        assert new_head.status_code == 200
        assert new_head.json()["deduplicated"] is False
        assert new_head.json()["task_id"] == created[0]["task_id"]
        task = await app.state.tasks.get(__import__("uuid").UUID(created[0]["task_id"]))
        assert task is not None and task.target.version == HEAD_B
        assert len((await app.state.tasks.list_by_project(
            uuid.UUID(project_id), limit=200, offset=0
        ))[0]) == 1


async def test_unhandled_event_returns_without_queueing(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings, sessionmaker=sessionmaker, mail=FakeMail(), repository_verifier=FakeVerifier()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        project_id = await _project_with_repo(client, owner)
        secret = await _enable_webhook(client, project_id, owner)

        other_event = await _deliver(
            client, project_id, secret=secret, event="push", body=_payload(action="opened")
        )
        assert other_event.status_code == 200
        assert other_event.json() == {"accepted": False, "deduplicated": False, "task_id": None}

        closed = await _deliver(
            client, project_id, secret=secret, body=_payload(action="closed")
        )
        assert closed.status_code == 200
        assert closed.json()["accepted"] is False

        malformed = await _deliver(
            client,
            project_id,
            secret=secret,
            body=json.dumps({"action": "opened"}).encode(),
        )
        assert malformed.status_code == 200
        assert malformed.json()["accepted"] is False

        assert len((await app.state.tasks.list_by_project(
            uuid.UUID(project_id), limit=200, offset=0
        ))[0]) == 0
        deliveries = await client.get(
            f"/api/projects/{project_id}/webhook/deliveries", headers=owner
        )
        assert deliveries.json() == []


async def test_event_rewrites_queued_webhook_task_head(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings, sessionmaker=sessionmaker, mail=FakeMail(), repository_verifier=FakeVerifier()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        project_id = await _project_with_repo(client, owner)
        secret = await _enable_webhook(client, project_id, owner)

        initial = await _deliver(client, project_id, secret=secret)
        task_id = initial.json()["task_id"]

        updated = await _deliver(
            client,
            project_id,
            secret=secret,
            body=_payload(action="synchronize", head=HEAD_B),
        )

        assert updated.status_code == 200
        result = updated.json()
        assert result["accepted"] is True and result["deduplicated"] is False
        assert result["task_id"] == task_id
        task = await app.state.tasks.get(__import__("uuid").UUID(task_id))
        assert task is not None and task.target.version == HEAD_B
        assert task.state is TaskState.QUEUED
        assert len((await app.state.tasks.list_by_project(
            uuid.UUID(project_id), limit=200, offset=0
        ))[0]) == 1

        events = await app.state.events.since(__import__("uuid").UUID(task_id), 0)
        changed = [event for event in events if event.event == "target_version_changed"]
        assert changed and changed[0].payload["from"] == HEAD_A
        assert changed[0].payload["to"] == HEAD_B

        deliveries = (
            await client.get(f"/api/projects/{project_id}/webhook/deliveries", headers=owner)
        ).json()
        by_head = {item["head_sha"]: item for item in deliveries}
        assert by_head[HEAD_A]["status"] == "superseded"
        assert by_head[HEAD_A]["task_id"] == task_id
        assert by_head[HEAD_B]["status"] == "accepted"
        assert by_head[HEAD_B]["task_id"] == task_id


async def test_same_head_already_reviewed_by_manual_task_is_deduplicated(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings, sessionmaker=sessionmaker, mail=FakeMail(), repository_verifier=FakeVerifier()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        project_id = await _project_with_repo(client, owner)
        secret = await _enable_webhook(client, project_id, owner)
        manual_task_id = await _manual_completed_review(
            sessionmaker, __import__("uuid").UUID(project_id), HEAD_A
        )

        response = await _deliver(client, project_id, secret=secret)

        assert response.status_code == 200
        result = response.json()
        assert result == {
            "accepted": True,
            "deduplicated": True,
            "task_id": str(manual_task_id),
        }
        assert len((await app.state.tasks.list_by_project(
            uuid.UUID(project_id), limit=200, offset=0
        ))[0]) == 1
        deliveries = (
            await client.get(f"/api/projects/{project_id}/webhook/deliveries", headers=owner)
        ).json()
        assert [item["status"] for item in deliveries] == ["deduplicated"]


async def test_webhook_management_requires_role(
    sessionmaker: Any, settings: Settings
) -> None:
    app = create_app(
        settings, sessionmaker=sessionmaker, mail=FakeMail(), repository_verifier=FakeVerifier()
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        owner = await _register(client, "owner@example.com")
        member = await _register(client, "member@example.com")
        project_id = await _project_with_repo(client, owner)
        invited = await client.post(
            f"/api/projects/{project_id}/invites", json={"role": "member"}, headers=owner
        )
        joined = await client.post(
            "/api/invites/redeem", json={"token": invited.json()["token"]}, headers=member
        )
        assert joined.status_code == 200

        denied = await client.post(
            f"/api/projects/{project_id}/webhook/secret", headers=member
        )
        assert denied.status_code == 403
        readable = await client.get(f"/api/projects/{project_id}/webhook", headers=member)
        assert readable.status_code == 200
        assert readable.json()["enabled"] is False
