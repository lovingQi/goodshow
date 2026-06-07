"""每日盘前速览：聚合大盘情绪 + 自选股异动 + 命中事件 + 热词（只读），可选 LLM 综述并落库。"""
from __future__ import annotations

from datetime import datetime

from invest_agent.analytics.market_radar import hotwords
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories import ReportRepository
from invest_agent.storage.repositories_market import (
    CapitalFlowRepository,
    EventOpportunityRepository,
    SentimentNewsRepository,
    SentimentScoreRepository,
)
from invest_agent.storage.repositories_user import WatchlistRepository

logger = get_logger(__name__)


def build_morning_brief(settings: Settings | None = None) -> dict:
    """只读聚合盘前速览数据。"""
    settings = settings or get_settings()
    with session_scope() as session:
        macro = SentimentScoreRepository(session).latest("macro", "MACRO")
        news_rows = SentimentNewsRepository(session).query(limit=300)
        words = hotwords(news_rows, top_n=20)

        score_repo = SentimentScoreRepository(session)
        flow_repo = CapitalFlowRepository(session)
        event_repo = EventOpportunityRepository(session)

        watch_rows: list[dict] = []
        watch_events: list[dict] = []
        for w in WatchlistRepository(session).list():
            sc = score_repo.latest("company", w.code)
            flows = flow_repo.range(w.code, limit=1)
            last_flow = flows[-1] if flows else None
            watch_rows.append({
                "code": w.code, "name": w.name, "industry": w.industry,
                "temperature": round(sc.temperature, 1) if sc else None,
                "main_net_inflow": round(last_flow.main_net_inflow, 2) if last_flow else None,
            })
            ev = event_repo.query(code=w.code, limit=1)
            if ev:
                watch_events.append({
                    "code": w.code, "name": w.name,
                    "title": ev[0].title, "time": ev[0].latest_report_time,
                })

        payload = {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "macro": {
                "temperature": round(macro.temperature, 1) if macro else 50.0,
                "pos": macro.pos_count if macro else 0,
                "neg": macro.neg_count if macro else 0,
                "neu": macro.neu_count if macro else 0,
                "sample_size": macro.sample_size if macro else 0,
            },
            "hotwords": words,
            "watchlist": watch_rows,
            "watch_events": watch_events,
        }
    return payload


def _render_md(payload: dict, narrative: str = "") -> str:
    m = payload["macro"]
    lines = [f"# 盘前速览 · {payload['date']}", ""]
    lines.append(f"> 生成时间：{payload['generated_at']}")
    lines.append("")
    if narrative:
        lines.append(narrative.strip())
        lines.append("")
    lines.append("## 大盘情绪")
    lines.append(f"- 温度 {m['temperature']}（正 {m['pos']} / 负 {m['neg']} / 中 {m['neu']}，样本 {m['sample_size']}）")
    lines.append("")
    if payload["hotwords"]:
        top = "、".join(f"{w['name']}({w['value']})" for w in payload["hotwords"][:12])
        lines.append("## 舆情热词")
        lines.append(top)
        lines.append("")
    if payload["watch_events"]:
        lines.append("## 自选股命中事件")
        for e in payload["watch_events"]:
            lines.append(f"- {e['name'] or e['code']}：{e['title']}（{e['time']}）")
        lines.append("")
    if payload["watchlist"]:
        lines.append("## 自选股速览")
        for w in payload["watchlist"]:
            temp = w["temperature"] if w["temperature"] is not None else "—"
            flow = w["main_net_inflow"]
            flow_s = f"{flow / 1e8:.2f}亿" if isinstance(flow, (int, float)) else "—"
            lines.append(f"- {w['name'] or w['code']}（{w['industry'] or '—'}）：温度 {temp}，主力净流入 {flow_s}")
        lines.append("")
    lines.append("> 本速览由系统自动聚合，仅供盘前参考，不构成投资建议。")
    return "\n".join(lines)


def generate_morning_brief(settings: Settings | None = None, with_llm: bool = True) -> dict:
    """生成盘前速览（含可选 LLM 综述）并落库 Report(template_type='morning')。"""
    payload = build_morning_brief(settings)
    narrative = ""
    if with_llm:
        narrative = _llm_narrative(payload)
    md = _render_md(payload, narrative)

    with session_scope() as session:
        report = ReportRepository(session).create(
            template_type="morning", industry="", time_window=payload["date"],
            status="done", content=md,
        )
        report_id = report.id
    payload["report_id"] = report_id
    payload["content"] = md
    return payload


def _llm_narrative(payload: dict) -> str:
    try:
        from invest_agent.llm.router import LLMRouter

        m = payload["macro"]
        watch = "、".join(w["name"] or w["code"] for w in payload["watchlist"][:10]) or "（无自选股）"
        words = "、".join(w["name"] for w in payload["hotwords"][:12])
        user = (
            f"请用 3-5 句话写一段简体中文盘前综述。大盘情绪温度 {m['temperature']}"
            f"（正 {m['pos']}/负 {m['neg']}/中 {m['neu']}）。热词：{words}。"
            f"自选股：{watch}。命中事件 {len(payload['watch_events'])} 个。"
            "客观陈述当前舆情水位与关注点，不要给出确定性投资建议。"
        )
        return LLMRouter().chat(messages=[
            {"role": "system", "content": "你是 A 股投研助理，输出客观、精炼。"},
            {"role": "user", "content": user},
        ]).strip()
    except Exception as exc:  # noqa: BLE001  LLM 不可用时退化为无综述
        logger.warning("盘前综述 LLM 生成失败，退化为纯聚合：%s", exc)
        return ""
