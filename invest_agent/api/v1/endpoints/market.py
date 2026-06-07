"""市场雷达看板端点：只读聚合 + 立即刷新触发。"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends

from invest_agent.analytics.market_radar import build_radar
from invest_agent.api.deps import verify_api_key
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.get("/market/radar", dependencies=[Depends(verify_api_key)])
def market_radar(news_limit: int = 300, feed_limit: int = 40, event_limit: int = 12) -> dict:
    """市场雷达总载荷（舆情温度/热词/行业/事件/受益股，只读，前端 5 分钟轮询）。"""
    return build_radar(news_limit=news_limit, feed_limit=feed_limit, event_limit=event_limit)


@router.post("/market/refresh", dependencies=[Depends(verify_api_key)])
def market_refresh(background: BackgroundTasks) -> dict:
    """触发一次后台轻量采集（舆情+温度+事件），立即返回。"""
    from invest_agent.scheduler import radar_refresh_job

    background.add_task(radar_refresh_job)
    return {"status": "accepted"}
