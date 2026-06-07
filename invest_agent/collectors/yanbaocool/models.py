"""yanbaocool 检索结果数据类。"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ReportItem:
    """单条研报元数据（对应检索响应 pageItems 中的一项）。"""

    id: int
    date: str          # 形如 "2026/06/04"
    title: str
    institution: str
    link: str          # PDF 下载相对路径，形如 "/api/pdf/.../H3_AP....pdf"


@dataclass
class SearchResult:
    """一次检索的结果。"""

    total_count: int
    items: list[ReportItem] = field(default_factory=list)
