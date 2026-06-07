"""预警规则引擎：对自选股/指定标的评估四类规则并落库命中事件。

规则类型：
- temp_jump    情绪温度突变（最近两日温差 ≥ 阈值）
- event_hit    最近事件机会命中标的
- dragon_tiger 当日登上龙虎榜
- main_inflow  当日主力净流入 ≥ 阈值

去重：同 rule+code+特征键 已存在则跳过。命中按规则 channel 发送通知。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from invest_agent.analytics.notify import notify
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    CapitalFlowRepository,
    DragonTigerRepository,
    EventOpportunityRepository,
    SentimentScoreRepository,
)
from invest_agent.storage.repositories_user import (
    AlertEventRepository,
    AlertRuleRepository,
    WatchlistRepository,
)

logger = get_logger(__name__)


def _params(rule) -> dict:
    try:
        return json.loads(rule.params or "{}") or {}
    except (ValueError, TypeError):
        return {}


def _resolve_targets(rule, watch: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """规则作用域 → [(code, name)]。industry/macro 用 scope_key 作为伪 code。"""
    st = rule.scope_type
    if st == "watchlist":
        return watch
    if st == "code":
        return [(rule.scope_key, "")]
    if st in ("industry", "macro"):
        return [(rule.scope_key or "MACRO", "")]
    return []


def _check(rule, code: str, name: str, session, settings: Settings) -> dict[str, Any] | None:
    p = _params(rule)
    rt = rule.rule_type

    if rt == "temp_jump":
        if rule.scope_type == "macro":
            level, key = "macro", "MACRO"
        elif rule.scope_type == "industry":
            level, key = "industry", code
        else:
            level, key = "company", code
        curve = SentimentScoreRepository(session).curve(level, key, limit=2)
        if len(curve) < 2:
            return None
        prev, latest = curve[-2], curve[-1]
        delta = latest.temperature - prev.temperature
        threshold = float(p.get("delta", settings.alert_temp_jump_threshold))
        if abs(delta) < threshold:
            return None
        arrow = "↑" if delta > 0 else "↓"
        return {
            "key": f"temp:{latest.score_date}",
            "title": f"{name or key} 情绪温度{arrow}{abs(delta):.1f}（{prev.temperature:.0f}→{latest.temperature:.0f}）",
            "detail": f"日期 {latest.score_date}，样本 {latest.sample_size}",
            "level": "warn" if abs(delta) >= threshold * 1.5 else "info",
        }

    if rt == "event_hit":
        events = EventOpportunityRepository(session).query(code=code, limit=1)
        if not events:
            return None
        ev = events[0]
        return {
            "key": f"event:{ev.external_id or ev.title[:24]}:{ev.latest_report_time}",
            "title": f"{name or code} 命中事件：{ev.title[:40]}",
            "detail": f"行业 {ev.industry}，热度 {ev.heat}，时间 {ev.latest_report_time}",
            "level": "info",
        }

    if rt == "dragon_tiger":
        rows = DragonTigerRepository(session).recent(code, limit=1)
        if not rows:
            return None
        dt = rows[0]
        today = datetime.now().strftime("%Y%m%d")
        max_age_days = int(p.get("max_age_days", 1))
        if not _within_days(dt.trade_date, today, max_age_days):
            return None
        return {
            "key": f"lhb:{dt.trade_date}",
            "title": f"{name or code} 登上龙虎榜（{dt.trade_date}）",
            "detail": f"原因 {dt.reason}，净额 {dt.net_amount:.0f}",
            "level": "warn",
        }

    if rt == "main_inflow":
        rows = CapitalFlowRepository(session).range(code, limit=1)
        if not rows:
            return None
        cf = rows[-1]
        threshold = float(p.get("amount", settings.alert_main_inflow_threshold))
        if abs(cf.main_net_inflow) < threshold:
            return None
        sign = "净流入" if cf.main_net_inflow > 0 else "净流出"
        return {
            "key": f"inflow:{cf.trade_date}",
            "title": f"{name or code} 主力{sign} {abs(cf.main_net_inflow) / 1e8:.2f}亿（{cf.trade_date}）",
            "detail": f"占比 {cf.main_net_ratio:.2f}%",
            "level": "warn" if cf.main_net_inflow > 0 else "info",
        }

    return None


def _within_days(date_a: str, date_b: str, days: int) -> bool:
    try:
        da = datetime.strptime(date_a[:8], "%Y%m%d")
        db = datetime.strptime(date_b[:8], "%Y%m%d")
        return abs((db - da).days) <= days
    except ValueError:
        return False


def evaluate_rules(settings: Settings | None = None) -> dict[str, int]:
    """评估所有启用规则，落库新命中并发送通知。返回统计。"""
    settings = settings or get_settings()
    triggered = 0
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with session_scope() as session:
        rules = AlertRuleRepository(session).list(enabled_only=True)
        watch = [(w.code, w.name) for w in WatchlistRepository(session).list()]
        ev_repo = AlertEventRepository(session)
        for rule in rules:
            for code, name in _resolve_targets(rule, watch):
                if not code:
                    continue
                try:
                    hit = _check(rule, code, name, session, settings)
                except Exception as exc:  # noqa: BLE001  单条规则失败不影响其余
                    logger.warning("规则评估失败 rule=%s code=%s：%s", rule.id, code, exc)
                    continue
                if hit is None:
                    continue
                dedup = f"{rule.id}:{code}:{hit['key']}"
                if ev_repo.exists(dedup):
                    continue
                ev_repo.add(
                    rule_id=rule.id, rule_type=rule.rule_type, code=code, name=name,
                    title=hit["title"], detail=hit["detail"], level=hit["level"],
                    dedup_key=dedup, triggered_at=now_str,
                )
                triggered += 1
                notify(rule.channel, {
                    "rule": rule.name or rule.rule_type,
                    "code": code, "name": name,
                    "title": hit["title"], "detail": hit["detail"], "level": hit["level"],
                })
    result = {"rules": len(rules), "triggered": triggered}
    logger.info("预警评估完成：%s", result)
    return result
