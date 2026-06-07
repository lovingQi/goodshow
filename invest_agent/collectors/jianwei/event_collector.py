"""题材/事件面采集器：从已入库的全网舆情中提炼「事件驱动机会」。

见微对舆情打了丰富的事件标签（对外合作/重大合同/收购并购/产品利好/财务预警…），
本采集器把"带公司事件标签"的舆情聚合为 EventOpportunity（题材面）。

注：见微 syq `recommend/event` 接口体契约尚未确认（实测 400 InvalidArgument，见
docs/见微接口契约.md 2.4）；当前以舆情标签衍生事件，待契约确认后可平滑切换/补充。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    EventOpportunityRepository,
    SentimentNewsRepository,
)

logger = get_logger(__name__)

_IMP_MULT = {"高": 3.0, "中": 2.0, "低": 1.0, "": 1.0}


@dataclass
class EventExtractStats:
    scanned: int = 0
    events: int = 0
    errors: list[str] = field(default_factory=list)


class EventCollector:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def extract(self, window_days: int | None = None, max_news: int = 2000) -> EventExtractStats:
        window_days = window_days or self.settings.sentiment_window_days
        since = (datetime.now() - timedelta(days=window_days)).strftime("%Y-%m-%d 00:00")
        stats = EventExtractStats()

        with session_scope() as session:
            news = SentimentNewsRepository(session).query(since=since, limit=max_news)
            rows: list[dict] = []
            for n in news:
                stats.scanned += 1
                row = self._to_event(n)
                if row:
                    rows.append(row)
            stats.events = EventOpportunityRepository(session).upsert_many(rows)

        logger.info("事件提炼完成：扫描 %d 条舆情 → %d 个事件机会", stats.scanned, stats.events)
        return stats

    def _to_event(self, news) -> dict | None:
        try:
            blob = json.loads(news.tags) if news.tags else {}
        except (ValueError, TypeError):
            blob = {}
        companies = blob.get("companies") or []
        title_tags = blob.get("titleTags") or []

        # 收集事件标签（公司标签优先，其次标题标签）
        event_tags: list[dict] = []
        related: list[dict] = []
        for c in companies:
            ctags = c.get("tags") or []
            if ctags:
                related.append({
                    "code": c.get("code"),
                    "name": c.get("name"),
                    "score": c.get("score"),
                    "tags": [t.get("tagName") for t in ctags if t.get("tagName")],
                })
                event_tags.extend(ctags)
        if not event_tags:
            event_tags = title_tags
        if not event_tags:
            return None  # 非事件型舆情，跳过

        importance = blob.get("importance_level") or ""
        imp_mult = _IMP_MULT.get(importance, 1.0)
        tag_names = [t.get("tagName") for t in event_tags if t.get("tagName")]
        scores = [c.get("score") for c in companies if isinstance(c.get("score"), (int, float))]
        avg_abs = (sum(abs(s) for s in scores) / len(scores)) if scores else 0.3
        heat = round(imp_mult * (1 + len(tag_names)) * (1 + avg_abs), 3)

        pos = sum(1 for t in event_tags if t.get("tagType") == "positive")
        neg = sum(1 for t in event_tags if t.get("tagType") == "negative")
        sentiment = "positive" if pos > neg else ("negative" if neg > pos else "neutral")

        industries = blob.get("industries") or ([news.industry] if news.industry else [])
        return {
            "external_id": news.external_id or f"news-{news.id}",
            "title": news.title[:512],
            "summary": " / ".join(dict.fromkeys(tag_names))[:1000],  # 去重事件类型
            "market": "A",
            "industry": industries[0] if industries else "",
            "related_codes": json.dumps(related, ensure_ascii=False),
            "heat": heat,
            "first_report_time": news.publish_time,
            "latest_report_time": news.publish_time,
            "sentiment": sentiment,
            "url": news.url,
        }
