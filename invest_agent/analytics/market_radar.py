"""市场雷达聚合层：把已落库的舆情/事件加工成看板可视化载荷（只读）。

设计：纯函数接收 ORM 行（便于单测），build_radar 在 session_scope 内组装总载荷。
不触发采集（采集由调度器 R2 后台完成），保证前端轮询秒开。
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    EventOpportunityRepository,
    SentimentNewsRepository,
    SentimentScoreRepository,
)

logger = get_logger(__name__)

# 极简停用词：过滤无信息量的通用词，避免热词被淹没
_STOPWORDS = {
    "公司", "股份", "有限公司", "集团", "中国", "A股", "股票", "市场",
    "正面", "负面", "中性", "利好", "利空", "概念", "板块", "行业", "其他",
}
_LABEL_CN = {"pos": "正面", "neg": "负面", "neu": "中性"}


def _load_tags(row) -> dict:
    """安全解析 SentimentNews.tags(JSON)。"""
    try:
        blob = json.loads(row.tags or "{}")
        return blob if isinstance(blob, dict) else {}
    except (ValueError, TypeError):
        return {}


def hotwords(news_rows, top_n: int = 60) -> list[dict[str, Any]]:
    """从最近舆情聚合热词：标题标签 + 公司关联标签 + 公司名。"""
    counter: Counter = Counter()
    for row in news_rows:
        blob = _load_tags(row)
        for t in blob.get("titleTags") or []:
            name = (t.get("tagName") or "").strip()
            if name and name not in _STOPWORDS:
                counter[name] += 1
        for c in blob.get("companies") or []:
            cname = (c.get("name") or "").strip()
            if cname and cname not in _STOPWORDS:
                counter[cname] += 1
            for t in c.get("tags") or []:
                name = (t.get("tagName") or "").strip()
                if name and name not in _STOPWORDS:
                    counter[name] += 1
    return [{"name": n, "value": v} for n, v in counter.most_common(top_n)]


def industry_sentiment(news_rows, top_n: int = 12) -> dict[str, Any]:
    """按行业聚合情绪净值（正-负），按总提及量排序取 top_n。"""
    pos: Counter = Counter()
    neg: Counter = Counter()
    total: Counter = Counter()
    for row in news_rows:
        ind = (row.industry or "").strip()
        if not ind:
            continue
        total[ind] += 1
        if row.sentiment_label == "pos":
            pos[ind] += 1
        elif row.sentiment_label == "neg":
            neg[ind] += 1
    ranked = [ind for ind, _ in total.most_common(top_n)]
    return {
        "x": ranked,
        "series": [{"name": "情绪净值(正-负)", "data": [pos[i] - neg[i] for i in ranked]}],
    }


def company_heat(news_rows, top_n: int = 15) -> dict[str, Any]:
    """公司热度 Top：按舆情中公司提及次数聚合（读取已存舆情，秒开；不调 rank/company 实时接口）。"""
    mention: Counter = Counter()
    name_of: dict[str, str] = {}
    for row in news_rows:
        blob = _load_tags(row)
        for c in blob.get("companies") or []:
            code = (c.get("code") or "").strip()
            name = (c.get("name") or "").strip()
            key = code or name
            if not key:
                continue
            mention[key] += 1
            if name:
                name_of[key] = name
    ranked = mention.most_common(top_n)
    return {
        "x": [name_of.get(k, k) for k, _ in ranked],
        "series": [{"name": "提及次数", "data": [v for _, v in ranked]}],
    }


def news_feed(news_rows, limit: int = 40) -> list[dict[str, Any]]:
    """实时舆情流：取最近 limit 条。"""
    out: list[dict[str, Any]] = []
    for row in news_rows[:limit]:
        out.append({
            "title": row.title,
            "detail": (row.summary or "")[:300],
            "label": row.sentiment_label,
            "value": round(row.sentiment_value or 0.0, 3),
            "source": row.source,
            "time": row.publish_time,
            "url": row.url,
            "industry": row.industry,
        })
    return out


def key_news(news_rows, limit: int = 8) -> list[dict[str, Any]]:
    """重磅舆情：优先 importance_level=='高'，不足按 |情绪值| 兜底补齐。"""
    high: list[dict[str, Any]] = []
    rest: list[tuple[float, dict[str, Any]]] = []
    for row in news_rows:
        item = {
            "title": row.title,
            "label": row.sentiment_label,
            "value": round(row.sentiment_value or 0.0, 3),
            "source": row.source,
            "time": row.publish_time,
            "url": row.url,
            "industry": row.industry,
        }
        if _load_tags(row).get("importance_level") == "高":
            high.append(item)
        else:
            rest.append((abs(row.sentiment_value or 0.0), item))
    if len(high) >= limit:
        return high[:limit]
    rest.sort(key=lambda x: x[0], reverse=True)
    return high + [it for _, it in rest[: limit - len(high)]]


def sentiment_overview(session) -> dict[str, Any]:
    """宏观情绪总览 + 温度曲线。"""
    repo = SentimentScoreRepository(session)
    score = repo.latest("macro", "MACRO")
    curve = repo.curve("macro", "MACRO", limit=30)
    overview = {
        "temperature": round(score.temperature, 1) if score else 50.0,
        "pos": score.pos_count if score else 0,
        "neg": score.neg_count if score else 0,
        "neu": score.neu_count if score else 0,
        "sample_size": score.sample_size if score else 0,
        "score_date": score.score_date if score else "",
    }
    return {"overview": overview, "curve": curve}


def _parse_codes(blob: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(blob or "[]")
        return data if isinstance(data, list) else []
    except (ValueError, TypeError):
        return []


def latest_events(session, limit: int = 12) -> list[dict[str, Any]]:
    """最新事件机会（按 latest_report_time 倒序）+ 受益股 + 产业链受益股。"""
    rows = EventOpportunityRepository(session).query(limit=limit)
    out: list[dict[str, Any]] = []
    for ev in rows:
        related = [{"name": c.get("name", ""), "code": c.get("code", "")} for c in _parse_codes(ev.related_codes)]
        chain = [{"name": c.get("name", ""), "code": c.get("code", "")} for c in _parse_codes(ev.related_chain)]
        out.append({
            "title": ev.title,
            "heat": ev.heat,
            "report_count": ev.report_count,
            "sentiment": ev.sentiment,
            "industry": ev.industry,
            "related": related,
            "chain": chain,
            "latest_time": ev.latest_report_time,
        })
    return out


def beneficiary_sectors(events: list[dict[str, Any]], top_n: int = 12) -> dict[str, Any]:
    """受益板块：按事件 industry 聚合事件数。"""
    counter: Counter = Counter()
    for ev in events:
        ind = (ev.get("industry") or "").strip()
        if ind:
            counter[ind] += 1
    ranked = counter.most_common(top_n)
    return {
        "x": [ind for ind, _ in ranked],
        "series": [{"name": "事件数", "data": [cnt for _, cnt in ranked]}],
    }


def event_sunburst(events: list[dict[str, Any]], max_events: int = 8, max_stocks: int = 5) -> dict[str, Any]:
    """事件→受益股 旭日图：内圈事件，外圈受益股（related 优先，补 chain）。"""
    nodes: list[dict[str, Any]] = []
    for ev in events[:max_events]:
        stocks: list[dict[str, Any]] = []
        seen: set[str] = set()
        for c in (ev.get("related") or []) + (ev.get("chain") or []):
            code = c.get("code")
            if not code or code in seen:
                continue
            seen.add(code)
            stocks.append({"name": c.get("name") or code, "value": 1})
            if len(stocks) >= max_stocks:
                break
        if not stocks:
            continue
        title = ev.get("title") or ""
        nodes.append({"name": title[:14], "children": stocks})
    return {"nodes": nodes}


def build_radar(
    settings: Settings | None = None,
    news_limit: int = 300,
    feed_limit: int = 40,
    event_limit: int = 12,
) -> dict[str, Any]:
    """组装市场雷达总载荷（只读，不触发采集）。"""
    settings = settings or get_settings()
    with session_scope() as session:
        news_rows = SentimentNewsRepository(session).query(limit=news_limit)
        senti = sentiment_overview(session)
        events = latest_events(session, limit=event_limit)

        ov = senti["overview"]
        curve = senti["curve"]
        words = hotwords(news_rows, top_n=60)

        charts: dict[str, Any] = {
            "gauge": {"kind": "gauge", "title": "市场情绪温度",
                      "data": {"value": ov["temperature"], "min": 0, "max": 100}},
            "dist": {"kind": "pie", "title": "情绪分布", "data": {"series": [
                {"name": "正面", "value": ov["pos"]},
                {"name": "负面", "value": ov["neg"]},
                {"name": "中性", "value": ov["neu"]},
            ]}},
            "curve": None,
            "hotword_bar": {"kind": "bar", "title": "热词 Top20", "data": {
                "x": [w["name"] for w in words[:20]],
                "series": [{"name": "提及", "data": [w["value"] for w in words[:20]]}],
            }},
            "wordcloud": {"kind": "wordcloud", "title": "舆情热词云", "data": {"words": words}},
            "industry": {"kind": "bar", "title": "行业情绪净值",
                         "data": industry_sentiment(news_rows, top_n=12)},
            "company_heat": {"kind": "bar", "title": "公司热度 Top（舆情提及）",
                             "data": company_heat(news_rows, top_n=15)},
            "sectors": {"kind": "bar", "title": "受益板块（事件聚合）",
                        "data": beneficiary_sectors(events, top_n=12)},
            "sunburst": {"kind": "sunburst", "title": "事件→受益股",
                         "data": event_sunburst(events)},
        }
        if len(curve) >= 2:
            charts["curve"] = {"kind": "line", "title": "情绪温度曲线", "data": {
                "x": [c.score_date for c in curve],
                "series": [{"name": "温度", "data": [round(c.temperature, 1) for c in curve]}],
            }}

        payload = {
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "overview": ov,
            "charts": charts,
            "feed": news_feed(news_rows, limit=feed_limit),
            "key_news": key_news(news_rows, limit=8),
            "events": events,
        }
    return payload
