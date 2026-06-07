"""题材面采集：event_row_from_api 纯函数映射/过滤/解析测试（无 DB / 无网络）。"""
from __future__ import annotations

import json

from invest_agent.collectors.jianwei.event_collector import event_row_from_api


def _ev(**kw):
    base = {
        "event_id": 1, "title": "新宙邦|与宁德时代签订电解液合作协议",
        "en_title": "EN title", "market": "A股, 债市", "heat": "100", "count": 5,
        "sentiment": "正面",
        "companies": [{"name": "深圳新宙邦科技股份有限公司", "stock_code": "新宙邦(300037.SZ)"}],
    }
    base.update(kw)
    return base


def test_basic_mapping():
    row = event_row_from_api(_ev())
    assert row["external_id"] == "jw-event-1"
    assert row["market"] == "A"
    assert isinstance(row["heat"], float) and row["heat"] == 100.0
    assert row["report_count"] == 5
    assert row["sentiment"] == "positive"
    assert row["summary"] == "EN title"
    rel = json.loads(row["related_codes"])
    assert rel[0]["code"] == "300037" and rel[0]["market"] == "SZ"


def test_sentiment_mapping():
    assert event_row_from_api(_ev(sentiment="负面"))["sentiment"] == "negative"
    assert event_row_from_api(_ev(sentiment="中性"))["sentiment"] == "neutral"
    assert event_row_from_api(_ev(sentiment="未知"))["sentiment"] == "neutral"


def test_non_a_market_skipped():
    assert event_row_from_api(_ev(market="港股")) is None
    assert event_row_from_api(_ev(market="美股")) is None


def test_no_parseable_code_skipped():
    ev = _ev(companies=[{"name": "广东清能新能源技术有限公司", "stock_code": "广东清能新能源技术有限公司"}])
    assert event_row_from_api(ev) is None


def test_multi_market_prefers_a_share():
    ev = _ev(companies=[{"name": "宁德时代", "stock_code": "宁德时代(300750.SZ)/宁德时代(03750.HK)"}])
    rel = json.loads(event_row_from_api(ev)["related_codes"])
    assert rel[0]["code"] == "300750" and rel[0]["market"] == "SZ"


def test_bad_heat_and_count():
    row = event_row_from_api(_ev(heat=None, count="x"))
    assert row["heat"] == 0.0 and row["report_count"] == 0


def test_industry_lookup_used():
    row = event_row_from_api(_ev(), industry_lookup=lambda c: "电池" if c == "300037" else "")
    assert row["industry"] == "电池"


def test_missing_id_or_title_skipped():
    assert event_row_from_api(_ev(event_id=None)) is None
    assert event_row_from_api(_ev(title="  ")) is None


def test_related_chain_extracted():
    ev = _ev(companies=[{
        "name": "深圳新宙邦科技股份有限公司",
        "stock_code": "新宙邦(300037.SZ)",
        "exist_related_company": True,
        "relation_and_related_companies": [
            {"name": "宁德时代", "stock_code": "宁德时代(300750.SZ)"},
            {"name": "比亚迪", "stock_code": "比亚迪(002594.SZ)"},
        ],
    }])
    chain = json.loads(event_row_from_api(ev)["related_chain"])
    codes = {c["code"] for c in chain}
    assert codes == {"300750", "002594"}
    assert any(c["name"] == "宁德时代" for c in chain)


def test_related_chain_empty_when_absent():
    assert json.loads(event_row_from_api(_ev())["related_chain"]) == []
