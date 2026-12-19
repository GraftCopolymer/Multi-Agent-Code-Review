"""定时评审：到期与变更判断、原子登记、分支累积 diff、配置来源与权限。"""

import asyncio
import subprocess
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from structlog.testing import capture_logs

from code_review.api.app import create_app
from code_review.auth.service import User, UserRecord
from code_review.core.env import Settings
from code_review.ingestion.github import GitHubClient
from code_review.ingestion.uploads import UploadStore
from code_review.persistence.db import utcnow
from code_review.persistence.events import EventStore
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import Base, TaskState, TaskStore
from code_review.projects.credentials import RepoCredential, RepositoryLink, RepositoryRef
from code_review.projects.service import ProjectConfig, ProjectRecord, ProjectService
from code_review.review.contracts import AGENT_ORDER, ReviewConfig
from code_review.review.service import ReviewService, SnapshotBuilder
from code_review.triggers.schedules import (
    ScheduleCadence,
    ScheduleRecord,
    ScheduleRunner,
    ScheduleStore,
    ScheduleTarget,
)

T0 = datetime(2026, 12, 19, tzinfo=UTC)
BRANCH = ScheduleTarget(kind="branch", ref="main")
HEAD_A = "a" * 40
HEAD_B = "b" * 40


def _at(hours: float) -> datetime:
    return T0 + timedelta(hours=hours)


class FakeGitHub:
    """提供分支 head、父提交与 compare 的 merge base；可切换为失败。"""

    def __init__(
        self,
        *,
        head: str = HEAD_A,
        parent: str | None = "0" * 40,
        merge_base: str = "0" * 40,
    ) -> None:
        self.head = head
        self.parent = parent
        self.merge_base = merge_base
        self.requests: list[str] = []
        self.fail_with: Exception | None = None
        self.transport = httpx.MockTransport(self._handler)

    def _handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request.url.path)
        if self.fail_with is not None:
            return httpx.Response(503, text="unavailable")
        if request.url.path.endswith("/commits/main"):
            parents = [{"sha": self.parent}] if self.parent is not None else []
            return httpx.Response(200, json={"sha": self.head, "parents": parents})
        if "/compare/" in request.url.path:
            return httpx.Response(200, json={"merge_base_commit": {"sha": self.merge_base}})
        return httpx.Response(404)

    def factory(self, token: str | None = None) -> GitHubClient:
        # 与生产一致：每次工厂调用新建客户端，由调用方用完关闭
        return GitHubClient(httpx.AsyncClient(transport=self.transport))

    async def close(self) -> None:
        return None


async def _user(sessionmaker: Any, email: str) -> User:
    user_id = uuid.uuid4()
    async with sessionmaker() as session:
        session.add(
            UserRecord(
                id=user_id,
                email=email,
                username=email.split("@")[0],
                password_hash="not-used",
                created_at=T0,
            )
        )
        await session.commit()
    return User(id=user_id, email=email, username=email.split("@")[0], created_at=T0)


class World(SimpleNamespace):
    pass


async def _world(tmp_path: Path, github: FakeGitHub) -> World:
    # 文件库 + 独立连接：并发到期时由 SQLite 写锁串行化，与部署形态一致
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'schedules.sqlite3'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)

    owner = await _user(sessionmaker, "owner@example.com")
    projects = ProjectService(sessionmaker)
    project = await projects.create(owner, "演示项目")
    async with sessionmaker() as session:
        await session.execute(
            update(ProjectRecord)
            .where(ProjectRecord.id == project.id)
            .values(
                repository_json=RepositoryLink(
                    owner="octocat", repo="demo", default_branch="main"
                ).model_dump()
            )
        )
        await session.commit()

    tasks = TaskStore(sessionmaker)
    events = EventStore(sessionmaker)
    uploads = UploadStore(tmp_path / "uploads")
    reviews = ReviewService(
        sessionmaker,
        tasks=tasks,
        results=ResultStore(sessionmaker),
        events=events,
        projects=projects,
        uploads=uploads,
        snapshot_builder=SnapshotBuilder(
            uploads=uploads,
            github_client_factory=github.factory,
            checkout_root=tmp_path / "repos",
            remote_base=f"file://{tmp_path}",
        ),
        model_name="test-model",
    )
    schedules = ScheduleStore(sessionmaker, clock=lambda: T0)
    runner = ScheduleRunner(
        schedules=schedules,
        tasks=tasks,
        events=events,
        projects=projects,
        reviews=reviews,
        github_client_factory=github.factory,
    )
    return World(
        engine=engine,
        sessionmaker=sessionmaker,
        owner=owner,
        project=project,
        projects=projects,
        tasks=tasks,
        reviews=reviews,
        schedules=schedules,
        runner=runner,
        github=github,
    )


