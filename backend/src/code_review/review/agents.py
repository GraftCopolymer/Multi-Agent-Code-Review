"""评审 Agent：BaseAgent 多轮循环骨架 + ReviewAgent 输出解析与证据校验。"""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import structlog
from pydantic import ValidationError

from code_review.ingestion.repository import RepositoryCheckout
from code_review.parsing.context import ReviewContext
from code_review.prompting.templates import PromptLibrary
from code_review.review.contracts import (
    AGENT_ORDER,
    AgentBatchResult,
    AgentRole,
    AgentRunFailure,
    ChatMessage,
    EvidenceRef,
    FindingLocation,
    RawFinding,
    ReviewConfig,
    Severity,
    TokenUsage,
    ToolCall,
    ToolEvent,
    ToolPolicy,
)
from code_review.review.jsonio import extract_json_object
from code_review.review.model import (
    LineKind,
    ModelClient,
    ModelLineCallback,
    ModelRequest,
    ModelResult,
)
from code_review.review.reload import PreparedReload, ReloadSession
from code_review.review.tooling import Tool, ToolRegistry
from code_review.review.tools import RepositoryTools, repository_tools

logger = structlog.get_logger()

AgentLineHook = Callable[[str, int, LineKind, str], Awaitable[None]]
AgentToolHook = Callable[[str, int, str, str], Awaitable[None]]


@dataclass
class ToolLoopRun:
    """一次多轮循环（或单轮调用）的产物。"""

    text: str = ""
    usage: TokenUsage = TokenUsage()
    failure: str | None = None
    finish_reason: str | None = None
    budget_exhausted: bool = False
    rounds_used: int = 0


@dataclass
class AgentRun:
    """单个 Agent 的运行产物：意见、失败原因、工具事件与已读范围。"""

    role: AgentRole
    findings: list[RawFinding] = field(default_factory=list)
    usage: TokenUsage = TokenUsage()
    failure: str | None = None
    prompt_version: str = ""
    rejected: int = 0
    tool_events: list[ToolEvent] = field(default_factory=list)
    read_ranges: dict[str, set[int]] = field(default_factory=dict)
    generation: int = 0
    head: str | None = None
    text: str = ""


