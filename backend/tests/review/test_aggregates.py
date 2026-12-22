"""聚合任务视图：跨项目任务 ∪ 快速评审，筛选与逐 Agent 进度。"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.persistence.events import EventStore
from code_review.persistence.results import ResultStore
from code_review.persistence.tasks import Base, ReviewTaskRecord, TaskState, TaskStore
from code_review.projects.service import ProjectMemberRecord, ProjectRecord
from code_review.review.aggregates import AggregateStore, ProgressInfo
from code_review.review.contracts import (
    AgentRole,
    Conclusion,
    Coverage,
    FinalFinding,
    FindingLocation,
    ReviewDraft,
    ReviewResult,
    ReviewTarget,
    Severity,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
PROJECT_ID = uuid.uuid4()
OTHER_PROJECT = uuid.uuid4()
USER = uuid.uuid4()
OTHER_USER = uuid.uuid4()


def _draft(key: str, *, project_id: UUID | None = PROJECT_ID, user: UUID = USER) -> ReviewDraft:
    return ReviewDraft(
        project_id=project_id,
        requested_by=None if project_id is not None else user,
        trigger="manual",
        source="snippet",
        target=ReviewTarget(kind="snippet", object_key=key, version="local"),
        config_snapshot={
            "model": "test-model",
            "enabled_agents": ["security", "logic_boundary", "performance", "conformance"],
        },
        input_json={"snippet": key},
    )


def _result(verdict: str) -> ReviewResult:
    finding = FinalFinding(
        id="final-1",
        location=FindingLocation(path="input.txt", start_line=1, end_line=1),
        kind="demo",
        description="d",
        severity=Severity.MEDIUM,
        suggestion="s",
        confidence=0.7,
        source_ids=("security-1",),
        decision_ids=(),
    )
    return ReviewResult(
        state="completed",
        version="local",
        coverage=Coverage(
            complete=True,
            attempted=(AgentRole.SECURITY,),
            succeeded=(AgentRole.SECURITY,),
            failed=(),
        ),
        conclusion=Conclusion(verdict=verdict, rationale="r"),  # type: ignore[arg-type]
        final_findings=(finding,),
    )


@pytest.fixture
async def env(tmp_path: Any) -> AsyncIterator[tuple[AggregateStore, TaskStore, Any]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'agg.sqlite3'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    store = AggregateStore(sessionmaker)
    tasks = TaskStore(sessionmaker)
    async with sessionmaker() as session:
        for pid, name, member in (
            (PROJECT_ID, "支付服务", USER),
            (OTHER_PROJECT, "别人项目", OTHER_USER),
        ):
            session.add(ProjectRecord(id=pid, name=name, config_json={}, created_at=NOW))
            session.add(
                ProjectMemberRecord(
                    id=uuid.uuid4(),
                    project_id=pid,
                    user_id=member,
                    role="owner",
                    created_at=NOW,
                )
            )
        await session.commit()
    yield store, tasks, sessionmaker
    await engine.dispose()


async def _seed(env: Any) -> dict[str, UUID]:
    store, tasks, sessionmaker = env
    events = EventStore(sessionmaker)
    seeds = [
        # key, created, state, verdict（None = 无结果）
        ("pr-refund", datetime(2026, 12, 20, 11, 0), "running", None),
        ("snippet-idem", datetime(2026, 12, 20, 10, 0), "completed", "yellow"),
        ("old-upload", datetime(2026, 12, 17, 10, 0), "completed", "green"),
        ("other-task", datetime(2026, 12, 20, 9, 0), "completed", "red"),
        ("quick-snippet", datetime(2026, 12, 20, 8, 0), "completed", "red"),
    ]
    ids: dict[str, UUID] = {}
    for key, created, state, verdict in seeds:
        # other-task 属于"别人项目"（USER 不可见）；quick-snippet 是快速评审（无项目）
        if key == "other-task":
            task = await tasks.create(_draft(key, project_id=OTHER_PROJECT))
        elif key == "quick-snippet":
            task = await tasks.create(_draft(key, project_id=None, user=USER))
        else:
            task = await tasks.create(_draft(key))
        ids[key] = task.id
        if verdict is not None:
            # save 内部完成 RUNNING → 终态的 CAS 与结果落库（同事务）
            assert await tasks.transition(task.id, TaskState.QUEUED, TaskState.RUNNING)
            await ResultStore(sessionmaker).save(task.id, _result(verdict))
        elif state != "queued":
            assert await tasks.transition(task.id, TaskState.QUEUED, TaskState.RUNNING)
            if state != "running":
                assert await tasks.transition(task.id, TaskState.RUNNING, TaskState(state))
        async with sessionmaker() as session:
            record = (
                await session.execute(
                    select(ReviewTaskRecord).where(ReviewTaskRecord.id == task.id)
                )
            ).scalar_one()
            record.created_at = created
            await session.commit()
    # 运行中任务：2 / 4 Agent 已完成
    for agent in ("security", "logic_boundary"):
        await events.append(
            ids["pr-refund"],
            "agent_finished",
            {"agent": agent, "findings_count": 1, "status": "completed"},
        )
    return ids


async def test_visible_tasks_union_and_order(env: Any) -> None:
    store, _, _ = env
    await _seed(env)

    page = await store.list_user_tasks(
        USER, days=7, status=None, verdict=None, project_id=None,
        keyword=None, limit=50, offset=0, now=NOW,
    )

    assert page.total == 4  # "别人项目"的任务对 USER 不可见
    keys = [item.target_object_key for item in page.items]
    assert keys == ["pr-refund", "snippet-idem", "quick-snippet", "old-upload"]  # 时间倒序
    quick = page.items[2]
    assert quick.is_quick is True and quick.project_id is None and quick.project_name is None
    project_task = page.items[0]
    assert project_task.is_quick is False
    assert project_task.project_name == "支付服务"


async def test_range_status_verdict_filters(env: Any) -> None:
    store, _, _ = env
    await _seed(env)

    three_days = await store.list_user_tasks(
        USER, days=3, status=None, verdict=None, project_id=None,
        keyword=None, limit=50, offset=0, now=NOW,
    )
    assert [item.target_object_key for item in three_days.items] == [
        "pr-refund", "snippet-idem", "quick-snippet"
    ]

    unfinished = await store.list_user_tasks(
        USER, days=7, status="unfinished", verdict=None, project_id=None,
        keyword=None, limit=50, offset=0, now=NOW,
    )
    assert [item.target_object_key for item in unfinished.items] == ["pr-refund"]

    red = await store.list_user_tasks(
        USER, days=7, status=None, verdict="red", project_id=None,
        keyword=None, limit=50, offset=0, now=NOW,
    )
    assert {item.target_object_key for item in red.items} == {"quick-snippet"}


async def test_project_and_keyword_filters(env: Any) -> None:
    store, _, _ = env
    await _seed(env)

    scoped = await store.list_user_tasks(
        USER, days=7, status=None, verdict=None, project_id=PROJECT_ID,
        keyword=None, limit=50, offset=0, now=NOW,
    )
    assert [item.target_object_key for item in scoped.items] == [
        "pr-refund",
        "snippet-idem",
        "old-upload",
    ]

    matched = await store.list_user_tasks(
        USER, days=7, status=None, verdict=None, project_id=None,
        keyword="refund", limit=50, offset=0, now=NOW,
    )
    assert [item.target_object_key for item in matched.items] == ["pr-refund"]


async def test_progress_counts_agent_finished_events(env: Any) -> None:
    store, _, _ = env
    await _seed(env)

    page = await store.list_user_tasks(
        USER, days=7, status=None, verdict=None, project_id=None,
        keyword=None, limit=50, offset=0, now=NOW,
    )
    running = next(item for item in page.items if item.state == "running")
    assert running.progress == ProgressInfo(done=2, total=4, percent=50)
    completed = next(item for item in page.items if item.state == "completed")
    assert completed.progress is None


async def test_report_url_follows_result_presence(env: Any) -> None:
    store, _, _ = env
    await _seed(env)

    page = await store.list_user_tasks(
        USER, days=7, status=None, verdict=None, project_id=None,
        keyword=None, limit=50, offset=0, now=NOW,
    )
    by_key = {item.target_object_key: item for item in page.items}
    # 有结果的任务携带报告链接；未完成任务不带
    assert by_key["snippet-idem"].report_url == f"/reviews/{by_key['snippet-idem'].task_id}"
    assert by_key["pr-refund"].report_url is None


async def test_non_member_project_is_invisible(env: Any) -> None:
    store, _, _ = env
    await _seed(env)

    page = await store.list_user_tasks(
        OTHER_USER, days=7, status=None, verdict=None, project_id=None,
        keyword=None, limit=50, offset=0, now=NOW,
    )
    assert [item.target_object_key for item in page.items] == ["other-task"]


async def test_pagination(env: Any) -> None:
    store, _, _ = env
    await _seed(env)

    page = await store.list_user_tasks(
        USER, days=7, status=None, verdict=None, project_id=None,
        keyword=None, limit=2, offset=0, now=NOW,
    )
    assert page.total == 4 and len(page.items) == 2
    second = await store.list_user_tasks(
        USER, days=7, status=None, verdict=None, project_id=None,
        keyword=None, limit=2, offset=2, now=NOW,
    )
    assert [item.target_object_key for item in second.items] == ["quick-snippet", "old-upload"]
