"""评审中热更新：fetch/switch 分离、单槽 pending、轮末驻留与冻结唤醒。

一个运行中 webhook 任务对应一个 ReloadSession：webhook 投递向槽位推送最新
head 并立即启动后台 fetch（append-only，只向本地对象库追加对象，对在跑
Agent 零影响）。Agent 在轮末检查点驻留：无 pending 零等待放行；有 pending
则等待 fetch 完成，消费切换材料并检出自己的 worktree。产出提交走确定性
新鲜度检查（代次等价，代码判定）；已完成 Agent 驻留（park）至冻结点，冻结
前到达的 push 唤醒其重跑（保留对话历史）。全部 Agent 驻留即冻结——冻结与
push/close 在同一把条件锁下串行，冻结时的 pending 转溢出供任务成功后补建。
失败/超时的 fetch 保 applied_head 继续，head 记为 skipped 进溢出。
单进程内存态：进程重启即丢失，恢复语义与既有约定一致。
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from pydantic import BaseModel

from code_review.ingestion.diff import ChangedFile
from code_review.parsing.context import ReviewContext, SourceSnapshot
from code_review.review.contracts import ReloadRecord

logger = structlog.get_logger()

_STATUS_LABELS = {"added": "新增", "modified": "修改", "deleted": "删除", "renamed": "重命名"}


class ReloadSlot:
    """单槽待处理 head：新事件直接覆盖，注入的是端点累积 diff。"""

    def __init__(self) -> None:
        self.pending: str | None = None
        self.on_push: Callable[[], None] | None = None

    def push(self, head_sha: str) -> None:
        self.pending = head_sha
        if self.on_push is not None:
            self.on_push()

    def peek_pending(self) -> str | None:
        return self.pending

    def take_pending(self) -> str | None:
        pending = self.pending
        self.pending = None
        return pending

    def has_pending(self) -> bool:
        return self.pending is not None


class PreparedReload(BaseModel):
    """一次热更新的应用材料：新快照、新上下文、注入通知与检出。

    checkout 是共享材料构建时的参考检出；派发到具体 Agent 时由会话替换为
    该 Agent 自己的 worktree（各树互不干扰）。
    """

    snapshot: SourceSnapshot
    context: ReviewContext
    notice: str
    from_head: str
    checkout: Any = None
    changed_paths: tuple[str, ...] = ()


def summarize_changed_files(changed_files: Iterable[ChangedFile]) -> str:
    """文件级变更摘要：哪些文件、状态与新增行号范围（通知模板新增段）。"""
    lines: list[str] = []
    for changed in changed_files:
        spans: list[str] = []
        for hunk in changed.hunks:
            # 摘要锚定真正新增的内容行（删除/上下文行不是新版本行号）
            new_lines = [
                entry.new_line
                for entry in hunk.entries
                if entry.kind == "added" and entry.new_line is not None
            ]
            if new_lines:
                spans.append(f"第 {min(new_lines)}–{max(new_lines)} 行")
        status = _STATUS_LABELS.get(changed.status, changed.status)
        span_text = "、".join(spans) if spans else "无新增行"
        lines.append(f"- {changed.path}（{status}，{span_text}）")
    return "\n".join(lines)


def render_reload_notice(
    *,
    from_head: str,
    to_head: str,
    diff_text: str,
    truncated: bool,
    file_summary: str | None = None,
) -> str:
    """热更新通知：模板见 docs/tasks-12-13-decisions.md，含文件级变更摘要段。"""
    stamp = datetime.now(UTC).strftime("%Y年%m月%d日 %H:%M:%S")
    lines = [
        f"在 {stamp}，有新的变更到来，变更详情：",
        f"{from_head} -> {to_head}",
        "变更文件：",
        file_summary if file_summary else "（无法生成文件级摘要，请使用仓库工具查看）",
        "变更内容：",
        diff_text,
    ]
    if truncated:
        lines.append("（变更内容超过输入预算，已截断；完整变更可使用仓库工具查看）")
    lines.append(
        "相关修改已同步，可使用仓库工具查看最新变更。此前基于旧版本的意见已作废，"
        "请基于最新代码重新核查，并重新提交完整的 JSON 意见；引用变更文件中的证据前请重新读取。"
    )
    return "\n".join(lines)


@dataclass
class ReloadDirective:
    """轮末检查点的切换指令：Agent 消费材料完成自己的 worktree 切换。"""

    generation: int
    head: str
    prepared: PreparedReload


FetchFn = Callable[[str], Awaitable[None]]
SwitchFn = Callable[..., Awaitable[PreparedReload]]
ProviderFn = Callable[[str, str], Awaitable[Any]]


class ReloadSession:
    """热更新协调：后台 fetch 循环 + 轮末驻留检查点 + 验收新鲜度 + 冻结唤醒。

    - push：登记 pending 并立即启动后台 fetch（append-only，无害）。
    - round_gate：轮末检查点。无 pending 且无在途 fetch 时零等待放行；有未决
      变更时驻留等待其 resolution（应用/跳过/失败），应用后返回切换指令。
    - submit：产出验收——代次与当前一致才有效（确定性新鲜度检查）。
    - park：已完成 Agent 驻留。全部 Agent 驻留即冻结（与 push 同锁串行）；
      冻结前应用的新版本唤醒驻留 Agent 重跑（返回 True），冻结后返回 False。
    """

    def __init__(
        self,
        *,
        slot: ReloadSlot,
        max_reloads: int,
        fetcher: FetchFn,
        switcher: SwitchFn,
        initial_head: str,
        provider: ProviderFn | None = None,
        on_applied: Callable[[str, str], Awaitable[None]] | None = None,
        fetch_timeout: float = 120.0,
    ) -> None:
        self._slot = slot
        self._max = max_reloads
        self._fetcher = fetcher
        self._switcher = switcher
        self._provider = provider
        self._initial_head = initial_head
        self._on_applied = on_applied
        self._fetch_timeout = fetch_timeout
        self._agent_keys: list[str] = []
        self._agent_checkouts: dict[str, Any] = {}
        self._consumed: dict[str, int] = {}
        self._parked: dict[str, int] = {}
        self._generation = 0
        self._generation_heads: list[str] = []
        self._reload_count = 0
        self._applied_head: str | None = None
        self._prepared: PreparedReload | None = None
        self._overflow: str | None = None
        self._fetching: str | None = None
        self._fetch_task: asyncio.Task[None] | None = None
        self._closed = False
        self._cond = asyncio.Condition()
        self._voided: list[Any] = []
        self.reload_log: list[ReloadRecord] = []
        self.snapshot: SourceSnapshot | None = None
        self.context: ReviewContext | None = None
        slot.on_push = self._kick_fetch
        if slot.peek_pending() is not None:
            # 会话创建前已登记的投递同样要取回
            self._kick_fetch()

    def bind(self, agents: list[Any]) -> None:
        self._agent_keys = [agent.agent_name for agent in agents]

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def applied_head(self) -> str | None:
        return self._applied_head

    @property
    def reload_count(self) -> int:
        return self._reload_count

    @property
    def overflow_head(self) -> str | None:
        return self._overflow or (self._slot.peek_pending() if self._closed else None)

    @property
    def superseded_outcomes(self) -> list[Any]:
        return list(self._voided)

    def head_for_generation(self, generation: int) -> str:
        """产出归属：代次 → 该产出所基于的 head（代次 0 即初始版本）。"""
        if generation <= 0 or generation > len(self._generation_heads):
            return self._initial_head
        return self._generation_heads[generation - 1]

    def push(self, head: str) -> bool:
        """登记待处理 head；冻结后转溢出（投递层走补建流程），同 head 幂等。"""
        if head == self._effective_head():
            return True
        if self._closed:
            self._overflow = head
            return False
        self._slot.push(head)
        return True

    def void(self, key: str, outcome: Any) -> None:
        self._voided.append(outcome)

    async def submit(self, key: str, outcome: Any) -> bool:
        """产出验收：代次一致才有效；过期产出整体作废（调用方 void 留档）。"""
        async with self._cond:
            return bool(outcome.generation == self._generation)

    async def park(self, key: str, generation: int) -> bool:
        """已完成 Agent 驻留（携带其产出所基于的代次）。

        False=冻结退出；True=存在未消费的新版本，唤醒重跑。
        """
        async with self._cond:
            self._parked[key] = generation
            self._maybe_freeze_locked()
            while True:
                if self._closed:
                    self._parked.pop(key, None)
                    return False
                if self._generation > generation:
                    self._parked.pop(key, None)
                    return True
                await self._cond.wait()

    async def round_gate(self, key: str) -> ReloadDirective | None:
        """轮末检查点：返回切换指令（需消费）或 None（零等待放行）。"""
        async with self._cond:
            while True:
                if self._generation > self._consumed.get(key, 0):
                    prepared = self._require_prepared_locked(key)
                    self._consumed[key] = self._generation
                    assert self._applied_head is not None
                    return ReloadDirective(
                        generation=self._generation,
                        head=self._applied_head,
                        prepared=prepared,
                    )
                if self._closed:
                    return None
                if self._slot.peek_pending() is not None:
                    self._kick_fetch()
                if self._slot.peek_pending() is None and self._fetching is None:
                    return None
                await self._cond.wait()

    async def finish(self) -> None:
        """关闭会话：在途 fetch 的 head 记为 skipped（不静默丢失），并等待后台任务收敛。

        等待有界（不阻塞 worker 终态清理）；超时的后台任务随后自行退出（closed
        已置位，所有锁路径短路），不产生额外状态变更。
        """
        async with self._cond:
            self._closed = True
            if self._fetching is not None:
                self._overflow = self._fetching
            self._cond.notify_all()
        task = self._fetch_task
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=5.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                task.cancel()

    def _effective_head(self) -> str:
        return self._applied_head or self._initial_head

    def _kick_fetch(self) -> None:
        if self._closed:
            return
        if self._fetch_task is not None and not self._fetch_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # 无事件循环时不启动；检查点驻留前会补启动
        self._fetch_task = loop.create_task(self._fetch_loop())

    def _maybe_freeze_locked(self) -> None:
        if self._closed or not self._agent_keys:
            return
        if len(self._parked) >= len(self._agent_keys) and all(
            generation == self._generation for generation in self._parked.values()
        ):
            # 冻结=全员驻留且产出都基于当前版本；过期驻留者会被唤醒重跑后再驻留
            self._closed = True
            self._cond.notify_all()

    def _require_prepared_locked(self, key: str) -> PreparedReload:
        assert self._prepared is not None
        checkout = self._agent_checkouts.get(key, self._prepared.checkout)
        return self._prepared.model_copy(update={"checkout": checkout})

    def _fail_locked(self, from_head: str, head: str, reason: str) -> None:
        """fetch/检出/工作树失败：不切换、保旧版、计数 +1、head 转溢出补建。"""
        logger.warning("reload_apply_failed", to_head=head[:12], reason=reason)
        self.reload_log.append(
            ReloadRecord(from_head=from_head, to_head=head, status="failed", reason=reason)
        )
        self._reload_count += 1
        self._overflow = head
        self._cond.notify_all()

    async def _fetch_loop(self) -> None:
        """后台取回循环：逐个消费 pending，取回成功即构建材料并应用。"""
        while True:
            head: str | None = None
            async with self._cond:
                if self._closed:
                    return
                head = self._slot.take_pending()
                if head is None:
                    return
                if head == self._effective_head():
                    self._cond.notify_all()
                    continue
                if self._reload_count >= self._max:
                    # 达上限不再注入：直接转溢出，任务成功后补建
                    self._overflow = head
                    self._cond.notify_all()
                    continue
                self._fetching = head
            from_head = self._effective_head()
            try:
                async with asyncio.timeout(self._fetch_timeout):
                    await self._fetcher(head)
            except Exception as exc:  # noqa: BLE001 — 失败保旧版继续评审
                reason = (
                    f"fetch 超过 {self._fetch_timeout}s 超时"
                    if isinstance(exc, TimeoutError)
                    else f"{type(exc).__name__}: {str(exc)[:200]}"
                )
                async with self._cond:
                    self._fetching = None
                    self._fail_locked(from_head, head, reason)
                continue
            try:
                material = await self._switcher(from_head=from_head, to_head=head)
            except Exception as exc:  # noqa: BLE001 — 检出失败不自动重试
                async with self._cond:
                    self._fetching = None
                    self._fail_locked(from_head, head, f"{type(exc).__name__}: {str(exc)[:200]}")
                continue
            async with self._cond:
                while not self._agent_keys and not self._closed:
                    # 未绑定 Agent 前不应用：工作树按 Agent 名惰性创建
                    await self._cond.wait()
                if self._closed:
                    self._fetching = None
                    self._overflow = head
                    self._cond.notify_all()
                    continue
            if self._provider is not None:
                try:
                    checkouts = {
                        key: await self._provider(key, head) for key in self._agent_keys
                    }
                except Exception as exc:  # noqa: BLE001 — 工作树失败等同检出失败
                    async with self._cond:
                        self._fetching = None
                        self._fail_locked(
                            from_head, head, f"{type(exc).__name__}: {str(exc)[:200]}"
                        )
                    continue
            else:
                checkouts = {}
            async with self._cond:
                self._fetching = None
                if self._closed:
                    # 冻结竞态：材料已建但不切换，head 转溢出补建
                    self._overflow = head
                    self._cond.notify_all()
                    continue
                self._agent_checkouts.update(checkouts)
                self._applied_head = head
                self._generation += 1
                self._generation_heads.append(head)
                self._reload_count += 1
                self._prepared = material
                self.snapshot = material.snapshot
                self.context = material.context
                self.reload_log.append(
                    ReloadRecord(from_head=from_head, to_head=head, status="applied")
                )
                self._cond.notify_all()
            if self._on_applied is not None:
                try:
                    await self._on_applied(from_head, head)
                except Exception as exc:  # noqa: BLE001 — 追溯记录失败不阻断评审
                    logger.warning("reload_trace_failed", reason=str(exc))


class HotReloadRegistry:
    """任务到热更新槽位的登记表：webhook 投递据此向运行中任务推送 head。"""

    def __init__(self) -> None:
        self._slots: dict[Any, ReloadSlot] = {}

    def register(self, task_id: Any) -> ReloadSlot:
        slot = self._slots.get(task_id)
        if slot is None:
            slot = ReloadSlot()
            self._slots[task_id] = slot
        return slot

    def peek(self, task_id: Any) -> str | None:
        """运行中任务当前待处理的 head；未注册返回 None。"""
        slot = self._slots.get(task_id)
        return slot.peek_pending() if slot is not None else None

    def push(self, task_id: Any, head_sha: str) -> bool:
        """向运行中任务登记待处理 head；任务未注册（未领取/非运行中）返回 False。"""
        slot = self._slots.get(task_id)
        if slot is None:
            return False
        superseded = slot.peek_pending()
        slot.push(head_sha)
        if superseded is not None:
            logger.info(
                "reload_pending_superseded",
                task_id=str(task_id),
                from_head=superseded[:12],
                to_head=head_sha[:12],
            )
        return True

    def release(self, task_id: Any) -> ReloadSlot | None:
        return self._slots.pop(task_id, None)