@pytest.fixture
async def world(tmp_path: Path) -> AsyncIterator[World]:
    github = FakeGitHub()
    result = await _world(tmp_path, github)
    yield result
    await github.close()
    await result.engine.dispose()


async def _enable(
    world: World,
    *,
    cadence: ScheduleCadence | None = None,
    follow: bool = True,
    config: ProjectConfig | None = None,
) -> Any:
    schedule = await world.schedules.create(
        world.project.id,
        world.owner.id,
        target=BRANCH,
        cadence=cadence or ScheduleCadence(type="interval", interval_minutes=120),
        follow_project_config=follow,
        config=config,
    )
    assert schedule.enabled is False
    assert schedule.next_due_at is None
    return await world.schedules.update(schedule.id, enabled=True)


async def _finish(
    tasks: TaskStore, task_id: uuid.UUID, state: TaskState = TaskState.COMPLETED
) -> None:
    assert await tasks.transition(task_id, TaskState.QUEUED, TaskState.RUNNING)
    assert await tasks.transition(task_id, TaskState.RUNNING, state)


async def _task_count(world: World) -> int:
    return len((await world.tasks.list_by_project(world.project.id, limit=200, offset=0))[0])


async def _task(world: World, task_id: uuid.UUID | None) -> Any:
    assert task_id is not None
    task = await world.tasks.get(task_id)
    assert task is not None
    return task


async def test_schedule_creates_only_when_due_and_target_changes(world: World) -> None:
    schedule = await _enable(world)

    assert await world.runner.tick(_at(1)) == []
    assert await _task_count(world) == 0

    due = await world.runner.tick(_at(2))
    assert [(result.disposition, result.due_at) for result in due] == [("created", _at(2))]
    created = await _task(world, due[0].task_id)
    assert created.trigger == "scheduled"
    assert created.source == "branch"
    assert created.requested_by is None
    assert created.project_id == world.project.id
    assert created.target.version == HEAD_A
    # 有完整检出的分支来源可以启用仓库上下文
    assert ReviewConfig.model_validate(created.config_snapshot).context_level == "repository"
    refreshed = await world.schedules.get(schedule.id)
    assert refreshed is not None and refreshed.next_due_at == _at(4)

    await _finish(world.tasks, created.id)
    unchanged = await world.runner.tick(_at(4))
    assert [result.disposition for result in unchanged] == ["skipped_unchanged"]
    assert await _task_count(world) == 1

    world.github.head = HEAD_B
    changed = await world.runner.tick(_at(6))
    assert [(result.disposition, result.due_at) for result in changed] == [("created", _at(6))]
    assert await _task_count(world) == 2
    runs = await world.schedules.list_runs(schedule.id)
    assert [run.disposition for run in runs] == ["created", "skipped_unchanged", "created"]
    assert [run.due_at for run in runs] == [_at(2), _at(4), _at(6)]


async def test_first_due_run_establishes_baseline(world: World) -> None:
    await _enable(world)

    first = await world.runner.tick(_at(2))
    assert [result.disposition for result in first] == ["created"]

    # 失败的评审不构成基线：版本未变也重新评审
    await _finish(world.tasks, first[0].task_id, TaskState.FAILED)
    retried = await world.runner.tick(_at(4))
    assert [result.disposition for result in retried] == ["created"]
    assert retried[0].task_id != first[0].task_id

    # 新任务尚未结束：本周期跳过
    running = await world.runner.tick(_at(6))
    assert [result.disposition for result in running] == ["skipped_running"]

    await _finish(world.tasks, retried[0].task_id)
    settled = await world.runner.tick(_at(8))
    assert [result.disposition for result in settled] == ["skipped_unchanged"]


async def test_concurrent_ticks_create_one_task_per_due_time(world: World) -> None:
    await _enable(world)

    first, second = await asyncio.gather(world.runner.tick(_at(2)), world.runner.tick(_at(2)))

    results = first + second
    assert sorted(result.disposition for result in results) == ["created"]
    assert await _task_count(world) == 1
    schedule = (await world.schedules.list_by_project(world.project.id))[0]
    runs = await world.schedules.list_runs(schedule.id)
    assert len(runs) == 1
    assert schedule.next_due_at == _at(4)


