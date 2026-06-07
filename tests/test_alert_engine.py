"""预警引擎测试：temp_jump 触发 / 去重 / 作用域解析（临时库）。"""
from __future__ import annotations

from invest_agent.analytics.alert_engine import evaluate_rules
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import SentimentScoreRepository
from invest_agent.storage.repositories_user import (
    AlertEventRepository,
    AlertRuleRepository,
    WatchlistRepository,
)


def _seed_temp_curve(code: str, t0: float, t1: float) -> None:
    """为某公司写两日温度（用于 temp_jump 检测）。"""
    with session_scope() as sess:
        repo = SentimentScoreRepository(sess)
        repo.upsert_many([
            {"scope_level": "company", "scope_key": code, "score_date": "20260601",
             "temperature": t0, "sample_size": 5},
            {"scope_level": "company", "scope_key": code, "score_date": "20260602",
             "temperature": t1, "sample_size": 5},
        ])


def test_temp_jump_triggers_and_dedup(temp_db):
    _seed_temp_curve("600519", 40.0, 70.0)  # 突变 +30 ≥ 阈值 15
    with session_scope() as sess:
        WatchlistRepository(sess).add("600519", name="贵州茅台")
        AlertRuleRepository(sess).create(
            name="温度突变", scope_type="watchlist", rule_type="temp_jump", channel="log",
        )

    r1 = evaluate_rules()
    assert r1["rules"] == 1 and r1["triggered"] == 1

    # 再次评估：同一特征键已存在 → 不重复
    r2 = evaluate_rules()
    assert r2["triggered"] == 0

    with session_scope() as sess:
        events = AlertEventRepository(sess).list()
        assert len(events) == 1
        assert "600519" == events[0].code


def test_temp_jump_below_threshold_no_trigger(temp_db):
    _seed_temp_curve("000001", 50.0, 55.0)  # +5 < 阈值 15
    with session_scope() as sess:
        WatchlistRepository(sess).add("000001")
        AlertRuleRepository(sess).create(
            name="温度突变", scope_type="watchlist", rule_type="temp_jump", channel="log",
        )
    assert evaluate_rules()["triggered"] == 0


def test_scope_code_targets_single(temp_db):
    _seed_temp_curve("300750", 30.0, 80.0)
    with session_scope() as sess:
        AlertRuleRepository(sess).create(
            name="指定代码", scope_type="code", scope_key="300750",
            rule_type="temp_jump", channel="none",
        )
    assert evaluate_rules()["triggered"] == 1
