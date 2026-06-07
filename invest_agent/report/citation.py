"""引用证据链：把召回的分块整理成带编号的参考资料，并跨章节去重。"""
from __future__ import annotations

from dataclasses import dataclass, field

from invest_agent.retrieval.retriever import RetrievedChunk


@dataclass
class Citation:
    index: int            # 全局引用编号（从 1 开始）
    chunk_id: int
    document_id: int
    title: str
    publish_time: str
    text: str


class CitationRegistry:
    """全局引用登记表：同一 chunk 复用同一编号。"""

    def __init__(self) -> None:
        self._by_chunk: dict[int, Citation] = {}
        self._order: list[Citation] = []

    def register(self, chunk: RetrievedChunk) -> Citation:
        if chunk.chunk_id in self._by_chunk:
            return self._by_chunk[chunk.chunk_id]
        citation = Citation(
            index=len(self._order) + 1,
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            title=chunk.title,
            publish_time=chunk.publish_time,
            text=chunk.text,
        )
        self._by_chunk[chunk.chunk_id] = citation
        self._order.append(citation)
        return citation

    def all(self) -> list[Citation]:
        return list(self._order)

    def references_for(self, chunks: list[RetrievedChunk]) -> list[dict]:
        """为某章节构造 prompt 用的 references 列表（注册并返回编号）。"""
        refs = []
        for ch in chunks:
            c = self.register(ch)
            refs.append(
                {
                    "index": c.index,
                    "title": c.title or f"文档#{c.document_id}",
                    "publish_time": c.publish_time or "时间未知",
                    "text": c.text,
                }
            )
        return refs
