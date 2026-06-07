"""报告相关 DTO。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ReportCreateRequest(BaseModel):
    industry: str = Field(..., description="目标行业，如 AIDC / 半导体 / 储能")
    time_window: str = Field("", description="时间范围描述，如 2025Q1 / 近一个月")
    template: str = Field("brief", description="模板类型，首期仅 brief")


class ReportCreateResponse(BaseModel):
    report_id: int
    status: str


class ReportListItem(BaseModel):
    id: int
    industry: str
    template_type: str
    status: str
    is_favorite: bool = False
    tags: str = ""
    created_at: datetime

    model_config = {"from_attributes": True}


class ReportPatch(BaseModel):
    is_favorite: bool | None = None
    tags: str | None = None


class CitationOut(BaseModel):
    index: int
    document_id: int
    title: str
    publish_time: str


class ReportOut(BaseModel):
    id: int
    template_type: str
    industry: str
    time_window: str
    status: str
    content: str = ""
    error: str = ""
    is_favorite: bool = False
    tags: str = ""
    created_at: datetime

    model_config = {"from_attributes": True}
