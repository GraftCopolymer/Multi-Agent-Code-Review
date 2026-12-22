import hashlib
import secrets
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from code_review.parsing.context import ReviewContext
from code_review.review.contracts import (
    SEVERITY_RANK,
    AgentRole,
    ChatMessage,
    RawFinding,
    ReviewConfig,
)

DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"

AGENT_DESCRIPTIONS: dict[AgentRole, str] = {
    AgentRole.SECURITY: "检查输入校验、注入风险、敏感信息泄露以及权限与鉴权问题。",
    AgentRole.LOGIC_BOUNDARY: "检查空值、异常路径、循环边界、状态一致性与并发竞态。",
    AgentRole.PERFORMANCE: "检查重复计算、N+1 查询、不必要 I/O、算法复杂度与资源泄漏。",
    AgentRole.CONFORMANCE: "检查命名、日志、错误码、目录结构以及项目规范文档的符合度。",
}


class AgentCatalogEntry(BaseModel):
    key: str
    label: str
    description: str
    default_prompt: str


def agent_catalog(prompts_dir: Path = DEFAULT_PROMPTS_DIR) -> tuple[AgentCatalogEntry, ...]:
    return tuple(
        AgentCatalogEntry(
            key=role.value,
            label={
                AgentRole.SECURITY: "安全",
                AgentRole.LOGIC_BOUNDARY: "逻辑与边界",
                AgentRole.PERFORMANCE: "性能",
                AgentRole.CONFORMANCE: "规范符合度",
            }[role],
            description=AGENT_DESCRIPTIONS[role],
            default_prompt=(prompts_dir / f"{role.value}.md").read_text(encoding="utf-8"),
        )
        for role in AgentRole
    )


class AgentPrompt(BaseModel):
    model_config = ConfigDict(frozen=True)

    messages: tuple[ChatMessage, ...]
    text: str
    version: str


class PromptLibrary:
    """构造时一次性加载模板，运行期不再读盘；版本为生效模板层的内容哈希。"""

    def __init__(self, prompts_dir: Path = DEFAULT_PROMPTS_DIR) -> None:
        self._common = (prompts_dir / "review_common.md").read_text(encoding="utf-8")
        self._arbitration = (prompts_dir / "arbitration.md").read_text(encoding="utf-8")
        self._dimension: dict[AgentRole, str] = {
            role: (prompts_dir / f"{role.value}.md").read_text(encoding="utf-8")
            for role in AgentRole
        }

    def render(self, agent: AgentRole, context: ReviewContext, config: ReviewConfig) -> AgentPrompt:
        dimension = config.prompt_overrides.get(agent) or self._dimension[agent]
        nonce = secrets.token_hex(4)
        messages = (
            ChatMessage(role="system", content=self._common),
            ChatMessage(role="user", content=_render_user(dimension, context, config, nonce)),
        )
        template_layer = self._common + "\n" + dimension + "\n" + (config.focus or "")
        return _wrap(messages, template_layer)

    def render_arbitration(
        self, context: ReviewContext, findings: Sequence[RawFinding], config: ReviewConfig
    ) -> AgentPrompt:
        nonce = secrets.token_hex(4)
        messages = (
            ChatMessage(role="system", content=self._arbitration),
            ChatMessage(
                role="user", content=_render_arbitration_user(context, findings, config, nonce)
            ),
        )
        template_layer = self._arbitration + "\n" + self._common + "\n" + (config.focus or "")
        return _wrap(messages, template_layer)


def _wrap(messages: tuple[ChatMessage, ...], template_layer: str) -> AgentPrompt:
    text = "\n\n".join(message.content for message in messages)
    version = hashlib.sha256(template_layer.encode("utf-8")).hexdigest()[:16]
    return AgentPrompt(messages=messages, text=text, version=version)


def _render_user(dimension: str, context: ReviewContext, config: ReviewConfig, nonce: str) -> str:
    sections = [
        f"## 评审角色\n{dimension}",
        f"## 本次侧重点\n{config.focus or '无'}",
        f"## 待评审输入\n<<<REVIEW_INPUT:{nonce}\n"
        + context.raw_input
        + f"\nREVIEW_INPUT_END:{nonce}",
        "## 相关上下文\n" + (_render_blocks(context, nonce) or "无"),
    ]
    return "\n\n".join(sections)


def _render_blocks(context: ReviewContext, nonce: str) -> str:
    parts = []
    for block in (*context.file_blocks, *context.related_blocks):
        parts.append(
            f'<<<CONTEXT:{nonce} path="{block.path}" lines="{block.start_line}-{block.end_line}"'
            f' origin="{block.origin}"\n' + block.content + f"\nCONTEXT_END:{nonce}"
        )
    return "\n\n".join(parts)


def _render_arbitration_user(
    context: ReviewContext,
    findings: Sequence[RawFinding],
    config: ReviewConfig,
    nonce: str,
) -> str:
    # 按文件聚类，文件内按严重程度排序，文件间按最高严重程度排序
    groups: dict[str, list[RawFinding]] = {}
    for finding in findings:
        groups.setdefault(finding.location.path, []).append(finding)
    ordered = sorted(
        groups.items(),
        key=lambda item: (min(SEVERITY_RANK[f.severity] for f in item[1]), item[0]),
    )
    lines: list[str] = []
    for path, group in ordered:
        lines.append(f"- 文件 {path}")
        for finding in sorted(group, key=lambda f: SEVERITY_RANK[f.severity]):
            evidence = (
                ", ".join(
                    f"{ref.path}:{ref.start_line}-{ref.end_line}({ref.side})"
                    for ref in finding.evidence
                )
                or "无"
            )
            position = (
                f"位置({finding.location.side})"
                f" {finding.location.start_line}-{finding.location.end_line}"
            )
            lines.append(
                f"  - {finding.id} [{finding.agent.value}/{finding.severity.value}]"
                f" {position} {finding.kind}: {finding.description}"
                f" | 建议: {finding.suggestion} | 触发: {finding.trigger}"
                f" | 影响: {finding.impact} | 置信度 {finding.confidence:.2f}"
                f" | 证据: {evidence}"
            )
    sections = [
        "## 仲裁角色\n（使用 submit_arbitration 工具提交裁决）",
        f"## 本次侧重点\n{config.focus or '无'}",
        "## 待裁决意见（按文件聚类，组内按严重程度排序）\n" + ("\n".join(lines) or "无"),
        "## 待评审输入\n<<<REVIEW_INPUT:{nonce}\n".replace("{nonce}", nonce)
        + context.raw_input
        + f"\nREVIEW_INPUT_END:{nonce}",
        "## 相关上下文\n" + (_render_blocks(context, nonce) or "无"),
    ]
    return "\n\n".join(sections)
