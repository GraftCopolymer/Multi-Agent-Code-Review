"""评审中热更新的登记表：webhook 投递向运行中任务推送待处理 head。

单进程内存态：worker 领取 webhook 任务时 register，终态 finally release；
进程重启即丢失，恢复语义与既有约定一致（运行中任务标记为失败）。
"""

import uuid
from uuid import UUID

import structlog

logger = structlog.get_logger()


class ReloadSlot:
    """单个运行中任务的热更新槽位：只保留最新待处理 head（单槽合并）。"""

    def __init__(self) -> None:
        self.pending: str | None = None
        self.applied: str | None = None
        self.reload_count: int = 0

    def push(self, head_sha: str) -> None:
        self.pending = head_sha

    def take_pending(self) -> str | None:
        pending = self.pending
        self.pending = None
        return pending

    def has_pending(self) -> bool:
        return self.pending is not None


class HotReloadRegistry:
    def __init__(self) -> None:
        self._slots: dict[UUID, ReloadSlot] = {}

    def register(self, task_id: uuid.UUID) -> ReloadSlot:
        slot = ReloadSlot()
        self._slots[task_id] = slot
        return slot

    def push(self, task_id: uuid.UUID, head_sha: str) -> bool:
        """向运行中任务登记待处理 head；任务未注册（未领取/非运行中）返回 False。"""
        slot = self._slots.get(task_id)
        if slot is None:
            return False
        superseded = slot.pending
        slot.push(head_sha)
        if superseded is not None:
            logger.info(
                "reload_pending_superseded",
                task_id=str(task_id),
                from_head=superseded[:12],
                to_head=head_sha[:12],
            )
        return True

    def release(self, task_id: uuid.UUID) -> ReloadSlot | None:
        return self._slots.pop(task_id, None)
