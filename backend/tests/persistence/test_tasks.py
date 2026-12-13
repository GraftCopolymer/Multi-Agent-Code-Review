import asyncio
import uuid
from datetime import UTC
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from code_review.persistence.tasks import TaskStore
from code_review.review.contracts import ReviewDraft, ReviewTarget, TaskState

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _migrate(db_path: Path) -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(config, "head")


def _make_store(db_path: Path) -> tuple[TaskStore, AsyncEngine]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    store = TaskStore(async_sessionmaker(engine, expire_on_commit=False))
    return store, engine


def _draft() -> ReviewDraft:
    return ReviewDraft(
        project_id=uuid.uuid4(),
        trigger="manual",
        source="github_pr",
        target=ReviewTarget(
            kind="pull_request",
            object_key="https://github.com/octocat/Hello-World/pull/1347",
            version="head-1",
        ),
        config_snapshot={"model": "test-model", "agents": {"security": True}},
    )


async def test_task_migration_and_round_trip(tmp_path: Path) -> None:
    db_path = tmp_path / "review.sqlite3"
    _migrate(db_path)
    store, engine = _make_store(db_path)
    draft = _draft()
    task = await store.create(draft)
    await engine.dispose()

    store2, engine2 = _make_store(db_path)
    loaded = await store2.get(task.id)
    await engine2.dispose()

    assert loaded is not None
    assert loaded.id == task.id
    assert loaded.state is TaskState.QUEUED
    assert loaded.trigger == "manual"
    assert loaded.source == "github_pr"
    assert loaded.target == draft.target
    assert loaded.target.version == "head-1"
    assert loaded.config_snapshot == draft.config_snapshot
    assert loaded.project_id == draft.project_id
    assert loaded.requested_by is None
    assert loaded.started_at is None
    assert loaded.ended_at is None


async def test_only_one_worker_claims_a_task(tmp_path: Path) -> None:
    db_path = tmp_path / "review.sqlite3"
    _migrate(db_path)
    store, engine = _make_store(db_path)
    task = await store.create(_draft())
    results = await asyncio.gather(
        store.transition(task.id, TaskState.QUEUED, TaskState.RUNNING),
        store.transition(task.id, TaskState.QUEUED, TaskState.RUNNING),
    )
    await engine.dispose()
    assert results.count(True) == 1


async def test_terminal_status_is_immutable(tmp_path: Path) -> None:
    db_path = tmp_path / "review.sqlite3"
    _migrate(db_path)
    store, engine = _make_store(db_path)
    task = await store.create(_draft())
    assert await store.transition(task.id, TaskState.QUEUED, TaskState.RUNNING) is True
    assert await store.transition(task.id, TaskState.RUNNING, TaskState.COMPLETED) is True
    assert await store.transition(task.id, TaskState.COMPLETED, TaskState.RUNNING) is False
    loaded = await store.get(task.id)
    await engine.dispose()
    assert loaded is not None
    assert loaded.state is TaskState.COMPLETED
    assert loaded.started_at is not None
    assert loaded.ended_at is not None
    assert loaded.started_at.tzinfo is UTC
    assert loaded.ended_at.tzinfo is UTC


def test_draft_requires_an_owner() -> None:
    target = ReviewTarget(kind="snippet", object_key="pasted-snippet", version="inline-1")
    with pytest.raises(ValidationError):
        ReviewDraft(trigger="quick", source="snippet", target=target, config_snapshot={})
    project_and_user = ReviewDraft(
        project_id=uuid.uuid4(),
        requested_by=uuid.uuid4(),
        trigger="manual",
        source="snippet",
        target=target,
        config_snapshot={},
    )
    assert project_and_user.project_id is not None
    assert project_and_user.requested_by is not None
