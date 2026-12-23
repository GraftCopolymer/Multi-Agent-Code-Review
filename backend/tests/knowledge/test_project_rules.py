"""团队规范知识库：切块、项目隔离、失败不切指针、评审引用与回退删除。"""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from qdrant_client import AsyncQdrantClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from code_review.knowledge.documents import MarkdownChunk, chunk_markdown
from code_review.knowledge.store import RuleStore
from code_review.persistence.tasks import Base
from code_review.review.contracts import AgentRole, ToolCall
from code_review.review.model import ModelRequest, ModelResult


class HashEmbedding:
    """确定性 fake 向量：相同文本得到相同向量（便于隔离断言）。"""

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(text) for text in texts]

    @staticmethod
    def _one(text: str) -> list[float]:
        dim = 16
        vector = [0.0] * dim
        for char in text:
            vector[ord(char) % dim] += 1
        norm = sum(vector) ** 0.5 or 1.0
        return [value / norm for value in vector]


class FailingEmbedding(HashEmbedding):
    def __init__(self, fail_on: str) -> None:
        self._fail_on = fail_on

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if any(self._fail_on in text for text in texts):
            raise RuntimeError("embedding 服务不可用")
        return await HashEmbedding.embed(self, texts)


@pytest.fixture
async def sessionmaker(tmp_path: Path) -> AsyncIterator[Any]:
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    await engine.dispose()


@pytest.fixture
def qdrant() -> AsyncQdrantClient:
    return AsyncQdrantClient(":memory:")


def _store(sessionmaker: Any, qdrant: AsyncQdrantClient, embedding: Any) -> RuleStore:
    return RuleStore(
        sessionmaker,
        embedding=embedding,
        qdrant=qdrant,
        model_name="Qwen/Qwen3-Embedding-0.6B",
        rules_root=Path("runtime/rules/test"),
    )


async def test_markdown_heading_chunking_is_structural() -> None:
    text = (
        "# 团队编码规范\n总则内容\n\n"
        "## 3. 输入校验\n3.1 所有外部输入必须校验。\n\n"
        "### 3.2 文件上传\n上传必须限制大小。\n"
    )

    chunks = chunk_markdown(text)

    assert [chunk.heading_path for chunk in chunks] == [
        "团队编码规范",
        "团队编码规范 > 3. 输入校验",
        "团队编码规范 > 3. 输入校验 > 3.2 文件上传",
    ]
    assert all(chunk.text.startswith(f"[{chunk.heading_path}]\n") for chunk in chunks)
    assert isinstance(chunks[0], MarkdownChunk)


async def test_similar_rule_from_other_project_is_never_returned(
    sessionmaker: Any, qdrant: AsyncQdrantClient
) -> None:
    store = _store(sessionmaker, qdrant, HashEmbedding())
    owner_id = uuid.uuid4()
    await store.add_document(
        uuid.UUID("11111111-1111-1111-1111-111111111111"),
        actor_id=owner_id,
        filename="rules.md",
        payload="# 甲项目规范\n所有函数必须有类型标注。\n".encode(),
        text=None,
    )
    await store.add_document(
        uuid.UUID("22222222-2222-2222-2222-222222222222"),
        actor_id=owner_id,
        filename="rules.md",
        payload="# 乙项目规范\n所有函数必须有类型标注。\n".encode(),
        text=None,
    )

    chunks_a = await store.retrieve(
        uuid.UUID("11111111-1111-1111-1111-111111111111"), 1, "类型标注", limit=10
    )
    assert chunks_a, "项目 A 必须能检索到自己的规范"
    assert all("乙项目" not in chunk.text for chunk in chunks_a)
    assert all(chunk.source == "rules.md" for chunk in chunks_a)
    versions = {chunk.version for chunk in chunks_a}
    assert versions == {1}

    chunks_b = await store.retrieve(
        uuid.UUID("22222222-2222-2222-2222-222222222222"), 1, "类型标注", limit=10
    )
    ids_a = {chunk.id for chunk in chunks_a}
    ids_b = {chunk.id for chunk in chunks_b}
    assert ids_a.isdisjoint(ids_b), "项目之间的片段不能交叉"


async def test_index_failure_keeps_previous_rules_active(
    tmp_path: Path, sessionmaker: Any, qdrant: AsyncQdrantClient
) -> None:
    project_id = uuid.uuid4()
    embedding = FailingEmbedding(fail_on="注定失败的新规范")
    store = _store(sessionmaker, qdrant, embedding)
    await store.add_document(
        project_id,
        actor_id=uuid.uuid4(),
        filename="v1.md",
        payload="# 旧规范\n旧内容。\n".encode(),
        text=None,
    )
    assert await store.active_version(project_id) == 1

    with pytest.raises(RuntimeError):
        await store.add_document(
            project_id,
            actor_id=uuid.uuid4(),
            filename="v2.md",
            payload="# 注定失败的新规范\n新内容。\n".encode(),
            text=None,
        )

    assert await store.active_version(project_id) == 1, "失败后指针必须保持旧版本"
    chunks = await store.retrieve(project_id, 1, "旧内容", limit=5)
    assert chunks and "旧内容" in chunks[0].text