class BaseAgent:
    """评审 Agent 基类：工具注册表、多轮循环骨架、预算与收尾；子类负责提示词组装与输出解析。"""

    def __init__(
        self,
        *,
        model: ModelClient,
        model_name: str,
        label: str,
        registry: ToolRegistry | None = None,
        policy: ToolPolicy | None = None,
        max_rounds: int | None = None,
        max_calls_per_round: int | None = None,
        timeout: float,
        temperature: float | None = None,
        seed: int | None = None,
        reload_session: ReloadSession | None = None,
        on_model_line: AgentLineHook | None = None,
        on_tool_call: AgentToolHook | None = None,
    ) -> None:
        self._model = model
        self._model_name = model_name
        self._label = label
        self._registry = registry
        self._policy = policy or ToolPolicy()
        self._max_rounds = max_rounds if max_rounds is not None else self._policy.max_rounds
        self._max_calls = max_calls_per_round
        self._timeout = timeout
        self._temperature = temperature
        self._seed = seed
        self._reload_session = reload_session
        self._on_model_line = on_model_line
        self._on_tool_call = on_tool_call
        self._seen_generation = 0
        self.tool_events: list[ToolEvent] = []

    def _line_emitter(self, round_index: int) -> ModelLineCallback | None:
        """把模型层的 (kind, text) 行包装为带 agent/轮次上下文的钩子调用。"""
        if self._on_model_line is None:
            return None
        hook = self._on_model_line
        agent = self.agent_name

        async def _emit(kind: LineKind, text: str) -> None:
            await hook(agent, round_index, kind, text)

        return _emit

    @property
    def agent_name(self) -> str:
        return self._label

    def wrap_up_instruction(self) -> str:
        return "查证轮数已用尽。请基于已获得的证据立即给出最终结论，不要再请求更多材料。"

    def on_unknown_tool(self, call: ToolCall, round_index: int) -> None:
        return None

    def on_tool_result(
        self, round_index: int, call: ToolCall, message: ChatMessage, status: str
    ) -> None:
        return None

    def apply_reload(self, prepared: PreparedReload) -> None:
        """热更新切换指令消费：子类实现注入/重绑；基类无操作。"""
        return None

    async def run_loop(self, messages: list[ChatMessage]) -> ToolLoopRun:
        """多轮工具循环：无工具注册表时退化为单轮无工具调用。"""
        usage = TokenUsage()
        rounds_allowed = self._max_rounds if self._registry is not None else 1
        specs = self._registry.specs() if self._registry is not None else ()
        finish_reason: str | None = None
        round_index = 0
        while True:
            if self._reload_session is not None:
                directive = await self._reload_session.round_gate(self.agent_name)
                if directive is not None:
                    # 热更新已应用：消费切换材料、预算刷新、轮号重新计数
                    self.apply_reload(directive.prepared)
                    self._seen_generation = directive.generation
                    rounds_allowed = self._max_rounds
                    round_index = 0
            round_index += 1
            if round_index > rounds_allowed:
                return ToolLoopRun(
                    usage=usage,
                    finish_reason=finish_reason,
                    budget_exhausted=True,
                    rounds_used=rounds_allowed,
                )
            request = ModelRequest(
                model=self._model_name,
                messages=tuple(messages),
                temperature=self._temperature,
                seed=self._seed,
                label=f"{self._label}:round-{round_index}",
                tools=specs,
            )
            try:
                async with asyncio.timeout(self._timeout):
                    result: ModelResult = await self._model.complete(
                        request, on_line=self._line_emitter(round_index)
                    )
            except TimeoutError:
                return ToolLoopRun(
                    usage=usage,
                    failure=f"模型调用超过 {self._timeout}s 超时",
                    rounds_used=round_index,
                )
            except Exception as exc:
                reason = f"模型调用失败: {type(exc).__name__}: {str(exc)[:200]}"
                logger.warning("model_call_failed", label=request.label, reason=reason)
                return ToolLoopRun(usage=usage, failure=reason, rounds_used=round_index)
            usage = usage + TokenUsage(
                input_tokens=result.input_tokens or 0, output_tokens=result.output_tokens or 0
            )
            finish_reason = result.finish_reason
            if not result.tool_calls:
                return ToolLoopRun(
                    text=result.text,
                    usage=usage,
                    finish_reason=finish_reason,
                    rounds_used=round_index,
                )
            messages.append(
                ChatMessage(role="assistant", content=result.text, tool_calls=result.tool_calls)
            )
            executed = 0
            for call in result.tool_calls:
                if self._on_tool_call is not None:
                    await self._on_tool_call(
                        self.agent_name, round_index, call.name, call.arguments
                    )
                if self._max_calls is not None and executed >= self._max_calls:
                    messages.append(
                        ChatMessage(
                            role="tool",
                            content=f"本轮工具调用数已达上限（{self._max_calls}），请继续",
                            tool_call_id=call.id,
                        )
                    )
                    self.tool_events.append(
                        ToolEvent(
                            agent=self.agent_name,
                            round=round_index,
                            tool=call.name,
                            arguments=call.arguments,
                            status="limit_exceeded",
                            truncated=False,
                            duration_ms=0,
                        )
                    )
                    self.on_tool_result(round_index, call, messages[-1], "limit_exceeded")
                    continue
                started = time.monotonic()
                if self._registry is not None and not self._registry.knows(call.name):
                    self.on_unknown_tool(call, round_index)
                detail = await self._registry_or_raise().dispatch_detailed(call)
                duration_ms = int((time.monotonic() - started) * 1000)
                messages.append(detail.message)
                self.tool_events.append(
                    ToolEvent(
                        agent=self.agent_name,
                        round=round_index,
                        tool=call.name,
                        arguments=call.arguments,
                        status=detail.status,
                        truncated=detail.truncated,
                        duration_ms=duration_ms,
                    )
                )
                self.on_tool_result(round_index, call, detail.message, detail.status)
                executed += 1
    async def final_call(
        self,
        messages: list[ChatMessage],
        *,
        instruction: str,
        registry: ToolRegistry | None = None,
    ) -> ToolLoopRun:
        """收尾单轮调用：不带工具（或仅收尾工具集），用于预算耗尽后的强制输出。"""
        messages.append(ChatMessage(role="user", content=instruction))
        specs = registry.specs() if registry is not None else ()
        request = ModelRequest(
            model=self._model_name,
            messages=tuple(messages),
            temperature=self._temperature,
            seed=self._seed,
            label=f"{self._label}:final",
            tools=specs,
        )
        try:
            async with asyncio.timeout(self._timeout):
                result: ModelResult = await self._model.complete(
                    request, on_line=self._line_emitter(0)
                )
        except TimeoutError:
            return ToolLoopRun(failure=f"模型调用超过 {self._timeout}s 超时")
        except Exception as exc:
            reason = f"模型调用失败: {type(exc).__name__}: {str(exc)[:200]}"
            logger.warning("model_call_failed", label=request.label, reason=reason)
            return ToolLoopRun(failure=reason)
        for call in result.tool_calls:
            if self._on_tool_call is not None:
                await self._on_tool_call(self.agent_name, 0, call.name, call.arguments)
            if registry is not None:
                if not registry.knows(call.name):
                    self.on_unknown_tool(call, 0)
                detail = await registry.dispatch_detailed(call)
                self.tool_events.append(
                    ToolEvent(
                        agent=self.agent_name,
                        round=0,
                        tool=call.name,
                        arguments=call.arguments,
                        status=detail.status,
                        truncated=detail.truncated,
                        duration_ms=0,
                    )
                )
        return ToolLoopRun(
            text=result.text,
            usage=TokenUsage(
                input_tokens=result.input_tokens or 0, output_tokens=result.output_tokens or 0
            ),
            finish_reason=result.finish_reason,
        )

    def _registry_or_raise(self) -> ToolRegistry:
        assert self._registry is not None
        return self._registry


