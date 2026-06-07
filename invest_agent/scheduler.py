"""定时调度：交易日定时采集全网舆情/事件并重算情绪温度分。

默认关闭（SCHEDULER_ENABLED=false）；显式开启后由 FastAPI lifespan 启动。
apscheduler 仅在启动调度时惰性导入——未安装/未启用都不影响主应用运行。
"""
from __future__ import annotations

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

_scheduler = None  # type: ignore[var-annotated]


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


def start_scheduler(settings: Settings | None = None):
    """按配置启动后台调度；未启用返回 None。"""
    global _scheduler
    settings = settings or get_settings()
    if not (settings.scheduler_enabled or settings.scheduler_radar_enabled):
        logger.info("调度未启用（SCHEDULER_ENABLED / SCHEDULER_RADAR_ENABLED 均为 false），跳过。")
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
            daily_collect_job, trigger, id="daily_collect",
            replace_existing=True, max_instances=1, coalesce=True,
        )
        logger.info("调度：daily_collect cron='%s'", settings.scheduler_daily_cron)
    if settings.scheduler_radar_enabled:
        sched.add_job(
            radar_refresh_job,
            IntervalTrigger(minutes=settings.scheduler_radar_interval_minutes),
            id="radar_refresh", replace_existing=True, max_instances=1, coalesce=True,
        )
        logger.info("调度：radar_refresh interval=%s 分钟", settings.scheduler_radar_interval_minutes)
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
