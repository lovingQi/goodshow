"""五面结果 DTO（API 输出 / 前端可视化用）。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChartOut(BaseModel):
    kind: str
    title: str
    data: dict[str, Any] = Field(default_factory=dict)


class FaceResultOut(BaseModel):
    face: str
    title: str
    status: str = "ok"
    summary: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    charts: list[ChartOut] = Field(default_factory=list)
    references: list[dict] = Field(default_factory=list)
    error: str = ""


class FaceRunRequest(BaseModel):
    """单面试跑（调试/前端按面取数）。"""

    level: str = Field("company", description="company / industry")
    code: str = ""
    name: str = ""
    industry: str = ""
    market: str = "A"
    time_window: str = ""
