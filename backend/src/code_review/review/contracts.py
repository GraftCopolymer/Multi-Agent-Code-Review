from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    input_json: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _validate_owner(self) -> "ReviewDraft":
        if self.project_id is None and self.requested_by is None:
            raise ValueError("任务必须归属一个项目或用户")
        return self


class ReviewTask(BaseModel):
    id: UUID
    project_id: UUID | None
    requested_by: UUID | None
    trigger: str
    source: str
    target: ReviewTarget
    config_snapshot: dict[str, Any]
    input_json: dict[str, Any] | None = None
    state: TaskState
    created_at: datetime | None = None
    started_at: datetime | None
    ended_at: datetime | None


class AgentRole(StrEnum):
    SECURITY = "security"
    LOGIC_BOUNDARY = "logic_boundary"
    PERFORMANCE = "performance"
    CONFORMANCE = "conformance"


AGENT_ORDER: tuple[AgentRole, ...] = (
    AgentRole.SECURITY,
    AgentRole.LOGIC_BOUNDARY,
    AgentRole.PERFORMANCE,
    AgentRole.CONFORMANCE,
)


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


SEVERITY_RANK: dict[Severity, int] = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
}


class FindingLocation(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    side: Literal["old", "new"] = "new"
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)

    @model_validator(mode="after")
    def _validate_range(self) -> "FindingLocation":
        if self.start_line > self.end_line:
            raise ValueError("start_line 不能大于 end_line")
        return self


class EvidenceRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    side: Literal["old", "new"] = "new"
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)

    @model_validator(mode="after")
    def _validate_range(self) -> "EvidenceRef":
        if self.start_line > self.end_line:
            raise ValueError("start_line 不能大于 end_line")
        return self


class RawFinding(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    agent: AgentRole
    location: FindingLocation
    kind: str
    description: str
    severity: Severity
    suggestion: str
    confidence: float = Field(ge=0, le=1)
    trigger: str
    impact: str
    evidence: tuple[EvidenceRef, ...] = ()


class FileSnapshotMeta(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    status: str
    changed_lines: tuple[int, ...] = ()


class AgentRunFailure(BaseModel):
    model_config = ConfigDict(frozen=True)

    agent: AgentRole
    reason: str


class ToolPolicy(BaseModel):
    """评审 Agent 的仓库工具预算：轮数、每轮调用数、结果条数与字节数上限。"""

    max_rounds: int = Field(default=3, ge=1)
    max_calls_per_round: int = Field(default=6, ge=1)
    max_results: int = Field(default=20, ge=1)
    max_bytes: int = Field(default=4_000, ge=1)


class ToolEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    agent: str
    round: int
    tool: str
    arguments: str
    status: str
    truncated: bool
    duration_ms: int


class TokenUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
        )


class ToolCall(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    arguments: str


class ToolSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    parameters: dict[str, Any]


class ChatMessage(BaseModel):
    model_config = ConfigDict(frozen=True)

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_call_id: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()


class ReviewConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: str
    enabled_agents: frozenset[AgentRole] = frozenset(AgentRole)
    context_level: Literal["diff", "files", "repository"] = "files"
    focus: str | None = None
    prompt_overrides: dict[AgentRole, str] = Field(default_factory=dict)
    temperature: float = 0.0
    seed: int | None = None
    use_tree_sitter: bool = True
    max_context_bytes: int = 24_000
    max_input_bytes: int = 200_000
    input_context_lines: int = Field(default=3, ge=0)
    tool_policy: ToolPolicy = Field(default_factory=ToolPolicy)
    rules_active_version: int | None = None
    dedup_enabled: bool = True
    arbitration_enabled: bool = True
    arbitration_max_rounds: int = Field(default=10, ge=1)
    request_timeout_seconds: float = 7_200.0
    low_severity_green_limit: int = 3

    @model_validator(mode="after")
    def _validate_enabled_agents(self) -> "ReviewConfig":
        if not self.enabled_agents:
            raise ValueError("至少启用一个评审 Agent")
        return self


class AgentBatchResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    raw_findings: tuple[RawFinding, ...] = ()
    attempted: tuple[AgentRole, ...] = ()
    succeeded: tuple[AgentRole, ...] = ()
    failed: tuple[AgentRunFailure, ...] = ()
    usage: TokenUsage = TokenUsage()
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    rejected_count: int = 0
    rules_used: tuple[str, ...] = ()
    tool_events: tuple[ToolEvent, ...] = ()


class ReloadRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    from_head: str
    to_head: str
    status: Literal["applied", "failed"]
    reason: str | None = None


class ArbitrationDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    kind: Literal["merged", "conflict_resolved", "dismissed", "kept", "needs_review"]
    source_ids: tuple[str, ...]
    rationale: str


class FinalFinding(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    location: FindingLocation
    kind: str
    description: str
    severity: Severity
    suggestion: str
    confidence: float = Field(ge=0, le=1)
    source_ids: tuple[str, ...]
    decision_ids: tuple[str, ...]


class Coverage(BaseModel):
    model_config = ConfigDict(frozen=True)

    complete: bool
    attempted: tuple[AgentRole, ...]
    succeeded: tuple[AgentRole, ...]
    failed: tuple[AgentRunFailure, ...]
    input_complete: bool = True
    input_files_declared: int | None = None
    input_files_in_diff: int | None = None


class Conclusion(BaseModel):
    model_config = ConfigDict(frozen=True)

    verdict: Literal["red", "yellow", "green"]
    rationale: str


class ReviewResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: Literal["completed", "partial", "failed"]
    version: str
    merge_base: str | None = None
    input_bytes: int = 0
    input_budget: int = 0
    input_truncated: bool = False
    input_ratio: float = 1.0
    rules_used: tuple[str, ...] = ()
    tool_events: tuple[ToolEvent, ...] = ()
    raw_findings: tuple[RawFinding, ...] = ()
    superseded_findings: tuple[RawFinding, ...] = ()
    reloads: tuple[ReloadRecord, ...] = ()
    input_diff: str = ""
    file_snapshots: tuple[FileSnapshotMeta, ...] = ()
    file_bodies: dict[str, str] = Field(default_factory=dict)
    arbitration: tuple[ArbitrationDecision, ...] = ()
    arbitration_failures: tuple[str, ...] = ()
    final_findings: tuple[FinalFinding, ...] = ()
    coverage: Coverage
    conclusion: Conclusion
    usage: TokenUsage = TokenUsage()
    prompt_versions: dict[str, str] = Field(default_factory=dict)
