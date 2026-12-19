"""评审中热更新：单槽 pending、代次一致性屏障与检出应用。

一个运行中 webhook 任务对应一个 ReloadSession：webhook 投递向槽位推送最新
head；Agent 在轮边界、产出提交与退出三个检查点进入屏障，集齐后统一裁决——
应用热更新（作废重跑）或放行（产出有效）。应用由注入的 applier 执行（检出
新 head、计算增量 diff、组装通知），失败时保留待处理 head 并计入次数。
单进程内存态：进程重启即丢失，恢复语义与既有约定一致。
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import structlog
from pydantic import BaseModel

from code_review.ingestion.repository import RepositoryCheckout
from code_review.parsing.context import ReviewContext, SourceSnapshot
from code_review.review.contracts import ReloadRecord

logger = structlog.get_logger()


class ReloadSlot:
    """单槽待处理 head：新事件直接覆盖，注入的是端点累积 diff。"""

    def __init__(self) -> None:
        self.pending: str | None = None

    def push(self, head_sha: str) -> None:
        self.pending = head_sha

    def peek_pending(self) -> str | None:
        return self.pending

    def take_pending(self) -> str | None:
        pending = self.pending
        self.pending = None
        return pending

    def has_pending(self) -> bool:
        return self.pending is not None


class PreparedReload(BaseModel):
    """一次热更新的应用材料：新快照、新上下文、注入通知与新检出。"""

    snapshot: SourceSnapshot
    context: ReviewContext
    notice: str
    from_head: str
    checkout: RepositoryCheckout | None = None
    changed_paths: tuple[str, ...] = ()


def render_reload_notice(*, from_head: str, to_head: str, diff_text: str, truncated: bool) -> str:
    """热更新通知：模板见 docs/tasks-12-13-decisions.md。"""
    stamp = datetime.now(UTC).strftime("%Y年%m月%d日 %H:%M:%S")
    lines = [
        f"在 {stamp}，有新的变更到来，变更详情：",
        f"{from_head} -> {to_head}",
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


class ReloadSession:
    """Agent 检查点屏障 + 热更新应用协调。

    检查点（轮边界、产出提交、退出）集齐全部 Agent 后统一裁决：
    有待处理 head 且未达上限 → 应用并作废本次产出（返回 False）；
    否则放行（返回 True）。失败的应用计入次数并保留 head 供补建。
    """

    def __init__(
        self,
        *,
        slot: ReloadSlot,
        max_reloads: int,
        applier: Any,
        initial_head: str,
        on_applied: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> None:
        self._slot = slot
        self._max = max_reloads
        self._applier = applier
        self._initial_head = initial_head
        self._on_applied = on_applied
        self._agents: list[Any] = []
        self._count = 0
        self._generation = 0
        self._reload_count = 0
        self._applied_head: str | None = None
        self._overflow: str | None = None
        self._arrived: set[str] = set()
        self._applying = False
        self._closed = False
        self._cond = asyncio.Condition()
        self._voided: list[Any] = []
        self.reload_log: list[ReloadRecord] = []
        self.snapshot: SourceSnapshot | None = None
        self.context: ReviewContext | None = None

    def bind(self, agents: list[Any]) -> None:
        self._agents = list(agents)
        self._count = len(self._agents)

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

    def push(self, head: str) -> bool:
        if self._closed:
            return False
        self._slot.push(head)
        return True

    def void(self, key: str, outcome: Any) -> None:
        self._voided.append(outcome)

    async def submit(self, key: str, outcome: Any) -> bool:
        """产出检查点：返回 True 表示产出有效，False 表示已被热更新作废。"""
        return await self._checkpoint(key, outcome.generation)

    async def retire(self, key: str) -> bool:
        """退出检查点：pending 存在时参与屏障，可能被作废重跑；退出后不再参与集齐。"""
        ok = await self._checkpoint(key, self._generation)
        if ok:
            async with self._cond:
                self._count -= 1
                self._cond.notify_all()
        return ok

    async def round_gate(self, key: str) -> int:
        """轮边界检查点：参与屏障裁决，返回当前 generation 供预算重置判断。"""
        await self._checkpoint(key, self._generation)
        return self._generation

    async def finish(self) -> None:
        async with self._cond:
            self._closed = True
            self._cond.notify_all()

    async def _checkpoint(self, key: str, gen0: int) -> bool:
        async with self._cond:
            while True:
                if self._applying:
                    await self._cond.wait()
                    continue
                if self._generation != gen0:
                    return False
                if self._closed:
                    return True
                self._arrived.add(key)
                if len(self._arrived) >= self._count:
                    return await self._adjudicate()
                await self._cond.wait()

    async def _adjudicate(self) -> bool:
        """集齐裁决（调用方持有条件锁）：应用待处理变更或放行本次产出。"""
        head = self._slot.take_pending()
        if head is not None and head == self._applied_head:
            head = None
        if head is not None and not self._closed and self._reload_count < self._max:
            from_head = self._applied_head or self._initial_head
            self._applying = True
            self._cond.notify_all()
            prepared: PreparedReload | None = None
            reason: str | None = None
            try:
                prepared = await self._applier(from_head=from_head, to_head=head)
            except Exception as exc:  # noqa: BLE001 — 检出失败保留旧版本继续评审
                reason = f"{type(exc).__name__}: {str(exc)[:200]}"
                logger.warning("reload_apply_failed", to_head=head[:12], reason=reason)
            if prepared is not None:
                for agent in self._agents:
                    agent.apply_reload(prepared)
                self.snapshot = prepared.snapshot
                self.context = prepared.context
                self._applied_head = head
                self._generation += 1
                self.reload_log.append(
                    ReloadRecord(from_head=from_head, to_head=head, status="applied")
                )
                if self._on_applied is not None:
                    try:
                        await self._on_applied(from_head, head)
                    except Exception as exc:  # noqa: BLE001 — 追溯记录失败不阻断评审
                        logger.warning("reload_trace_failed", reason=str(exc))
            else:
                self.reload_log.append(
                    ReloadRecord(from_head=from_head, to_head=head, status="failed", reason=reason)
                )
                # 检出失败不自动重试：待处理 head 直接转溢出，任务成功结束后补建
                self._overflow = head
            self._reload_count += 1
            self._applying = False
            self._arrived.clear()
            self._cond.notify_all()
            return prepared is None
        if head is not None:
            self._overflow = head
        self._arrived.clear()
        self._cond.notify_all()
        return True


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
