"""真实模型热更新验收（验收 16/17 + TODO-2 数据采集）。

场景：本地 file:// 远端构造双 head PR 仓库，真实模型（backend/.env）驱动单个
security Agent 评审 head_a；首轮产出后 push head_b（后台 fetch → 轮末驻留 →
per-agent worktree 切换 → 通知注入），检查：

- 验收 16（TODO-3）：模型是否按通知重新取证——重跑轮有新的仓库工具调用，
  产出意见基于新版本锚点（非原样重交旧意见）；
- TODO-2：热更新的 Token/延迟增量（作废轮 vs 重跑轮用量对比）。

用法：
    uv run python scripts/accept_hot_reload.py \
        --output runtime/exports/hot-reload-acceptance.md
"""

import argparse
import asyncio
import subprocess
import time
from pathlib import Path

import structlog
from openai import AsyncOpenAI

from code_review.core.env import load_settings
from code_review.core.logging import configure_logging
from code_review.ingestion.diff import parse_diff
from code_review.ingestion.repository import RepositoryCheckout, add_worktree
from code_review.parsing.context import LineAnchor, ReviewContext, SourceSnapshot
from code_review.prompting.templates import PromptLibrary
from code_review.review.agents import AgentBatchResult, run_agents
from code_review.review.contracts import AgentRole, ReviewConfig, ToolPolicy
from code_review.review.model import OpenAIModelClient
from code_review.review.reload import (
    PreparedReload,
    ReloadSession,
    ReloadSlot,
    render_reload_notice,
    summarize_changed_files,
)

logger = structlog.get_logger()

BACKEND_ROOT = Path(__file__).resolve().parents[1]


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


def _commit(cwd: Path, body: str, message: str) -> str:
    (cwd / "src").mkdir(exist_ok=True)
    (cwd / "src" / "app.py").write_text(body, encoding="utf-8")
    _git(cwd, "add", "-A")
    _git(
        cwd,
        "-c",
        "user.email=accept@example.com",
        "-c",
        "user.name=accept",
        "commit",
        "-q",
        "-m",
        message,
    )
    return _git(cwd, "rev-parse", "HEAD")


def _build_remote(tmp: Path) -> tuple[Path, str, str, str]:
    """main 停在 base；PR 两次提交 head_a、head_b，均挂 refs/pull/1/head。"""
    origin = tmp / "origin.git"
    origin.mkdir(parents=True)
    _git(origin, "init", "-q", "-b", "main")
    base = _commit(origin, "def load():\n    return 1\n", "base")
    _git(origin, "checkout", "-q", "--detach")
    head_a = _commit(origin, "VALUE = 1\nPASSWORD_MAX_RETRIES = 999\n", "head a")
    _git(origin, "update-ref", "refs/pull/1/head", head_a)
    head_b = _commit(
        origin,
        "VALUE = 1\nPASSWORD_MAX_RETRIES = 5\nLOCKOUT_SECONDS = 900\n",
        "head b",
    )
    _git(origin, "update-ref", "refs/pull/1/head", head_b)
    _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    _git(origin, "config", "uploadpack.allowFilter", "true")
    return origin, base, head_a, head_b


def _anchors(top: int) -> tuple[LineAnchor, ...]:
    return tuple(
        LineAnchor(path="src/app.py", side="new", line=n) for n in range(1, top + 1)
    )


