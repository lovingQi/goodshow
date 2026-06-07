"""通达信离线日线采集器：.day → 前复权 → 落库 DailyPrice。

- 个股：read_day_file → make_fq（gbbq+cw）→ 取最近 N 个交易日 → upsert
- 指数：read_day_file → 直接落库（adj=1，无流通字段）
gbbq / cw 在进程内惰性加载并缓存，批处理全程复用（cw 体量大，只载一次）。
"""
from __future__ import annotations

import os

from invest_agent.collectors.akshare.price_collector import PriceCollectStats
from invest_agent.collectors.tdx import reader
from invest_agent.collectors.tdx.fq import make_fq
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import DailyPriceRepository

logger = get_logger(__name__)

# 进程内缓存：{'gbbq': DataFrame, 'cw': dict}
_CACHE: dict = {}


def clear_cache() -> None:
    """清空 gbbq/cw 缓存（测试或手动重载时用）。"""
    _CACHE.clear()


class TdxPriceCollector:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    # ---- 缓存加载 ----
    def _gbbq(self):
        if "gbbq" not in _CACHE:
            _CACHE["gbbq"] = reader.load_gbbq(self.settings.tdx_gbbq_path_resolved)
        return _CACHE["gbbq"]

    def _cw(self) -> dict:
        if "cw" not in _CACHE:
            cw_dat_dir = os.path.join(self.settings.tdx_path, "vipdoc", "cw")
            _CACHE["cw"] = reader.load_cw_dict(self.settings.tdx_cw_dir, cw_dat_dir)
        return _CACHE["cw"]

    def _is_index(self, code: str) -> bool:
        return str(code).strip().lower() in set(self.settings.tdx_index_list_list)

    # ---- 采集入口 ----
    def collect(self, code: str, days: int | None = None) -> PriceCollectStats:
        days = days or self.settings.tdx_store_days
        path = reader.day_path(self.settings.tdx_path, code)
        if not os.path.isfile(path):
            raise FileNotFoundError(f"通达信日线文件不存在：{path}")

        if self._is_index(code):
            rows = self._build_index_rows(code, path, days)
        else:
            rows = self._build_stock_rows(code, path, days)

        with session_scope() as session:
            n = DailyPriceRepository(session).upsert_many(rows)
        logger.info("通达信价格采集完成：%s %d 个交易日", code, n)
        return PriceCollectStats(code=code, rows=n)

    # ---- 个股：前复权 ----
    def _build_stock_rows(self, code: str, path: str, days: int) -> list[dict]:
        _, num = reader.split_market(code)
        df_raw = reader.read_day_file(path, num)
        if df_raw.empty:
            return []
        df = make_fq(num, df_raw, self._gbbq(), df_cw=self._cw())
        if isinstance(df, str) or df is None or len(df) == 0:
            return []
        df = df.sort_values("date").tail(int(days)).reset_index(drop=True)

        rows: list[dict] = []
        prev_close = 0.0
        for rec in df.to_dict("records"):
            close = _f(rec.get("close"))
            trade_date = _date_str(rec.get("date"))
            if not trade_date:
                continue
            change_pct = ((close - prev_close) / prev_close * 100) if prev_close else 0.0
            rows.append({
                "instrument_code": code,
                "trade_date": trade_date,
                "open": _f(rec.get("open")),
                "high": _f(rec.get("high")),
                "low": _f(rec.get("low")),
                "close": close,
                "pre_close": prev_close,
                "volume": _f(rec.get("vol")),
                "amount": _f(rec.get("amount")),
                "change_pct": round(change_pct, 4),
                "turnover": _f(rec.get("换手率")),
                "adj": _f(rec.get("adj"), 1.0),
                "float_shares": _f(rec.get("流通股")),
                "float_mktcap": _f(rec.get("流通市值")),
            })
            prev_close = close
        return rows

    # ---- 指数：不复权直读 ----
    def _build_index_rows(self, code: str, path: str, days: int) -> list[dict]:
        market, num = reader.split_market(code)
        df = reader.read_day_file(path, num)
        if df.empty:
            return []
        df = df.tail(int(days)).reset_index(drop=True)
        rows: list[dict] = []
        prev_close = 0.0
        for rec in df.to_dict("records"):
            close = _f(rec.get("close"))
            trade_date = _date_str(rec.get("date"))
            if not trade_date:
                continue
            change_pct = ((close - prev_close) / prev_close * 100) if prev_close else 0.0
            rows.append({
                "instrument_code": code.lower(),
                "trade_date": trade_date,
                "open": _f(rec.get("open")),
                "high": _f(rec.get("high")),
                "low": _f(rec.get("low")),
                "close": close,
                "pre_close": prev_close,
                "volume": _f(rec.get("vol")),
                "amount": _f(rec.get("amount")),
                "change_pct": round(change_pct, 4),
                "turnover": 0.0,
                "adj": 1.0,
                "float_shares": 0.0,
                "float_mktcap": 0.0,
            })
            prev_close = close
        return rows


def _f(value, default: float = 0.0) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    if f != f:  # NaN
        return default
    return f


def _date_str(value) -> str:
    """date 列（Timestamp 或 'YYYY-MM-DD' 字符串）→ 'YYYYMMDD'。"""
    if value is None:
        return ""
    s = str(value)[:10]
    return s.replace("-", "")
