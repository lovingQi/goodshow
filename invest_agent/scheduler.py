"""定时调度：交易日定时采集全网舆情/事件并重算情绪温度分。

默认关闭（SCHEDULER_ENABLED=false）；显式开启后由 FastAPI lifespan 启动。
apscheduler 仅在启动调度时惰性导入——未安装/未启用都不影响主应用运行。
"""
from __future__ import annotations

import json
from typing import Callable

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

_scheduler = None  # type: ignore[var-annotated]


def _tracked(job_name: str, fn: Callable[[], dict | None]) -> dict | None:
    """记录任务执行历史（running→done/failed）；失败按配置发送通知。"""
    from invest_agent.storage.database import session_scope
    from invest_agent.storage.repositories_user import TaskRunRepository

    run_id = None
    try:
        with session_scope() as session:
            run_id = TaskRunRepository(session).start(job_name)
    except Exception as exc:  # noqa: BLE001  历史记录失败不应阻断任务本身
        logger.warning("任务历史 start 失败 %s：%s", job_name, exc)

    try:
        stats = fn() or {}
        if run_id is not None:
            with session_scope() as session:
                TaskRunRepository(session).finish(
                    run_id, "done", stats=json.dumps(stats, ensure_ascii=False)
                )
        return stats
    except Exception as exc:  # noqa: BLE001
        logger.exception("任务执行失败 %s：%s", job_name, exc)
        if run_id is not None:
            try:
                with session_scope() as session:
                    TaskRunRepository(session).finish(run_id, "failed", error=str(exc))
            except Exception:  # noqa: BLE001
                pass
        _notify_failure(job_name, str(exc))
        return None


def _notify_failure(job_name: str, error: str) -> None:
    try:
        from invest_agent.analytics.notify import notify

        settings = get_settings()
        channel = "webhook" if settings.alert_webhook_url else "log"
        notify(channel, {"job": job_name, "status": "failed", "error": error, "level": "warn"})
    except Exception as exc:  # noqa: BLE001
        logger.warning("失败通知发送异常：%s", exc)


def alert_eval_job() -> dict:
    """评估自选股预警规则。"""
    from invest_agent.analytics.alert_engine import evaluate_rules

    logger.info("调度任务开始：预警评估")
    return evaluate_rules()


def morning_brief_job() -> dict:
    """生成每日盘前速览（含 LLM 综述）。"""
    from invest_agent.analytics.morning_brief import generate_morning_brief

    logger.info("调度任务开始：盘前速览生成")
    payload = generate_morning_brief(with_llm=True)
    return {"report_id": payload.get("report_id"), "date": payload.get("date")}


def full_collect_job() -> dict:
    """全A结构化数据每日增量采集（基本面/技术/资金）。"""
    from invest_agent.collectors.batch.full_market import FullMarketCollector

    logger.info("调度任务开始：全A增量采集")
    return FullMarketCollector().run(refresh_universe=True)