async def main_async(output: Path) -> int:
    configure_logging(log_file=BACKEND_ROOT / "runtime/logs/accept-hot-reload.jsonl")
    settings = load_settings()
    model = OpenAIModelClient(
        AsyncOpenAI(
            api_key=settings.llm_api_key.get_secret_value(),
            base_url=settings.llm_base_url,
        )
    )
    prompts = PromptLibrary()  # 默认提示词库

    tmp = BACKEND_ROOT / "runtime/tmp/hot-reload-accept"
    if tmp.exists():
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)
    origin, base, head_a, head_b = _build_remote(tmp)
    print(f"remote={origin}")
    print(f"head_a={head_a[:12]} head_b={head_b[:12]}")

    # 主检出（blobless，对象库 + fetch 目标）
    workspace = tmp / "workspace"
    import subprocess as sp

    main_root = workspace / "repo-main"
    main_root.mkdir(parents=True)
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "PATH": "/usr/bin:/bin"}
    sp.run(["git", "init", "-q", "."], cwd=main_root, check=True, env=env)
    sp.run(
        ["git", "remote", "add", "origin", f"file://{origin}"],
        cwd=main_root,
        check=True,
        env=env,
    )
    sp.run(
        [
            "git",
            "fetch",
            "--filter=blob:none",
            "origin",
            f"+{base}:refs/pr-review/base",
            f"+{head_a}:refs/pr-review/head",
        ],
        cwd=main_root,
        check=True,
        env=env,
    )
    sp.run(["git", "checkout", "-q", "--detach", head_a], cwd=main_root, check=True, env=env)
    main_checkout = RepositoryCheckout(root=main_root, commit=head_a, merge_base=base)

    config = ReviewConfig(
        model=settings.llm_model_name,
        context_level="repository",
        enabled_agents=frozenset({AgentRole.SECURITY}),
        tool_policy=ToolPolicy(max_rounds=6, max_calls_per_round=8),
        request_timeout_seconds=180,
    )
    snapshot = SourceSnapshot(
        source="github_pr",
        version=head_a,
        raw_input=_git(main_root, "diff", "--no-color", base, head_a),
        anchors=_anchors(4),
        repository=main_checkout,
        merge_base_sha=base,
    )
    context = ReviewContext(raw_input=snapshot.raw_input, anchors=_anchors(4))

    async def switcher(*, from_head: str, to_head: str) -> "PreparedReload":
        """共享材料构建：参考 worktree 检出新 head，算端点累积 diff 与真实通知。"""
        from code_review.ingestion.repository import diff_between, switch_worktree

        reference = workspace / "wt-reference"
        if reference.exists():
            ref = await switch_worktree(
                RepositoryCheckout(root=reference, commit=from_head, merge_base=base),
                commit=to_head,
            )
        else:
            ref = await add_worktree(
                main_checkout, name="reference", commit=to_head, workspace=workspace
            )
        incremental = await diff_between(ref, from_head, to_head)
        changed = parse_diff(incremental)
        notice = render_reload_notice(
            from_head=from_head,
            to_head=to_head,
            diff_text=incremental,
            truncated=False,
            file_summary=summarize_changed_files(changed),
        )
        new_snapshot = SourceSnapshot(
            source="github_pr",
            version=to_head,
            raw_input=_git(ref.root, "diff", "--no-color", base, to_head),
            anchors=_anchors(8),
            repository=ref,
            merge_base_sha=base,
        )
        return PreparedReload(
            snapshot=new_snapshot,
            context=ReviewContext(raw_input=new_snapshot.raw_input, anchors=_anchors(8)),
            notice=notice,
            from_head=from_head,
            checkout=ref,
            changed_paths=tuple(changed.path for changed in changed),
        )

    async def fetcher(to_head: str) -> None:
        from code_review.ingestion.repository import fetch_commit

        await fetch_commit(main_checkout, commit=to_head, base_ref=base)

    async def provider(key: str, to_head: str) -> RepositoryCheckout:
        return await add_worktree(
            main_checkout, name=key, commit=to_head, workspace=workspace
        )

    session = ReloadSession(
        slot=ReloadSlot(),
        max_reloads=2,
        fetcher=fetcher,
        switcher=switcher,
        provider=provider,
        initial_head=head_a,
        fetch_timeout=60,
    )

    started = time.monotonic()

    async def on_agent_done(role: object, count: int, status: str) -> None:
        print(f"agent_finished agent={role} findings={count} status={status}")

    # 模型客户端包装：第 2 次调用前确定性 push head_b——Agent 必然处于轮中
    # （首轮工具调用之后、下一轮开始之前），保证驻留检查点路径被触发
    class ReloadTriggerClient:
        def __init__(self, inner: object, trigger_head: str, trigger_on: int = 2) -> None:
            self._inner = inner
            self._head = trigger_head
            self._trigger_on = trigger_on
            self._calls = 0
            self.pushed_at_call: int | None = None

        async def complete(self, request: object) -> object:
            self._calls += 1
            if self.pushed_at_call is None and self._calls >= self._trigger_on:
                self.pushed_at_call = self._calls
                session.push(self._head)
                print(f"pushed {self._head[:12]} before call #{self._calls}", flush=True)
            return await self._inner.complete(request)  # type: ignore[attr-defined]

    trigger_model = ReloadTriggerClient(model, head_b, trigger_on=2)

    # 引擎级 run_agents 驱动完整循环（含检查点协议与通知注入）
    batch_holder: dict[str, AgentBatchResult] = {}

    async def drive() -> None:
        batch = await run_agents(
            context,
            config,
            trigger_model,  # type: ignore[arg-type]
            prompts=prompts,
            repository=main_checkout,
            reload_session=session,
            on_agent_done=on_agent_done,
        )
        batch_holder["batch"] = batch

    await asyncio.wait_for(drive(), timeout=900)
    elapsed = time.monotonic() - started

    batch = batch_holder["batch"]
    events = batch.tool_events
    reload_events = [e for e in events if e.tool == "(reload)"]
    # 输出结构化验收材料
    report = [
        "# 热更新真实模型验收（验收 16/17 + TODO-2）",
        "",
        f"- 远端：`{origin}`（file://，双 head PR 模拟）",
        f"- 初始 head：`{head_a[:12]}`；热更新至：`{head_b[:12]}`",
        f"- 应用结果：applied_head={session.applied_head} generation={session.generation}",
        f"- reload 记录：{[(r.status, r.to_head[:12], r.reason) for r in session.reload_log]}",
        f"- 作废产出：{len(session.superseded_outcomes)} 轮",
        f"- 总耗时：{elapsed:.1f}s",
        "",
        "## 验收 16（TODO-3）：模型是否重新取证",
        "",
        f"- `(reload)` 事件：{len(reload_events)} 次",
        "- 逐轮工具调用：",
    ]
    for event in events:
        report.append(
            f"  - round={event.round} tool={event.tool} status={event.status} "
            f"args={event.arguments[:120]}"
        )
    report.append("")
    report.append("## 产出意见（按代次归属）")
    report.append("")
    for finding in batch.raw_findings:
        report.append(
            f"- [{finding.severity.value}] {finding.location.path}:"
            f"{finding.location.start_line} {finding.description[:120]}"
        )
    report.append("")
    report.append("## TODO-2：用量")
    report.append("")
    report.append(f"- 总输入 tokens：{batch.usage.input_tokens}")
    report.append(f"- 总输出 tokens：{batch.usage.output_tokens}")
    report.append(f"- 作废轮数：{len(session.superseded_outcomes)}（其用量已计入总数）")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(report), encoding="utf-8")
    print(f"report={output}")
    print(f"applied={session.applied_head} gen={session.generation} elapsed={elapsed:.1f}s")

    # 判定：应用成功 + 重跑后仍成功 = 链路可用；人工复核报告中工具调用与锚点
    ok = session.applied_head == head_b and batch.failed == ()
    print("ACCEPTANCE:", "PASS" if ok else "CHECK-MANUALLY")
    return 0 if ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="真实模型热更新验收")
    parser.add_argument(
        "--output",
        default="runtime/exports/hot-reload-acceptance.md",
        help="验收材料输出路径",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main_async(Path(args.output))))


if __name__ == "__main__":
    main()
