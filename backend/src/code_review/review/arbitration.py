"""仲裁 Agent：意见聚合、语义去重与冲突裁决，经 submit_arbitration 工具提交，多轮查证。"""

from collections.abc import Awaitable, Callable
from typing import Any, Literal

import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from code_review.ingestion.repository import RepositoryCheckout
from code_review.parsing.context import ReviewContext
from code_review.prompting.templates import PromptLibrary
from code_review.review.agents import AgentLineHook, AgentToolHook, BaseAgent
from code_review.review.contracts import (
    SEVERITY_RANK,
    ArbitrationDecision,
    ChatMessage,
    FinalFinding,
    RawFinding,
    ReviewConfig,
    Severity,
    TokenUsage,
    ToolCall,
    ToolEvent,
)
from code_review.review.model import ModelClient
from code_review.review.tooling import DispatchDetail, JsonTool, ToolRegistry
from code_review.review.tools import repository_tools

logger = structlog.get_logger()

_TOOL_NAME = "submit_arbitration"
_LABEL = "arbitration"

_WRAP_UP_INSTRUCTION = (
    "查证轮数已用尽。请立即调用 submit_arbitration 提交当前证据下能得出的裁决；"
    "证据不足的意见用 needs_review 保留待复核，不要再请求更多材料。"
)


class FinalOverrideInput(BaseModel):
    severity: Severity
    description: str = Field(min_length=1)
    suggestion: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)


class DecisionInput(BaseModel):
    source_ids: tuple[str, ...] = Field(min_length=1)
    action: Literal["merge", "resolve", "dismiss", "keep"]
    rationale: str = Field(min_length=1)
    final: FinalOverrideInput | None = None


class ArbitrationToolInput(BaseModel):
    decisions: tuple[DecisionInput, ...] = Field(min_length=1)


class RejectedDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    decision_index: int
    reason: str


class ArbitrationOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    decisions: tuple[ArbitrationDecision, ...] = ()
    failures: tuple[str, ...] = ()
    rejected_decisions: tuple[RejectedDecision, ...] = ()
    final_findings: tuple[FinalFinding, ...] = ()
    usage: TokenUsage = TokenUsage()
    prompt_version: str | None = None
    tool_events: tuple[ToolEvent, ...] = ()


class _MergedGroup(BaseModel):
    source_ids: tuple[str, ...]
    decision_id: str
    base: RawFinding
    final: FinalOverrideInput | None


class _State:
    def __init__(self) -> None:
        self.decisions: list[ArbitrationDecision] = []
        self.failures: list[str] = []
        self.rejected: list[RejectedDecision] = []
        self.claimed: set[str] = set()
        self.dismissed: set[str] = set()
        self.linked: dict[str, list[str]] = {}
        self.merged: list[_MergedGroup] = []


def _tool_description(config: ReviewConfig) -> str:
    allowed = ["dismiss", "keep"]
    if config.dedup_enabled:
        allowed.insert(0, "merge")
    if config.arbitration_enabled:
        allowed.insert(1, "resolve")
    return (
        "提交一批仲裁裁决。允许的 action: "
        + ", ".join(allowed)
        + "。每条裁决必须包含 source_ids、action、rationale；merge/resolve 可附 final。"
        "一次调用可以提交多组裁决，意见被处理后不可再次引用。"
    )


class SubmitArbitrationTool(JsonTool[ArbitrationToolInput]):
    """裁决提交工具：校验与执行共用 JsonTool 模板，参数级错误记入仲裁失败。"""

    name = _TOOL_NAME
    input_model = ArbitrationToolInput

    def __init__(
        self,
        config: ReviewConfig,
        findings_by_id: dict[str, RawFinding],
        state: _State,
    ) -> None:
        self.description = _tool_description(config)
        self._config = config
        self._findings_by_id = findings_by_id
        self._state = state

    def _invalid_params(self, call: ToolCall, exc: ValidationError) -> DispatchDetail:
        reason = f"工具参数不合法: {exc.error_count()} 处错误"
        self._state.failures.append(reason)
        return DispatchDetail(
            ChatMessage(role="tool", content=reason, tool_call_id=call.id), "invalid_params", False
        )

    async def invoke(self, payload: ArbitrationToolInput) -> dict[str, Any]:
        feedback = [
            _apply_decision(decision, index, self._findings_by_id, self._state, self._config)
            for index, decision in enumerate(payload.decisions)
        ]
        return {"results": feedback}