def daily_collect_job() -> None:
    """交易日定时任务：采集全网舆情 → 重算温度分 → 提炼事件机会。

    各步骤独立兜底，单步失败不影响后续步骤。
    """
    from invest_agent.collectors.jianwei.event_collector import EventCollector
    from invest_agent.collectors.jianwei.sentiment_collector import SentimentCollector
    from invest_agent.faces.sentiment_score import SentimentScorer

    logger.info("调度任务开始：每日舆情/事件采集")
    sc = SentimentCollector()
    try:
        stats = sc.collect(market="A股")
        logger.info("舆情采集完成：fetched=%s stored=%s", stats.fetched, stats.stored)
    except Exception as exc:  # noqa: BLE001
        logger.exception("调度·舆情采集失败：%s", exc)
    finally:
        sc.close()

    try:
        score = SentimentScorer().compute_and_store()
        logger.info("温度分重算完成：%s", score)
    except Exception as exc:  # noqa: BLE001
        logger.exception("调度·温度分重算失败：%s", exc)

    try:
        ev = EventCollector().fetch()
        logger.info(
            "事件采集完成：pages=%s fetched=%s stored=%s", ev.pages, ev.fetched, ev.stored
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("调度·事件采集失败：%s", exc)

    logger.info("调度任务结束")


def radar_refresh_job() -> None:
    """市场雷达高频任务：轻量采集舆情 → 重算温度分 → 提炼事件机会。

    采集量受 RADAR_COLLECT_MAX_ITEMS 限制，缓解 5 分钟级高频对接口的压力。
    各步骤独立兜底。
    """
    from invest_agent.collectors.jianwei.event_collector import EventCollector
    from invest_agent.collectors.jianwei.sentiment_collector import SentimentCollector
    from invest_agent.faces.sentiment_score import SentimentScorer

    settings = get_settings()
    logger.info("调度任务开始：市场雷达高频刷新")
    sc = SentimentCollector()
    try:
        stats = sc.collect(market="A股", max_items=settings.radar_collect_max_items)
        logger.info("雷达·舆情采集完成：fetched=%s stored=%s", stats.fetched, stats.stored)
    except Exception as exc:  # noqa: BLE001
        logger.exception("雷达·舆情采集失败：%s", exc)
    finally:
        sc.close()

    try:
        SentimentScorer().compute_and_store()
    except Exception as exc:  # noqa: BLE001
        logger.exception("雷达·温度分重算失败：%s", exc)

    try:
        ev = EventCollector().fetch()
        logger.info("雷达·事件采集完成：fetched=%s stored=%s", ev.fetched, ev.stored)
    except Exception as exc:  # noqa: BLE001
        logger.exception("雷达·事件采集失败：%s", exc)


# ---- 调度入口（带任务历史记录的包装）----
def _run_daily() -> None:
    _tracked("daily_collect", daily_collect_job)


def _run_radar() -> None:
    _tracked("radar_refresh", radar_refresh_job)


def _run_alert() -> None:
    _tracked("alert_eval", alert_eval_job)


def _run_morning() -> None:
    _tracked("morning_brief", morning_brief_job)


def _run_full() -> None:
    _tracked("full_collect", full_collect_job)


def start_scheduler(settings: Settings | None = None):
    """按配置启动后台调度；未启用返回 None。"""
    global _scheduler
    settings = settings or get_settings()
    any_enabled = (
        settings.scheduler_enabled
        or settings.scheduler_radar_enabled
        or settings.scheduler_alert_enabled
        or settings.scheduler_morning_enabled
        or settings.scheduler_full_enabled
    )
    if not any_enabled:
        logger.info("调度未启用（相关 SCHEDULER_* 开关均为 false），跳过。")
        return None
    if _scheduler is not None:
        return _scheduler

    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
        from apscheduler.triggers.interval import IntervalTrigger
    except ImportError as exc:  # noqa: BLE001
        logger.warning("调度已启用但未安装 apscheduler，跳过：%s", exc)
        return None

    sched = BackgroundScheduler(timezone=settings.scheduler_timezone)
    if settings.scheduler_enabled:
        trigger = CronTrigger.from_crontab(
            settings.scheduler_daily_cron, timezone=settings.scheduler_timezone
        )
        sched.add_job(
            _run_daily, trigger, id="daily_collect",
            replace_existing=True, max_instances=1, coalesce=True,
        )
        logger.info("调度：daily_collect cron='%s'", settings.scheduler_daily_cron)
    if settings.scheduler_radar_enabled:
        sched.add_job(
            _run_radar,
            IntervalTrigger(minutes=settings.scheduler_radar_interval_minutes),
            id="radar_refresh", replace_existing=True, max_instances=1, coalesce=True,
        )
        logger.info("调度：radar_refresh interval=%s 分钟", settings.scheduler_radar_interval_minutes)
    if settings.scheduler_alert_enabled:
        sched.add_job(
            _run_alert,
            IntervalTrigger(minutes=settings.scheduler_alert_interval_minutes),
            id="alert_eval", replace_existing=True, max_instances=1, coalesce=True,
        )
        logger.info("调度：alert_eval interval=%s 分钟", settings.scheduler_alert_interval_minutes)
    if settings.scheduler_morning_enabled:
        sched.add_job(
            _run_morning,
            CronTrigger.from_crontab(settings.scheduler_morning_cron, timezone=settings.scheduler_timezone),
            id="morning_brief", replace_existing=True, max_instances=1, coalesce=True,
        )
        logger.info("调度：morning_brief cron='%s'", settings.scheduler_morning_cron)
    if settings.scheduler_full_enabled:
        sched.add_job(
            _run_full,
            CronTrigger.from_crontab(settings.scheduler_full_cron, timezone=settings.scheduler_timezone),
            id="full_collect", replace_existing=True, max_instances=1, coalesce=True,
        )
        logger.info("调度：full_collect cron='%s'", settings.scheduler_full_cron)
    sched.start()
    _scheduler = sched
    logger.info("调度已启动 tz=%s", settings.scheduler_timezone)
    return sched


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown(wait=False)
        finally:
            _scheduler = None
            logger.info("调度已停止")
