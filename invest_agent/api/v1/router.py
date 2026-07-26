"""聚合 v1 路由。"""
from __future__ import annotations

from fastapi import APIRouter

from invest_agent.api.v1.endpoints import (
    alerts,
    collect,
    collect_batch,
    collect_jianwei,
    collect_kimi,
    documents,
    faces,
    health,
    holdings,
    industries,
    instruments,
    market,
    ops,
    reports,
    templates,
    watchlist,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(documents.router, tags=["documents"])
api_router.include_router(reports.router, tags=["reports"])
api_router.include_router(collect.router, tags=["collect"])
api_router.include_router(collect_batch.router, tags=["collect-batch"])
api_router.include_router(collect_jianwei.router, tags=["collect-jianwei"])
api_router.include_router(collect_kimi.router, tags=["collect-kimi"])
api_router.include_router(instruments.router, tags=["instruments"])
api_router.include_router(industries.router, tags=["industries"])
api_router.include_router(faces.router, tags=["faces"])
api_router.include_router(templates.router, tags=["templates"])
api_router.include_router(market.router, tags=["market"])
api_router.include_router(watchlist.router, tags=["watchlist"])
api_router.include_router(alerts.router, tags=["alerts"])
api_router.include_router(holdings.router, tags=["holdings"])
api_router.include_router(ops.router, tags=["ops"])
