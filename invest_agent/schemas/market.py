"""结构化市场数据相关 DTO（标的、行业、采集结果）。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class InstrumentOut(BaseModel):
    code: str
    name: str = ""
    short_name: str = ""
    market: str = "A"
    board: str = ""
    industry: str = ""
    sector: str = ""

    model_config = {"from_attributes": True}


class CollectMarketRequest(BaseModel):
    """触发某标的的见微结构化数据采集。"""

    code: str = Field(..., description="标的代码，如 600519")
    faces: list[str] = Field(
        default_factory=list,
        description="要采集的面数据：fundamental/event/sentiment/capital/technical；空=全部已实现",
    )


class CollectMarketResponse(BaseModel):
    code: str
    collected: dict[str, int] = Field(default_factory=dict, description="各数据集写入条数")
    errors: dict[str, str] = Field(default_factory=dict)


class IndustryOut(BaseModel):
    industry: str
    instrument_count: int = 0