class ReviewAgent(BaseAgent):
    """专职评审 Agent：单轮 JSON 意见或多轮仓库查证后输出，带证据范围校验。"""

    def __init__(
        self,
        *,
        model: ModelClient,
        config: ReviewConfig,
        role: AgentRole,
        context: ReviewContext,
        prompts: PromptLibrary,
        registry: ToolRegistry | None = None,
        evidence_required: bool = False,
        reload_session: ReloadSession | None = None,
        on_model_line: AgentLineHook | None = None,
        on_tool_call: AgentToolHook | None = None,
    ) -> None:
        super().__init__(
            model=model,
            model_name=config.model,
            label=f"agent:{role.value}",
            registry=registry,
            policy=config.tool_policy,
            timeout=config.request_timeout_seconds,
            temperature=config.temperature,
            seed=config.seed,
            reload_session=reload_session,
            on_model_line=on_model_line,
            on_tool_call=on_tool_call,
        )
        self._role = role
        self._config = config
        prompt = prompts.render(role, context, config)
        self._messages: list[ChatMessage] = list(prompt.messages)
        self._prompt_version = prompt.version
        self._accepted = _accepted_lines(context)
        self._evidence_required = evidence_required
        self._read_ranges: dict[str, set[int]] = {}

    @property
    def agent_name(self) -> str:
        return self._role.value

    @property
    def role_of_output(self) -> AgentRole:
        return self._role

    def wrap_up_instruction(self) -> str:
        return (
            "查证轮数已用尽。请基于已获得的证据立即输出最终 JSON 意见（遵循输出格式），"
            "不要再请求更多材料。"
        )

    def on_tool_result(
        self, round_index: int, call: ToolCall, message: ChatMessage, status: str
    ) -> None:
        if status != "ok":
            return
        try:
            payload = json.loads(message.content)
        except ValueError:
            return
        if not isinstance(payload, dict):
            return
        if call.name in ("search_text", "locate_symbol"):
            for hit in payload.get("hits", []):
                self._read_ranges.setdefault(str(hit["path"]), set()).add(int(hit["line"]))
        elif call.name == "read_lines":
            slice = payload.get("slice", {})
            path = slice.get("path")
            start = slice.get("start_line")
            lines = slice.get("lines", [])
            if path and start:
                self._read_ranges.setdefault(str(path), set()).update(
                    range(int(start), int(start) + len(lines))
                )

    async def run(self) -> AgentRun:
        outcome = await self.run_loop(self._messages)
        if outcome.failure is not None:
            return AgentRun(
                role=self._role,
                failure=outcome.failure,
                usage=outcome.usage,
                prompt_version=self._prompt_version,
                tool_events=self.tool_events,
                generation=self._seen_generation,
            )
        loop_usage = outcome.usage
        if outcome.budget_exhausted:
            self.tool_events.append(
                ToolEvent(
                    agent=self._role.value,
                    round=outcome.rounds_used,
                    tool="(budget)",
                    arguments="",
                    status="budget_exhausted",
                    truncated=False,
                    duration_ms=0,
                )
            )
            final_outcome = await self.final_call(
                self._messages, instruction=self.wrap_up_instruction()
            )
            loop_usage = loop_usage + final_outcome.usage
            outcome = final_outcome
            if outcome.failure is not None:
                return AgentRun(
                    role=self._role,
                    failure=outcome.failure,
                    usage=loop_usage,
                    prompt_version=self._prompt_version,
                    tool_events=self.tool_events,
                    generation=self._seen_generation,
                )
        try:
            findings, rejected = self._parse_findings(outcome.text)
        except ValueError as exc:
            return AgentRun(
                role=self._role,
                failure=f"评审输出无法解析: {exc}",
                usage=loop_usage,
                prompt_version=self._prompt_version,
                tool_events=self.tool_events,
                generation=self._seen_generation,
            )
        return AgentRun(
            role=self._role,
            findings=findings,
            usage=loop_usage,
            prompt_version=self._prompt_version,
            rejected=rejected,
            tool_events=self.tool_events,
            read_ranges=self._read_ranges,
            generation=self._seen_generation,
            text=outcome.text,
        )

    def apply_reload(self, prepared: PreparedReload) -> None:
        """热更新应用：注入通知、更新锚点、作废变更文件已读范围并重绑仓库工具。"""
        self._messages.append(ChatMessage(role="user", content=prepared.notice))
        self._accepted = _accepted_lines(prepared.context)
        for path in prepared.changed_paths:
            self._read_ranges.pop(path, None)
        if self._registry is not None and prepared.checkout is not None:
            for tool in self._registry.tools():
                inner = getattr(tool, "_tools", None)
                if isinstance(inner, RepositoryTools):
                    inner.checkout = prepared.checkout
        self.tool_events.append(
            ToolEvent(
                agent=self._role.value,
                round=0,
                tool="(reload)",
                arguments=f"{prepared.from_head[:12]}..{prepared.snapshot.version[:12]}",
                status="applied",
                truncated=False,
                duration_ms=0,
            )
        )

    def record_voided_outcome(self, outcome: AgentRun) -> None:
        """被唤醒重跑前留痕：把已验收产出的文本写回对话历史并标注作废。

        模型由此知道自己的旧意见基于旧版本、已被作废（配合 reload 通知），
        唤醒重跑保留完整对话历史（验收 5）。
        """
        if outcome.failure is None and outcome.text:
            self._messages.append(ChatMessage(role="assistant", content=outcome.text))
        self._messages.append(
            ChatMessage(
                role="user",
                content="（系统提示）你此前提交的上述意见基于旧版本代码，已随本次变更作废；"
                "请基于最新版本重新核查。下一条消息是变更通知。",
            )
        )

    def _parse_findings(self, text: str) -> tuple[list[RawFinding], int]:
        payload = extract_json_object(text)
        if not isinstance(payload.get("findings"), list):
            raise ValueError("顶层必须是含 findings 数组的 JSON 对象")
        findings: list[RawFinding] = []
        rejected = 0
        for item in payload["findings"]:
            finding_id = f"{self._role.value}-{len(findings) + 1}"
            finding = self._validated_finding(finding_id, item)
            if finding is not None:
                findings.append(finding)
            else:
                rejected += 1
        return findings, rejected

    def _validated_finding(self, finding_id: str, item: Any) -> RawFinding | None:
        def reject(reason: str) -> None:
            logger.warning(
                "finding_rejected", agent=self._role.value, id=finding_id, reason=reason
            )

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
        if not _location_known(location, self._accepted):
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
            evidence = tuple(EvidenceRef.model_validate(ref) for ref in raw_evidence)
        except (ValidationError, TypeError):
            reject("证据引用不合法")
            return None
        if self._evidence_required and not all(self._evidence_known(ref) for ref in evidence):
            reject("证据不在已读取范围内")
            return None
        try:
            return RawFinding(
                id=finding_id,
                agent=self._role,
                location=location,
                kind=kind,
                description=description,
                severity=severity,
                suggestion=suggestion,
                confidence=float(item.get("confidence", 0.0)),
                trigger=str(item.get("trigger") or ""),
                impact=str(item.get("impact") or ""),
                evidence=evidence,
            )
        except (ValidationError, TypeError, ValueError) as exc:
            reject(str(exc))
            return None

    def _evidence_known(self, ref: EvidenceRef) -> bool:
        lines = self._accepted.get((ref.path, ref.side))
        if lines and any(ref.start_line <= line <= ref.end_line for line in lines):
            return True
        if ref.side == "new":
            ranges = self._read_ranges.get(ref.path)
            if ranges and any(ref.start_line <= line <= ref.end_line for line in ranges):
                return True
        return False