async def test_version_lookup_failure_does_not_advance_baseline(world: World) -> None:
    schedule = await _enable(world)
    world.github.fail_with = RuntimeError("down")

    failed = await world.runner.tick(_at(2))
    assert [result.disposition for result in failed] == ["baseline_error"]
    assert "503" in (failed[0].detail or "")
    assert failed[0].task_id is None
    assert await _task_count(world) == 0
    refreshed = await world.schedules.get(schedule.id)
    assert refreshed is not None and refreshed.next_due_at == _at(4)

    world.github.fail_with = None
    recovered = await world.runner.tick(_at(4))
    assert [result.disposition for result in recovered] == ["created"]


async def test_running_task_blocks_next_due_with_reason(world: World) -> None:
    schedule = await _enable(world)
    first = await world.runner.tick(_at(2))
    world.github.head = HEAD_B

    with capture_logs() as logs:
        blocked = await world.runner.tick(_at(4))

    assert [(result.disposition, result.task_id) for result in blocked] == [
        ("skipped_running", first[0].task_id)
    ]
    assert await _task_count(world) == 1
    assert any(
        entry.get("event") == "schedule_run_skipped"
        and "尚未结束" in entry.get("reason", "")
        and entry.get("schedule_id") == str(schedule.id)
        for entry in logs
    )
    runs = await world.schedules.list_runs(schedule.id)
    assert runs[-1].disposition == "skipped_running"
    assert "尚未结束" in (runs[-1].detail or "")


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


def _origin(tmp_path: Path) -> tuple[Path, list[str]]:
    origin = tmp_path / "octocat" / "demo.git"
    origin.mkdir(parents=True)
    _git(origin, "init", "-q", "-b", "main")
    shas = [
        _commit(origin, "MARK_C1 = 1\n"),
        _commit(origin, "MARK_C1 = 1\nMARK_C2 = 2\n"),
        _commit(origin, "MARK_C1 = 1\nMARK_C2 = 2\nMARK_C3 = 3\n"),
        _commit(origin, "MARK_C1 = 1\nMARK_C2 = 2\nMARK_C3 = 3\nMARK_C4 = 4\n"),
    ]
    _git(origin, "config", "uploadpack.allowFilter", "true")
    _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    return origin, shas


async def _snapshot_text(world: World, task_id: uuid.UUID | None) -> str:
    snapshot, checkout = await world.reviews.build_snapshot(await _task(world, task_id))
    world.reviews.release_snapshot(checkout)
    return str(snapshot.raw_input)


async def test_branch_target_reviews_cumulative_diff_and_supports_repository_context(
    tmp_path: Path,
) -> None:
    origin, (c1, c2, c3, c4) = _origin(tmp_path)
    github = FakeGitHub(head=c2, parent=c1, merge_base=c1)
    world = await _world(tmp_path, github)
    try:
        await _enable(world)

        # 首跑没有基线：评审父提交到 HEAD 的一次提交
        first = await world.runner.tick(_at(2))
        task = await _task(world, first[0].task_id)
        assert task.input_json == {
            "branch": "main",
            "repository": "octocat/demo",
            "base_sha": c1,
            "head_sha": c2,
        }
        text = await _snapshot_text(world, task.id)
        assert "MARK_C2" in text and "MARK_C3" not in text
        assert not any("/compare/" in path for path in github.requests)
        await _finish(world.tasks, task.id)

        # 两次推送之间跳过一个周期：覆盖上次评审之后的全部变更，基线取 compare 的公共祖先
        github.head, github.parent, github.merge_base = c4, c3, c2
        second = await world.runner.tick(_at(4))
        accumulated = await _task(world, second[0].task_id)
        assert accumulated.input_json is not None
        assert (accumulated.input_json["base_sha"], accumulated.input_json["head_sha"]) == (c2, c4)
        text = await _snapshot_text(world, accumulated.id)
        assert "MARK_C3" in text and "MARK_C4" in text and "+MARK_C2" not in text
        assert any(f"/compare/{c2}...{c4}" in path for path in github.requests)
        await _finish(world.tasks, accumulated.id)

        # force push：main 被改写为 c1 → c5，上次评审的 c4 不再是祖先，
        # 基线取 compare 给出的公共祖先 c1，仍能得到有意义的 diff
        _git(origin, "checkout", "-q", "-B", "main", c1)
        c5 = _commit(origin, "MARK_C5 = 5\n")
        github.head, github.parent, github.merge_base = c5, c1, c1
        third = await world.runner.tick(_at(6))
        rebased = await _task(world, third[0].task_id)
        assert rebased.input_json is not None
        assert (rebased.input_json["base_sha"], rebased.input_json["head_sha"]) == (c1, c5)
        text = await _snapshot_text(world, rebased.id)
        assert "+MARK_C5" in text and "MARK_C2" not in text
        assert any(f"/compare/{c4}...{c5}" in path for path in github.requests)
    finally:
        await github.close()
        await world.engine.dispose()


