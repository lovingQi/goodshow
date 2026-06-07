"""市场雷达聚合纯函数测试（无 DB / 无网络）。"""
from __future__ import annotations

import json

from invest_agent.analytics.market_radar import (
    beneficiary_sectors,
    company_heat,
    event_sunburst,
    hotwords,
    industry_sentiment,
    key_news,
    news_feed,
)
from invest_agent.storage.models_market import SentimentNews


def _news(title="t", label="neu", value=0.0, industry="", source="src", time="2026-06-07 10:00",
          url="", title_tags=None, companies=None, importance=""):
    tags = {
        "titleTags": title_tags or [],
        "companies": companies or [],
        "importance_level": importance,
    }
    return SentimentNews(
        title=title, sentiment_label=label, sentiment_value=value, industry=industry,
        source=source, publish_time=time, url=url, tags=json.dumps(tags, ensure_ascii=False),
    )


def test_hotwords_counts_tags_and_companies():
    rows = [
        _news(title_tags=[{"tagName": "并购", "tagType": "positive"}],
              companies=[{"name": "贵州茅台", "tags": [{"tagName": "提价"}]}]),
        _news(title_tags=[{"tagName": "并购"}],
              companies=[{"name": "贵州茅台", "tags": [{"tagName": "回购"}]}]),
    ]
    words = {w["name"]: w["value"] for w in hotwords(rows)}
    assert words["并购"] == 2
    assert words["贵州茅台"] == 2
    assert words["提价"] == 1 and words["回购"] == 1


def test_hotwords_filters_stopwords():
    rows = [_news(title_tags=[{"tagName": "公司"}, {"tagName": "利好"}, {"tagName": "电解液"}])]
    names = {w["name"] for w in hotwords(rows)}
    assert "电解液" in names
    assert "公司" not in names and "利好" not in names


def test_industry_sentiment_net():
    rows = [
        _news(industry="电池", label="pos"),
        _news(industry="电池", label="pos"),
        _news(industry="电池", label="neg"),
        _news(industry="白酒", label="neg"),
        _news(industry="", label="pos"),  # 无行业跳过
    ]
    res = industry_sentiment(rows)
    data = dict(zip(res["x"], res["series"][0]["data"]))
    assert data["电池"] == 1   # 2 正 - 1 负
    assert data["白酒"] == -1
    assert "" not in data


def test_news_feed_limit_and_shape():
    rows = [_news(title=f"n{i}", label="pos", source="s", time="t") for i in range(50)]
    feed = news_feed(rows, limit=10)
    assert len(feed) == 10
    assert set(feed[0]) == {"title", "detail", "label", "value", "source", "time", "url", "industry"}


def test_key_news_importance_priority():
    rows = [
        _news(title="高1", value=0.1, importance="高"),
        _news(title="高2", value=0.0, importance="高"),
        _news(title="普通强", value=0.9),
        _news(title="普通弱", value=0.1),
    ]
    res = key_news(rows, limit=3)
    titles = [n["title"] for n in res]
    assert titles[0] in ("高1", "高2") and titles[1] in ("高1", "高2")
    assert titles[2] == "普通强"  # 兜底按 |value| 取强者


def test_beneficiary_sectors_aggregates():
    events = [
        {"industry": "电池"}, {"industry": "电池"}, {"industry": "白酒"}, {"industry": ""},
    ]
    res = beneficiary_sectors(events)
    data = dict(zip(res["x"], res["series"][0]["data"]))
    assert data["电池"] == 2 and data["白酒"] == 1
    assert "" not in data


def test_event_sunburst_structure_and_dedup():
    events = [{
        "title": "新宙邦合作协议事件标题很长需要截断处理",
        "related": [{"name": "新宙邦", "code": "300037"}, {"name": "新宙邦", "code": "300037"}],
        "chain": [{"name": "宁德时代", "code": "300750"}],
    }]
    res = event_sunburst(events)
    node = res["nodes"][0]
    assert len(node["name"]) <= 14
    codes_names = {c["name"] for c in node["children"]}
    assert codes_names == {"新宙邦", "宁德时代"}  # 去重后 2 个


def test_event_sunburst_skips_empty():
    events = [{"title": "无受益股事件", "related": [], "chain": []}]
    assert event_sunburst(events)["nodes"] == []


def test_company_heat_counts_mentions():
    rows = [
        _news(companies=[{"code": "600519", "name": "贵州茅台"}, {"code": "300750", "name": "宁德时代"}]),
        _news(companies=[{"code": "600519", "name": "贵州茅台"}]),
        _news(companies=[{"code": "", "name": ""}]),  # 无主键跳过
    ]
    res = company_heat(rows, top_n=10)
    data = dict(zip(res["x"], res["series"][0]["data"]))
    assert data["贵州茅台"] == 2
    assert data["宁德时代"] == 1
    assert "" not in data
