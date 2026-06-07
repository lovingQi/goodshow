"""主链路冒烟测试：用假的 LLMRouter（mock embed/chat）打通入库 + 召回，不依赖云端。"""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from invest_agent.ingestion.pipeline import IngestionPipeline
from invest_agent.retrieval.retriever import Retriever
from invest_agent.retrieval.vector_store import VectorStore
from invest_agent.storage.database import init_db


class FakeRouter:
    """确定性假 router：embed 返回基于文本哈希的固定向量，chat 返回拼接。"""

    def __init__(self, dim: int = 8) -> None:
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        h = abs(hash(text))
        return [((h >> (i * 3)) & 7) / 7.0 for i in range(self.dim)]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_one(self, text: str) -> list[float]:
        return self._vec(text)

    def chat(self, messages, temperature=None, max_tokens=None) -> str:
        return "（mock 生成内容）"


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    """把 DB 与 Milvus 指向临时目录，隔离测试副作用。"""
    from invest_agent.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("DB_DSN", f"sqlite:///{tmp_path}/app.db")
    monkeypatch.setenv("MILVUS_URI", f"{tmp_path}/milvus.db")
    monkeypatch.setenv("RAW_FILE_DIR", f"{tmp_path}/raw")
    monkeypatch.setenv("EMBEDDING_DIM", "8")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_ingest_and_retrieve_smoke(isolated_env):
    # 重新导入以应用隔离配置
    import importlib

    import invest_agent.storage.database as dbmod

    importlib.reload(dbmod)
    dbmod.init_db()

    fake = FakeRouter(dim=8)
    vs = VectorStore()
    pipeline = IngestionPipeline(router=fake, vector_store=vs)

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write("半导体行业近期景气度回升。\n\n下游需求改善，晶圆厂稼动率提升。\n\n风险在于周期波动。")
        sample = f.name

    from invest_agent.storage.object_store import LocalObjectStore

    path, content_hash = LocalObjectStore().save_file(sample)
    result = pipeline.ingest(path, content_hash, title="半导体样例", industry="半导体")
    assert result.chunk_count >= 1

    retriever = Retriever(router=fake, vector_store=vs)
    hits = retriever.retrieve("半导体 需求", industry="半导体")
    assert isinstance(hits, list)
    assert len(hits) >= 1
    assert hits[0].document_id == result.document_id
