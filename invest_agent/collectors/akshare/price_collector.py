"""技术面价格采集器：akshare 新浪日线 → 落库 DailyPrice。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from invest_agent.collectors.akshare.common import norm_date, to_sina_symbol
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import DailyPriceRepository

logger = get_logger(__name__)


@dataclass
class PriceCollectStats:
    code: str = ""
    rows: int = 0


class PriceCollector:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def collect(self, code: str, days: int | None = None) -> PriceCollectStats:
        import akshare as ak

        days = days or self.settings.technical_history_days
        end = datetime.now()
        start = end - timedelta(days=int(days * 1.6) + 40)  # 预留非交易日
        symbol = to_sina_symbol(code)
        df = ak.stock_zh_a_daily(
            symbol=symbol,
            start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
            adjust="qfq",
        )
        rows: list[dict] = []
        prev_close = 0.0
        for rec in df.to_dict("records"):
            close = float(rec.get("close") or 0.0)
            trade_date = norm_date(rec.get("date"))
            if not trade_date:
                continue
            change_pct = ((close - prev_close) / prev_close * 100) if prev_close else 0.0
            rows.append({
                "instrument_code": code,
                "trade_date": trade_date,
                "open": float(rec.get("open") or 0.0),
                "high": float(rec.get("high") or 0.0),
                "low": float(rec.get("low") or 0.0),
                "close": close,
                "pre_close": prev_close,
                "volume": float(rec.get("volume") or 0.0),
                "amount": float(rec.get("amount") or 0.0),
                "change_pct": round(change_pct, 4),
                "turnover": float(rec.get("turnover") or 0.0) * 100,  # 新浪为比例
            })
            prev_close = close

        with session_scope() as session:
            n = DailyPriceRepository(session).upsert_many(rows)

        logger.info("价格采集完成：%s %d 个交易日", code, n)
        return PriceCollectStats(code=code, rows=n)
