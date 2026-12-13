import hashlib
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from code_review.parsing.context import ReviewContext
from code_review.review.contracts import AgentRole, ChatMessage, RawFinding, ReviewConfig

DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"


class AgentPrompt(BaseModel):
    model_config = ConfigDict(frozen=True)

    messages: tuple[ChatMessage, ...]
    text: str
    version: str


class PromptLibrary:
    """构造时一次性加载模板，运行期不再读盘；版本为组装文本的内容哈希。"""

    def __init__(self, prompts_dir: Path = DEFAULT_PROMPTS_DIR) -> None:
        self._common = (prompts_dir / "review_common.md").read_text(encoding="utf-8")
        self._arbitration = (prompts_dir / "arbitration.md").read_text(encoding="utf-8")
        self._dimension: dict[AgentRole, str] = {
            role: (prompts_dir / f"{role.value}.md").read_text(encoding="utf-8")
            for role in AgentRole
        }

    def render(
        self, agent: AgentRole, context: ReviewContext, config: ReviewConfig
    ) -> AgentPrompt:
        dimension = config.prompt_overrides.get(agent) or self._dimension[agent]
        messages = (
            ChatMessage(role="system", content=self._common),
            ChatMessage(role="user", content=_render_user(dimension, context, config)),
        )
        return _wrap(messages)

    def render_arbitration(
        self, context: ReviewContext, findings: Sequence[RawFinding], config: ReviewConfig
    ) -> AgentPrompt:
        user = _render_arbitration_user(self._arbitration, context, findings, config)
        messages = (
            ChatMessage(role="system", content=self._common),
            ChatMessage(role="user", content=user),
        )
        return _wrap(messages)


def _wrap(messages: tuple[ChatMessage, ...]) -> AgentPrompt:
    text = "\n\n".join(message.content for message in messages)
    version = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return AgentPrompt(messages=messages, text=text, version=version)


def _render_user(dimension: str, context: ReviewContext, config: ReviewConfig) -> str:
    sections = [
        f"## 评审角色\n{dimension}",
        f"## 本次侧重点\n{config.focus or '无'}",
        "## 待评审输入\n<<<REVIEW_INPUT\n" + context.raw_input + "\nREVIEW_INPUT",
        "## 相关上下文\n" + (_render_blocks(context) or "无"),
    ]
    return "\n\n".join(sections)


def _render_blocks(context: ReviewContext) -> str:
    parts = []
    for block in (*context.file_blocks, *context.related_blocks):
        parts.append(
            f'<<<CONTEXT path="{block.path}" lines="{block.start_line}-{block.end_line}"'
            f' origin="{block.origin}"\n'
            + block.content
            + "\nCONTEXT"
        )
    return "\n\n".join(parts)


def _render_arbitration_user(
    template: str, context: ReviewContext, findings: Sequence[RawFinding], config: ReviewConfig
) -> str:
    lines = [
        f"- {finding.id} [{finding.agent.value}/{finding.severity.value}]"
        f" {finding.location.path}:{finding.location.start_line}-{finding.location.end_line}"
        f" {finding.kind}: {finding.description} | 建议: {finding.suggestion}"
        f" | 置信度 {finding.confidence:.2f}"
        for finding in findings
    ]
    sections = [
        f"## 仲裁角色\n{template}",
        f"## 本次侧重点\n{config.focus or '无'}",
        "## 待裁决意见\n" + ("\n".join(lines) or "无"),
        "## 相关上下文\n" + (_render_blocks(context) or "无"),
    ]
    return "\n\n".join(sections)
