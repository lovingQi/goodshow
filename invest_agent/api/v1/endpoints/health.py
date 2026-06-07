"""健康检查。"""
from __future__ import annotations

from fastapi import APIRouter

from invest_agent.config import get_settings

router = APIRouter()


@router.get("/health")
def health() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "egress_mode": settings.data_egress_mode,
        "chat_model": settings.llm_chat_model,
        "embedding_model": settings.embedding_model,
    }
