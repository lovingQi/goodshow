"""个人助手仓储测试：自选 / 持仓 / 预警 / 任务历史（临时库）。"""
from __future__ import annotations

from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_user import (
    AlertEventRepository,
    AlertRuleRepository,
    TaskRunRepository,
    UserHoldingRepository,
    WatchlistRepository,
)


def test_watchlist_crud(temp_db):
    with session_scope() as sess:
        repo = WatchlistRepository(sess)
        repo.add("600519", name="贵州茅台", industry="白酒")
        repo.add("600519", note="补充备注")  # 重复 add → 更新
        assert len(repo.list()) == 1
        item = repo.get("600519")
        assert item.name == "贵州茅台" and item.note == "补充备注"
        repo.update("600519", note="新备注")
        assert repo.get("600519").note == "新备注"
        assert repo.remove("600519") is True
        assert repo.list() == []


def test_holding_upsert(temp_db):
    with session_scope() as sess:
        repo = UserHoldingRepository(sess)
        repo.upsert("600519", name="贵州茅台", cost_price=1600.0, shares=100.0)
        repo.upsert("600519", cost_price=1700.0)  # 更新成本
        items = repo.list()
        assert len(items) == 1 and items[0].cost_price == 1700.0
        assert repo.remove("600519") is True


def test_alert_rule_and_event_dedup(temp_db):
    with session_scope() as sess:
        rrepo = AlertRuleRepository(sess)
        rule = rrepo.create(name="r", rule_type="temp_jump", channel="log")
        assert len(rrepo.list(enabled_only=True)) == 1

        erepo = AlertEventRepository(sess)
        assert erepo.exists("k1") is False
        erepo.add(rule_id=rule.id, code="600519", title="t", dedup_key="k1", triggered_at="2026-06-02")
        assert erepo.exists("k1") is True
        assert erepo.unread_count() == 1
        ev = erepo.list()[0]
        assert erepo.mark_read(ev.id) is True
        assert erepo.unread_count() == 0


def test_task_run_lifecycle(temp_db):
    with session_scope() as sess:
        repo = TaskRunRepository(sess)
        rid = repo.start("daily_collect")
        repo.finish(rid, "done", stats='{"stored": 5}')
        latest = repo.latest("daily_collect")
        assert latest.status == "done" and "stored" in latest.stats
        assert len(repo.list()) == 1
