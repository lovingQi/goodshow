"""资金面采集器：eastmoney 主力净流入 + 龙虎榜 + 北向 → 落库。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from invest_agent.collectors.akshare.common import norm_date
from invest_agent.collectors.eastmoney.client import EastmoneyClient
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    CapitalFlowRepository,
    DragonTigerRepository,
    NorthCapitalRepository,
)

logger = get_logger(__name__)


@dataclass
class CapitalCollectStats:
    code: str = ""
    fund_flow_rows: int = 0
    dragon_tiger_rows: int = 0
    north_rows: int = 0
    errors: list[str] = field(default_factory=list)


def _f(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


class CapitalCollector:
    def __init__(
        self,
        settings: Settings | None = None,
        client: EastmoneyClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._owns = client is None

    def _get_client(self) -> EastmoneyClient:
        if self._client is None:
            self._client = EastmoneyClient(timeout=self.settings.akshare_timeout_seconds)
        return self._client

    def close(self) -> None:
        if self._owns and self._client is not None:
            self._client.close()

    def collect(self, code: str, include_north: bool = True) -> CapitalCollectStats:
        client = self._get_client()
        stats = CapitalCollectStats(code=code)

        # 1) 主力净流入
        try:
            stats.fund_flow_rows = self._collect_fund_flow(client, code)
        except Exception as exc:  # noqa: BLE001
            stats.errors.append(f"fund_flow:{exc}")
            logger.warning("主力净流入采集失败 %s：%s", code, exc)

        # 2) 龙虎榜（近 90 天）
        try:
            stats.dragon_tiger_rows = self._collect_dragon_tiger(client, code)
        except Exception as exc:  # noqa: BLE001
            stats.errors.append(f"dragon_tiger:{exc}")
            logger.warning("龙虎榜采集失败 %s：%s", code, exc)

        # 3) 北向（市场级）
        if include_north:
            try:
                stats.north_rows = self._collect_north(client)
            except Exception as exc:  # noqa: BLE001
                stats.errors.append(f"north:{exc}")
                logger.warning("北向采集失败：%s", exc)

        logger.info(
            "资金面采集完成：%s 主力%d 龙虎%d 北向%d",
            code, stats.fund_flow_rows, stats.dragon_tiger_rows, stats.north_rows,
        )
        return stats

    def collect_market_north(self) -> int:
        """仅采集市场级北向（批处理用：全程只采一次，避免逐只重复）。"""
        return self._collect_north(self._get_client())

    def _collect_fund_flow(self, client: EastmoneyClient, code: str) -> int:
        lines = client.fund_flow_daykline(code, lmt=0)
        rows = []
        for p in lines:
            if len(p) < 13:
                continue
            rows.append({
                "instrument_code": code,
                "trade_date": norm_date(p[0]),
                "main_net_inflow": _f(p[1]),
                "small_net": _f(p[2]),
                "medium_net": _f(p[3]),
                "large_net": _f(p[4]),
                "super_large_net": _f(p[5]),
                "main_net_ratio": _f(p[6]),
                "source": "eastmoney",
            })
        with session_scope() as session:
            return CapitalFlowRepository(session).upsert_many(rows)

    def _collect_dragon_tiger(self, client: EastmoneyClient, code: str) -> int:
        end = datetime.now()
        start = end - timedelta(days=90)
        data = client.dragon_tiger(code, start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"))
        rows = []
        for d in data:
            rows.append({
                "instrument_code": code,
                "trade_date": norm_date(d.get("TRADE_DATE")),
                "reason": str(d.get("EXPLANATION") or d.get("EXPLAIN") or "")[:256],
                "buy_amount": _f(d.get("BILLBOARD_BUY_AMT")),
                "sell_amount": _f(d.get("BILLBOARD_SELL_AMT")),
                "net_amount": _f(d.get("BILLBOARD_NET_AMT")),
                "change_pct": _f(d.get("CHANGE_RATE")),
                "source": "eastmoney",
            })
        with session_scope() as session:
            return DragonTigerRepository(session).upsert_many(rows)

    def _collect_north(self, client: EastmoneyClient) -> int:
        flows = client.north_flow(lmt=60)
        rows = [{
            "instrument_code": "MARKET",
            "trade_date": norm_date(d),
            "net_buy_amount": v,
            "source": "eastmoney",
        } for d, v in flows]
        with session_scope() as session:
            return NorthCapitalRepository(session).upsert_many(rows)