async def test_single_commit_branch_reports_baseline_error(tmp_path: Path) -> None:
    github = FakeGitHub(parent=None)
    world = await _world(tmp_path, github)
    try:
        schedule = await _enable(world)

        failed = await world.runner.tick(_at(2))

        assert [result.disposition for result in failed] == ["baseline_error"]
        assert "只有一个提交" in (failed[0].detail or "")
        assert await _task_count(world) == 0
        refreshed = await world.schedules.get(schedule.id)
        assert refreshed is not None and refreshed.next_due_at == _at(4)
    finally:
        await github.close()
        await world.engine.dispose()


def test_cadence_validation_and_next_due_roll_forward() -> None:
    with pytest.raises(ValidationError):
        ScheduleCadence(type="interval", interval_minutes=119)
    with pytest.raises(ValidationError):
        ScheduleCadence(type="daily", time="9am")
    with pytest.raises(ValidationError):
        ScheduleCadence(type="weekly", time="09:00")
    with pytest.raises(ValidationError):
        ScheduleCadence(type="daily", time="09:00", interval_minutes=120)
    with pytest.raises(ValidationError):
        ScheduleCadence(type="weekly", time="09:00", weekday=7)

    interval = ScheduleCadence(type="interval", interval_minutes=120)
    assert interval.next_due(after=T0, now=T0, timezone="UTC") == _at(2)
    # 停机 5 小时后恢复：不补跑错过的两个时点，直接落到未来的下一个
    assert interval.next_due(after=T0, now=_at(5.01), timezone="UTC") == _at(6)

    daily = ScheduleCadence(type="daily", time="09:00")
    shanghai = "Asia/Shanghai"
    # 00:30（+08）→ 当天 09:00（+08）= 01:00 UTC
    assert daily.next_due(after=_at(-7.5), now=_at(-7.5), timezone=shanghai) == _at(1)
    # 恰在 09:00（+08）→ 次日
    assert daily.next_due(after=_at(1), now=_at(1), timezone=shanghai) == _at(25)
    # 停机到次日 10:00（+08）→ 第三天 09:00（+08）
    assert daily.next_due(after=_at(1), now=_at(26), timezone=shanghai) == _at(49)

    weekly = ScheduleCadence(type="weekly", time="09:00", weekday=0)
    # 2026-12-19 是周六 → 下周一 09:00（+08）= 12-21 01:00 UTC
    assert weekly.next_due(after=T0, now=T0, timezone=shanghai) == _at(49)


async def test_follow_project_config_resolves_live_while_snapshot_stays_fixed(
    world: World,
) -> None:
    following = await _enable(world, follow=True)
    fixed = await _enable(world, follow=False, config=ProjectConfig())

    # 两个计划创建后，项目关闭了性能维度
    await world.projects.update_config(
        world.owner.id,
        world.project.id,
        ProjectConfig(enabled_agents=["security", "logic_boundary", "conformance"]),
    )

    results = await world.runner.tick(_at(2))
    assert sorted(result.disposition for result in results) == ["created", "created"]
    configs = {
        result.schedule_id: ReviewConfig.model_validate(
            (await _task(world, result.task_id)).config_snapshot
        )
        for result in results
    }
    assert configs[following.id].enabled_agents == frozenset(
        {AGENT_ORDER[0], AGENT_ORDER[1], AGENT_ORDER[3]}
    )
    assert configs[fixed.id].enabled_agents == frozenset(AGENT_ORDER)

    # 修改计划的配置副本不影响项目配置
    await world.schedules.update(
        fixed.id, config=ProjectConfig(enabled_agents=["security"])
    )
    detail = await world.projects.get(world.owner.id, world.project.id)
    assert detail.config.enabled_agents == ["security", "logic_boundary", "conformance"]
    stored = await world.schedules.get(fixed.id)
    assert stored is not None and stored.config is not None
    assert stored.config.enabled_agents == ["security"]


