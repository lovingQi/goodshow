"""Kimi 月度调用额度守护（本地计数器）。

会员额度池是所有功能共享的，datasource 每次调用按次消耗。此守护在本地
记录「当月已调用次数」，超过配置上限即拒绝，避免脚本失控烧穿额度。

注意：这是本地保守估计，非服务端真实余额；仅作为防护栏。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from invest_agent.logging_config import get_logger

logger = get_logger(__name__)


class KimiQuotaExceeded(RuntimeError):
    """本月本地计数已达上限。"""


class KimiQuotaGuard:
    def __init__(self, path: str, monthly_limit: int, *, enabled: bool = True) -> None:
        self.path = Path(path)
        self.monthly_limit = monthly_limit
        self.enabled = enabled

    @staticmethod
    def _current_month() -> str:
        return datetime.now().strftime("%Y%m")

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, month: str, count: int) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"month": month, "count": count}, ensure_ascii=False),
            encoding="utf-8",
        )

    def snapshot(self) -> dict:
        month = self._current_month()
        data = self._read()
        count = int(data.get("count", 0)) if data.get("month") == month else 0
        return {
            "month": month,
            "count": count,
            "limit": self.monthly_limit,
            "remaining": max(0, self.monthly_limit - count),
        }

    def check_and_incr(self, n: int = 1) -> int:
        """预扣 n 次额度；超限抛 KimiQuotaExceeded。返回扣后计数。"""
        if not self.enabled:
            return 0
        month = self._current_month()
        data = self._read()
        count = int(data.get("count", 0)) if data.get("month") == month else 0
        if count + n > self.monthly_limit:
            raise KimiQuotaExceeded(
                f"本月 Kimi 调用已达上限（{count}/{self.monthly_limit}），拒绝调用"
            )
        count += n
        self._write(month, count)
        return count
