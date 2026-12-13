import asyncio
from typing import Literal

import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from code_review.parsing.context import ReviewContext
from code_review.prompting.templates import PromptLibrary
from code_review.review.contracts import (
    SEVERITY_RANK,
    ArbitrationDecision,
    FinalFinding,
    RawFinding,
    ReviewConfig,
    Severity,
)
from code_review.review.jsonio import extract_json_object
from code_review.review.model import ModelClient, ModelRequest, ModelResult

logger = structlog.get_logger()


class FinalOverride(BaseModel):
    model_config = ConfigDict(frozen=True)

    severity: Severity
    description: str
    suggestion: str
    confidence: float = Field(ge=0, le=1)


class GroupVerdict(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_ids: tuple[str, ...]
    verdict: Literal["duplicate", "conflict", "distinct"]
    rationale: str = ""
    final: FinalOverride | None = None


class ArbitrationOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    decisions: tuple[ArbitrationDecision, ...] = ()
    failures: tuple[str, ...] = ()
    final_findings: tuple[FinalFinding, ...] = ()


async def arbitrate(
    raw_findings: tuple[RawFinding, ...],
    context: ReviewContext,
    config: ReviewConfig,
    model: ModelClient,
    *,
    prompts: PromptLibrary | None = None,
) -> ArbitrationOutcome:
    if not raw_findings or (not config.dedup_enabled and not config.arbitration_enabled):
        return _passthrough(raw_findings)
    library = prompts if prompts is not None else PromptLibrary()
    prompt = library.render_arbitration(context, raw_findings, config)
    request = ModelRequest(
        model=config.model, messages=prompt.messages, temperature=config.temperature
    )
    timeout_reason = f"仲裁模型调用超过 {config.request_timeout_seconds}s 超时"
    try:
        async with asyncio.timeout(config.request_timeout_seconds):
            result: ModelResult = await model.complete(request)
    except TimeoutError:
        return _passthrough(raw_findings, (timeout_reason,))
    except Exception as exc:
        return _passthrough(raw_findings, (f"仲裁模型调用失败: {type(exc).__name__}",))
    try:
        groups, group_failures = _parse_groups(result.text)
    except ValueError as exc:
        return _passthrough(raw_findings, (f"仲裁输出无法解析: {exc}",))
    return _assemble(raw_findings, groups, group_failures, config)


def _passthrough(
    raw_findings: tuple[RawFinding, ...], failures: tuple[str, ...] = ()
) -> ArbitrationOutcome:
    finals = tuple(
        FinalFinding(
            id=f"final-{index + 1}",
            location=finding.location,
            kind=finding.kind,
            description=finding.description,
            severity=finding.severity,
            suggestion=finding.suggestion,
            confidence=finding.confidence,
            source_ids=(finding.id,),
            decision_ids=(),
        )
        for index, finding in enumerate(raw_findings)
    )
    return ArbitrationOutcome(decisions=(), failures=failures, final_findings=_sorted(finals))


def _sorted(finals: tuple[FinalFinding, ...]) -> tuple[FinalFinding, ...]:
    return tuple(
        sorted(
            finals,
            key=lambda finding: (
                SEVERITY_RANK[finding.severity],
                finding.location.path,
                finding.location.start_line,
            ),
        )
    )


def _parse_groups(text: str) -> tuple[tuple[GroupVerdict, ...], tuple[str, ...]]:
    payload = extract_json_object(text)
    if not isinstance(payload.get("groups"), list):
        raise ValueError("顶层必须是含 groups 数组的 JSON 对象")
    groups: list[GroupVerdict] = []
    failures: list[str] = []
    for index, item in enumerate(payload["groups"]):
        try:
            groups.append(GroupVerdict.model_validate(item))
        except ValidationError:
            failures.append(f"仲裁组 {index + 1} 格式不合法")
    return tuple(groups), tuple(failures)


def _assemble(
    raw_findings: tuple[RawFinding, ...],
    groups: tuple[GroupVerdict, ...],
    group_failures: tuple[str, ...],
    config: ReviewConfig,
) -> ArbitrationOutcome:
    findings_by_id = {finding.id: finding for finding in raw_findings}
    decisions: list[ArbitrationDecision] = []
    failures: list[str] = list(group_failures)
    claimed: set[str] = set()
    merged: list[FinalFinding] = []
    for group in groups:
        unknown = [sid for sid in group.source_ids if sid not in findings_by_id]
        if unknown:
            failures.append(f"仲裁组引用未知意见 ID: {', '.join(unknown)}")
            continue
        repeated = sorted({sid for sid in group.source_ids if sid in claimed})
        if repeated:
            failures.append(f"意见被多个仲裁组重复引用: {', '.join(repeated)}")
            continue
        if group.verdict == "distinct":
            continue
        if group.verdict == "duplicate" and not config.dedup_enabled:
            logger.warning(
                "arbitration_group_skipped", verdict="duplicate", reason="语义去重已关闭"
            )
            continue
        if group.verdict == "conflict" and not config.arbitration_enabled:
            logger.warning("arbitration_group_skipped", verdict="conflict", reason="冲突仲裁已关闭")
            continue
        if len(set(group.source_ids)) < 2:
            failures.append("仲裁组至少需要两条不同意见")
            continue
        claimed.update(group.source_ids)
        decision_id = f"arb-{len(decisions) + 1}"
        sources = [findings_by_id[sid] for sid in group.source_ids]
        top = min(sources, key=lambda finding: SEVERITY_RANK[finding.severity])
        decisions.append(
            ArbitrationDecision(
                id=decision_id,
                kind="merged" if group.verdict == "duplicate" else "conflict_resolved",
                source_ids=tuple(group.source_ids),
                rationale=group.rationale,
            )
        )
        merged.append(
            FinalFinding(
                id=f"final-{len(merged) + 1}",
                location=top.location,
                kind=top.kind,
                description=group.final.description if group.final else top.description,
                severity=group.final.severity if group.final else top.severity,
                suggestion=group.final.suggestion if group.final else top.suggestion,
                confidence=group.final.confidence if group.final else top.confidence,
                source_ids=tuple(group.source_ids),
                decision_ids=(decision_id,),
            )
        )
    rest = [finding for finding in raw_findings if finding.id not in claimed]
    passthrough = tuple(
        FinalFinding(
            id=f"final-{len(merged) + index + 1}",
            location=finding.location,
            kind=finding.kind,
            description=finding.description,
            severity=finding.severity,
            suggestion=finding.suggestion,
            confidence=finding.confidence,
            source_ids=(finding.id,),
            decision_ids=(),
        )
        for index, finding in enumerate(rest)
    )
    return ArbitrationOutcome(
        decisions=tuple(decisions),
        failures=tuple(failures),
        final_findings=_sorted(tuple(merged) + passthrough),
    )
