"""采集相关 DTO。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class CollectRequest(BaseModel):
    title_include: str = ""          # 研报标题包含词
    text_include: str = ""           # 研报正文包含词（全文检索）
    company: str = ""                # 公司名称/代码
    institution: list[str] = Field(default_factory=list)  # 研究机构筛选
    industry: str = ""               # 入库行业标签（同时不作为站内行业码下发）
    genre: list[str] = Field(default_factory=list)        # 行业定期/深度/点评 等
    date_start: str = ""             # "2026-01-01"
    date_end: str = ""
    max_items: int = 20              # 本次最多采集篇数（受 crawler_max_items 夹断）
    page_size: int = 20
    sort_by: str = "relativity"      # relativity / latest / earliest


class ReportPreview(BaseModel):
    id: int
    date: str
    title: str
    institution: str


class CollectResponse(BaseModel):
    matched: int
    attempted: int
    ingested: int
    skipped: int
    failures: list[dict] = Field(default_factory=list)


class CollectJobOut(BaseModel):
    job_id: str
    status: str                      # running / done / failed
    matched: int = 0
    total: int = 0                   # 本次计划采集篇数
    attempted: int = 0
    ingested: int = 0
    skipped: int = 0
    current_title: str = ""
    failures: list[dict] = Field(default_factory=list)
    error: str = ""
