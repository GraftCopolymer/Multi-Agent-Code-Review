import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator


class TaskState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


TERMINAL_STATES = frozenset(
    {TaskState.CANCELLED, TaskState.COMPLETED, TaskState.PARTIAL, TaskState.FAILED}
)


class ReviewTarget(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: str
    object_key: str
    version: str


class ReviewDraft(BaseModel):
    project_id: UUID | None = None
    requested_by: UUID | None = None
    trigger: str
    source: str
    target: ReviewTarget
    config_snapshot: dict[str, Any]

    @model_validator(mode="after")
    def _validate_single_owner(self) -> "ReviewDraft":
        if (self.project_id is None) == (self.requested_by is None):
            raise ValueError("任务必须且只能归属一个项目或用户")
        return self


class ReviewTask(BaseModel):
    id: UUID
    project_id: UUID | None
    requested_by: UUID | None
    trigger: str
    source: str
    target: ReviewTarget
    config_snapshot: dict[str, Any]
    state: TaskState
    started_at: datetime | None
    ended_at: datetime | None


def next_task_id() -> uuid.UUID:
    return uuid.uuid4()
