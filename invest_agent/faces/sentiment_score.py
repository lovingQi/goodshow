"""情绪温度分：加权（维度权重，财务/资金更高）+ 时间衰减（越近越重）+ 分层（公司/行业/宏观）。

读取 SentimentNews 窗口数据，产出并落库 SentimentScore（温度 [0,100]，50 为中性）。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    SentimentNewsRepository,
    SentimentScoreRepository,
)

logger = get_logger(__name__)

_DAY_MS = 86_400_000

# 维度关键词 → 维度名（命中即归入；优先级 financial > capital > event > news）
_DIM_KEYWORDS = {
    "financial": ["财务", "业绩", "利润", "营收", "营业收入", "预警", "亏损", "商誉", "减值", "毛利", "净利", "现金流"],
    "capital": ["资金", "股价", "涨停", "跌停", "龙虎", "增持", "减持", "回购", "股东", "质押", "解禁", "北向"],
    "event": ["合作", "订单", "合同", "项目", "中标", "收购", "并购", "重组", "产品", "扩张", "投产", "签约"],
}

_LEVEL_MULT = {"高": 1.5, "中": 1.0, "低": 0.6, "": 1.0}


@dataclass
class _Contribution:
    score: float
    weight: float
    dimension: str


@dataclass
class TemperatureResult:
    scope_level: str
    scope_key: str
    temperature: float
    pos_count: int = 0
    neg_count: int = 0
    neu_count: int = 0
    sample_size: int = 0
    components: dict = field(default_factory=dict)

    def to_row(self, score_date: str) -> dict:
        return {
            "scope_level": self.scope_level,
            "scope_key": self.scope_key,
            "score_date": score_date,
            "temperature": round(self.temperature, 2),
            "pos_count": self.pos_count,
            "neg_count": self.neg_count,
            "neu_count": self.neu_count,
            "sample_size": self.sample_size,
            "components": json.dumps(self.components, ensure_ascii=False),
        }


class SentimentScorer:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    # ---- 维度权重 ----
    def _dimension(self, text: str) -> str:
        for dim, kws in _DIM_KEYWORDS.items():
            if any(k in text for k in kws):
                return dim
        return "news"

    def _dim_weight(self, dim: str) -> float:
        s = self.settings
        return {
            "financial": s.sentiment_weight_financial,
            "capital": s.sentiment_weight_capital,
            "event": s.sentiment_weight_event,
            "news": s.sentiment_weight_news,
        }.get(dim, s.sentiment_weight_news)

    def _decay(self, date_num: float | None, now_ms: float) -> float:
        if not date_num:
            return 0.5
        age_days = max(0.0, (now_ms - float(date_num)) / _DAY_MS)
        half = max(0.1, self.settings.sentiment_decay_half_life_days)
        return 0.5 ** (age_days / half)

    # ---- 单 scope 温度 ----
    def _aggregate(self, contribs: list[_Contribution]) -> tuple[float, int, int, int, dict]:
        if not contribs:
            return 50.0, 0, 0, 0, {}
        wsum = sum(c.weight for c in contribs)
        wscore = sum(c.weight * c.score for c in contribs)
        avg = (wscore / wsum) if wsum > 0 else 0.0
        temp = 50.0 + 50.0 * max(-1.0, min(1.0, avg))
        pos = sum(1 for c in contribs if c.score > 0.05)
        neg = sum(1 for c in contribs if c.score < -0.05)
        neu = len(contribs) - pos - neg
        dim_breakdown: dict[str, dict] = {}
        for c in contribs:
            d = dim_breakdown.setdefault(c.dimension, {"weight": 0.0, "wscore": 0.0, "n": 0})
            d["weight"] += c.weight
            d["wscore"] += c.weight * c.score
            d["n"] += 1
        for d in dim_breakdown.values():
            d["weight"] = round(d["weight"], 3)
            d["wscore"] = round(d["wscore"], 3)
        return temp, pos, neg, neu, dim_breakdown

    # ---- 单批舆情 → 三层贡献（纯逻辑，compute_and_store / backfill 共用）----
    def _score_news(
        self, news, now_ms: float
    ) -> tuple[list[_Contribution], dict[str, list[_Contribution]], dict[str, list[_Contribution]]]:
        macro: list[_Contribution] = []
        by_industry: dict[str, list[_Contribution]] = {}
        by_company: dict[str, list[_Contribution]] = {}

        for n in news:
            blob = self._blob(n)
            date_num = blob.get("dateNum")
            decay = self._decay(date_num, now_ms)
            imp_mult = _LEVEL_MULT.get(blob.get("importance_level", ""), 1.0)
            title = n.title or ""
            companies = blob.get("companies") or []
            industries = blob.get("industries") or ([n.industry] if n.industry else [])

            # 宏观：用整条新闻综合分
            dim = self._dimension(title + " ".join(t.get("tagName", "") for c in companies for t in c.get("tags", [])))
            base_w = self._dim_weight(dim) * imp_mult * decay
            macro.append(_Contribution(score=n.sentiment_value, weight=base_w, dimension=dim))

            for ind in industries:
                if ind:
                    by_industry.setdefault(ind, []).append(
                        _Contribution(score=n.sentiment_value, weight=base_w, dimension=dim)
                    )

            for c in companies:
                code = c.get("code")
                if not code:
                    continue
                cscore = c.get("score")
                if not isinstance(cscore, (int, float)):
                    cscore = n.sentiment_value
                ctags = " ".join(t.get("tagName", "") for t in c.get("tags", []))
                cdim = self._dimension(title + " " + ctags)
                c_important = any(t.get("important") for t in c.get("tags", []))
                cw = self._dim_weight(cdim) * imp_mult * decay * (1.3 if c_important else 1.0)
                by_company.setdefault(code, []).append(
                    _Contribution(score=float(cscore), weight=cw, dimension=cdim)
                )

        return macro, by_industry, by_company

    def _build_results(
        self,
        macro: list[_Contribution],
        by_industry: dict[str, list[_Contribution]],
        by_company: dict[str, list[_Contribution]],
    ) -> list[TemperatureResult]:
        results: list[TemperatureResult] = [self._make("macro", "MACRO", macro)]
        for ind, cs in by_industry.items():
            results.append(self._make("industry", ind, cs))
        for code, cs in by_company.items():
            results.append(self._make("company", code, cs))
        return results

    # ---- 计算并落库 ----
    def compute_and_store(self, window_days: int | None = None) -> dict[str, int]:
        window_days = window_days or self.settings.sentiment_window_days
        since = self._since(window_days)
        now_ms = time.time() * 1000

        with session_scope() as session:
            news = SentimentNewsRepository(session).query(since=since, limit=5000)

        macro, by_industry, by_company = self._score_news(news, now_ms)
        results = self._build_results(macro, by_industry, by_company)

        score_date = datetime.now().strftime("%Y%m%d")
        rows = [r.to_row(score_date) for r in results]
        with session_scope() as session:
            n_written = SentimentScoreRepository(session).upsert_many(rows)

        summary = {
            "news": len(news),
            "macro": 1,
            "industries": len(by_industry),
            "companies": len(by_company),
            "written": n_written,
        }
        logger.info("情绪温度分计算完成：%s", summary)
        return summary

    # ---- 历史回填：逐日重建温度曲线 ----
    def backfill(self, days: int = 30, window_days: int | None = None) -> dict[str, int]:
        """对过去 days 天逐日重算温度并落库（score_date=当日）。

        以"当日 23:59"为衰减基准，仅纳入 dateNum 落在 [当日-窗口, 当日末] 的舆情，
        从而让 macro/industry/company 三层温度曲线立即拥有历史序列。
        """
        window_days = window_days or self.settings.sentiment_window_days
        load_since = (datetime.now() - timedelta(days=days + window_days + 1)).strftime("%Y-%m-%d 00:00")
        with session_scope() as session:
            news = SentimentNewsRepository(session).query(since=load_since, limit=20000)

        # 预解析每条舆情的时间戳（ms），无法定位时间的条目跳过
        dated: list[tuple[float, object]] = []
        for n in news:
            ms = self._news_ms(self._blob(n), n)
            if ms is not None:
                dated.append((ms, n))

        today = datetime.now().date()
        all_rows: list[dict] = []
        days_with_data = 0
        for back in range(days):
            day = today - timedelta(days=back)
            score_date = day.strftime("%Y%m%d")
            end_ms = datetime(day.year, day.month, day.day, 23, 59, 59).timestamp() * 1000
            start_ms = end_ms - window_days * _DAY_MS
            window_news = [n for ms, n in dated if start_ms <= ms <= end_ms]
            if not window_news:
                continue
            macro, by_industry, by_company = self._score_news(window_news, end_ms)
            all_rows.extend(r.to_row(score_date) for r in self._build_results(macro, by_industry, by_company))
            days_with_data += 1

        with session_scope() as session:
            written = SentimentScoreRepository(session).upsert_many(all_rows)

        summary = {
            "days": days,
            "days_with_data": days_with_data,
            "news_loaded": len(dated),
            "written": written,
        }
        logger.info("情绪温度分历史回填完成：%s", summary)
        return summary

    def _make(self, level: str, key: str, contribs: list[_Contribution]) -> TemperatureResult:
        temp, pos, neg, neu, breakdown = self._aggregate(contribs)
        return TemperatureResult(
            scope_level=level, scope_key=key, temperature=temp,
            pos_count=pos, neg_count=neg, neu_count=neu,
            sample_size=len(contribs), components=breakdown,
        )

    @staticmethod
    def _blob(news_row) -> dict:
        try:
            return json.loads(news_row.tags) if news_row.tags else {}
        except (ValueError, TypeError):
            return {}

    @staticmethod
    def _news_ms(blob: dict, news_row) -> float | None:
        """舆情时间戳（ms）：优先 blob.dateNum，回退解析 publish_time。"""
        dn = blob.get("dateNum")
        if isinstance(dn, (int, float)) and dn > 0:
            return float(dn)
        pt = (getattr(news_row, "publish_time", "") or "").strip()
        if pt:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    return datetime.strptime(pt, fmt).timestamp() * 1000
                except ValueError:
                    continue
        return None

    @staticmethod
    def _since(window_days: int) -> str:
        return (datetime.now() - timedelta(days=window_days)).strftime("%Y-%m-%d 00:00")
