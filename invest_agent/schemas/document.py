"""文档相关 DTO。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class IngestResponse(BaseModel):
    document_id: int
    chunk_count: int
    reused: bool = False
    message: str = "ok"


class DocumentOut(BaseModel):
    id: int
    title: str
    source: str
    industry: str
    publish_time: str
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}
