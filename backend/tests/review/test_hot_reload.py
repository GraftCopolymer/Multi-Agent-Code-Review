"""热更新重设计：后台 fetch、轮末驻留、验收新鲜度、单槽合并、冻结唤醒与溢出。"""

import asyncio
import json
from pathlib import Path
from typing import Any

from code_review.ingestion.repository import RepositoryCheckout
from code_review.parsing.context import LineAnchor, ReviewContext, SourceSnapshot
from code_review.prompting.templates import PromptLibrary
from code_review.review.agents import AgentRun, run_agents
from code_review.review.contracts import AgentRole, ReviewConfig, ToolCall, ToolPolicy
from code_review.review.engine import ReviewEngine
from code_review.review.model import ModelRequest, ModelResult
from code_review.review.reload import (
    PreparedReload,
    ReloadSession,
    ReloadSlot,
    render_reload_notice,
    summarize_changed_files,
)

HEAD_A = "a" * 40
HEAD_B = "b" * 40
HEAD_C = "c" * 40


def _context() -> ReviewContext:
    return ReviewContext(
        raw_input="@@ -1,8 +1,8 @@\n context\n-old\n+new",
        anchors=tuple(
            LineAnchor(path="src/app.py", side="new", line=number) for number in range(1, 9)
        ),
    )


def _finding(agent: str, *, line: int = 2, description: str = "finding") -> dict[str, object]:
    return {
        "location": {"path": "src/app.py", "side": "new", "start_line": line, "end_line": line},
        "kind": "demo",
        "description": description,
        "severity": "high",
        "suggestion": "fix it",
        "confidence": 0.7,
        "trigger": "when empty",
        "impact": "fails",
        "evidence": [],
    }


def _payload(*findings: dict[str, object]) -> str:
    return json.dumps({"findings": list(findings)}, ensure_ascii=False)


def _library(tmp_path: Path) -> PromptLibrary:
    (tmp_path / "review_common.md").write_text("COMMON RULES v1", encoding="utf-8")
    (tmp_path / "arbitration.md").write_text("ARBITRATION RULES", encoding="utf-8")
    for role in AgentRole:
        (tmp_path / f"{role.value}.md").write_text(f"ROLE:{role.value} scope", encoding="utf-8")
    return PromptLibrary(tmp_path)


def _prepared(to_head: str, from_head: str, *, checkout: Any = None) -> PreparedReload:
    anchors = tuple(
        LineAnchor(path="src/app.py", side="new", line=number) for number in range(1, 12)
    )
    return PreparedReload(
        snapshot=SourceSnapshot(
            source="github_pr", version=to_head, raw_input=f"diff-to-{to_head[:8]}"
        ),
        context=ReviewContext(raw_input=f"diff-to-{to_head[:8]}", anchors=anchors),
        notice=f"RELOAD {from_head[:8]} -> {to_head[:8]} 请重新核查",
        from_head=from_head,
        checkout=checkout,
        changed_paths=("src/app.py",),
    )


class FakeFetcher:
    """记录 fetch 调用；可配置门控（模拟在途）与失败/超时。"""

    def __init__(
        self,
        *,
        gate: asyncio.Event | None = None,
        fail_for: set[str] | None = None,
        sleep: float = 0.0,
    ) -> None:
        self.calls: list[str] = []
        self.gate = gate
        self.fail_for = fail_for or set()
        self.sleep = sleep

    async def __call__(self, to_head: str) -> None:
        self.calls.append(to_head)
        if self.gate is not None:
            await self.gate.wait()
        if self.sleep:
            await asyncio.sleep(self.sleep)
        if to_head in self.fail_for:
            raise RuntimeError(f"fetch {to_head[:8]} unavailable")


