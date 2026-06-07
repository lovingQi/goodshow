"""预警 / 任务失败通知发送：log / webhook / email（预留）。"""
from __future__ import annotations

from typing import Any

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)


def notify(channel: str, payload: dict[str, Any], settings: Settings | None = None) -> bool:
    """按渠道发送通知。返回是否成功送出（log 视为成功）。"""
    settings = settings or get_settings()
    channel = (channel or "log").lower()
    if channel in ("", "none"):
        return False
    if channel == "log":
        logger.info("[ALERT] %s", payload)
        return True
    if channel == "webhook":
        url = settings.alert_webhook_url
        if not url:
            logger.warning("webhook 未配置 ALERT_WEBHOOK_URL，降级日志：%s", payload)
            return False
        try:
            import httpx

            httpx.post(url, json=payload, timeout=10.0)
            return True
        except Exception as exc:  # noqa: BLE001  通知失败不阻断主流程
            logger.warning("webhook 通知发送失败：%s", exc)
            return False
    if channel == "email":
        logger.info("[ALERT-EMAIL 预留] %s", payload)
        return False
    logger.info("[ALERT:%s] %s", channel, payload)
    return True
