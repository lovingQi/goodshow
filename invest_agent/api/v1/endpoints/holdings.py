"""持仓端点：决策类 P 模板（P5/P6/P7/P10/P11/P12）的私有上下文来源。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from invest_agent.api.deps import get_db, verify_api_key
from invest_agent.storage.repositories_market import InstrumentRepository
from invest_agent.storage.repositories_user import UserHoldingRepository

router = APIRouter()


class HoldingIn(BaseModel):
    code: str
    name: str = ""
    cost_price: float = 0.0
    shares: float = 0.0
    open_date: str = ""
    note: str = ""


def _to_dict(h) -> dict:
    return {
        "code": h.code, "name": h.name, "cost_price": h.cost_price,
        "shares": h.shares, "open_date": h.open_date, "note": h.note,
    }


@router.get("/holdings", dependencies=[Depends(verify_api_key)])
def list_holdings(db: Session = Depends(get_db)) -> list[dict]:
    """持仓列表。"""
    return [_to_dict(h) for h in UserHoldingRepository(db).list()]


@router.post("/holdings", dependencies=[Depends(verify_api_key)])
def upsert_holding(body: HoldingIn, db: Session = Depends(get_db)) -> dict:
    """新增/更新持仓（按 code 唯一）。"""
    code = body.code.strip()
    if not code:
        raise HTTPException(status_code=400, detail="缺少标的代码")
    name = body.name
    if not name:
        inst = InstrumentRepository(db).get(code)
        if inst is not None:
            name = inst.name
    h = UserHoldingRepository(db).upsert(
        code, name=name, cost_price=body.cost_price, shares=body.shares,
        open_date=body.open_date, note=body.note,
    )
    db.commit()
    return _to_dict(h)


@router.delete("/holdings/{code}", dependencies=[Depends(verify_api_key)])
def remove_holding(code: str, db: Session = Depends(get_db)) -> dict:
    """删除持仓。"""
    ok = UserHoldingRepository(db).remove(code)
    if not ok:
        raise HTTPException(status_code=404, detail="持仓不存在")
    db.commit()
    return {"status": "ok", "code": code}
