"""五面模块的公共抽象：FaceTarget / FaceContext / FaceResult / FaceModule。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from invest_agent.config import Settings, get_settings
from invest_agent.llm.router import LLMRouter
from invest_agent.retrieval.retriever import Retriever


@dataclass
class FaceTarget:
    """分析对象：个股或行业（同一套面，两种粒度）。"""

    level: str = "company"        # company / industry
    code: str = ""                # 个股代码，如 600519
    name: str = ""                # 个股名称或行业名
    industry: str = ""            # 所属行业（见微分类）
    market: str = "A"             # A / HK / US

    @property
    def display(self) -> str:
        return self.name or self.code or self.industry or "标的"


@dataclass
class FaceContext:
    """各面共享的运行期资源，避免重复构造 router/retriever（省 token、统一计量）。"""

    settings: Settings = field(default_factory=get_settings)
    router: LLMRouter | None = None
    retriever: Retriever | None = None
    time_window: str = ""

    def get_router(self) -> LLMRouter:
        if self.router is None:
            self.router = LLMRouter()
        return self.router

    def get_retriever(self) -> Retriever:
        if self.retriever is None:
            self.retriever = Retriever(router=self.get_router())
        return self.retriever


@dataclass
class ChartSpec:
    """前端 ECharts 友好的图表载荷（与具体图库解耦）。"""

    kind: str                      # line / bar / kline / gauge / pie / radar
    title: str
    data: dict[str, Any] = field(default_factory=dict)  # 如 {"x":[...],"series":[{"name","data"}]}

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "title": self.title, "data": self.data}


@dataclass
class FaceResult:
    """单个面的产出。"""

    face: str                      # 面 key，如 fundamental
    title: str                     # 显示名，如 基本面
    status: str = "ok"             # ok / empty / error
    summary: str = ""              # 叙述（规则或 LLM 生成）
    metrics: dict[str, Any] = field(default_factory=dict)   # 结构化指标
    charts: list[ChartSpec] = field(default_factory=list)   # 图表载荷
    references: list[dict] = field(default_factory=list)    # RAG 引用
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "face": self.face,
            "title": self.title,
            "status": self.status,
            "summary": self.summary,
            "metrics": self.metrics,
            "charts": [c.to_dict() for c in self.charts],
            "references": self.references,
            "error": self.error,
        }

    @classmethod
    def empty(cls, face: str, title: str, reason: str = "暂无数据") -> "FaceResult":
        return cls(face=face, title=title, status="empty", summary=reason)

    @classmethod
    def failed(cls, face: str, title: str, error: str) -> "FaceResult":
        return cls(face=face, title=title, status="error", error=error,
                   summary=f"（{title}分析失败：{error}）")


class FaceModule(ABC):
    """五面模块抽象基类。每个子类实现一个独立闭环。"""

    key: str = ""
    title: str = ""

    @abstractmethod
    def run(self, target: FaceTarget, context: FaceContext) -> FaceResult:
        """对 target 执行该面分析，返回 FaceResult。实现内自行处理无数据/异常。"""
        raise NotImplementedError

    def safe_run(self, target: FaceTarget, context: FaceContext) -> FaceResult:
        """带兜底的执行：任何异常都转成 error 结果，绝不打断编排。"""
        try:
            return self.run(target, context)
        except Exception as exc:  # noqa: BLE001
            return FaceResult.failed(self.key, self.title, str(exc))
