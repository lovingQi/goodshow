"""RAG 召回：查询向量化 → Milvus 检索 → 回查分块/文档元数据。"""
from __future__ import annotations

from dataclasses import dataclass

from invest_agent.config import get_settings
from invest_agent.llm.router import LLMRouter
from invest_agent.retrieval.vector_store import VectorStore
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories import ChunkRepository, DocumentRepository


@dataclass
class RetrievedChunk:
    chunk_id: int
    document_id: int
    text: str
    distance: float
    title: str
    publish_time: str
    section: str


class Retriever:
    def __init__(
        self,
        router: LLMRouter | None = None,
        vector_store: VectorStore | None = None,
    ) -> None:
        self.settings = get_settings()
        self.router = router or LLMRouter()
        self.vector_store = vector_store or VectorStore(self.settings)

    def retrieve(
        self,
        query: str,
        industry: str | None = None,
        top_k: int | None = None,
    ) -> list[RetrievedChunk]:
        top_k = top_k or self.settings.retrieval_top_k
        query_vec = self.router.embed_one(query)
        if not query_vec:
            return []
        hits = self.vector_store.search(query_vec, top_k=top_k, industry=industry)
        if not hits:
            return []

        chunk_ids = [int(h["pk"]) for h in hits if h.get("pk") is not None]
        dist_map = {int(h["pk"]): float(h.get("distance") or 0.0) for h in hits}

        with session_scope() as session:
            chunks = ChunkRepository(session).get_many(chunk_ids)
            doc_repo = DocumentRepository(session)
            doc_cache: dict[int, object] = {}
            results: list[RetrievedChunk] = []
            for ch in chunks:
                doc = doc_cache.get(ch.document_id)
                if doc is None:
                    doc = doc_repo.get(ch.document_id)
                    doc_cache[ch.document_id] = doc
                results.append(
                    RetrievedChunk(
                        chunk_id=ch.id,
                        document_id=ch.document_id,
                        text=ch.text,
                        distance=dist_map.get(ch.id, 0.0),
                        title=getattr(doc, "title", "") if doc else "",
                        publish_time=getattr(doc, "publish_time", "") if doc else "",
                        section=ch.section,
                    )
                )

        # 按相似度（COSINE：越大越相近）降序
        results.sort(key=lambda r: r.distance, reverse=True)
        return results
