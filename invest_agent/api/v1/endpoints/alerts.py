"""预警端点：规则管理 + 命中事件列表 + 手动评估。"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from invest_agent.api.deps import get_db, verify_api_key
from invest_agent.storage.repositories_user import (
    AlertEventRepository,
    AlertRuleRepository,
)

router = APIRouter()

_VALID_RULE_TYPES = {"temp_jump", "event_hit", "dragon_tiger", "main_inflow"}
_VALID_SCOPES = {"watchlist", "code", "industry", "macro"}


class AlertRuleIn(BaseModel):
    name: str = ""
    scope_type: str = "watchlist"
    scope_key: str = ""
    rule_type: str = "temp_jump"
    params: dict = {}
    channel: str = "log"
    enabled: bool = True


@router.get("/alert-rules", dependencies=[Depends(verify_api_key)])
def list_rules(db: Session = Depends(get_db)) -> list[dict]:
    """预警规则列表。"""
    out = []
    for r in AlertRuleRepository(db).list():
        try:
            params = json.loads(r.params or "{}")
        except (ValueError, TypeError):
            params = {}
        out.append({
            "id": r.id, "name": r.name, "scope_type": r.scope_type, "scope_key": r.scope_key,
            "rule_type": r.rule_type, "params": params, "channel": r.channel, "enabled": r.enabled,
        })
    return out


@router.post("/alert-rules", dependencies=[Depends(verify_api_key)])
def create_rule(body: AlertRuleIn, db: Session = Depends(get_db)) -> dict:
    """创建预警规则。"""
    if body.rule_type not in _VALID_RULE_TYPES:
        raise HTTPException(status_code=400, detail=f"非法 rule_type，应为 {_VALID_RULE_TYPES}")
    if body.scope_type not in _VALID_SCOPES:
        raise HTTPException(status_code=400, detail=f"非法 scope_type，应为 {_VALID_SCOPES}")
    rule = AlertRuleRepository(db).create(
        name=body.name, scope_type=body.scope_type, scope_key=body.scope_key,
        rule_type=body.rule_type, params=json.dumps(body.params, ensure_ascii=False),
        channel=body.channel, enabled=body.enabled,
    )
    db.commit()
    return {"id": rule.id}


@router.delete("/alert-rules/{rule_id}", dependencies=[Depends(verify_api_key)])
def delete_rule(rule_id: int, db: Session = Depends(get_db)) -> dict:
    """删除预警规则。"""
    ok = AlertRuleRepository(db).remove(rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail="规则不存在")
    db.commit()
    return {"status": "ok"}


@router.get("/alerts", dependencies=[Depends(verify_api_key)])
def list_alerts(limit: int = 100, unread_only: bool = False, db: Session = Depends(get_db)) -> dict:
    """命中事件列表（未读优先）+ 未读数。"""
    repo = AlertEventRepository(db)
    events = repo.list(limit=limit, unread_only=unread_only)
    return {
        "unread": repo.unread_count(),
        "items": [{
            "id": e.id, "rule_type": e.rule_type, "code": e.code, "name": e.name,
            "title": e.title, "detail": e.detail, "level": e.level,
            "triggered_at": e.triggered_at, "is_read": e.is_read,
        } for e in events],
    }


@router.post("/alerts/{event_id}/read", dependencies=[Depends(verify_api_key)])
def read_alert(event_id: int, db: Session = Depends(get_db)) -> dict:
    """标记单条预警已读。"""
    ok = AlertEventRepository(db).mark_read(event_id)
    if not ok:
        raise HTTPException(status_code=404, detail="事件不存在")
    db.commit()
    return {"status": "ok"}


@router.post("/alerts/evaluate", dependencies=[Depends(verify_api_key)])
def evaluate_alerts() -> dict:
    """立即评估所有启用规则。"""
    from invest_agent.analytics.alert_engine import evaluate_rules

    return evaluate_rules()