class ArbitrationAgent(BaseAgent):
    """仲裁 Agent：多轮仓库查证 + submit_arbitration 裁决提交 + 预算耗尽收尾。"""

    def __init__(
        self,
        *,
        model: ModelClient,
        config: ReviewConfig,
        raw_findings: tuple[RawFinding, ...],
        context: ReviewContext,
        prompts: PromptLibrary | None = None,
        repository: RepositoryCheckout | None = None,
        on_model_line: AgentLineHook | None = None,
        on_tool_call: AgentToolHook | None = None,
    ) -> None:
        self._raw_findings = raw_findings
        self._state = _State()
        self._findings_by_id = {finding.id: finding for finding in raw_findings}
        submit_tool = SubmitArbitrationTool(config, self._findings_by_id, self._state)
        tools: list[Any] = [submit_tool]
        if repository is not None:
            tools.extend(repository_tools(repository))
        super().__init__(
            model=model,
            model_name=config.model,
            label=_LABEL,
            registry=ToolRegistry(tools, label=_LABEL),
            max_rounds=config.arbitration_max_rounds,
            max_calls_per_round=None,
            timeout=config.request_timeout_seconds,
            temperature=config.temperature,
            seed=config.seed,
            on_model_line=on_model_line,
            on_tool_call=on_tool_call,
        )
        library = prompts if prompts is not None else PromptLibrary()
        prompt = library.render_arbitration(context, raw_findings, config)
        self._messages: list[ChatMessage] = list(prompt.messages)
        self._prompt_version = prompt.version
        self._config = config
        self._submit_registry = ToolRegistry((submit_tool,), label=_LABEL)

    def wrap_up_instruction(self) -> str:
        return _WRAP_UP_INSTRUCTION

    def on_unknown_tool(self, call: ToolCall, round_index: int) -> None:
        self._state.failures.append(f"未知工具: {call.name}")

    async def run(self) -> ArbitrationOutcome:
        outcome = await self.run_loop(self._messages)
        usage = outcome.usage
        if outcome.failure is not None:
            self._state.failures.append(outcome.failure)
        elif outcome.budget_exhausted:
            if not self._state.decisions:
                extra = await self.final_call(
                    self._messages,
                    instruction=self.wrap_up_instruction(),
                    registry=self._submit_registry,
                )
                usage = usage + extra.usage
                if extra.failure is not None:
                    self._state.failures.append(extra.failure)
                elif not self._state.decisions:
                    self._state.failures.append("仲裁轮数耗尽，收尾调用未提交任何裁决")
        elif outcome.finish_reason == "length":
            self._state.failures.append("仲裁模型输出因长度限制被截断")
        return _finalize(self._raw_findings, self._state, usage, self._prompt_version)


async def arbitrate(
    raw_findings: tuple[RawFinding, ...],
    context: ReviewContext,
    config: ReviewConfig,
    model: ModelClient,
    *,
    prompts: PromptLibrary | None = None,
    repository: RepositoryCheckout | None = None,
    on_model_line: AgentLineHook | None = None,
    on_tool_call: AgentToolHook | None = None,
    on_event: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None,
) -> ArbitrationOutcome:
    if len(raw_findings) < 2 or (not config.dedup_enabled and not config.arbitration_enabled):
        return _finalize(raw_findings, _State(), TokenUsage(), None)
    if on_event is not None:
        await on_event("arbitration_started", {})
    agent = ArbitrationAgent(
        model=model,
        config=config,
        raw_findings=raw_findings,
        context=context,
        prompts=prompts,
        repository=repository,
        on_model_line=on_model_line,
        on_tool_call=on_tool_call,
    )
    outcome = await agent.run()
    outcome = outcome.model_copy(update={"tool_events": tuple(agent.tool_events)})
    if on_event is not None:
        status = "failed" if outcome.failures and not outcome.decisions else "completed"
        await on_event(
            "agent_finished",
            {"agent": _LABEL, "status": status, "decisions_count": len(outcome.decisions)},
        )
    return outcome


