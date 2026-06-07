"""自选股端点：清单管理 + 五面快照总览。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from invest_agent.api.deps import get_db, verify_api_key
from invest_agent.storage.repositories_market import (
    CapitalFlowRepository,
    DailyPriceRepository,
    EventOpportunityRepository,
    InstrumentRepository,
    SentimentScoreRepository,
)
from invest_agent.storage.repositories_user import WatchlistRepository

router = APIRouter()


class WatchlistIn(BaseModel):
    code: str
    name: str = ""
    industry: str = ""
    market: str = "A"
    note: str = ""
    sort_order: int | None = None


class WatchlistPatch(BaseModel):
    note: str | None = None
    sort_order: int | None = None
    name: str | None = None


def _to_dict(item) -> dict:
    return {
        "code": item.code,
        "name": item.name,
        "industry": item.industry,
        "market": item.market,
        "note": item.note,
        "sort_order": item.sort_order,
    }


@router.get("/watchlist", dependencies=[Depends(verify_api_key)])
def list_watchlist(db: Session = Depends(get_db)) -> list[dict]:
    """自选股清单。"""
    return [_to_dict(it) for it in WatchlistRepository(db).list()]


@router.post("/watchlist", dependencies=[Depends(verify_api_key)])
def add_watchlist(body: WatchlistIn, db: Session = Depends(get_db)) -> dict:
    """加入自选；若标的已入库则自动回填名称/行业。"""
    code = body.code.strip()
    if not code:
        raise HTTPException(status_code=400, detail="缺少标的代码")
    name, industry = body.name, body.industry
    if not name or not industry:
        inst = InstrumentRepository(db).get(code)
        if inst is not None:
            name = name or inst.name
            industry = industry or inst.industry
    fields = {"name": name, "industry": industry, "market": body.market, "note": body.note}
    if body.sort_order is not None:
        fields["sort_order"] = body.sort_order
    item = WatchlistRepository(db).add(code, **fields)
    db.commit()
    return _to_dict(item)


@router.patch("/watchlist/{code}", dependencies=[Depends(verify_api_key)])
def patch_watchlist(code: str, body: WatchlistPatch, db: Session = Depends(get_db)) -> dict:
    """更新备注/排序/名称。"""
    item = WatchlistRepository(db).update(
        code, note=body.note, sort_order=body.sort_order, name=body.name
    )
    if item is None:
        raise HTTPException(status_code=404, detail="自选股不存在")
    db.commit()
    return _to_dict(item)


@router.delete("/watchlist/{code}", dependencies=[Depends(verify_api_key)])
def remove_watchlist(code: str, db: Session = Depends(get_db)) -> dict:
    """移出自选。"""
    ok = WatchlistRepository(db).remove(code)
    if not ok:
        raise HTTPException(status_code=404, detail="自选股不存在")
    db.commit()
    return {"status": "ok", "code": code}


@router.get("/watchlist/overview", dependencies=[Depends(verify_api_key)])
def watchlist_overview(db: Session = Depends(get_db)) -> list[dict]:
    """每只自选股的五面快照：情绪温度 / 主力净流入 / 最新价 / 最近命中事件。"""
    items = WatchlistRepository(db).list()
    score_repo = SentimentScoreRepository(db)
    flow_repo = CapitalFlowRepository(db)
    price_repo = DailyPriceRepository(db)
    event_repo = EventOpportunityRepository(db)

    out: list[dict] = []
    for it in items:
        score = score_repo.latest("company", it.code)
        flows = flow_repo.range(it.code, limit=1)
        prices = price_repo.range(it.code, limit=1)
        events = event_repo.query(code=it.code, limit=1)
        last_flow = flows[-1] if flows else None
        last_price = prices[-1] if prices else None
        last_event = events[0] if events else None
        out.append({
            "code": it.code,
            "name": it.name,
            "industry": it.industry,
            "note": it.note,
            "temperature": round(score.temperature, 1) if score else None,
            "temp_date": score.score_date if score else "",
            "main_net_inflow": round(last_flow.main_net_inflow, 2) if last_flow else None,
            "flow_date": last_flow.trade_date if last_flow else "",
            "close": last_price.close if last_price else None,
            "change_pct": round(last_price.change_pct, 2) if last_price else None,
            "price_date": last_price.trade_date if last_price else "",
            "event_title": last_event.title if last_event else "",
            "event_time": last_event.latest_report_time if last_event else "",
        })
    return out