class FakeMail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        self.sent.append((email, code, purpose))


class FakeVerifier:
    async def verify(self, ref: RepositoryRef, credentials: RepoCredential) -> RepositoryLink:
        return RepositoryLink(owner=ref.owner, repo=ref.repo, default_branch="main")


async def _register(client: httpx.AsyncClient, email: str) -> dict[str, str]:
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


async def test_schedule_api_permissions_and_default_disabled(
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
        project_id = (
            await client.post("/api/projects", json={"name": "演示项目"}, headers=owner)
        ).json()["id"]
        linked = await client.put(
            f"/api/projects/{project_id}/repository",
            json={"repository": {"owner": "octocat", "repo": "demo"}, "credentials": {}},
            headers=owner,
        )
        assert linked.status_code == 200, linked.text
        invited = await client.post(
            f"/api/projects/{project_id}/invites", json={"role": "member"}, headers=owner
        )
        joined = await client.post(
            "/api/invites/redeem", json={"token": invited.json()["token"]}, headers=member
        )
        assert joined.status_code == 200

        base = f"/api/projects/{project_id}/review-schedules"
        cadence = {"type": "interval", "interval_minutes": 120}

        too_short = await client.post(
            base,
            json={"cadence": {"type": "interval", "interval_minutes": 60}},
            headers=owner,
        )
        assert too_short.status_code == 422
        denied = await client.post(base, json={"cadence": cadence}, headers=member)
        assert denied.status_code == 403

        response = await client.post(base, json={"cadence": cadence}, headers=owner)
        assert response.status_code == 200, response.text
        schedule = response.json()
        assert schedule["enabled"] is False
        assert schedule["next_due_at"] is None
        assert schedule["target"] == {"kind": "branch", "ref": "main"}
        assert schedule["follow_project_config"] is True
        assert schedule["config"] is None
        assert schedule["timezone"] == "Asia/Shanghai"

        listed = await client.get(base, headers=member)
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()] == [schedule["id"]]

        enabled = await client.patch(
            f"{base}/{schedule['id']}", json={"enabled": True}, headers=owner
        )
        assert enabled.status_code == 200, enabled.text
        assert enabled.json()["enabled"] is True
        assert enabled.json()["next_due_at"] is not None

        runs = await client.get(f"{base}/{schedule['id']}/runs", headers=member)
        assert runs.status_code == 200 and runs.json() == []

        forbidden = await client.patch(
            f"{base}/{schedule['id']}", json={"enabled": False}, headers=member
        )
        assert forbidden.status_code == 403

        removed = await client.delete(f"{base}/{schedule['id']}", headers=owner)
        assert removed.status_code == 200
        assert (await client.get(base, headers=owner)).json() == []


async def test_scheduler_loop_runs_in_app_lifespan(
    sessionmaker: Any, settings: Settings
) -> None:
    github = FakeGitHub()
    app = create_app(
        settings,
        sessionmaker=sessionmaker,
        mail=FakeMail(),
        repository_verifier=FakeVerifier(),
        run_scheduler_loop=True,
        schedule_tick_seconds=0.05,
        github_client_factory=github.factory,
    )
    try:
        async with app.router.lifespan_context(app):
            owner = await _user(sessionmaker, "loop@example.com")
            project = await app.state.projects.create(owner, "演示项目")
            schedules = app.state.schedules
            schedule = await schedules.create(
                project.id,
                owner.id,
                target=BRANCH,
                cadence=ScheduleCadence(type="interval", interval_minutes=120),
            )
            # 项目未关联仓库且目标不是缺省推导：到期后版本解析失败被记录为可观察结果
            await schedules.update(schedule.id, enabled=True)
            async with sessionmaker() as session:
                await session.execute(
                    update(ScheduleRecord)
                    .where(ScheduleRecord.id == schedule.id)
                    .values(next_due_at=utcnow() - timedelta(seconds=1))
                )
                await session.commit()

            runs: list[Any] = []
            for _ in range(400):
                runs = await schedules.list_runs(schedule.id)
                if runs:
                    break
                await asyncio.sleep(0.05)
            assert runs and runs[0].disposition == "baseline_error"
            assert "仓库" in (runs[0].detail or "")
    finally:
        await github.close()
