"""报告模板与（扩展）报告请求 DTO。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class TemplateOut(BaseModel):
    template_id: str
    name: str
    scope: str                 # company / industry / market
    description: str = ""
    faces: list[str] = Field(default_factory=list)
    prompt_file: str = ""
    enabled: bool = True


class ExtendedReportRequest(BaseModel):
    """五面体系下的报告生成请求。

    - template_id：报告模板蓝图（对应 P 提示词）。
    - target：分析对象（个股代码或行业名）。
    - faces_override：临时覆盖模板声明的面集合（调试用）。
    """

    template_id: str = Field("P1", description="模板蓝图 id，如 P1")
    level: str = Field("company", description="company / industry")
    code: str = ""
    name: str = ""
    industry: str = ""
    market: str = "A"
    time_window: str = ""
    faces_override: list[str] = Field(default_factory=list)
