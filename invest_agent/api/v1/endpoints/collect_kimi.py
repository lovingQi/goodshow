"""Kimi Datasource 采集端点（会员专业数据库直连）。

- 通道 / 侦察：
  - /collect/kimi/datasource-desc   某数据源 API 文档
  - /collect/kimi/quota             本地月度额度快照
- 天眼查（工商/股权/司法，灌入 RAG 知识库）：
  - /collect/kimi/tianyancha/search   不知全称时查公司全称
  - /collect/kimi/tianyancha/discover 按关键词发现可用接口
  - /collect/kimi/tianyancha/fetch    调用具体接口（可选灌 RAG）
- stock_finance_data（补充/降级，按需透传 + CSV 落盘）：
  - /collect/kimi/stock               实时行情/技术/摘要
  - /collect/kimi/finance/{api}       stock-info/holder/financials/index/price

需先运行 `python scripts/kimi_login.py`（login 或 import-local）缓存凭证，
并在 .env 设 KIMI_DATASOURCE_ENABLED=true。
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException

from invest_agent.api.deps import verify_api_key
from invest_agent.collectors.kimi.client import (
    KNOWN_DATA_SOURCES,
    VALID_STOCK_QUERY_TYPES,
    KimiAuthError,
    KimiDataError,
    KimiDatasourceClient,
    KimiQuotaError,
)
from invest_agent.collectors.kimi.finance_collector import (
    FINANCIAL_INDEX_CATEGORIES,
    FinanceCollector,
)
from invest_agent.collectors.kimi.tianyancha_collector import TianyanchaCollector
from invest_agent.config import get_settings
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter()


def _ensure_enabled() -> None:
    if not get_settings().kimi_datasource_enabled:
        raise HTTPException(
            status_code=503,
            detail="Kimi Datasource 未启用（.env 设 KIMI_DATASOURCE_ENABLED=true）",
        )


def _guard(fn):
    """统一异常映射：额度→429，鉴权→401，数据→502。"""
    try:
        return fn()
    except KimiQuotaError as exc:
        raise HTTPException(status_code=429, detail=f"Kimi 额度超限：{exc}") from exc
    except KimiAuthError as exc:
        raise HTTPException(status_code=401, detail=f"Kimi 鉴权失败：{exc}") from exc
    except KimiDataError as exc:
        raise HTTPException(status_code=502, detail=f"Kimi 接口异常：{exc}") from exc


# ---- 通道 / 侦察 ----
@router.post("/collect/kimi/datasource-desc", dependencies=[Depends(verify_api_key)])
def datasource_desc(name: str) -> dict:
    """获取某数据源的 API 文档。name 取值见 KNOWN_DATA_SOURCES。"""
    _ensure_enabled()
    if name not in KNOWN_DATA_SOURCES:
        logger.warning("datasource name 不在已知清单：%s（仍尝试）", name)
    cli = KimiDatasourceClient()
    try:
        result = _guard(lambda: cli.get_data_source_desc(name))
    finally:
        cli.close()
    return {"name": name, "known_sources": KNOWN_DATA_SOURCES, **result}


@router.get("/collect/kimi/quota", dependencies=[Depends(verify_api_key)])
def quota_snapshot() -> dict:
    """本地月度调用额度快照（保守估计，非服务端真实余额）。"""
    _ensure_enabled()
    cli = KimiDatasourceClient()
    try:
        return cli.quota.snapshot()
    finally:
        cli.close()


# ---- 天眼查 ----
@router.post("/collect/kimi/tianyancha/search", dependencies=[Depends(verify_api_key)])
def tianyancha_search(keyword: str) -> dict:
    """不知公司全称时，按关键词搜索公司全称/信用代码。"""
    _ensure_enabled()
    tc = TianyanchaCollector()
    try:
        return _guard(lambda: tc.search_company(keyword))
    finally:
        tc.close()


@router.post("/collect/kimi/tianyancha/discover", dependencies=[Depends(verify_api_key)])
def tianyancha_discover(query: str, limit: int = 10) -> dict:
    """按关键词发现可用天眼查接口（返回 api_call_name 及参数）。"""
    _ensure_enabled()
    tc = TianyanchaCollector()
    try:
        return _guard(lambda: tc.discover_apis(query, limit=limit))
    finally:
        tc.close()


@router.post("/collect/kimi/tianyancha/fetch", dependencies=[Depends(verify_api_key)])
def tianyancha_fetch(
    api_call_name: str,
    company: str,
    ingest: bool = False,
    industry: str = "",
    extra: dict = Body(default=None),
) -> dict:
    """调用具体天眼查接口。company 需为完整企业全称/信用代码。

    ingest=true 时把结果灌入 RAG 知识库（source=kimi:tianyancha）。
    """
    _ensure_enabled()
    tc = TianyanchaCollector()
    try:
        result = _guard(lambda: tc.fetch(api_call_name, company, extra_params=extra))
        resp = {"api_call_name": api_call_name, "company": company, **result}
        if ingest:
            ing = tc.ingest_to_rag(company, api_call_name, result, industry=industry)
            resp["ingested"] = {
                "document_id": ing.document_id,
                "chunk_count": ing.chunk_count,
                "reused": ing.reused,
            }
        return resp
    finally:
        tc.close()


# ---- stock_finance_data ----
@router.post("/collect/kimi/stock", dependencies=[Depends(verify_api_key)])
def collect_stock(ticker: str, type: str = "realtime_price", time: str = "") -> dict:
    """股票行情/技术/摘要。ticker 最多 3 个（逗号分隔）；type 见 VALID_STOCK_QUERY_TYPES。"""
    _ensure_enabled()
    if type not in VALID_STOCK_QUERY_TYPES:
        raise HTTPException(status_code=400, detail=f"type 必须是 {VALID_STOCK_QUERY_TYPES} 之一")
    cli = KimiDatasourceClient()
    try:
        return _guard(lambda: cli.get_stock_realtime_price(ticker, query_type=type, query_time=time))
    finally:
        cli.close()


@router.post("/collect/kimi/finance/{api}", dependencies=[Depends(verify_api_key)])
def collect_finance(
    api: str,
    codes: str,
    financial_parameter: str = "",
    category: str = "",
    statement: str = "all",
    start_date: str = "",
    end_date: str = "",
) -> dict:
    """stock_finance_data 薄封装（透传 + CSV 落盘）。

    api：stock-info / holder / financials / index / price / announcement。
    """
    _ensure_enabled()
    fc = FinanceCollector()
    try:
        if api == "stock-info":
            return _guard(lambda: fc.stock_info(codes))
        if api == "holder":
            return _guard(lambda: fc.holder_info(codes))
        if api == "financials":
            if not financial_parameter:
                raise HTTPException(status_code=400, detail="financials 需提供 financial_parameter，如 20241231")
            return _guard(lambda: fc.financial_statements(codes, financial_parameter, statement=statement))
        if api == "index":
            if not financial_parameter or category not in FINANCIAL_INDEX_CATEGORIES:
                raise HTTPException(
                    status_code=400,
                    detail=f"index 需 financial_parameter 且 category ∈ {FINANCIAL_INDEX_CATEGORIES}",
                )
            return _guard(lambda: fc.financial_index(codes, financial_parameter, category))
        if api == "price":
            if not (start_date and end_date):
                raise HTTPException(status_code=400, detail="price 需提供 start_date 与 end_date")
            return _guard(lambda: fc.price(codes, start_date, end_date))
        if api == "announcement":
            if not (start_date and end_date):
                raise HTTPException(status_code=400, detail="announcement 需提供 start_date 与 end_date")
            return _guard(lambda: fc.announcement(codes, start_date, end_date))
        raise HTTPException(
            status_code=400,
            detail="api 必须是 stock-info / holder / financials / index / price / announcement 之一",
        )
    finally:
        fc.close()
