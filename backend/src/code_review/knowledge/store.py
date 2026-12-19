"""团队规范向量库：源真相入库、按模型命名集合、按版本懒重建与检索。"""

import asyncio
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

import structlog
from pydantic import BaseModel, ConfigDict
from qdrant_client import AsyncQdrantClient, models
from sqlalchemy import Integer, String, Text, Uuid, delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from code_review.knowledge.documents import MarkdownChunk, chunk_markdown
from code_review.persistence.db import UtcDateTime, utcnow
from code_review.persistence.tasks import Base

logger = structlog.get_logger()

_COLLECTION_PREFIX = "team_rules"
_PROBE_TEXT = "维度探针"


@dataclass
class RulesBinding:
    """一次评审的规范检索绑定：项目、生效版本与存储。"""

    project_id: UUID
    version: int
    store: "RuleStore"


class RuleChunk(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source: str
    version: int
    heading_path: str
    text: str


class EmbeddingClient(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class LocalSentenceTransformerEmbedding:
    """本地 sentence-transformers 加载 embedding 模型；懒加载单例，编码走线程池。"""

    _cache: dict[tuple[str, str], Any] = {}
    _lock = asyncio.Lock()

    def __init__(self, model_name: str, device: str = "cpu") -> None:
        self._model_name = model_name
        self._device = device

    def _load(self) -> Any:
        from sentence_transformers import SentenceTransformer

        key = (self._model_name, self._device)
        if key not in LocalSentenceTransformerEmbedding._cache:
            LocalSentenceTransformerEmbedding._cache[key] = SentenceTransformer(
                self._model_name, device=self._device
            )
        return LocalSentenceTransformerEmbedding._cache[key]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._encode, texts)

    def _encode(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        vectors = model.encode(texts, normalize_embeddings=True)
        return [vector.tolist() for vector in vectors]


class RuleDocumentRecord(Base):
    __tablename__ = "rule_documents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), index=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer(), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class _ProjectRulesPointer(Base):
    __tablename__ = "project_rules_pointer"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True)
    active_version: Mapped[int | None] = mapped_column(Integer(), nullable=True)


class RuleDocument(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    project_id: UUID
    version: int
    name: str
    source_kind: str
    created_at: datetime


class RuleStore:
    """团队规范存储：源真相入库（文件 + 元数据）、按模型集合懒重建与语义检索。"""

    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        embedding: EmbeddingClient,
        qdrant: AsyncQdrantClient,
        model_name: str,
        rules_root: Path,
        chunk_target: int = 800,
        chunk_overlap: int = 100,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._embedding = embedding
        self._qdrant = qdrant
        self._model_name = model_name
        self._rules_root = rules_root
        self._chunk_target = chunk_target
        self._chunk_overlap = chunk_overlap

    async def list_documents(self, project_id: UUID) -> list[RuleDocument]:
        async with self._sessionmaker() as session:
            records = (
                (
                    await session.execute(
                        select(RuleDocumentRecord)
                        .where(RuleDocumentRecord.project_id == project_id)
                        .order_by(RuleDocumentRecord.version)
                    )
                )
                .scalars()
                .all()
            )
        return [
            RuleDocument(
                id=record.id,
                project_id=record.project_id,
                version=record.version,
                name=record.name,
                source_kind=record.source_kind,
                created_at=record.created_at,
            )
            for record in records
        ]

    async def active_version(self, project_id: UUID) -> int | None:
        async with self._sessionmaker() as session:
            record = await session.get(_ProjectRulesPointer, project_id)
        return record.active_version if record is not None else None

    async def add_document(
        self,
        project_id: UUID,
        *,
        actor_id: UUID,
        filename: str,
        payload: bytes | None,
        text: str | None,
        save_file: Callable[[Path, bytes], Any] = lambda path, data: path.write_bytes(data),
    ) -> tuple[int, int]:
        """入库源真相并预热向量；成功后切换生效版本，失败抛错且指针不变。返回（版本, 块数）。"""
        now = utcnow()
        if payload is not None:
            from code_review.knowledge.documents import convert_to_markdown

            content_md = convert_to_markdown(filename, payload)
            source_kind = Path(filename).suffix.lower().lstrip(".") or "text"
        else:
            content_md = text or ""
            filename = filename or "inline.md"
            source_kind = "text"
        if not content_md.strip():
            from code_review.knowledge.documents import UnsupportedDocumentError

            raise UnsupportedDocumentError()
        chunks = chunk_markdown(
            content_md, target_chars=self._chunk_target, overlap_chars=self._chunk_overlap
        )
        version = await self._next_version(project_id)

        upload_id = uuid.uuid4().hex
        directory = self._rules_root / str(project_id) / "team_rules"
        directory.mkdir(parents=True, exist_ok=True)
        file_path = directory / f"{upload_id}__{filename}"
        if payload is not None:
            save_file(file_path, payload)
        else:
            save_file(file_path, content_md.encode("utf-8"))

        async with self._sessionmaker() as session:
            session.add(
                RuleDocumentRecord(
                    id=uuid.uuid4(),
                    project_id=project_id,
                    version=version,
                    name=Path(filename).name,
                    source_kind=source_kind,
                    storage_path=str(file_path),
                    content_md=content_md,
                    created_by=actor_id,
                    created_at=now,
                )
            )
            await session.commit()
        try:
            await self._rebuild(project_id, version, chunks, source=filename)
        except Exception:
            logger.error("rules_embed_failed", project_id=str(project_id), version=version)
            raise
        await self._set_active_version(project_id, version)
        logger.info(
            "rules_document_added",
            project_id=str(project_id),
            version=version,
            chunks=len(chunks),
        )
        return version, len(chunks)

    async def activate_version(self, project_id: UUID, version: int) -> bool:
        async with self._sessionmaker() as session:
            record = (
                await session.execute(
                    select(RuleDocumentRecord.id).where(
                        RuleDocumentRecord.project_id == project_id,
                        RuleDocumentRecord.version == version,
                    )
                )
            ).scalar_one_or_none()
        if record is None:
            return False
        await self._set_active_version(project_id, version)
        return True

    async def delete_document(self, project_id: UUID, doc_id: UUID) -> bool:
        async with self._sessionmaker() as session:
            record = await session.get(RuleDocumentRecord, doc_id)
            if record is None or record.project_id != project_id:
                return False
            await session.execute(
                delete(RuleDocumentRecord).where(RuleDocumentRecord.id == record.id)
            )
            await session.commit()
        storage = Path(record.storage_path)
        storage.unlink(missing_ok=True)
        for collection in await self._existing_collections():
            await self._qdrant.delete(
                collection_name=collection,
                points_selector=models.FilterSelector(
                    filter=models.Filter(
                        must=[
                            models.FieldCondition(
                                key="project_id",
                                match=models.MatchValue(value=str(project_id)),
                            ),
                            models.FieldCondition(
                                key="version",
                                match=models.MatchValue(value=record.version),
                            ),
                        ]
                    )
                ),
            )
        active = await self.active_version(project_id)
        if active == record.version:
            remaining = await self.list_documents(project_id)
            latest = max((doc.version for doc in remaining), default=None)
            if latest is None:
                await self._clear_active_version(project_id)
            else:
                await self._set_active_version(project_id, latest)
        logger.info(
            "rules_document_deleted", project_id=str(project_id), version=record.version
        )
        return True

    async def retrieve(
        self, project_id: UUID, version: int, query: str, limit: int = 5
    ) -> list[RuleChunk]:
        collection = await self._ensure_collection()
        await self._ensure_points(collection, project_id, version)
        query_vector = (await self._embedding.embed([query]))[0]
        hits = await self._qdrant.query_points(
            collection_name=collection,
            query=query_vector,
            query_filter=self._version_filter(project_id, version),
            limit=limit,
            with_payload=True,
        )
        chunks: list[RuleChunk] = []
        for point in hits.points:
            payload = point.payload or {}
            chunks.append(
                RuleChunk(
                    id=str(point.id),
                    source=str(payload.get("source", "")),
                    version=int(payload.get("version", version)),
                    heading_path=str(payload.get("heading_path", "")),
                    text=str(payload.get("text", "")),
                )
            )
        return chunks

    async def _ensure_collection(self) -> str:
        probe = (await self._embedding.embed([_PROBE_TEXT]))[0]
        collection = self._collection_name(len(probe))
        described = await self._qdrant.get_collections()
        names = {item.name for item in described.collections}
        if collection not in names:
            await self._qdrant.create_collection(
                collection_name=collection,
                vectors_config=models.VectorParams(
                    size=len(probe), distance=models.Distance.COSINE
                ),
            )
            logger.info("rules_collection_created", collection=collection, dim=len(probe))
        return collection

    async def _ensure_points(self, collection: str, project_id: UUID, version: int) -> None:
        count = await self._qdrant.count(
            collection_name=collection,
            count_filter=models.Filter(must=self._version_conditions(project_id, version)),
            exact=True,
        )
        if count.count > 0:
            return
        async with self._sessionmaker() as session:
            record = (
                await session.execute(
                    select(RuleDocumentRecord).where(
                        RuleDocumentRecord.project_id == project_id,
                        RuleDocumentRecord.version == version,
                    )
                )
            ).scalar_one_or_none()
        if record is None:
            return
        chunks = chunk_markdown(
            record.content_md, target_chars=self._chunk_target, overlap_chars=self._chunk_overlap
        )
        await self._upsert_chunks(collection, project_id, version, record.name, chunks)
        logger.info(
            "rules_points_rebuilt",
            collection=collection,
            project_id=str(project_id),
            version=version,
            chunks=len(chunks),
        )

    async def _rebuild(
        self,
        project_id: UUID,
        version: int,
        chunks: list[MarkdownChunk],
        *,
        source: str = "",
    ) -> None:
        collection = await self._ensure_collection()
        await self._upsert_chunks(collection, project_id, version, source, chunks)

    async def _upsert_chunks(
        self,
        collection: str,
        project_id: UUID,
        version: int,
        source: str,
        chunks: list[MarkdownChunk],
    ) -> None:
        if not chunks:
            return
        vectors = await self._embedding.embed([chunk.text for chunk in chunks])
        points = [
            models.PointStruct(
                id=uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"{project_id}:{version}:{chunk.heading_path}:{index}",
                ),
                vector=vector,
                payload={
                    "project_id": str(project_id),
                    "version": version,
                    "source": source,
                    "heading_path": chunk.heading_path,
                    "chunk_index": index,
                    "text": chunk.text,
                },
            )
            for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
        ]
        await self._qdrant.upsert(collection_name=collection, points=points)

    async def _next_version(self, project_id: UUID) -> int:
        async with self._sessionmaker() as session:
            record = (
                await session.execute(
                    select(RuleDocumentRecord.version)
                    .where(RuleDocumentRecord.project_id == project_id)
                    .order_by(RuleDocumentRecord.version.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        return (record or 0) + 1

    async def _set_active_version(self, project_id: UUID, version: int) -> None:
        async with self._sessionmaker() as session:
            record = await session.get(_ProjectRulesPointer, project_id)
            if record is None:
                session.add(_ProjectRulesPointer(project_id=project_id, active_version=version))
            else:
                record.active_version = version
            await session.commit()

    async def _clear_active_version(self, project_id: UUID) -> None:
        async with self._sessionmaker() as session:
            record = await session.get(_ProjectRulesPointer, project_id)
            if record is not None:
                record.active_version = None
                await session.commit()

    async def _existing_collections(self) -> list[str]:
        described = await self._qdrant.get_collections()
        return [
            item.name for item in described.collections if item.name.startswith(_COLLECTION_PREFIX)
        ]

    def _collection_name(self, dim: int) -> str:
        sanitized = re.sub(r"[^a-zA-Z0-9]+", "_", self._model_name).strip("_").lower()
        return f"{_COLLECTION_PREFIX}__{sanitized}__{dim}"

    @staticmethod
    def _version_filter(project_id: UUID, version: int) -> models.Filter:
        return models.Filter(must=RuleStore._version_conditions(project_id, version))

    @staticmethod
    def _version_conditions(project_id: UUID, version: int) -> list[models.Condition]:
        return [
            models.FieldCondition(
                key="project_id", match=models.MatchValue(value=str(project_id))
            ),
            models.FieldCondition(key="version", match=models.MatchValue(value=version)),
        ]