def _apply_decision(
    decision: DecisionInput,
    index: int,
    findings_by_id: dict[str, RawFinding],
    state: _State,
    config: ReviewConfig,
) -> dict[str, str]:
    outcome: dict[str, str] = {"decision_index": str(index)}

    def reject(reason: str) -> dict[str, str]:
        # 被拒的裁决是模型的过程性纠错（反馈后可重试），不算调用级失败
        state.rejected.append(RejectedDecision(decision_index=index, reason=reason))
        outcome["rejected_reason"] = reason
        return outcome

    seen: set[str] = set()
    source_ids: list[str] = []
    for sid in decision.source_ids:
        if sid not in seen:
            seen.add(sid)
            source_ids.append(sid)
    unknown = [sid for sid in source_ids if sid not in findings_by_id]
    if unknown:
        return reject(f"引用未知意见 ID: {', '.join(unknown)}")
    repeated = [sid for sid in source_ids if sid in state.claimed]
    if repeated:
        return reject(f"意见已被其他裁决处理: {', '.join(repeated)}")
    min_count = 2 if decision.action in ("merge", "resolve") else 1
    if len(source_ids) < min_count:
        return reject(f"{decision.action} 至少需要 {min_count} 条意见")
    if decision.action == "merge" and not config.dedup_enabled:
        return reject("语义去重已关闭，不能 merge")
    if decision.action == "resolve" and not config.arbitration_enabled:
        return reject("冲突仲裁已关闭，不能 resolve")
    decision_id = f"arb-{len(state.decisions) + 1}"
    if decision.action == "merge":
        kind: Literal[
            "merged", "conflict_resolved", "dismissed", "kept", "needs_review"
        ] = "merged"
        sources = [findings_by_id[sid] for sid in source_ids]
        top = min(sources, key=lambda finding: SEVERITY_RANK[finding.severity])
        state.merged.append(
            _MergedGroup(
                source_ids=tuple(source_ids),
                decision_id=decision_id,
                base=top,
                final=decision.final,
            )
        )
        effect = f"合并 {', '.join(source_ids)} 为一条最终意见"
    elif decision.action == "resolve":
        if decision.final is None:
            kind = "needs_review"
            effect = f"冲突待复核，保留 {', '.join(source_ids)}"
        else:
            kind = "conflict_resolved"
            sources = [findings_by_id[sid] for sid in source_ids]
            top = min(sources, key=lambda finding: SEVERITY_RANK[finding.severity])
            state.merged.append(
                _MergedGroup(
                    source_ids=tuple(source_ids),
                    decision_id=decision_id,
                    base=top,
                    final=decision.final,
                )
            )
            effect = f"裁决 {', '.join(source_ids)} 为一条结论"
    elif decision.action == "dismiss":
        kind = "dismissed"
        state.dismissed.update(source_ids)
        effect = f"删除 {', '.join(source_ids)}"
    else:
        kind = "kept"
        effect = f"保留 {', '.join(source_ids)} 相互独立"
    state.claimed.update(source_ids)
    if kind in ("kept", "needs_review"):
        for sid in source_ids:
            state.linked.setdefault(sid, []).append(decision_id)
    state.decisions.append(
        ArbitrationDecision(
            id=decision_id, kind=kind, source_ids=tuple(source_ids), rationale=decision.rationale
        )
    )
    outcome["decision_id"] = decision_id
    outcome["effect"] = effect
    return outcome


def _finalize(
    raw_findings: tuple[RawFinding, ...],
    state: _State,
    usage: TokenUsage,
    prompt_version: str | None,
    failures: tuple[str, ...] = (),
) -> ArbitrationOutcome:
    consumed: set[str] = set()
    finals: list[FinalFinding] = []
    for group in state.merged:
        consumed.update(group.source_ids)
        finals.append(
            FinalFinding(
                id="pending",
                location=group.base.location,
                kind=group.base.kind,
                description=group.final.description if group.final else group.base.description,
                severity=group.final.severity if group.final else group.base.severity,
                suggestion=group.final.suggestion if group.final else group.base.suggestion,
                confidence=group.final.confidence if group.final else group.base.confidence,
                source_ids=group.source_ids,
                decision_ids=(group.decision_id,),
            )
        )
    for finding in raw_findings:
        if finding.id in consumed or finding.id in state.dismissed:
            continue
        finals.append(
            FinalFinding(
                id="pending",
                location=finding.location,
                kind=finding.kind,
                description=finding.description,
                severity=finding.severity,
                suggestion=finding.suggestion,
                confidence=finding.confidence,
                source_ids=(finding.id,),
                decision_ids=tuple(state.linked.get(finding.id, ())),
            )
        )
    ordered = sorted(
        finals,
        key=lambda finding: (
            SEVERITY_RANK[finding.severity],
            finding.location.path,
            finding.location.start_line,
        ),
    )
    numbered = [
        finding.model_copy(update={"id": f"final-{index + 1}"})
        for index, finding in enumerate(ordered)
    ]
    return ArbitrationOutcome(
        decisions=tuple(state.decisions),
        failures=tuple(state.failures) + failures,
        rejected_decisions=tuple(state.rejected),
        final_findings=tuple(numbered),
        usage=usage,
        prompt_version=prompt_version,
    )
