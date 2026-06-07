"""情绪面采集器：见微全网舆情 news-list → 解密公司 → 落库 SentimentNews。

一条 SentimentNews = 一条舆情；关联公司（含见微情绪分 score）存入 tags(JSON)，
供温度分按公司/行业/宏观分层聚合。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from invest_agent.collectors.jianwei.client import JianweiDataClient
from invest_agent.collectors.jianwei.crypto import decrypt_companies, parse_stock_code
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import SentimentNewsRepository

logger = get_logger(__name__)


@dataclass
class SentimentCollectStats:
    market: str = "A股"
    fetched: int = 0
    stored: int = 0
    with_company: int = 0
    errors: list[str] = field(default_factory=list)


class SentimentCollector:
    def __init__(
        self,
        settings: Settings | None = None,
        client: JianweiDataClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._owns_client = client is None

    def _get_client(self) -> JianweiDataClient:
        if self._client is None:
            self._client = JianweiDataClient(self.settings)
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()

    def collect(
        self,
        market: str = "A股",
        max_items: int | None = None,
        page_size: int = 40,
    ) -> SentimentCollectStats:
        client = self._get_client()
        stats = SentimentCollectStats(market=market)
        target = max_items or max(self.settings.face_news_top_k, 100)

        rows: list[dict] = []
        earliest_news_id = -1
        earliest_date_num = -1
        guard = 0
        while stats.fetched < target and guard < 50:
            guard += 1
            data = client.get_news_list(
                market=market,
                page_size=page_size,
                earliest_news_id=earliest_news_id,
                earliest_date_num=earliest_date_num,
            )
            items = data.get("result") or []
            if not items:
                break
            for it in items:
                stats.fetched += 1
                row = self._build_row(it, market)
                if row["instrument_code"]:
                    stats.with_company += 1
                rows.append(row)
            last = items[-1]
            earliest_news_id = last.get("newsId", -1)
            earliest_date_num = last.get("dateNum", -1)
            if stats.fetched >= target:
                break

        with session_scope() as session:
            stats.stored = SentimentNewsRepository(session).upsert_many(rows)

        logger.info(
            "情绪采集完成：market=%s fetched=%d stored=%d 含公司=%d",
            market, stats.fetched, stats.stored, stats.with_company,
        )
        return stats

    def _build_row(self, it: dict, market: str) -> dict:
        companies = self._extract_companies(it)
        industries = it.get("industries") or []
        industry = industries[0] if industries else ""
        primary_code = companies[0]["code"] if companies else ""

        # 综合情绪分：优先公司 score 均值，其次 titleTags 极性
        scores = [c["score"] for c in companies if isinstance(c.get("score"), (int, float))]
        if scores:
            sval = sum(scores) / len(scores)
        else:
            sval = self._tag_polarity(it.get("titleTags") or [])
        label = "pos" if sval > 0.05 else ("neg" if sval < -0.05 else "neu")

        level = "company" if primary_code else ("industry" if industry else "macro")
        tags_blob = {
            "titleTags": it.get("titleTags") or [],
            "importance_level": it.get("importance_level") or "",
            "industries": industries,
            "companies": companies,
            "dateNum": it.get("dateNum"),
            "market": market,
        }
        return {
            "external_id": str(it.get("newsId") or ""),
            "instrument_code": primary_code,
            "industry": industry,
            "level": level,
            "title": str(it.get("title") or "")[:512],
            "summary": self._first_thread(companies) or str(it.get("enTitle") or "")[:1000],
            "source": str(it.get("urlSource") or it.get("source") or "")[:64],
            "url": str(it.get("url") or "")[:1024],
            "publish_time": str(it.get("date") or ""),
            "tags": json.dumps(tags_blob, ensure_ascii=False),
            "sentiment_label": label,
            "sentiment_value": round(float(sval), 4),
        }

    @staticmethod
    def _extract_companies(it: dict) -> list[dict]:
        raw = decrypt_companies(
            it.get("majorCompaniesEncrypt") or "", it.get("key") or "", it.get("iv") or ""
        )
        out: list[dict] = []
        for c in raw:
            code = parse_stock_code(str(c.get("stockCode") or ""))
            out.append({
                "code": code,
                "name": c.get("companyName") or "",
                "score": c.get("score"),
                "thread": str(c.get("thread") or "")[:600],
                "tags": [
                    {
                        "tagName": t.get("tagName"),
                        "tagType": t.get("tagType"),
                        "important": bool(t.get("important")),
                    }
                    for t in (c.get("tags") or [])
                ],
            })
        return out

    @staticmethod
    def _first_thread(companies: list[dict]) -> str:
        """取首条非空详文（thread）作为摘要补充。"""
        for c in companies:
            thread = (c.get("thread") or "").strip()
            if thread:
                return thread[:500]
        return ""

    @staticmethod
    def _tag_polarity(title_tags: list[dict]) -> float:
        pos = sum(1 for t in title_tags if t.get("tagType") == "positive")
        neg = sum(1 for t in title_tags if t.get("tagType") == "negative")
        total = pos + neg
        if total == 0:
            return 0.0
        return (pos - neg) / total
