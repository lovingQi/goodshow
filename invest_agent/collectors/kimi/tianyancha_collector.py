"""天眼查采集器（Kimi datasource 动态平台）。

天眼查是 226 接口的动态平台，调用是三步：
- search_company：不知公司全称时先查全称/信用代码
- discover_apis：按关键词发现可用 api_call_name 及其参数
- fetch：用 api_call_name + api_call_params 调具体接口

工商/股权/司法等数据 schema 异构，落地采用「灌入现有 RAG」：把返回文本 +
CSV 内容合成 Markdown 落盘，经 IngestionPipeline 入库（source='kimi:tianyancha'），
供基本面/报告 RAG 召回。
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from invest_agent.collectors.kimi.client import KimiDatasourceClient
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

_SOURCE = "kimi:tianyancha"
_DATA_SOURCE = "tianyancha"


class TianyanchaCollector:
    def __init__(
        self,
        client: KimiDatasourceClient | None = None,
        pipeline: Any | None = None,
    ) -> None:
        self._client = client
        self._owns_client = client is None
        self._pipeline = pipeline  # 延迟构造（IngestionPipeline 依赖向量库/LLM）

    def _get_client(self) -> KimiDatasourceClient:
        if self._client is None:
            self._client = KimiDatasourceClient()
        return self._client

    def _get_pipeline(self):
        if self._pipeline is None:
            from invest_agent.ingestion.pipeline import IngestionPipeline

            self._pipeline = IngestionPipeline()
        return self._pipeline

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()

    @staticmethod
    def _tmp_csv(tag: str) -> str:
        return f"/tmp/kimi_tyc_{tag}_{int(time.time())}.csv"

    # ---- 三步工具 ----
    def search_company(self, keyword: str, page_size: int = 20, page_num: int = 1) -> dict[str, Any]:
        """不知公司全称时按关键词搜索公司（返回全称/信用代码等）。"""
        return self._get_client().call_kimi_tool(
            "call_data_source_tool",
            {
                "data_source_name": _DATA_SOURCE,
                "api_name": "tianyancha_company_search",
                "params": {
                    "search_keyword": keyword,
                    "file_path": self._tmp_csv("search"),
                    "page_size": page_size,
                    "page_num": page_num,
                },
            },
        )

    def discover_apis(self, query: str, limit: int = 10) -> dict[str, Any]:
        """按关键词发现可用天眼查接口（返回 api_call_name 及所需参数）。"""
        return self._get_client().call_kimi_tool(
            "call_data_source_tool",
            {
                "data_source_name": _DATA_SOURCE,
                "api_name": "tianyancha_api_search",
                "params": {"query": query, "limit": str(limit)},
            },
        )

    def fetch(
        self,
        api_call_name: str,
        company: str,
        extra_params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """调用具体天眼查接口。company 需为完整企业全称/信用代码。"""
        api_call_params: dict[str, Any] = {"keyword": company}
        if extra_params:
            api_call_params.update(extra_params)
        return self._get_client().call_kimi_tool(
            "call_data_source_tool",
            {
                "data_source_name": _DATA_SOURCE,
                "api_name": "tianyancha_api_call",
                "params": {
                    "api_call_name": api_call_name,
                    "api_call_params": api_call_params,
                    "file_path": self._tmp_csv(api_call_name),
                },
            },
        )

    # ---- 灌入 RAG ----
    def ingest_to_rag(
        self,
        company: str,
        api_call_name: str,
        result: dict[str, Any],
        industry: str = "",
    ) -> Any:
        """把 fetch 结果（文本 + CSV）合成 Markdown 落盘并入库到向量知识库。"""
        from invest_agent.storage.object_store import LocalObjectStore

        parts: list[str] = [f"# {company} — {api_call_name}\n", f"数据来源：天眼查（Kimi datasource）\n"]
        text = str(result.get("text") or "").strip()
        if text:
            parts.append(text)
        for csv_path in result.get("files") or []:
            try:
                content = Path(csv_path).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            parts.append(f"\n## 数据表（{Path(csv_path).name}）\n\n```\n{content}\n```")
        body = "\n\n".join(parts).encode("utf-8")

        store = LocalObjectStore()
        safe_company = company.replace("/", "_")[:40]
        path, content_hash = store.save_bytes(f"tyc_{safe_company}_{api_call_name}.md", body)
        return self._get_pipeline().ingest(
            file_path=path,
            content_hash=content_hash,
            title=f"{company} {api_call_name}",
            industry=industry,
            source=_SOURCE,
        )