class FakeSwitcher:
    """按目标 head 返回预制共享材料；记录调用并支持注入失败。"""

    def __init__(self, materials: dict[str, PreparedReload] | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self.materials = materials or {}
        self.fail_for: set[str] = set()

    async def __call__(self, *, from_head: str, to_head: str) -> PreparedReload:
        self.calls.append((from_head, to_head))
        if to_head in self.fail_for:
            raise RuntimeError(f"checkout {to_head[:8]} unavailable")
        return self.materials[to_head]


class FakeProvider:
    """按 Agent 名创建可区分的检出对象；记录 (key, head)。"""

    def __init__(self, *, fail_for: set[str] | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self.fail_for = fail_for or set()

    async def __call__(self, key: str, to_head: str) -> RepositoryCheckout:
        self.calls.append((key, to_head))
        if key in self.fail_for or to_head in self.fail_for:
            raise RuntimeError(f"worktree {key}@{to_head[:8]} failed")
        return RepositoryCheckout(root=Path(f"/tmp/wt-{key}-{to_head[:8]}"), commit=to_head)


class _FakeAgent:
    def __init__(self, name: str) -> None:
        self.agent_name = name


def _session(
    fetcher: FakeFetcher,
    switcher: FakeSwitcher,
    provider: Any = None,
    *,
    max_reloads: int = 2,
    initial_head: str = HEAD_A,
    fetch_timeout: float = 120.0,
) -> ReloadSession:
    return ReloadSession(
        slot=ReloadSlot(),
        max_reloads=max_reloads,
        fetcher=fetcher,
        switcher=switcher,
        provider=provider,
        initial_head=initial_head,
        fetch_timeout=fetch_timeout,
    )


async def _wait(predicate: Any, timeout: float = 2.0) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.005)


def _usage() -> Any:
    from code_review.review.contracts import TokenUsage

    return TokenUsage()


def _fake_run(generation: int) -> AgentRun:
    return AgentRun(role=AgentRole.SECURITY, usage=_usage(), generation=generation)


# ---------------- 会话协调层 ----------------


async def test_burst_updates_coalesce_to_latest_head() -> None:
    """单槽合并（Q20）：只 fetch/应用最新 head，端点累积 diff 覆盖中间变更。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher({HEAD_C: _prepared(HEAD_C, HEAD_A)})
    session = _session(fetcher, switcher)
    session.bind([_FakeAgent("security")])

    session.push(HEAD_B)
    session.push(HEAD_C)
    await _wait(lambda: session.generation == 1)

    assert fetcher.calls == [HEAD_C]
    assert switcher.calls == [(HEAD_A, HEAD_C)]
    assert session.applied_head == HEAD_C
    assert session.reload_count == 1


async def test_update_during_refresh_is_applied_immediately_after() -> None:
    """fetch B 在途时 C 到达：B 应用完成后紧接着 fetch/应用 C（Q20 连续计数）。"""
    gate = asyncio.Event()
    fetcher = FakeFetcher(gate=gate)
    switcher = FakeSwitcher(
        {HEAD_B: _prepared(HEAD_B, HEAD_A), HEAD_C: _prepared(HEAD_C, HEAD_B)}
    )
    session = _session(fetcher, switcher)
    session.bind([_FakeAgent("security")])

    session.push(HEAD_B)
    await _wait(lambda: fetcher.calls == [HEAD_B])
    session.push(HEAD_C)
    gate.set()
    await _wait(lambda: session.generation == 2)

    assert fetcher.calls == [HEAD_B, HEAD_C]
    assert switcher.calls == [(HEAD_A, HEAD_B), (HEAD_B, HEAD_C)]
    assert session.reload_count == 2
    assert session.applied_head == HEAD_C


async def test_reload_limit_leaves_latest_head_overflow() -> None:
    """达到 HOT_RELOAD_LIMIT 后不再 fetch/注入：head 直接转溢出。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher(
        {HEAD_B: _prepared(HEAD_B, HEAD_A), HEAD_C: _prepared(HEAD_C, HEAD_B)}
    )
    session = _session(fetcher, switcher, max_reloads=1)
    session.bind([_FakeAgent("security")])

    session.push(HEAD_B)
    await _wait(lambda: session.generation == 1)
    session.push(HEAD_C)
    await _wait(lambda: session.overflow_head == HEAD_C)

    assert fetcher.calls == [HEAD_B]  # C 未达 fetch 阶段
    assert session.reload_count == 1
    assert session.generation == 1
    assert session.applied_head == HEAD_B


async def test_fetch_failure_keeps_applied_head_and_records_reason() -> None:
    """fetch 失败：不切换、计数 +1、失败入日志、head 转溢出补建。"""
    fetcher = FakeFetcher(fail_for={HEAD_B})
    switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(fetcher, switcher)
    session.bind([_FakeAgent("security")])

    session.push(HEAD_B)
    await _wait(lambda: len(session.reload_log) == 1)

    assert session.generation == 0 and session.applied_head is None
    assert switcher.calls == []  # fetch 失败不进入检出
    failed = session.reload_log[0]
    assert failed.status == "failed" and failed.to_head == HEAD_B
    assert failed.reason and "RuntimeError" in failed.reason
    assert session.overflow_head == HEAD_B
    assert session.reload_count == 1


async def test_fetch_timeout_releases_waiters_and_overflow_records_head() -> None:
    """fetch 超时：取消在途 fetch、保旧版继续、skipped head 转溢出（验收 9）。"""
    fetcher = FakeFetcher(sleep=5.0)
    switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(fetcher, switcher, fetch_timeout=0.05)
    session.bind([_FakeAgent("security")])

    session.push(HEAD_B)
    directive_task = asyncio.create_task(session.round_gate("security"))
    directive = await asyncio.wait_for(directive_task, timeout=2.0)

    assert directive is None
    assert session.generation == 0 and session.applied_head is None
    assert session.reload_log[0].status == "failed"
    assert "超时" in (session.reload_log[0].reason or "")
    assert session.overflow_head == HEAD_B


async def test_offering_applied_head_is_a_no_op() -> None:
    """与已应用 head 相同的投递幂等：不重复 fetch、不重复计数。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(fetcher, switcher)
    session.bind([_FakeAgent("security")])

    session.push(HEAD_B)
    await _wait(lambda: session.generation == 1)
    assert session.push(HEAD_B) is True

    await asyncio.sleep(0.05)
    assert fetcher.calls == [HEAD_B]
    assert session.reload_count == 1


async def test_round_gate_zero_wait_without_pending() -> None:
    """无 pending 且无在途 fetch：轮末检查点零等待放行（验收 1）。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher()
    session = _session(fetcher, switcher)
    session.bind([_FakeAgent("security")])

    directive = await asyncio.wait_for(session.round_gate("security"), timeout=0.5)

    assert directive is None
    assert fetcher.calls == []


async def test_round_gate_parks_until_fetch_completes_then_directs() -> None:
    """有 pending：驻留等待 fetch+材料构建完成后返回切换指令，携带 Agent 自己的检出。"""
    gate = asyncio.Event()
    fetcher = FakeFetcher(gate=gate)
    switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    provider = FakeProvider()
    session = _session(fetcher, switcher, provider)
    session.bind([_FakeAgent("security")])

    session.push(HEAD_B)
    task = asyncio.create_task(session.round_gate("security"))
    await asyncio.sleep(0.05)
    assert not task.done()  # 驻留等待 fetch
    gate.set()

    directive = await asyncio.wait_for(task, timeout=2.0)
    assert directive is not None
    assert directive.generation == 1 and directive.head == HEAD_B
    assert "RELOAD" in directive.prepared.notice
    # per-agent worktree：provider 按 Agent 名取回各自检出
    assert provider.calls == [("security", HEAD_B)]
    assert directive.prepared.checkout.root == Path(f"/tmp/wt-security-{HEAD_B[:8]}")
    # 已消费该代次：后续检查点零等待
    assert await asyncio.wait_for(session.round_gate("security"), timeout=0.5) is None


async def test_round_gate_catchup_consumes_latest_generation_material() -> None:
    """错过中间代次：检查点一次性消费最新代次的累积材料。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher(
        {HEAD_B: _prepared(HEAD_B, HEAD_A), HEAD_C: _prepared(HEAD_C, HEAD_B)}
    )
    provider = FakeProvider()
    session = _session(fetcher, switcher, provider)
    session.bind([_FakeAgent("security")])

    session.push(HEAD_B)
    await _wait(lambda: session.generation == 1)
    session.push(HEAD_C)
    await _wait(lambda: session.generation == 2)

    directive = await session.round_gate("security")
    assert directive is not None
    assert directive.generation == 2
    assert f"{HEAD_B[:8]} -> {HEAD_C[:8]}" in directive.prepared.notice
    assert provider.calls == [("security", HEAD_B), ("security", HEAD_C)]


async def test_provider_failure_prevents_generation_bump() -> None:
    """worktree 创建失败：等同检出失败——不 bump 代次、转溢出、计数 +1。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    provider = FakeProvider(fail_for={"security"})
    session = _session(fetcher, switcher, provider)
    session.bind([_FakeAgent("security")])

    session.push(HEAD_B)
    await _wait(lambda: len(session.reload_log) == 1)

    assert session.generation == 0 and session.applied_head is None
    assert session.reload_log[0].status == "failed"
    assert session.overflow_head == HEAD_B
    assert session.reload_count == 1


async def test_park_wakes_on_new_version_and_freezes_when_all_parked() -> None:
    """驻留唤醒（retire 边角关闭）+ 全员驻留即冻结；冻结后 push 转溢出。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(fetcher, switcher)
    session.bind([_FakeAgent("security"), _FakeAgent("performance")])

    assert await session.submit("security", _fake_run(0)) is True
    park1 = asyncio.create_task(session.park("security", 0))
    await _wait(lambda: "security" in session._parked)

    # security 已驻留；performance 继续跑；B 到达并在两者驻留期间应用
    session.push(HEAD_B)
    assert await asyncio.wait_for(park1, timeout=2.0) is True

    # security 重跑提交新代次产出并驻留；performance 旧产出过期后重交、驻留
    assert await session.submit("security", _fake_run(1)) is True
    assert await session.submit("performance", _fake_run(0)) is False
    assert await session.submit("performance", _fake_run(1)) is True
    park2 = asyncio.create_task(session.park("performance", 1))
    park1b = asyncio.create_task(session.park("security", 1))
    assert await asyncio.wait_for(park1b, timeout=2.0) is False
    assert await asyncio.wait_for(park2, timeout=2.0) is False

    # 冻结后到达的 push 转溢出（不静默丢失）
    assert session.push(HEAD_C) is False
    assert session.overflow_head == HEAD_C


async def test_pending_at_freeze_becomes_overflow() -> None:
    """冻结时槽内有 pending：转溢出，任何 push 不静默丢失（验收 6/7）。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher()
    session = _session(fetcher, switcher)
    session.bind([_FakeAgent("security")])

    assert await session.submit("security", _fake_run(0)) is True
    session._slot.push(HEAD_B)  # 投递层直接登记（等价 webhook 路径）
    assert await asyncio.wait_for(session.park("security", 0), timeout=2.0) is False
    assert session.overflow_head == HEAD_B


async def test_freeze_and_push_are_atomic_under_race() -> None:
    """竞态窗口：push 与冻结并发交错时，pending 要么被应用、要么进溢出，不丢失。"""
    for _ in range(20):
        fetcher = FakeFetcher()
        switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
        session = _session(fetcher, switcher)
        session.bind([_FakeAgent("security")])
        assert await session.submit("security", _fake_run(0)) is True

        park = asyncio.create_task(session.park("security", 0))
        await asyncio.sleep(0)  # 让 park 先注册
        session.push(HEAD_B)
        await _wait(lambda s=session: s.generation == 1 or s.overflow_head == HEAD_B)
        outcome = await asyncio.wait_for(park, timeout=2.0)
        assert outcome is True or session.overflow_head == HEAD_B
        if outcome is True:
            # 被唤醒重跑后再次驻留才能冻结
            assert await session.submit("security", _fake_run(1)) is True
            assert await asyncio.wait_for(session.park("security", 1), timeout=2.0) is False
        await session.finish()


async def test_submit_rejects_stale_outcome_and_stamps_head() -> None:
    """验收新鲜度（确定性代次检查）+ head 归属（验收 4/13）。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(fetcher, switcher)
    session.bind([_FakeAgent("security")])

    stale = _fake_run(0)
    stale.head = session.head_for_generation(stale.generation)
    session.push(HEAD_B)
    await _wait(lambda: session.generation == 1)

    assert await session.submit("security", stale) is False
    session.void("security", stale)
    assert len(session.superseded_outcomes) == 1
    assert stale.head == HEAD_A
    fresh = _fake_run(1)
    fresh.head = session.head_for_generation(fresh.generation)
    assert fresh.head == HEAD_B
    assert await session.submit("security", fresh) is True


def test_notice_template_keeps_locked_sentences_and_adds_file_summary() -> None:
    """通知保留 Q16/Q17 关键句并新增文件级摘要段。"""
    from code_review.ingestion.diff import parse_diff

    diff = (
        "diff --git a/src/app.py b/src/app.py\n"
        "--- a/src/app.py\n+++ b/src/app.py\n"
        "@@ -1,2 +1,3 @@\n context\n+added = 1\n"
    )
    summary = summarize_changed_files(parse_diff(diff))
    assert "src/app.py" in summary and "第 2" in summary
    notice = render_reload_notice(
        from_head=HEAD_A, to_head=HEAD_B, diff_text=diff, truncated=False, file_summary=summary
    )
    assert "此前基于旧版本的意见已作废" in notice
    assert "引用变更文件中的证据前请重新读取" in notice
    assert f"{HEAD_A} -> {HEAD_B}" in notice
    assert "变更文件" in notice


# ---------------- Agent 层（run_agents） ----------------


class SequencedModel:
    """按 agent 与调用序号返回脚本结果；元组项 (结果, 前置钩子) 在响应前执行钩子。"""

    def __init__(self, steps: dict[str, list[Any]]) -> None:
        self._steps = steps
        self.requests: list[ModelRequest] = []

    def _role_of(self, request: ModelRequest) -> str | None:
        joined = "\n".join(message.content for message in request.messages)
        for candidate in AgentRole:
            if f"ROLE:{candidate.value}" in joined:
                return candidate.value
        return None

    def runs_for(self, role: AgentRole) -> int:
        marker = f"ROLE:{role.value}"
        return sum(
            1
            for request in self.requests
            if marker in "\n".join(message.content for message in request.messages)
        )

    async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
        self.requests.append(request)
        steps = self._steps.get(self._role_of(request) or "", [])
        if not steps:
            return ModelResult(text="")
        step = steps.pop(0)
        if isinstance(step, tuple):
            result, hook = step
            if hook is not None:
                await hook()
            step = result
        if isinstance(step, ModelResult):
            return step
        return ModelResult(text=str(step), input_tokens=11, output_tokens=7, finish_reason="stop")


def _tool_step(name: str, arguments: str, call_id: str = "call-1") -> ModelResult:
    return ModelResult(
        text="",
        tool_calls=(ToolCall(id=call_id, name=name, arguments=arguments),),
        input_tokens=5,
        output_tokens=4,
    )


def _checkout(tmp_path: Path, marker: str) -> RepositoryCheckout:
    root = tmp_path / f"repo-{marker}"
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "src" / "app.py").write_text(f"VALUE = '{marker}'\n", encoding="utf-8")
    (root / "src" / "common.py").write_text("SHARED = 'stable'\n", encoding="utf-8")
    return RepositoryCheckout(root=root, commit="head")


async def test_reload_at_round_boundary_refreshes_budget_and_injects_notice(
    tmp_path: Path,
) -> None:
    """轮末驻留应用热更新：预算重置、轮次重新计数、通知注入对话（验收 3）。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    provider = FakeProvider()
    session = _session(fetcher, switcher, provider)
    library = _library(tmp_path)

    async def push_b() -> None:
        session.push(HEAD_B)

    steps = [
        (_tool_step("search_text", '{"query": "VALUE"}'), None),
        (_tool_step("search_text", '{"query": "VALUE"}', "call-2"), push_b),
        (_payload(_finding("security", line=2, description="after reload")), None),
    ]
    model = SequencedModel({"security": steps})
    config = ReviewConfig(
        model="test-model",
        context_level="repository",
        enabled_agents=frozenset({AgentRole.SECURITY}),
        tool_policy=ToolPolicy(max_rounds=2, max_calls_per_round=6),
    )

    batch = await run_agents(
        _context(),
        config,
        model,
        prompts=library,
        repository=_checkout(tmp_path, "a"),
        reload_session=session,
    )

    assert batch.failed == ()
    assert batch.succeeded == (AgentRole.SECURITY,)
    assert switcher.calls == [(HEAD_A, HEAD_B)]
    labels = [request.label for request in model.requests]
    # 轮次重启：round-1 出现两次（切换前后），预算刷新后查证继续
    assert labels == ["agent:security:round-1", "agent:security:round-2", "agent:security:round-1"]
    reload_request = next(
        request
        for request in model.requests
        if "RELOAD" in "\n".join(message.content for message in request.messages)
    )
    assert reload_request.label == "agent:security:round-1"
    events = batch.tool_events
    reload_events = [event for event in events if event.tool == "(reload)"]
    assert len(reload_events) == 1 and reload_events[0].status == "applied"
    assert [event.round for event in events if event.tool != "(reload)"] == [1, 2]
    assert [finding.description for finding in batch.raw_findings] == ["after reload"]


async def test_no_push_zero_lockstep(tmp_path: Path) -> None:
    """无 push 的常见路径：两 Agent 各自独立跑完，检查点零等待（验收 1）。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher()
    session = _session(fetcher, switcher)
    library = _library(tmp_path)
    steps: dict[str, list[Any]] = {
        "security": [_payload(_finding("security", description="sec"))],
        "performance": [_payload(_finding("performance", description="perf"))],
    }
    model = SequencedModel(steps)
    config = ReviewConfig(
        model="test-model",
        context_level="files",
        enabled_agents=frozenset({AgentRole.SECURITY, AgentRole.PERFORMANCE}),
    )

    batch = await asyncio.wait_for(
        run_agents(_context(), config, model, prompts=library, reload_session=session),
        timeout=2.0,
    )

    assert sorted(f.description for f in batch.raw_findings) == ["perf", "sec"]
    assert model.runs_for(AgentRole.SECURITY) == 1
    assert model.runs_for(AgentRole.PERFORMANCE) == 1
    assert fetcher.calls == []
    assert not [event for event in batch.tool_events if event.tool == "(reload)"]


async def test_stale_outcome_voided_no_temporary_agent_finished(tmp_path: Path) -> None:
    """验收后发事件：被作废的旧产出不发临时 agent_finished（验收 11）。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    provider = FakeProvider()
    session = _session(fetcher, switcher, provider)
    library = _library(tmp_path)
    events: list[tuple[str, int, str]] = []

    async def push_and_settle() -> None:
        session.push(HEAD_B)
        await _wait(lambda: session.generation == 1)

    async def on_agent_done(role: Any, count: int, status: str) -> None:
        events.append((str(role), count, status))

    steps = [
        (_payload(_finding("security", description="stale")), push_and_settle),
        (_payload(_finding("security", description="fresh")), None),
    ]
    model = SequencedModel({"security": steps})
    config = ReviewConfig(
        model="test-model", context_level="files", enabled_agents=frozenset({AgentRole.SECURITY})
    )

    batch = await run_agents(
        _context(),
        config,
        model,
        prompts=library,
        reload_session=session,
        on_agent_done=on_agent_done,
    )

    # 旧产出（stale）整体作废，不发完成事件；仅最终验收发一次
    assert [finding.description for finding in batch.raw_findings] == ["fresh"]
    voided = session.superseded_outcomes
    assert [finding.description for item in voided for finding in item.findings] == ["stale"]
    assert events == [(str(AgentRole.SECURITY), 1, "completed")]


async def test_completed_agent_woken_and_rerun_keeps_history(tmp_path: Path) -> None:
    """retire 边角关闭：已完成 Agent 驻留，push 唤醒重跑保留对话历史（验收 5）。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    provider = FakeProvider()
    session = _session(fetcher, switcher, provider)
    library = _library(tmp_path)

    async def push_b() -> None:
        session.push(HEAD_B)
        await _wait(lambda: session.generation == 1)

    steps = [
        (_payload(_finding("security", description="before")), push_b),
        (_payload(_finding("security", description="after")), None),
    ]
    model = SequencedModel({"security": steps})
    config = ReviewConfig(
        model="test-model", context_level="files", enabled_agents=frozenset({AgentRole.SECURITY})
    )

    batch = await run_agents(
        _context(),
        config,
        model,
        prompts=library,
        reload_session=session,
    )

    assert [finding.description for finding in batch.raw_findings] == ["after"]
    assert model.runs_for(AgentRole.SECURITY) == 2
    # 第二次运行：对话含首轮产出与切换通知，历史保留
    rerun_request = model.requests[1]
    joined = "\n".join(message.content for message in rerun_request.messages)
    assert "before" in joined and "RELOAD" in joined


async def test_reload_rebinds_tools_and_drops_changed_file_read_ranges(
    tmp_path: Path,
) -> None:
    """切换后工具重绑到 Agent 自己的 worktree；仅变更文件已读范围作废（验收 3）。"""
    old_checkout = _checkout(tmp_path, "old")
    new_root = tmp_path / "wt-security-new"
    (new_root / "src").mkdir(parents=True, exist_ok=True)
    (new_root / "src" / "app.py").write_text(
        "\n" * 4 + "VALUE = 'new'\n" + "extra = 1\n", encoding="utf-8"
    )
    (new_root / "src" / "common.py").write_text("SHARED = 'stable'\n", encoding="utf-8")
    agent_checkout = RepositoryCheckout(root=new_root, commit=HEAD_B)
    material = _prepared(HEAD_B, HEAD_A)
    # 新上下文锚点不含行 1：旧行号引用被位置校验拒绝
    material.context = ReviewContext(
        raw_input=material.context.raw_input,
        anchors=tuple(
            LineAnchor(path="src/app.py", side="new", line=number) for number in range(5, 12)
        ),
    )
    material.changed_paths = ("src/app.py",)

    fetcher = FakeFetcher()

    class _Provider:
        async def __call__(self, key: str, to_head: str) -> RepositoryCheckout:
            return agent_checkout

    switcher = FakeSwitcher({HEAD_B: material})
    session = _session(fetcher, switcher, _Provider())
    library = _library(tmp_path)

    async def push_b() -> None:
        session.push(HEAD_B)
        await _wait(lambda: session.generation == 1)

    def _finding_payload(
        line: int, description: str, *, extra_evidence: dict[str, object] | None = None
    ) -> dict[str, object]:
        evidence: list[dict[str, object]] = [
            {"path": "src/app.py", "side": "new", "start_line": line, "end_line": line}
        ]
        if extra_evidence is not None:
            evidence.append(extra_evidence)
        return {
            "location": {
                "path": "src/app.py",
                "side": "new",
                "start_line": line,
                "end_line": line,
            },
            "kind": "demo",
            "description": description,
            "severity": "high",
            "suggestion": "fix",
            "confidence": 0.7,
            "trigger": "t",
            "impact": "i",
            "evidence": evidence,
        }

    steps = [
        (_tool_step("read_lines", '{"path": "src/app.py", "start_line": 1, "end_line": 1}'), None),
        (
            _tool_step(
                "read_lines", '{"path": "src/common.py", "start_line": 1, "end_line": 1}', "call-c"
            ),
            None,
        ),
        (_payload(_finding_payload(1, "stale evidence")), push_b),
        (
            _tool_step(
                "read_lines",
                '{"path": "src/app.py", "start_line": 5, "end_line": 5}',
                "call-2",
            ),
            None,
        ),
        (
            _payload(
                _finding_payload(
                    5,
                    "fresh with preserved evidence",
                    extra_evidence={
                        "path": "src/common.py",
                        "side": "new",
                        "start_line": 1,
                        "end_line": 1,
                    },
                ),
                # 变更文件旧行号（不在新锚点 5–11 内）被位置校验拒绝
                _finding_payload(1, "stale line evidence"),
            ),
            None,
        ),
    ]
    model = SequencedModel({"security": steps})
    config = ReviewConfig(
        model="test-model",
        context_level="repository",
        enabled_agents=frozenset({AgentRole.SECURITY}),
        tool_policy=ToolPolicy(max_rounds=6, max_calls_per_round=6),
    )

    batch = await run_agents(
        _context(),
        config,
        model,
        prompts=library,
        repository=old_checkout,
        reload_session=session,
    )

    # 变更文件的旧行号被拒；未变更文件 reload 前的已读范围仍可作为证据
    assert [finding.description for finding in batch.raw_findings] == [
        "fresh with preserved evidence"
    ]
    assert batch.rejected_count == 1
    second_read = next(
        request
        for request in model.requests
        if any(
            message.role == "tool" and "VALUE = 'new'" in (message.content or "")
            for message in request.messages
        )
    )
    assert second_read.label is not None
    assert second_read.label.startswith("agent:security:round")


async def test_engine_reports_final_version_superseded_findings_and_usage(
    tmp_path: Path,
) -> None:
    """引擎结果：最终版本、作废意见留档、reload 记录与全周期用量。"""
    fetcher = FakeFetcher()
    switcher = FakeSwitcher(
        {HEAD_B: _prepared(HEAD_B, HEAD_A), HEAD_C: _prepared(HEAD_C, HEAD_B)}
    )
    provider = FakeProvider()
    session = _session(fetcher, switcher, provider, max_reloads=2)
    library = _library(tmp_path)

    async def push_and_settle(head: str, generation: int) -> None:
        session.push(head)
        await _wait(lambda: session.generation >= generation)

    steps: dict[str, list[Any]] = {
        "security": [
            # 两次产出均在钩子内自推自等：提交时已过期，整体作废重跑
            (
                _payload(_finding("security", line=2, description="stale at A")),
                lambda: push_and_settle(HEAD_B, 1),
            ),
            (
                _payload(_finding("security", line=3, description="stale at B")),
                lambda: push_and_settle(HEAD_C, 2),
            ),
            (_payload(_finding("security", line=4, description="fresh at C")), None),
        ],
    }
    model = SequencedModel(steps)
    engine = ReviewEngine(model, prompts=library)
    config = ReviewConfig(
        model="test-model",
        context_level="files",
        enabled_agents=frozenset({AgentRole.SECURITY}),
    )
    snapshot = SourceSnapshot(
        source="github_pr",
        version=HEAD_A,
        raw_input="diff",
        anchors=tuple(
            LineAnchor(path="src/app.py", side="new", line=number) for number in range(1, 9)
        ),
    )

    result = await engine.review(snapshot, config, reload=session)

    assert result.version == HEAD_C
    superseded = sorted(finding.description for finding in result.superseded_findings)
    assert superseded == ["stale at A", "stale at B"]
    assert len(result.reloads) == 2
    assert result.reloads[0].status == "applied" and result.reloads[0].to_head == HEAD_B
    assert result.reloads[1].status == "applied" and result.reloads[1].to_head == HEAD_C
    # 用量含作废轮次：3 次产出调用（2 次作废 + 1 次有效）
    assert result.usage.input_tokens == 33
    assert result.usage.output_tokens == 21


def test_session_requires_slot_fetcher_and_switcher() -> None:
    kwargs: dict[str, Any] = {
        "slot": ReloadSlot(),
        "switcher": FakeSwitcher(),
        "initial_head": HEAD_A,
    }
    try:
        ReloadSession(**kwargs)  # type: ignore[arg-type]
    except TypeError:
        pass
    else:
        raise AssertionError("缺少 fetcher 必须报错")
