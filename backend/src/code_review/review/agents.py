import asyncio
from typing import Any

import structlog
from pydantic import ValidationError

from code_review.parsing.context import ReviewContext
from code_review.prompting.templates import PromptLibrary
from code_review.review.contracts import (
    AGENT_ORDER,
    AgentBatchResult,
    AgentRole,
    AgentRunFailure,
    EvidenceRef,
    FindingLocation,
    RawFinding,
    ReviewConfig,
    Severity,
    TokenUsage,
)
from code_review.review.jsonio import extract_json_object
from code_review.review.model import ModelClient, ModelRequest, ModelResult

logger = structlog.get_logger()


async def run_agents(
    context: ReviewContext,
    config: ReviewConfig,
    model: ModelClient,
    *,
    prompts: PromptLibrary | None = None,
) -> AgentBatchResult:
    library = prompts if prompts is not None else PromptLibrary()
    roles = [role for role in AGENT_ORDER if role in config.enabled_agents]
    outcomes = await asyncio.gather(
        *(_run_one(role, context, config, model, library) for role in roles)
    )
    raw_findings: list[RawFinding] = []
    succeeded: list[AgentRole] = []
    failed: list[AgentRunFailure] = []
    usage = TokenUsage()
    prompt_versions: dict[str, str] = {}
    rejected_total = 0
    for role, findings, role_usage, failure, version, rejected in outcomes:
        prompt_versions[role.value] = version
        usage = usage + role_usage
        rejected_total += rejected
        if failure is not None:
            failed.append(AgentRunFailure(agent=role, reason=failure))
            continue
        succeeded.append(role)
        raw_findings.extend(findings)
    return AgentBatchResult(
        raw_findings=tuple(raw_findings),
        attempted=tuple(roles),
        succeeded=tuple(succeeded),
        failed=tuple(failed),
        usage=usage,
        prompt_versions=prompt_versions,
        rejected_count=rejected_total,
    )


async def _run_one(
    role: AgentRole,
    context: ReviewContext,
    config: ReviewConfig,
    model: ModelClient,
    library: PromptLibrary,
) -> tuple[AgentRole, list[RawFinding], TokenUsage, str | None, str, int]:
    prompt = library.render(role, context, config)
    request = ModelRequest(
        model=config.model,
        messages=prompt.messages,
        temperature=config.temperature,
        seed=config.seed,
        label=f"agent:{role.value}",
    )
    timeout_reason = f"模型调用超过 {config.request_timeout_seconds}s 超时"
    try:
        async with asyncio.timeout(config.request_timeout_seconds):
            result: ModelResult = await model.complete(request)
    except TimeoutError:
        return role, [], TokenUsage(), timeout_reason, prompt.version, 0
    except Exception as exc:
        reason = f"模型调用失败: {type(exc).__name__}: {str(exc)[:200]}"
        logger.warning("model_call_failed", label=request.label, reason=reason)
        return role, [], TokenUsage(), reason, prompt.version, 0
    usage = TokenUsage(
        input_tokens=result.input_tokens or 0,
        output_tokens=result.output_tokens or 0,
    )
    try:
        findings, rejected = _parse_findings(role, result.text, context)
    except ValueError as exc:
        return role, [], usage, f"评审输出无法解析: {exc}", prompt.version, 0
    return role, findings, usage, None, prompt.version, rejected


def _parse_findings(
    role: AgentRole, text: str, context: ReviewContext
) -> tuple[list[RawFinding], int]:
    payload = extract_json_object(text)
    if not isinstance(payload.get("findings"), list):
        raise ValueError("顶层必须是含 findings 数组的 JSON 对象")
    accepted = _accepted_lines(context)
    findings: list[RawFinding] = []
    rejected = 0
    for item in payload["findings"]:
        finding_id = f"{role.value}-{len(findings) + 1}"
        finding = _validated_finding(role, finding_id, item, accepted)
        if finding is not None:
            findings.append(finding)
        else:
            rejected += 1
    return findings, rejected


def _accepted_lines(context: ReviewContext) -> dict[tuple[str, str], set[int]]:
    accepted: dict[tuple[str, str], set[int]] = {}
    for anchor in context.anchors:
        accepted.setdefault((anchor.path, anchor.side), set()).add(anchor.line)
    for block in (*context.file_blocks, *context.related_blocks):
        lines = accepted.setdefault((block.path, "new"), set())
        lines.update(range(block.start_line, block.end_line + 1))
    return accepted


def _location_known(location: FindingLocation, accepted: dict[tuple[str, str], set[int]]) -> bool:
    lines = accepted.get((location.path, location.side))
    if lines is None:
        return False
    return any(location.start_line <= line <= location.end_line for line in lines)


def _validated_finding(
    role: AgentRole,
    finding_id: str,
    item: Any,
    accepted: dict[tuple[str, str], set[int]],
) -> RawFinding | None:
    def reject(reason: str) -> None:
        logger.warning("finding_rejected", agent=role.value, id=finding_id, reason=reason)

    try:
        severity = Severity(str(item["severity"]).strip().lower())
    except (KeyError, ValueError, TypeError):
        reject("严重程度不在枚举内")
        return None
    try:
        location = FindingLocation.model_validate(item["location"])
    except (KeyError, ValidationError):
        reject("位置字段不完整或不合法")
        return None
    if not _location_known(location, accepted):
        reject("行号不在可引用范围内")
        return None
    kind = str(item.get("kind") or "").strip()
    description = str(item.get("description") or "").strip()
    suggestion = str(item.get("suggestion") or "").strip()
    if not kind or not description or not suggestion:
        reject("意见字段不完整")
        return None
    raw_evidence = item.get("evidence") or []
    if not isinstance(raw_evidence, list):
        reject("证据引用必须是数组")
        return None
    try:
        return RawFinding(
            id=finding_id,
            agent=role,
            location=location,
            kind=kind,
            description=description,
            severity=severity,
            suggestion=suggestion,
            confidence=float(item.get("confidence", 0.0)),
            trigger=str(item.get("trigger") or ""),
            impact=str(item.get("impact") or ""),
            evidence=tuple(EvidenceRef.model_validate(ref) for ref in raw_evidence),
        )
    except (ValidationError, TypeError, ValueError) as exc:
        reject(str(exc))
        return None
