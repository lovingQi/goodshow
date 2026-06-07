"""运维端点：调度任务执行历史。"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from invest_agent.api.deps import get_db, verify_api_key
from invest_agent.storage.repositories_user import TaskRunRepository

router = APIRouter()


@router.get("/ops/tasks", dependencies=[Depends(verify_api_key)])
def list_tasks(limit: int = 50, db: Session = Depends(get_db)) -> list[dict]:
    """最近调度任务执行记录。"""
    out: list[dict] = []
    for r in TaskRunRepository(db).list(limit=limit):
        try:
            stats = json.loads(r.stats or "{}")
        except (ValueError, TypeError):
            stats = {}
        out.append({
            "id": r.id, "job": r.job, "status": r.status,
            "started_at": r.started_at, "finished_at": r.finished_at,
            "stats": stats, "error": r.error,
        })
    return out
