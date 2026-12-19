"""Agent loop 热更新：轮边界刷新、代次一致性屏障、单槽合并与上限溢出。"""

import json
from pathlib import Path
from typing import Any

from code_review.ingestion.repository import RepositoryCheckout
from code_review.parsing.context import LineAnchor, ReviewContext, SourceSnapshot
from code_review.prompting.templates import PromptLibrary
from code_review.review.agents import run_agents
from code_review.review.contracts import AgentRole, ReviewConfig, ToolCall, ToolPolicy
from code_review.review.engine import ReviewEngine
from code_review.review.model import ModelRequest, ModelResult
from code_review.review.reload import PreparedReload, ReloadSession, ReloadSlot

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


def _prepared(
    to_head: str, from_head: str, *, checkout: RepositoryCheckout | None = None
) -> PreparedReload:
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


class FakeApplier:
    """按目标 head 返回预制应用材料；记录调用并支持注入失败。"""

    def __init__(self, results: dict[str, PreparedReload] | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self.results = results or {}
        self.fail_for: set[str] = set()

    async def __call__(self, *, from_head: str, to_head: str) -> PreparedReload:
        self.calls.append((from_head, to_head))
        if to_head in self.fail_for:
            raise RuntimeError(f"checkout {to_head[:8]} unavailable")
        return self.results[to_head]


def _session(
    applier: FakeApplier, *, max_reloads: int = 2, initial_head: str = HEAD_A
) -> ReloadSession:
    return ReloadSession(
        slot=ReloadSlot(),
        max_reloads=max_reloads,
        applier=applier,
        initial_head=initial_head,
    )


def _fake_run(generation: int) -> Any:
    from code_review.review.agents import AgentRun
    from code_review.review.contracts import AgentRole, TokenUsage

    return AgentRun(role=AgentRole.SECURITY, usage=TokenUsage(), generation=generation)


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

    async def complete(self, request: ModelRequest) -> ModelResult:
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
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text(f"VALUE = '{marker}'\n", encoding="utf-8")
    return RepositoryCheckout(root=root, commit="head")


async def test_reload_at_round_boundary_refreshes_budget_and_injects_notice(tmp_path: Path) -> None:
    """轮边界应用热更新：预算重置、轮次从 1 重新计数、通知注入对话。"""
    applier = FakeApplier({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(applier)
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
    assert applier.calls == [(HEAD_A, HEAD_B)]
    assert session.applied_head == HEAD_B and session.generation == 1
    labels = [request.label for request in model.requests]
    # 轮次重启：round-1 出现两次（重载前后），预算刷新后查证继续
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
    assert events.index(reload_events[0]) == 2
    assert [event.round for event in events if event.tool != "(reload)"] == [1, 2]
    assert [finding.description for finding in batch.raw_findings] == ["after reload"]


async def test_reload_waits_for_every_agent_to_reach_a_checkpoint(tmp_path: Path) -> None:
    """屏障语义：全部 Agent 到达检查点才应用，应用后所有 Agent 重跑。"""
    applier = FakeApplier({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(applier)
    library = _library(tmp_path)
    applied_while_pending = {"value": False}

    async def push_and_mark() -> None:
        session.push(HEAD_B)
        await asyncio_sleep(0.05)
        # 快慢 Agent 未经屏障集齐：此时不允许已经应用
        applied_while_pending["value"] = session.generation > 0

    steps: dict[str, list[Any]] = {
        "security": [
            (_payload(_finding("security", line=2, description="sec first")), push_and_mark),
            (_payload(_finding("security", line=2, description="sec second")), None),
        ],
        "performance": [
            _payload(_finding("performance", line=3, description="perf first")),
            _payload(_finding("performance", line=3, description="perf second")),
        ],
    }
    model = SequencedModel(steps)
    config = ReviewConfig(
        model="test-model",
        context_level="files",
        enabled_agents=frozenset({AgentRole.SECURITY, AgentRole.PERFORMANCE}),
    )

    batch = await run_agents(_context(), config, model, prompts=library, reload_session=session)

    assert applied_while_pending["value"] is False
    assert applier.calls == [(HEAD_A, HEAD_B)]
    assert session.generation == 1
    assert model.runs_for(AgentRole.SECURITY) == 2
    assert model.runs_for(AgentRole.PERFORMANCE) == 2
    descriptions = [finding.description for finding in batch.raw_findings]
    assert "sec second" in descriptions and "perf second" in descriptions
    assert len(session.superseded_outcomes) == 2


async def asyncio_sleep(seconds: float) -> None:
    import asyncio

    await asyncio.sleep(seconds)


async def test_reload_after_agent_finished_voids_findings_and_reruns(tmp_path: Path) -> None:
    """产出提交时到达的变更：意见作废、以新上下文重跑，结果只含新版本意见。"""
    applier = FakeApplier({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(applier)
    library = _library(tmp_path)

    async def push_b() -> None:
        session.push(HEAD_B)

    steps = [
        (_payload(_finding("security", line=2, description="stale")), push_b),
        (_payload(_finding("security", line=4, description="fresh")), None),
    ]
    model = SequencedModel({"security": steps})
    config = ReviewConfig(
        model="test-model", context_level="files", enabled_agents=frozenset({AgentRole.SECURITY})
    )

    batch = await run_agents(_context(), config, model, prompts=library, reload_session=session)

    assert [finding.description for finding in batch.raw_findings] == ["fresh"]
    voided = session.superseded_outcomes
    assert len(voided) == 1
    assert [finding.description for finding in voided[0].findings] == ["stale"]
    assert applier.calls == [(HEAD_A, HEAD_B)]


async def test_burst_updates_coalesce_to_latest_head() -> None:
    """同一暂停点的连续 push 合并：只应用最新 head，端点 diff 覆盖中间变更。"""
    applier = FakeApplier({HEAD_C: _prepared(HEAD_C, HEAD_A)})
    session = _session(applier)
    session.bind([])
    session.push(HEAD_B)
    session.push(HEAD_C)

    rerun = await session.submit("agent:security", _fake_run(0))

    assert rerun is False
    assert applier.calls == [(HEAD_A, HEAD_C)]
    assert session.applied_head == HEAD_C
    assert session.reload_count == 1
    assert session.generation == 1


async def test_update_during_refresh_is_applied_immediately_after(tmp_path: Path) -> None:
    """应用 B 期间 C 到达：本次完成后立即追加应用 C（计数连续累加）。"""
    applier = FakeApplier({HEAD_B: _prepared(HEAD_B, HEAD_A), HEAD_C: _prepared(HEAD_C, HEAD_B)})
    session = _session(applier, max_reloads=2)
    library = _library(tmp_path)

    async def push_b() -> None:
        session.push(HEAD_B)

    async def push_c() -> None:
        session.push(HEAD_C)

    steps = [
        (_payload(_finding("security", line=2, description="v0")), push_b),
        (_payload(_finding("security", line=2, description="v1")), push_c),
        (_payload(_finding("security", line=2, description="v2")), None),
    ]
    model = SequencedModel({"security": steps})
    config = ReviewConfig(
        model="test-model", context_level="files", enabled_agents=frozenset({AgentRole.SECURITY})
    )

    batch = await run_agents(_context(), config, model, prompts=library, reload_session=session)

    assert applier.calls == [(HEAD_A, HEAD_B), (HEAD_B, HEAD_C)]
    assert session.reload_count == 2 and session.generation == 2
    assert [finding.description for finding in batch.raw_findings] == ["v2"]
    assert len(session.superseded_outcomes) == 2


async def test_reload_limit_leaves_latest_head_pending(tmp_path: Path) -> None:
    """达到次数上限后不再注入：最新 head 保留为溢出，任务结束后补建。"""
    applier = FakeApplier({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(applier, max_reloads=1)
    library = _library(tmp_path)

    async def push_b() -> None:
        session.push(HEAD_B)

    async def push_c() -> None:
        session.push(HEAD_C)

    steps = [
        (_payload(_finding("security", line=2, description="v0")), push_b),
        (_payload(_finding("security", line=2, description="v1")), push_c),
    ]
    model = SequencedModel({"security": steps})
    config = ReviewConfig(
        model="test-model", context_level="files", enabled_agents=frozenset({AgentRole.SECURITY})
    )

    batch = await run_agents(_context(), config, model, prompts=library, reload_session=session)
    await session.finish()

    assert applier.calls == [(HEAD_A, HEAD_B)]
    assert session.reload_count == 1
    assert session.overflow_head == HEAD_C
    assert [finding.description for finding in batch.raw_findings] == ["v1"]
    assert len(session.superseded_outcomes) == 1


async def test_refresh_failure_keeps_applied_head_and_records_reason(tmp_path: Path) -> None:
    """检出失败：不切换版本、产出仍有效、失败记录入 reload 日志、head 转溢出。"""
    applier = FakeApplier()
    applier.fail_for.add(HEAD_B)
    session = _session(applier)
    library = _library(tmp_path)

    async def push_b() -> None:
        session.push(HEAD_B)

    steps = [(_payload(_finding("security", line=2, description="kept")), push_b)]
    model = SequencedModel({"security": steps})
    config = ReviewConfig(
        model="test-model", context_level="files", enabled_agents=frozenset({AgentRole.SECURITY})
    )

    batch = await run_agents(_context(), config, model, prompts=library, reload_session=session)
    await session.finish()

    assert [finding.description for finding in batch.raw_findings] == ["kept"]
    assert session.applied_head is None and session.generation == 0
    assert applier.calls == [(HEAD_A, HEAD_B)]
    assert len(session.reload_log) == 1
    failed = session.reload_log[0]
    assert failed.status == "failed" and failed.to_head == HEAD_B
    assert failed.reason and "RuntimeError" in failed.reason
    assert session.overflow_head == HEAD_B
    assert session.reload_count == 1


async def test_reload_rebinds_tools_and_drops_changed_file_read_ranges(tmp_path: Path) -> None:
    """工具重绑到新检出；变更文件的已读范围作废，旧行号引用被证据校验拒绝。"""
    old_checkout = _checkout(tmp_path, "old")
    new_root = tmp_path / "repo-new"
    (new_root / "src").mkdir(parents=True)
    (new_root / "src" / "app.py").write_text(
        "\n" * 4 + "VALUE = 'new'\n" + "extra = 1\n", encoding="utf-8"
    )
    # 新上下文的锚点不含行 1：旧行号意见必须被证据校验拒绝
    new_checkout = RepositoryCheckout(root=new_root, commit=HEAD_B)
    reload_prepared = _prepared(HEAD_B, HEAD_A, checkout=new_checkout)
    reload_prepared.context = ReviewContext(
        raw_input=reload_prepared.context.raw_input,
        anchors=tuple(
            LineAnchor(path="src/app.py", side="new", line=number) for number in range(5, 12)
        ),
    )
    applier = FakeApplier({HEAD_B: reload_prepared})
    session = _session(applier)
    library = _library(tmp_path)

    async def push_b() -> None:
        session.push(HEAD_B)

    def finding_with_evidence(line: int, description: str) -> str:
        return json.dumps(
            {
                "findings": [
                    {
                        **_finding("security", line=line),
                        "description": description,
                        "evidence": [
                            {
                                "path": "src/app.py",
                                "side": "new",
                                "start_line": line,
                                "end_line": line,
                            }
                        ],
                    }
                ]
            },
            ensure_ascii=False,
        )

    steps = [
        (_tool_step("read_lines", '{"path": "src/app.py", "start_line": 1, "end_line": 1}'), None),
        (finding_with_evidence(1, "stale evidence"), push_b),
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
                {
                    **_finding("security", line=1),
                    "description": "stale evidence",
                    "evidence": [
                        {"path": "src/app.py", "side": "new", "start_line": 1, "end_line": 1}
                    ],
                },
                {
                    **_finding("security", line=5),
                    "description": "fresh evidence",
                    "evidence": [
                        {"path": "src/app.py", "side": "new", "start_line": 5, "end_line": 5}
                    ],
                },
            ),
            None,
        ),
    ]
    model = SequencedModel({"security": steps})
    config = ReviewConfig(
        model="test-model",
        context_level="repository",
        enabled_agents=frozenset({AgentRole.SECURITY}),
    )

    batch = await run_agents(
        _context(),
        config,
        model,
        prompts=library,
        repository=old_checkout,
        reload_session=session,
    )

    assert [finding.description for finding in batch.raw_findings] == ["fresh evidence"]
    assert batch.rejected_count == 1
    read_events = [event for event in batch.tool_events if event.tool == "read_lines"]
    assert [event.status for event in read_events] == ["ok", "ok"]
    # 第二次读取来自重绑后的新检出
    second_read = next(
        request
        for request in model.requests
        if any(
            message.role == "tool" and "VALUE = 'new'" in (message.content or "")
            for message in request.messages
        )
    )
    # 工具调用发生在重跑后的第 1 轮，其结果出现在第 2 轮请求中
    assert second_read.label == "agent:security:round-2"


async def test_offering_applied_head_is_a_no_op(tmp_path: Path) -> None:
    """与已应用 head 相同的投递不再触发热更新。"""
    applier = FakeApplier({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(applier)
    library = _library(tmp_path)

    async def push_b() -> None:
        session.push(HEAD_B)

    async def push_b_again() -> None:
        session.push(HEAD_B)

    steps = [
        (_payload(_finding("security", line=2, description="v0")), push_b),
        (_payload(_finding("security", line=2, description="v1")), push_b_again),
    ]
    model = SequencedModel({"security": steps})
    config = ReviewConfig(
        model="test-model", context_level="files", enabled_agents=frozenset({AgentRole.SECURITY})
    )

    batch = await run_agents(_context(), config, model, prompts=library, reload_session=session)

    assert [finding.description for finding in batch.raw_findings] == ["v1"]
    assert applier.calls == [(HEAD_A, HEAD_B)]
    assert session.reload_count == 1


async def test_engine_reports_final_version_superseded_findings_and_usage(
    tmp_path: Path,
) -> None:
    """引擎结果：最终版本、作废意见留档、reload 记录与全周期用量。"""
    applier = FakeApplier({HEAD_B: _prepared(HEAD_B, HEAD_A)})
    session = _session(applier)
    library = _library(tmp_path)

    async def push_b() -> None:
        session.push(HEAD_B)

    steps: dict[str, list[Any]] = {
        "security": [
            (_payload(_finding("security", line=2, description="stale")), push_b),
            (_payload(_finding("security", line=3, description="fresh")), None),
        ],
        "performance": [
            _payload(_finding("performance", line=4, description="perf first")),
            _payload(_finding("performance", line=4, description="perf final")),
        ],
    }
    model = SequencedModel(steps)
    engine = ReviewEngine(model, prompts=library)
    config = ReviewConfig(model="test-model", context_level="files")
    snapshot = SourceSnapshot(
        source="github_pr",
        version=HEAD_A,
        raw_input="diff",
        anchors=tuple(
            LineAnchor(path="src/app.py", side="new", line=number) for number in range(1, 9)
        ),
    )

    result = await engine.review(snapshot, config, reload=session)

    assert result.version == HEAD_B
    assert [finding.description for finding in result.superseded_findings] == [
        "stale",
        "perf first",
    ]
    assert len(result.reloads) == 1
    assert result.reloads[0].from_head == HEAD_A and result.reloads[0].to_head == HEAD_B
    assert result.reloads[0].status == "applied"
    # 用量含作废轮次：4 次产出调用（2 次作废 + 2 次有效）
    assert result.usage.input_tokens == 44
    assert result.usage.output_tokens == 28


def test_session_requires_slot_and_applier() -> None:
    kwargs: dict[str, Any] = {
        "slot": ReloadSlot(),
        "applier": FakeApplier(),
        "initial_head": HEAD_A,
    }
    del kwargs["slot"]
    try:
        ReloadSession(**kwargs)  # type: ignore[arg-type]
    except TypeError:
        pass
    else:
        raise AssertionError("缺少 slot 必须报错")
