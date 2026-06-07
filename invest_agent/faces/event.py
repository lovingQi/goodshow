"""题材/事件面 Face：见微舆情衍生的事件驱动机会（公司/行业/宏观）+ LLM 题材小结。"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta

from invest_agent.collectors.jianwei.event_collector import EventCollector
from invest_agent.faces.base import ChartSpec, FaceContext, FaceModule, FaceResult, FaceTarget
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    EventOpportunityRepository,
    SentimentNewsRepository,
)

logger = get_logger(__name__)


class EventFace(FaceModule):
    key = "event"
    title = "题材面"

    def run(self, target: FaceTarget, context: FaceContext) -> FaceResult:
        self._ensure_data(context)

        with session_scope() as session:
            repo = EventOpportunityRepository(session)
            if target.level == "company" and target.code:
                events = repo.query(code=target.code, limit=30)
                scope = f"个股 {target.display}"
            elif target.level == "industry":
                events = repo.query(industry=(target.industry or target.name), limit=40)
                scope = f"行业 {target.industry or target.name}"
            else:
                events = repo.query(market="A", limit=120)
                scope = "全市场"
            events = sorted(events, key=lambda e: e.heat, reverse=True)
            event_dicts = [self._event_dict(e) for e in events]

        if not event_dicts:
            return FaceResult.empty(self.key, self.title, f"{scope}近期暂无显著事件机会")

        charts = self._charts(event_dicts)
        summary = self._summarize(context, target, scope, event_dicts)
        return FaceResult(
            face=self.key, title=self.title, status="ok",
            summary=summary,
            metrics={"scope": scope, "count": len(event_dicts), "events": event_dicts[:30]},
            charts=charts,
        )

    # ---- 数据保障 ----
    def _ensure_data(self, context: FaceContext) -> None:
        today = datetime.now().strftime("%Y-%m-%d")
        with session_scope() as session:
            recent_news = SentimentNewsRepository(session).recent_count(
                (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d 00:00")
            )
            events_today = EventOpportunityRepository(session).query(market="A", limit=1)
            has_today = bool(events_today) and (events_today[0].latest_report_time or "").startswith(today)
        if recent_news < 30:
            from invest_agent.collectors.jianwei.sentiment_collector import SentimentCollector

            sc = SentimentCollector(context.settings)
            try:
                sc.collect(market="A股")
            except Exception as exc:  # noqa: BLE001
                logger.warning("事件面：舆情采集失败：%s", exc)
            finally:
                sc.close()
        if recent_news < 30 or not has_today:
            EventCollector(context.settings).extract()

    @staticmethod
    def _event_dict(e) -> dict:
        try:
            related = json.loads(e.related_codes) if e.related_codes else []
        except (ValueError, TypeError):
            related = []
        return {
            "title": e.title,
            "event_types": e.summary,
            "heat": e.heat,
            "sentiment": e.sentiment,
            "industry": e.industry,
            "time": e.latest_report_time,
            "url": e.url,
            "related": related,
        }

    # ---- 图表 ----
    def _charts(self, events: list[dict]) -> list[ChartSpec]:
        # 事件类型频次
        counter: Counter = Counter()
        for ev in events:
            for t in (ev["event_types"] or "").split(" / "):
                if t:
                    counter[t] += 1
        top_types = counter.most_common(12)
        charts = []
        if top_types:
            charts.append(ChartSpec(
                kind="bar", title="事件类型分布",
                data={"x": [t for t, _ in top_types],
                      "series": [{"name": "次数", "data": [c for _, c in top_types]}]},
            ))
        top_heat = events[:10]
        if top_heat:
            charts.append(ChartSpec(
                kind="bar", title="热度 Top 事件",
                data={"x": [e["title"][:16] for e in top_heat],
                      "series": [{"name": "热度", "data": [round(e["heat"], 1) for e in top_heat]}]},
            ))
        return charts

    # ---- LLM 题材小结 ----
    def _summarize(self, context, target, scope, events: list[dict]) -> str:
        lines = []
        for e in events[:15]:
            codes = "、".join(f"{r.get('name', '')}({r.get('code', '')})" for r in e["related"][:3])
            lines.append(
                f"- [{e['sentiment']}|热度{e['heat']:.1f}] {e['title']}"
                f"（{e['event_types']}；{codes}；{e['industry']}）"
            )
        events_text = "\n".join(lines)
        prompt = (
            f"你是题材/事件驱动策略分析师。请基于以下「{scope}」近期事件机会清单，"
            f"写一段 180-280 字的题材面分析：归纳当前主要事件主线/催化剂（如重大合同、收购并购、"
            f"产品利好、政策事件等），指出值得关注的方向与潜在风险事件。客观、聚焦催化剂，不臆测、"
            f"不给确定性投资建议。\n\n【事件机会清单】\n{events_text}\n"
        )
        try:
            return context.get_router().chat(messages=[{"role": "user", "content": prompt}]).strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("题材面 LLM 小结失败，退化为清单：%s", exc)
            return events_text
