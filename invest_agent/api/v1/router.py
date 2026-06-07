"""聚合 v1 路由。"""
from __future__ import annotations

from fastapi import APIRouter

from invest_agent.api.v1.endpoints import (
    collect,
    collect_jianwei,
    documents,
    faces,
    health,
    industries,
    instruments,
    market,
    reports,
    templates,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(documents.router, tags=["documents"])
api_router.include_router(reports.router, tags=["reports"])
api_router.include_router(collect.router, tags=["collect"])
api_router.include_router(collect_jianwei.router, tags=["collect-jianwei"])
api_router.include_router(instruments.router, tags=["instruments"])
api_router.include_router(industries.router, tags=["industries"])
api_router.include_router(faces.router, tags=["faces"])
api_router.include_router(templates.router, tags=["templates"])
api_router.include_router(market.router, tags=["market"])
