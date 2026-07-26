"""stock_finance_data 薄封装（补充 / 降级源）。

定位：按需透传 + CSV 落盘，不做见微式全字段落库（避免脆弱 CSV 解析与重复）。
返回 {text, files, raw}，CSV 已由 client 落到 data/raw_files/kimi/。

ticker 走 to_kimi_ticker() 补全交易所后缀（A 股裸码 -> 600223.SH）。
"""
from __future__ import annotations

import time
from typing import Any

from invest_agent.collectors.kimi.client import KimiDatasourceClient, to_kimi_ticker
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

_DATA_SOURCE = "stock_finance_data"

# category 供 financial_index 使用
FINANCIAL_INDEX_CATEGORIES = [
    "capital_structure",
    "liquidity",
    "efficiency",
    "profitability",
    "growth",
    "cash_coverage",
]


class FinanceCollector:
    def __init__(self, client: KimiDatasourceClient | None = None) -> None:
        self._client = client
        self._owns_client = client is None

    def _get_client(self) -> KimiDatasourceClient:
        if self._client is None:
            self._client = KimiDatasourceClient()
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()

    @staticmethod
    def _tmp_csv(tag: str) -> str:
        return f"/tmp/kimi_fin_{tag}_{int(time.time())}.csv"

    @staticmethod
    def _tickers(codes: str) -> str:
        return ",".join(to_kimi_ticker(c) for c in codes.split(",") if c.strip())

    def _call(self, api_name: str, params: dict[str, Any]) -> dict[str, Any]:
        params.setdefault("file_path", self._tmp_csv(api_name))
        return self._get_client().call_data_source_tool(_DATA_SOURCE, api_name, params)

    # ---- 各接口薄封装 ----
    def stock_info(self, codes: str) -> dict[str, Any]:
        return self._call("stock_finance_data_get_stock_info", {"ticker": self._tickers(codes)})

    def holder_info(self, codes: str) -> dict[str, Any]:
        return self._call("stock_finance_data_get_holder_info", {"ticker": self._tickers(codes)})

    def financial_statements(
        self, codes: str, financial_parameter: str, statement: str = "all"
    ) -> dict[str, Any]:
        return self._call(
            "stock_finance_data_get_financial_statements",
            {
                "ticker": self._tickers(codes),
                "statement": statement,
                "financial_parameter": financial_parameter,
            },
        )

    def financial_index(
        self, codes: str, financial_parameter: str, category: str
    ) -> dict[str, Any]:
        if category not in FINANCIAL_INDEX_CATEGORIES:
            from invest_agent.collectors.kimi.client import KimiDataError

            raise KimiDataError(
                f"category 必须是 {FINANCIAL_INDEX_CATEGORIES} 之一，收到：{category}"
            )
        return self._call(
            "stock_finance_data_get_stock_financial_index",
            {
                "ticker": self._tickers(codes),
                "financial_parameter": financial_parameter,
                "category": category,
            },
        )

    def price(
        self, codes: str, start_date: str, end_date: str, adjust: str = "forward", interval: str = "D"
    ) -> dict[str, Any]:
        return self._call(
            "stock_finance_data_get_price",
            {
                "ticker": self._tickers(codes),
                "start_date": start_date,
                "end_date": end_date,
                "adjust": adjust,
                "interval": interval,
            },
        )

    def announcement(self, codes: str, start_date: str, end_date: str) -> dict[str, Any]:
        """A 股公告（标题/发布时间/PDF URL 等）。仅 A 股。"""
        return self._call(
            "stock_finance_data_get_stock_announcement",
            {
                "ticker": self._tickers(codes),
                "start_date": start_date,
                "end_date": end_date,
            },
        )
