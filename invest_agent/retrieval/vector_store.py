"""Milvus 向量库封装（首期 Milvus Lite，通过 MilvusClient）。

主键 pk 与关系库 chunk.id 保持一致（auto_id=False），便于检索后回查元数据。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from pymilvus import DataType, MilvusClient

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)


class VectorStore:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.collection = self.settings.milvus_collection
        self.dim = self.settings.embedding_dim
        uri = self.settings.milvus_uri_resolved
        # Milvus Lite：确保本地文件父目录存在
        if uri.endswith(".db"):
            Path(uri).parent.mkdir(parents=True, exist_ok=True)
        self.client = MilvusClient(uri=uri)

    def ensure_collection(self) -> None:
        if self.client.has_collection(self.collection):
            return
        schema = self.client.create_schema(auto_id=False, enable_dynamic_field=False)
        schema.add_field("pk", DataType.INT64, is_primary=True)
        schema.add_field("vector", DataType.FLOAT_VECTOR, dim=self.dim)
        schema.add_field("document_id", DataType.INT64)
        schema.add_field("industry", DataType.VARCHAR, max_length=64)
        schema.add_field("publish_time", DataType.VARCHAR, max_length=32)
        schema.add_field("source", DataType.VARCHAR, max_length=128)

        index_params = self.client.prepare_index_params()
        index_params.add_index(
            field_name="vector",
            index_type="AUTOINDEX",
            metric_type="COSINE",
        )
        self.client.create_collection(
            collection_name=self.collection,
            schema=schema,
            index_params=index_params,
        )
        logger.info("已创建 Milvus collection: %s (dim=%d)", self.collection, self.dim)

    def insert(self, rows: list[dict[str, Any]]) -> int:
        """插入向量记录。rows 每项含 pk/vector/document_id/industry/publish_time/source。"""
        if not rows:
            return 0
        self.ensure_collection()
        result = self.client.insert(collection_name=self.collection, data=rows)
        return int(result.get("insert_count", len(rows)))

    def search(
        self,
        query_vector: list[float],
        top_k: int = 8,
        industry: str | None = None,
    ) -> list[dict[str, Any]]:
        """向量检索，返回 [{pk, distance, document_id}]。"""
        if not self.client.has_collection(self.collection):
            return []
        # 跨进程重连后集合可能处于 released 状态，检索前确保已加载（load 幂等）
        self.client.load_collection(self.collection)
        flt = f'industry == "{industry}"' if industry else ""
        hits = self.client.search(
            collection_name=self.collection,
            data=[query_vector],
            limit=top_k,
            filter=flt,
            output_fields=["pk", "document_id"],
        )
        results: list[dict[str, Any]] = []
        if hits and hits[0]:
            for h in hits[0]:
                entity = h.get("entity", {}) or {}
                # 主键可能在顶层 "id" 或 entity["pk"]，做兼容
                pk = h.get("id")
                if pk is None:
                    pk = entity.get("pk")
                results.append(
                    {
                        "pk": pk,
                        "distance": h.get("distance"),
                        "document_id": entity.get("document_id"),
                    }
                )
        return results
