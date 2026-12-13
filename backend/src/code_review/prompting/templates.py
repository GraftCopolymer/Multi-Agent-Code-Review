import hashlib
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from code_review.parsing.context import ReviewContext
from code_review.review.contracts import AgentRole, ChatMessage, ReviewConfig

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
