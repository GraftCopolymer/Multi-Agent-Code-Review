import asyncio
import json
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
    for role, findings, role_usage, failure in outcomes:
        usage = usage + role_usage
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
    )


async def _run_one(
    role: AgentRole,
    context: ReviewContext,
    config: ReviewConfig,
    model: ModelClient,
    library: PromptLibrary,
) -> tuple[AgentRole, list[RawFinding], TokenUsage, str | None]:
    prompt = library.render(role, context, config)
    request = ModelRequest(
        model=config.model, messages=prompt.messages, temperature=config.temperature
    )
    try:
        async with asyncio.timeout(config.request_timeout_seconds):
            result: ModelResult = await model.complete(request)
    except TimeoutError:
        return role, [], TokenUsage(), f"模型调用超过 {config.request_timeout_seconds}s 超时"
    except Exception as exc:
        return role, [], TokenUsage(), f"模型调用失败: {type(exc).__name__}"
    usage = TokenUsage(
        input_tokens=result.input_tokens or 0,
        output_tokens=result.output_tokens or 0,
    )
    try:
        findings = _parse_findings(role, result.text, context)
    except ValueError as exc:
        return role, [], usage, f"评审输出无法解析: {exc}"
    return role, findings, usage, None


def _parse_findings(role: AgentRole, text: str, context: ReviewContext) -> list[RawFinding]:
    payload = json.loads(_extract_json(text))
    if not isinstance(payload, dict) or not isinstance(payload.get("findings"), list):
        raise ValueError("顶层必须是含 findings 数组的 JSON 对象")
    accepted = _accepted_lines(context)
    findings: list[RawFinding] = []
    for index, item in enumerate(payload["findings"]):
        finding = _validated_finding(role, index, item, accepted)
        if finding is not None:
            findings.append(finding)
    return findings


def _extract_json(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        first_newline = cleaned.find("\n")
        if first_newline != -1:
            cleaned = cleaned[first_newline + 1 :]
        if cleaned.rstrip().endswith("```"):
            cleaned = cleaned.rstrip()[:-3]
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("未找到 JSON 对象")
    return cleaned[start : end + 1]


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
    return any(line in lines for line in range(location.start_line, location.end_line + 1))


def _validated_finding(
    role: AgentRole, index: int, item: Any, accepted: dict[tuple[str, str], set[int]]
) -> RawFinding | None:
    try:
        severity = Severity(item["severity"])
    except (KeyError, ValueError, TypeError):
        logger.warning(
            "finding_rejected", agent=role.value, index=index, reason="严重程度不在枚举内"
        )
        return None
    try:
        location = FindingLocation.model_validate(item["location"])
    except (KeyError, ValidationError):
        logger.warning("finding_rejected", agent=role.value, index=index, reason="位置字段不完整")
        return None
    if not _location_known(location, accepted):
        logger.warning(
            "finding_rejected",
            agent=role.value,
            index=index,
            path=location.path,
            line=location.start_line,
            reason="行号不在可引用范围内",
        )
        return None
    try:
        return RawFinding(
            id=f"{role.value}-{index + 1}",
            agent=role,
            location=location,
            kind=str(item.get("kind", "")),
            description=str(item.get("description", "")),
            severity=severity,
            suggestion=str(item.get("suggestion", "")),
            confidence=float(item.get("confidence", 0.0)),
            trigger=str(item.get("trigger", "")),
            impact=str(item.get("impact", "")),
            evidence=tuple(
                EvidenceRef.model_validate(ref) for ref in item.get("evidence", [])
            ),
        )
    except (ValidationError, TypeError, ValueError) as exc:
        logger.warning("finding_rejected", agent=role.value, index=index, reason=str(exc))
        return None