async def test_review_records_rule_chunk_versions(
    tmp_path: Path, sessionmaker: Any, qdrant: AsyncQdrantClient
) -> None:
    from code_review.review.engine import ReviewEngine
    from code_review.review.model import ModelRequest

    project_id = uuid.uuid4()
    store = _store(sessionmaker, qdrant, HashEmbedding())
    version, _ = await store.add_document(
        project_id,
        actor_id=uuid.uuid4(),
        filename="rules.md",
        payload="# 团队规范\n所有函数必须有类型标注。\n".encode(),
        text=None,
    )

    class RulesAwareModel:
        def __init__(self) -> None:
            self.requests: list[ModelRequest] = []

        async def complete(self, request: ModelRequest, on_line: object = None) -> ModelResult:
            self.requests.append(request)
            joined = "\n".join(message.content for message in request.messages)
            if "ARBITRATION-MARKER" in joined:
                return ModelResult(text="")
            if "ROLE:conformance" in joined and "search_rules" not in joined:
                return ModelResult(
                    text="",
                    tool_calls=(
                        ToolCall(
                            id="c1",
                            name="search_rules",
                            arguments='{"query": "类型标注", "limit": 5}',
                        ),
                    ),
                )
            if "ROLE:conformance" in joined:
                return ModelResult(text=json_findings(), input_tokens=6, output_tokens=4)
            return ModelResult(text='{"findings": []}', input_tokens=6, output_tokens=4)

    def json_findings() -> str:
        import json as _json

        finding = {
            "location": {
                "path": "input.txt",
                "side": "new",
                "start_line": 1,
                "end_line": 1,
            },
            "kind": "规范",
            "description": "缺少类型标注",
            "severity": "low",
            "suggestion": "补类型标注",
            "confidence": 0.8,
            "trigger": "t",
            "impact": "i",
            "evidence": [],
        }
        return _json.dumps({"findings": [finding]}, ensure_ascii=False)

    from code_review.parsing.context import LineAnchor, SourceFile, SourceSnapshot
    from code_review.review.contracts import ReviewConfig

    snapshot = SourceSnapshot(
        source="snippet",
        version="snippet",
        raw_input="def load():\n    return 1\n",
        anchors=tuple(LineAnchor(path="input.txt", side="new", line=n) for n in (1, 2)),
        source_files=(SourceFile(path="input.txt", content="def load():\n    return 1\n"),),
    )
    config = ReviewConfig(
        model="test-model",
        enabled_agents=frozenset({AgentRole.CONFORMANCE}),
        rules_active_version=version,
    )
    library = _prompt_library()
    model = RulesAwareModel()

    result = await ReviewEngine(model, prompts=library).review(
        snapshot, config, rules=(project_id, version, store)
    )

    assert result.rules_used, "规范片段标识必须记录"
    assert len(model.requests) >= 2
    assert _tool_names(model.requests[0]) == ["search_rules"]
    tool_result_request = next(
        request for request in model.requests
        if any(message.role == "tool" for message in request.messages)
    )
    tool_message = tool_result_request.messages[-1].content or ""
    assert "团队规范" in tool_message
    assert "search_rules" in _tool_names(tool_result_request)


def _tool_names(request: ModelRequest) -> list[str]:
    return [tool.name for tool in request.tools]


def _prompt_library() -> Any:
    import tempfile
    from pathlib import Path as _Path

    from code_review.prompting.templates import PromptLibrary

    directory = _Path(tempfile.mkdtemp())
    (directory / "review_common.md").write_text("COMMON", encoding="utf-8")
    for role in AgentRole:
        (directory / f"{role.value}.md").write_text(f"ROLE:{role.value}", encoding="utf-8")
    (directory / "arbitration.md").write_text("ARBITRATION", encoding="utf-8")
    return PromptLibrary(directory)


async def test_upload_pointer_rollback_and_delete(
    tmp_path: Path, sessionmaker: Any, qdrant: AsyncQdrantClient
) -> None:
    project_id = uuid.uuid4()
    owner_id = uuid.uuid4()
    store = _store(sessionmaker, qdrant, HashEmbedding())
    rules_root = Path("runtime/rules/test")

    v1, _ = await store.add_document(
        project_id,
        actor_id=owner_id,
        filename="v1.md",
        payload="# 规范一\n版本一内容。\n".encode(),
        text=None,
    )
    v2, _ = await store.add_document(
        project_id,
        actor_id=owner_id,
        filename="v2.md",
        payload="# 规范二\n版本二内容。\n".encode(),
        text=None,
    )
    assert (v1, v2) == (1, 2)
    assert await store.active_version(project_id) == 2

    # 回退到 v1：检索直接使用 v1 的既有向量
    assert await store.activate_version(project_id, 1) is True
    chunks = await store.retrieve(project_id, 1, "版本一内容", limit=5)
    assert chunks and "版本一内容" in chunks[0].text

    documents = await store.list_documents(project_id)
    assert len(documents) == 2
    doc_v2 = next(doc for doc in documents if doc.version == 2)
    assert await store.delete_document(project_id, doc_v2.id) is True
    assert [doc.version for doc in await store.list_documents(project_id)] == [1]
    assert await store.active_version(project_id) == 1
    deleted_files = list((rules_root / str(project_id) / "team_rules").glob("*v2.md"))
    assert deleted_files == []
