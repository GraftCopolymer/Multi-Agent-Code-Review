import uuid
from datetime import UTC
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from code_review.persistence.results import ResultStore, ResultWriteError
from code_review.persistence.tasks import TaskStore
from code_review.review.contracts import (
    Conclusion,
    Coverage,
    ReviewConfig,
    ReviewDraft,
    ReviewResult,
    ReviewTarget,
    TaskState,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _migrate(db_path: Path) -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(config, "head")


def _make_stores(db_path: Path) -> tuple[TaskStore, ResultStore, AsyncEngine]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    return TaskStore(sessionmaker), ResultStore(sessionmaker), engine


def _draft() -> ReviewDraft:
    return ReviewDraft(
        project_id=uuid.uuid4(),
        trigger="manual",
        source="github_pr",
        target=ReviewTarget(
            kind="pull_request",
            object_key="https://github.com/octocat/demo/pull/1347",
            version="head456",
        ),
        config_snapshot=ReviewConfig(model="test-model").model_dump(mode="json"),
    )


def _result() -> ReviewResult:
    return ReviewResult(
        state="completed",
        version="head456",
        coverage=Coverage(complete=True, attempted=(), succeeded=(), failed=()),
        conclusion=Conclusion(verdict="green", rationale="ok"),
    )


async def test_result_round_trip_and_terminal_state(tmp_path: Path) -> None:
    db_path = tmp_path / "review.sqlite3"
    _migrate(db_path)
    tasks, results, engine = _make_stores(db_path)
    task = await tasks.create(_draft())
    assert await tasks.transition(task.id, TaskState.QUEUED, TaskState.RUNNING) is True

    await results.save(task.id, _result())

    loaded_task = await tasks.get(task.id)
    loaded_result = await results.get(task.id)
    await engine.dispose()

    assert loaded_task is not None
    assert loaded_task.state.value == "completed"
    assert loaded_task.ended_at is not None
    assert loaded_task.ended_at.tzinfo is UTC
    assert loaded_result is not None
    assert loaded_result.version == "head456"


async def test_late_write_after_terminal_state_is_rejected(tmp_path: Path) -> None:
    db_path = tmp_path / "review.sqlite3"
    _migrate(db_path)
    tasks, results, engine = _make_stores(db_path)
    task = await tasks.create(_draft())
    await tasks.transition(task.id, TaskState.QUEUED, TaskState.RUNNING)
    await results.save(task.id, _result())

    with pytest.raises(ResultWriteError):
        await results.save(task.id, _result())
    await engine.dispose()


async def test_write_without_running_state_is_rejected(tmp_path: Path) -> None:
    db_path = tmp_path / "review.sqlite3"
    _migrate(db_path)
    tasks, results, engine = _make_stores(db_path)
    task = await tasks.create(_draft())

    with pytest.raises(ResultWriteError):
        await results.save(task.id, _result())

    loaded = await tasks.get(task.id)
    await engine.dispose()
    assert loaded is not None
    assert loaded.state.value == "queued"
    assert await results.get(task.id) is None
