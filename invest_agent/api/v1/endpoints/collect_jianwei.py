"""见微结构化数据采集端点（按面）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from invest_agent.api.deps import verify_api_key
from invest_agent.collectors.jianwei.client import JianweiAuthError, JianweiDataError
from invest_agent.collectors.jianwei.event_collector import EventCollector
from invest_agent.collectors.jianwei.financial_collector import FinancialCollector
from invest_agent.collectors.jianwei.sentiment_collector import SentimentCollector
from invest_agent.faces.sentiment_score import SentimentScorer
from invest_agent.logging_config import get_logger
from invest_agent.schemas.market import CollectMarketRequest, CollectMarketResponse

logger = get_logger(__name__)
router = APIRouter()


@router.post(
    "/collect/jianwei/financial",
    response_model=CollectMarketResponse,
    dependencies=[Depends(verify_api_key)],
)
def collect_financial(req: CollectMarketRequest) -> CollectMarketResponse:
    """采集某标的基本面数据（公司信息 + 财务报表）。"""
    resp = CollectMarketResponse(code=req.code)
    fc = FinancialCollector()
    try:
        stats = fc.collect(req.code)
        resp.collected["financial_rows"] = stats.statement_rows
        resp.collected["instrument"] = 1 if stats.instrument_upserted else 0
    except JianweiDataError as exc:
        raise HTTPException(status_code=502, detail=f"见微接口异常：{exc}") from exc
    except Exception as exc:  # noqa: BLE001
        resp.errors["financial"] = str(exc)
        logger.exception("基本面采集失败：%s", req.code)
    finally:
        fc.close()
    return resp


@router.post(
    "/collect/jianwei/sentiment",
    dependencies=[Depends(verify_api_key)],
)
def collect_sentiment(market: str = "A股", max_items: int = 200, recompute: bool = True) -> dict:
    """采集全网舆情并（可选）重算情绪温度分。"""
    sc = SentimentCollector()
    try:
        stats = sc.collect(market=market, max_items=max_items)
    except JianweiAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except JianweiDataError as exc:
        raise HTTPException(status_code=502, detail=f"见微接口异常：{exc}") from exc
    finally:
        sc.close()
    result = {
        "market": stats.market,
        "fetched": stats.fetched,
        "stored": stats.stored,
        "with_company": stats.with_company,
    }
    if recompute:
        result["score"] = SentimentScorer().compute_and_store()
    return result


@router.post(
    "/sentiment/recompute",
    dependencies=[Depends(verify_api_key)],
)
def recompute_sentiment(window_days: int | None = None) -> dict:
    """仅重算情绪温度分（不重新采集）。"""
    return SentimentScorer().compute_and_store(window_days=window_days)


@router.post(
    "/sentiment/backfill",
    dependencies=[Depends(verify_api_key)],
)
def backfill_sentiment(days: int = 30, window_days: int | None = None) -> dict:
    """历史回填情绪温度曲线（基于已采舆情逐日重算，不重新采集）。"""
    return SentimentScorer().backfill(days=days, window_days=window_days)


@router.post(
    "/collect/jianwei/events",
    dependencies=[Depends(verify_api_key)],
)
def extract_events(max_pages: int | None = None) -> dict:
    """直连见微 RecommendPage 采集事件驱动机会（题材面）。"""
    stats = EventCollector().fetch(max_pages=max_pages)
    return {
        "pages": stats.pages,
        "fetched": stats.fetched,
        "stored": stats.stored,
        "skipped": stats.skipped,
        "errors": stats.errors,
    }


@router.post(
    "/collect/jianwei/company-rank",
    dependencies=[Depends(verify_api_key)],
)
def collect_company_rank(market: str = "A股", page_size: int = 20) -> dict:
    """公司热度榜（见微 rank/company）。字段待抓包实测，先返回原始结果供校准。"""
    from invest_agent.collectors.jianwei.client import JianweiDataClient

    cli = JianweiDataClient()
    try:
        rows = cli.get_company_rank(market=market, page_size=page_size)
    finally:
        cli.close()
    return {"count": len(rows), "result": rows}


@router.post(
    "/collect/prices",
    dependencies=[Depends(verify_api_key)],
)
def collect_prices(code: str, days: int | None = None) -> dict:
    """采集个股日线行情（默认通达信离线前复权，可回退 akshare）。技术面数据源。"""
    from invest_agent.collectors.price_source import get_price_collector

    try:
        stats = get_price_collector().collect(code, days=days)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"行情采集失败：{exc}") from exc
    return {"code": stats.code, "rows": stats.rows}


@router.post(
    "/collect/instruments/backfill",
    dependencies=[Depends(verify_api_key)],
)
def backfill_instruments(max_industries: int | None = None) -> dict:
    """补全 A 股 code→行业映射（akshare 东财行业板块）。受益板块/行业情绪/P14 的基础。"""
    from invest_agent.collectors.akshare.instrument_collector import InstrumentBackfill

    stats = InstrumentBackfill().collect(max_industries=max_industries)
    return {
        "industries": stats.industries,
        "instruments": stats.instruments,
        "errors": stats.errors,
    }


@router.post(
    "/collect/capital",
    dependencies=[Depends(verify_api_key)],
)
def collect_capital(code: str, include_north: bool = True) -> dict:
    """采集个股资金面：主力净流入 + 龙虎榜 + 北向（eastmoney）。"""
    from invest_agent.collectors.eastmoney.capital_collector import CapitalCollector

    cc = CapitalCollector()
    try:
        stats = cc.collect(code, include_north=include_north)
    finally:
        cc.close()
    return {
        "code": stats.code,
        "fund_flow_rows": stats.fund_flow_rows,
        "dragon_tiger_rows": stats.dragon_tiger_rows,
        "north_rows": stats.north_rows,
        "errors": stats.errors,
    }
