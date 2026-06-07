"""行业查询端点：行业清单（含成分股数量）与某行业成分股。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from invest_agent.api.deps import get_db, verify_api_key
from invest_agent.schemas.market import IndustryOut, InstrumentOut
from invest_agent.storage.repositories_market import InstrumentRepository

router = APIRouter()


@router.get(
    "/industries",
    response_model=list[IndustryOut],
    dependencies=[Depends(verify_api_key)],
)
def list_industries(db: Session = Depends(get_db)) -> list[IndustryOut]:
    """已入库标的覆盖的行业清单（按成分股数量降序）。"""
    rows = InstrumentRepository(db).industry_counts()
    return [IndustryOut(industry=ind, instrument_count=cnt) for ind, cnt in rows]


@router.get(
    "/industries/{industry}/instruments",
    response_model=list[InstrumentOut],
    dependencies=[Depends(verify_api_key)],
)
def industry_instruments(industry: str, db: Session = Depends(get_db)) -> list[InstrumentOut]:
    """某行业已入库成分股。"""
    rows = InstrumentRepository(db).list_by_industry(industry)
    if not rows:
        raise HTTPException(status_code=404, detail="该行业暂无已入库成分股")
    return [InstrumentOut.model_validate(r) for r in rows]
