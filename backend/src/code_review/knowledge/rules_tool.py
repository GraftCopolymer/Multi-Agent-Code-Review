"""规范检索工具：conformance Agent 在多轮评审中按需调用。"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from code_review.knowledge.store import RuleChunk, RuleStore
from code_review.review.tooling import JsonTool


class SearchRulesInput(BaseModel):
    query: str = Field(min_length=1)
    limit: int = Field(default=5, ge=1, le=10)


class SearchRulesTool(JsonTool[SearchRulesInput]):
    """团队规范语义检索：返回片段 id、来源、章节路径与文本。"""

    name = "search_rules"
    input_model = SearchRulesInput
    description = (
        "检索本项目的团队规范片段（语义搜索）。返回片段 id、来源文档、章节路径与文本；"
        "判断是否符合团队约定时先检索再下结论。"
    )

    def __init__(
        self,
        *,
        store: RuleStore,
        project_id: UUID,
        version: int,
        on_chunks: Callable[[list[RuleChunk]], None] | None = None,
    ) -> None:
        self._store = store
        self._project_id = project_id
        self._version = version
        self._on_chunks = on_chunks or (lambda chunks: None)

    async def invoke(self, payload: SearchRulesInput) -> dict[str, Any]:
        chunks = await self._store.retrieve(
            self._project_id, self._version, payload.query, payload.limit
        )
        self._on_chunks(chunks)
        return {
            "chunks": [
                {
                    "id": chunk.id,
                    "source": chunk.source,
                    "heading": chunk.heading_path,
                    "text": chunk.text,
                }
                for chunk in chunks
            ]
        }
