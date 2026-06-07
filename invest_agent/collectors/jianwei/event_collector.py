"""题材/事件面采集器：直连见微 RecommendPage 的事件机会接口。

数据源：`POST syq/v1/api/recommend/event`（见 docs/见微接口契约.md 2.4，已实测确认）。
按 event_id 游标翻页拉取「事件驱动机会」，解析关联标的（A 股优先）并入库为
EventOpportunity（题材面）。仅保留 market 含「A股」的事件，贴合偏 A 股定位。
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from invest_agent.collectors.jianwei.client import JianweiDataClient
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    EventOpportunityRepository,
    InstrumentRepository,
)

logger = get_logger(__name__)

_CODE_RE = re.compile(r"\((\d{6})\.([A-Z]{2})\)")
_SENTIMENT_MAP = {"正面": "positive", "负面": "negative", "中性": "neutral"}
_A_MARKETS = ("SH", "SZ", "BJ")


def event_row_from_api(
    ev: dict, industry_lookup: Callable[[str], str] | None = None
) -> dict | None:
    """见微 recommend/event 单条事件 → EventOpportunity 行（纯函数，便于单测）。

    过滤：非 A 股（market 不含「A股」）或无可解析 6 位代码者返回 None。
    """
    if "A股" not in (ev.get("market") or ""):
        return None
    event_id = ev.get("event_id")
    title = (ev.get("title") or "").strip()
    if event_id is None or not title:
        return None

    related: list[dict] = []
    chain: list[dict] = []
    chain_seen: set[str] = set()
    for c in ev.get("companies") or []:
        sc = c.get("stock_code") or ""
        matches = _CODE_RE.findall(sc)
        if not matches:
            continue
        pick = next((m for m in matches if m[1] in _A_MARKETS), matches[0])
        related.append({
            "name": c.get("name") or "",
            "code": pick[0],
            "market": pick[1],
            "stock_code": sc,
        })
        # 产业链/间接受益股：内部 shape 未知，对 JSON 串正则扫码，鲁棒抽取
        for rc in c.get("relation_and_related_companies") or []:
            text = json.dumps(rc, ensure_ascii=False) if not isinstance(rc, str) else rc
            for code, mkt in _CODE_RE.findall(text):
                if code in chain_seen:
                    continue
                chain_seen.add(code)
                chain.append({
                    "name": rc.get("name", "") if isinstance(rc, dict) else "",
                    "code": code,
                    "market": mkt,
                })
    if not related:
        return None

    industry = ""
    if industry_lookup:
        for r in related:
            ind = industry_lookup(r["code"])
            if ind:
                industry = ind
                break

    try:
        heat = float(ev.get("heat"))
    except (TypeError, ValueError):
        heat = 0.0
    try:
        report_count = int(ev.get("count") or 0)
    except (TypeError, ValueError):
        report_count = 0

    return {
        "external_id": f"jw-event-{event_id}",
        "title": title[:512],
        "summary": (ev.get("en_title") or "")[:1000],
        "market": "A",
        "industry": industry,
        "related_codes": json.dumps(related, ensure_ascii=False),
        "related_chain": json.dumps(chain, ensure_ascii=False),
        "heat": heat,
        "report_count": report_count,
        "first_report_time": ev.get("min_publish_date") or "",
        "latest_report_time": ev.get("max_publish_date") or "",
        "sentiment": _SENTIMENT_MAP.get((ev.get("sentiment") or "").strip(), "neutral"),
        "url": "",
    }


@dataclass
class EventFetchStats:
    pages: int = 0
    fetched: int = 0   # API 返回事件总数
    stored: int = 0    # upsert 行数
    skipped: int = 0   # 非 A 股 / 无代码 被过滤
    errors: list[str] = field(default_factory=list)


class EventCollector:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def fetch(
        self,
        max_pages: int | None = None,
        order: str | None = None,
        page_size: int | None = None,
    ) -> EventFetchStats:
        """按 event_id 游标翻页拉取事件机会并入库。"""
        max_pages = max_pages or self.settings.jianwei_event_max_pages
        order = order or self.settings.jianwei_event_order
        page_size = page_size or self.settings.jianwei_event_page_size
        stats = EventFetchStats()
        rows: list[dict] = []

        with session_scope() as session:
            inst_repo = InstrumentRepository(session)
            ind_cache: dict[str, str] = {}

            def industry_lookup(code: str) -> str:
                if code not in ind_cache:
                    inst = inst_repo.get(code)
                    ind_cache[code] = inst.industry if inst else ""
                return ind_cache[code]

            client = JianweiDataClient(self.settings)
            try:
                event_id = -1
                for _ in range(max_pages):
                    try:
                        items = client.get_recommend_events(
                            page_num=stats.pages + 1,
                            event_id=event_id,
                            order=order,
                            page_size=page_size,
                        )
                    except Exception as exc:  # noqa: BLE001
                        stats.errors.append(str(exc))
                        logger.warning("事件采集翻页失败：%s", exc)
                        break
                    if not items:
                        break
                    stats.pages += 1
                    stats.fetched += len(items)
                    for ev in items:
                        row = event_row_from_api(ev, industry_lookup)
                        if row:
                            rows.append(row)
                        else:
                            stats.skipped += 1
                    last_id = items[-1].get("event_id")
                    if last_id is None:
                        break
                    event_id = last_id
            finally:
                client.close()

            stats.stored = EventOpportunityRepository(session).upsert_many(rows)

        logger.info(
            "事件采集完成：翻页 %d 取 %d 条 → 入库 %d（跳过 %d）",
            stats.pages, stats.fetched, stats.stored, stats.skipped,
        )
        return stats