async def run_agents(
    context: ReviewContext,
    config: ReviewConfig,
    model: ModelClient,
    *,
    prompts: PromptLibrary | None = None,
    repository: RepositoryCheckout | None = None,
    rules_tools: Sequence[Tool] = (),
    reload_session: ReloadSession | None = None,
    on_agent_done: Callable[[AgentRole, int, str], Awaitable[None]] | None = None,
    on_model_line: AgentLineHook | None = None,
    on_tool_call: AgentToolHook | None = None,
) -> AgentBatchResult:
    library = prompts if prompts is not None else PromptLibrary()
    roles = [role for role in AGENT_ORDER if role in config.enabled_agents]
    repo_tools: tuple[Tool, ...] = repository_tools(repository) if repository is not None else ()
    agents = []
    for role in roles:
        tools: list[Tool] = list(repo_tools)
        if role is AgentRole.CONFORMANCE:
            tools.extend(rules_tools)
        registry = ToolRegistry(tools) if tools else None
        agents.append(
            ReviewAgent(
                model=model,
                config=config,
                role=role,
                context=context,
                prompts=library,
                registry=registry,
                evidence_required=repository is not None,
                reload_session=reload_session,
                on_model_line=on_model_line,
                on_tool_call=on_tool_call,
            )
        )
    if reload_session is None:
        outcomes = await asyncio.gather(*(_drive(agent, None, on_agent_done) for agent in agents))
    else:
        reload_session.bind(agents)
        try:
            outcomes = await asyncio.gather(
                *(_drive(agent, reload_session, on_agent_done) for agent in agents)
            )
        finally:
            await reload_session.finish()
    raw_findings: list[RawFinding] = []
    succeeded: list[AgentRole] = []
    failed: list[AgentRunFailure] = []
    usage = TokenUsage()
    prompt_versions: dict[str, str] = {}
    rejected_total = 0
    tool_events: list[ToolEvent] = []
    for outcome in outcomes:
        prompt_versions[outcome.role.value] = outcome.prompt_version
        usage = usage + outcome.usage
        rejected_total += outcome.rejected
        tool_events.extend(outcome.tool_events)
        if outcome.failure is not None:
            failed.append(AgentRunFailure(agent=outcome.role, reason=outcome.failure))
            continue
        succeeded.append(outcome.role)
        raw_findings.extend(outcome.findings)
    return AgentBatchResult(
        raw_findings=tuple(raw_findings),
        attempted=tuple(roles),
        succeeded=tuple(succeeded),
        failed=tuple(failed),
        usage=usage,
        prompt_versions=prompt_versions,
        rejected_count=rejected_total,
        tool_events=tuple(tool_events),
    )


