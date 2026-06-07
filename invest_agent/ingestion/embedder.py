"""分块向量化：调用 LLMRouter.embed，支持分批。"""
from __future__ import annotations

from invest_agent.llm.router import LLMRouter


class Embedder:
    # 安思派 Anspire Embedding 接口限制单批 ≤ 10 条，故默认 10。
    def __init__(self, router: LLMRouter, batch_size: int = 10) -> None:
        self.router = router
        self.batch_size = batch_size

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            vectors.extend(self.router.embed(batch))
        return vectors
