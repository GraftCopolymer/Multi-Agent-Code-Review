import asyncio
from typing import Any, Literal

import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from code_review.ingestion.repository import RepositoryCheckout
from code_review.parsing.context import ReviewContext
from code_review.prompting.templates import PromptLibrary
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
)
from code_review.review.model import ModelClient, ModelRequest, ModelResult
from code_review.review.tooling import JsonTool, Tool, ToolRegistry
from code_review.review.tools import repository_tools

logger = structlog.get_logger()

_TOOL_NAME = "submit_arbitration"
_LABEL = "arbitration"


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

    def _invalid_params(self, call: ToolCall, exc: ValidationError) -> ChatMessage:
        reason = f"工具参数不合法: {exc.error_count()} 处错误"
        self._state.failures.append(reason)
        return ChatMessage(role="tool", content=reason, tool_call_id=call.id)

    async def invoke(self, payload: ArbitrationToolInput) -> dict[str, Any]:
        feedback = [
            _apply_decision(decision, index, self._findings_by_id, self._state, self._config)
            for index, decision in enumerate(payload.decisions)
        ]
        return {"results": feedback}


async def arbitrate(
    raw_findings: tuple[RawFinding, ...],
    context: ReviewContext,
    config: ReviewConfig,
    model: ModelClient,
    *,
    prompts: PromptLibrary | None = None,
    repository: RepositoryCheckout | None = None,
) -> ArbitrationOutcome:
    if len(raw_findings) < 2 or (not config.dedup_enabled and not config.arbitration_enabled):
        return _finalize(raw_findings, _State(), TokenUsage(), None)
    library = prompts if prompts is not None else PromptLibrary()
    prompt = library.render_arbitration(context, raw_findings, config)
    state = _State()
    findings_by_id = {finding.id: finding for finding in raw_findings}
    submit_tool = SubmitArbitrationTool(config, findings_by_id, state)
    tools: list[Tool] = [submit_tool]
    if repository is not None:
        tools.extend(repository_tools(repository))
    registry = ToolRegistry(tools, label=_LABEL)
    messages: list[ChatMessage] = list(prompt.messages)
    usage = TokenUsage()
    timeout_reason = f"仲裁模型调用超过 {config.request_timeout_seconds}s 超时"
    for round_index in range(1, config.arbitration_max_rounds + 1):
        request = ModelRequest(
            model=config.model,
            messages=tuple(messages),
            temperature=config.temperature,
            seed=config.seed,
            label=f"{_LABEL}:round-{round_index}",
            tools=registry.specs(),
        )
        try:
            async with asyncio.timeout(config.request_timeout_seconds):
                result: ModelResult = await model.complete(request)
        except TimeoutError:
            state.failures.append(timeout_reason)
            break
        except Exception as exc:
            reason = f"仲裁模型调用失败: {type(exc).__name__}: {str(exc)[:200]}"
            logger.warning("arbitration_call_failed", label=request.label, reason=reason)
            state.failures.append(reason)
            break
        usage = usage + TokenUsage(
            input_tokens=result.input_tokens or 0, output_tokens=result.output_tokens or 0
        )
        if not result.tool_calls:
            if result.finish_reason == "length":
                state.failures.append("仲裁模型输出因长度限制被截断")
            break
        messages.append(
            ChatMessage(role="assistant", content=result.text, tool_calls=result.tool_calls)
        )
        for call in result.tool_calls:
            if not registry.knows(call.name):
                state.failures.append(f"未知工具: {call.name}")
            messages.append(await registry.dispatch(call))
    else:
        # 轮数耗尽且模型仍在查证：去掉浏览工具再要一轮，只保留裁决提交通道
        if not state.decisions:
            usage = usage + await _force_final_submission(
                model, messages, submit_tool, config, state
            )
    return _finalize(raw_findings, state, usage, prompt.version)


async def _force_final_submission(
    model: ModelClient,
    messages: list[ChatMessage],
    submit_tool: SubmitArbitrationTool,
    config: ReviewConfig,
    state: _State,
) -> TokenUsage:
    submit_registry = ToolRegistry((submit_tool,), label=_LABEL)
    instruction = ChatMessage(
        role="user",
        content=(
            "查证轮数已用尽。请立即调用 submit_arbitration 提交当前证据下能得出的裁决；"
            "证据不足的意见用 needs_review 保留待复核，不要再请求更多材料。"
        ),
    )
    request = ModelRequest(
        model=config.model,
        messages=(*messages, instruction),
        temperature=config.temperature,
        seed=config.seed,
        label=f"{_LABEL}:wrap-up",
        tools=submit_registry.specs(),
    )
    try:
        async with asyncio.timeout(config.request_timeout_seconds):
            result: ModelResult = await model.complete(request)
    except TimeoutError:
        state.failures.append(f"仲裁收尾调用超过 {config.request_timeout_seconds}s 超时")
        return TokenUsage()
    except Exception as exc:
        reason = f"仲裁收尾调用失败: {type(exc).__name__}: {str(exc)[:200]}"
        logger.warning("arbitration_wrap_up_failed", label=request.label, reason=reason)
        state.failures.append(reason)
        return TokenUsage()
    for call in result.tool_calls:
        if not submit_registry.knows(call.name):
            state.failures.append(f"未知工具: {call.name}")
        await submit_registry.dispatch(call)
    if not state.decisions:
        state.failures.append("仲裁轮数耗尽，收尾调用未提交任何裁决")
    return TokenUsage(
        input_tokens=result.input_tokens or 0, output_tokens=result.output_tokens or 0
    )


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