async def _drive(
    agent: ReviewAgent,
    session: ReloadSession | None,
    on_agent_done: Callable[[AgentRole, int, str], Awaitable[None]] | None,
) -> AgentRun:
    """驱动单个 Agent：产出经验收后驻留至冻结；被新版本唤醒则作废旧产出重跑。"""
    while True:
        outcome = await agent.run()
        if session is None:
            if on_agent_done is not None:
                status = "completed" if outcome.failure is None else "failed"
                await on_agent_done(agent.role_of_output, len(outcome.findings), status)
            return outcome
        outcome.head = session.head_for_generation(outcome.generation)
        if not await session.submit(agent.agent_name, outcome):
            # 验收失败：产出基于过期版本，整体作废并写回历史后重跑
            session.void(agent.agent_name, outcome)
            agent.record_voided_outcome(outcome)
            continue
        if on_agent_done is not None:
            # 事件只在验收后发出：被作废的重跑不发临时 agent_finished
            status = "completed" if outcome.failure is None else "failed"
            await on_agent_done(agent.role_of_output, len(outcome.findings), status)
        if not await session.park(agent.agent_name, outcome.generation):
            return outcome
        # 被唤醒：已验收的产出被新版本取代，留档并写回对话历史后重跑
        session.void(agent.agent_name, outcome)
        agent.record_voided_outcome(outcome)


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
