"""聚合 v1 路由。"""
from __future__ import annotations

from fastapi import APIRouter

from invest_agent.api.v1.endpoints import collect, documents, health, reports

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(documents.router, tags=["documents"])
api_router.include_router(reports.router, tags=["reports"])
api_router.include_router(collect.router, tags=["collect"])
