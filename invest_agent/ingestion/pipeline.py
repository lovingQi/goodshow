"""入库流水线：解析 → 清洗 → 分块 → 向量化 → 双写（SQLite 元数据 + Milvus 向量）。"""
from __future__ import annotations

from dataclasses import dataclass

from invest_agent.config import get_settings
from invest_agent.ingestion import parsers
from invest_agent.ingestion.chunker import chunk_text
from invest_agent.ingestion.cleaner import clean
from invest_agent.ingestion.embedder import Embedder
from invest_agent.llm.router import LLMRouter
from invest_agent.logging_config import get_logger
from invest_agent.retrieval.vector_store import VectorStore
from invest_agent.storage.database import session_scope
from invest_agent.storage.models import Chunk
from invest_agent.storage.repositories import ChunkRepository, DocumentRepository

logger = get_logger(__name__)


@dataclass
class IngestResult:
    document_id: int
    chunk_count: int
    reused: bool = False


class IngestionPipeline:
    def __init__(
        self,
        router: LLMRouter | None = None,
        vector_store: VectorStore | None = None,
    ) -> None:
        self.settings = get_settings()
        self.router = router or LLMRouter()
        self.embedder = Embedder(self.router)
        self.vector_store = vector_store or VectorStore(self.settings)

    def ingest(
        self,
        file_path: str,
        content_hash: str,
        title: str = "",
        industry: str = "",
        publish_time: str = "",
        source: str = "upload",
    ) -> IngestResult:
        """处理一个已落盘的文件，写入知识库。基于 content_hash 去重。"""
        with session_scope() as session:
            doc_repo = DocumentRepository(session)
            existing = doc_repo.find_by_hash(content_hash)
            if existing and existing.status == "done":
                logger.info("文档已存在，跳过：%s", title or file_path)
                return IngestResult(existing.id, len(existing.chunks), reused=True)

            doc = existing or doc_repo.create(
                source=source,
                title=title or file_path,
                file_path=file_path,
                content_hash=content_hash,
                industry=industry,
                publish_time=publish_time,
                status="processing",
            )
            doc_id = doc.id

        # 解析 + 清洗 + 分块（不持有 DB session，避免长事务）
        raw_text = parsers.parse(file_path)
        cleaned = clean(raw_text)
        text_chunks = chunk_text(
            cleaned,
            chunk_size=self.settings.chunk_size,
            chunk_overlap=self.settings.chunk_overlap,
        )
        if not text_chunks:
            with session_scope() as session:
                DocumentRepository(session).set_status(doc_id, "empty")
            return IngestResult(doc_id, 0)

        # 向量化
        vectors = self.embedder.embed_texts([c.text for c in text_chunks])

        # 写 SQLite（拿到 chunk.id 作为 Milvus 主键）
        with session_scope() as session:
            chunk_repo = ChunkRepository(session)
            orm_chunks = [
                Chunk(
                    document_id=doc_id,
                    section=tc.section,
                    chunk_index=tc.chunk_index,
                    text=tc.text,
                    keywords=tc.keywords,
                )
                for tc in text_chunks
            ]
            chunk_repo.bulk_create(orm_chunks)
            # vector_id 与 chunk.id 一致
            for ch in orm_chunks:
                ch.vector_id = ch.id
            chunk_ids = [ch.id for ch in orm_chunks]

        # 写 Milvus
        rows = [
            {
                "pk": chunk_ids[i],
                "vector": vectors[i],
                "document_id": doc_id,
                "industry": industry or "",
                "publish_time": publish_time or "",
                "source": source or "upload",
            }
            for i in range(len(chunk_ids))
        ]
        self.vector_store.insert(rows)

        with session_scope() as session:
            DocumentRepository(session).set_status(doc_id, "done")

        logger.info("入库完成：doc_id=%d chunks=%d", doc_id, len(chunk_ids))
        return IngestResult(doc_id, len(chunk_ids))
