"""标的（个股）查询端点。"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from invest_agent.api.deps import get_db, verify_api_key
from invest_agent.schemas.market import InstrumentOut
from invest_agent.storage.repositories_market import InstrumentRepository

router = APIRouter()


@router.get(
    "/instruments/search",
    response_model=list[InstrumentOut],
    dependencies=[Depends(verify_api_key)],
)
def search_instruments(q: str, limit: int = 20, db: Session = Depends(get_db)) -> list[InstrumentOut]:
    """按代码/名称模糊检索已入库标的。"""
    rows = InstrumentRepository(db).search(q, limit=limit)
    return [InstrumentOut.model_validate(r) for r in rows]


@router.get(
    "/instruments/{code}",
    dependencies=[Depends(verify_api_key)],
)
def get_instrument(code: str, db: Session = Depends(get_db)) -> dict:
    """标的详情（含画像 extra）。"""
    inst = InstrumentRepository(db).get(code)
    if inst is None:
        raise HTTPException(status_code=404, detail="标的未入库，请先采集基本面数据")
    profile = {}
    try:
        profile = json.loads(inst.extra) if inst.extra else {}
    except (ValueError, TypeError):
        profile = {}
    return {
        "code": inst.code,
        "name": inst.name,
        "short_name": inst.short_name,
        "market": inst.market,
        "board": inst.board,
        "industry": inst.industry,
        "sector": inst.sector,
        "list_date": inst.list_date,
        "profile": profile,
    }
