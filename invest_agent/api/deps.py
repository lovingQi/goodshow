"""FastAPI 依赖：DB session 与简单 API Key 鉴权。"""
from __future__ import annotations

from fastapi import Header, HTTPException

from invest_agent.config import get_settings
from invest_agent.storage.database import get_db  # noqa: F401  (供 endpoints 导入)


def verify_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """若配置了 API_KEY 则强制校验；留空表示开发免鉴权。"""
    settings = get_settings()
    if settings.api_key and x_api_key != settings.api_key:
        raise HTTPException(status_code=401, detail="无效的 API Key")
