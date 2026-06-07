"""情绪温度分：加权 / 时间衰减 / 聚合（纯方法）+ 分层落库（临时库）测试。"""
from __future__ import annotations

import json
from datetime import datetime

from invest_agent.faces.sentiment_score import SentimentScorer, _Contribution

_DAY_MS = 86_400_000


def test_decay_monotonic_and_halflife():
    s = SentimentScorer()
    now = 1_700_000_000_000.0
    half = s.settings.sentiment_decay_half_life_days
    assert abs(s._decay(now, now) - 1.0) < 1e-6           # 当下不衰减
    assert abs(s._decay(now - half * _DAY_MS, now) - 0.5) < 1e-3  # 半衰期 → 0.5
    assert s._decay(now - 10 * _DAY_MS, now) < s._decay(now - 1 * _DAY_MS, now)  # 越久越小
    assert s._decay(None, now) == 0.5                      # 无日期 → 中性默认


def test_dimension_priority():
    s = SentimentScorer()
    assert s._dimension("净利润大增") == "financial"
    assert s._dimension("股东增持龙虎榜") == "capital"
    assert s._dimension("签署战略合作协议") == "event"
    assert s._dimension("一段无关键词文本") == "news"
    assert s._dimension("利润 增持") == "financial"  # financial 优先于 capital


def test_dim_weight_ordering():
    s = SentimentScorer()
    assert (
        s._dim_weight("financial") > s._dim_weight("capital")
        > s._dim_weight("event") > s._dim_weight("news")
    )


def test_aggregate_temperature_and_counts():
    s = SentimentScorer()
    temp, *_ = s._aggregate([])
    assert temp == 50.0  # 空 → 中性 50
    assert s._aggregate([_Contribution(0.8, 1.0, "event")])[0] > 50
    assert s._aggregate([_Contribution(-0.8, 1.0, "event")])[0] < 50
    temp, pos, neg, neu, _ = s._aggregate(
        [_Contribution(0.5, 2.0, "financial"), _Contribution(-0.5, 1.0, "news")]
    )
    assert temp > 50 and pos == 1 and neg == 1 and neu == 0  # 财务权重更高 → 偏正


def test_compute_and_store_layers(temp_db):
    """构造舆情入临时库，验证 macro/industry/company 三层均产出温度。"""
    import time

    from invest_agent.storage.database import session_scope
    from invest_agent.storage.repositories_market import (
        SentimentNewsRepository,
        SentimentScoreRepository,
    )

    now_ms = time.time() * 1000
    pub = datetime.now().strftime("%Y-%m-%d 12:00")
    with session_scope() as sess:
        SentimentNewsRepository(sess).upsert_many([
            {
                "external_id": "n1", "title": "重大合同利好", "industry": "食品饮料",
                "sentiment_value": 0.8, "publish_time": pub,
                "tags": json.dumps({
                    "dateNum": now_ms, "importance_level": "高",
                    "companies": [{"code": "600519", "score": 0.8,
                                   "tags": [{"tagName": "重大合同", "important": True}]}],
                    "industries": ["食品饮料"],
                }),
            },
            {
                "external_id": "n2", "title": "行业政策面向好", "industry": "银行",
                "sentiment_value": 0.3, "publish_time": pub,
                "tags": json.dumps({"dateNum": now_ms, "industries": ["银行"], "companies": []}),
            },
        ])

    summary = SentimentScorer().compute_and_store()
    assert summary["companies"] >= 1 and summary["industries"] >= 2

    with session_scope() as sess:
        repo = SentimentScoreRepository(sess)
        assert repo.latest("macro", "MACRO") is not None
        assert repo.latest("company", "600519") is not None
        assert repo.latest("industry", "食品饮料") is not None
        assert repo.latest("industry", "银行") is not None


def test_backfill_builds_multi_day_curve(temp_db):
    """跨 3 天的舆情 → backfill 逐日重建 macro 温度曲线（≥2 个点）。"""
    from datetime import timedelta

    from invest_agent.storage.database import session_scope
    from invest_agent.storage.repositories_market import (
        SentimentNewsRepository,
        SentimentScoreRepository,
    )

    today = datetime.now()
    rows = []
    for d in range(3):  # 今天 / 昨天 / 前天
        day = today - timedelta(days=d)
        day_ms = day.timestamp() * 1000
        rows.append({
            "external_id": f"d{d}", "title": "重大合同利好", "industry": "食品饮料",
            "sentiment_value": 0.6, "publish_time": day.strftime("%Y-%m-%d 12:00"),
            "tags": json.dumps({
                "dateNum": day_ms, "industries": ["食品饮料"],
                "companies": [{"code": "600519", "score": 0.6, "tags": []}],
            }),
        })
    with session_scope() as sess:
        SentimentNewsRepository(sess).upsert_many(rows)

    summary = SentimentScorer().backfill(days=3)
    assert summary["days_with_data"] == 3
    assert summary["news_loaded"] == 3

    with session_scope() as sess:
        curve = SentimentScoreRepository(sess).curve("macro", "MACRO", limit=10)
        assert len(curve) >= 2
        assert len({c.score_date for c in curve}) >= 2
