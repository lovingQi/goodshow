"""全A批处理采集：一键采集全市场结构化数据（基本面/技术/资金），每日增量。

设计要点：
- 票池来源：Instrument 表（为空则先跑行业映射补全再读）。
- 增量：日线固定回看 N 天（幂等 upsert，自愈缺口）；财务按「应到报告期」启发式跳过；
  资金面每天追加（幂等）。北向为市场级，全程只采一次。
- 串行 + 分源差异化限速；单只单类失败跳过并记录，支持失败重采。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import (
    DailyPriceRepository,
    FinancialRepository,
    InstrumentRepository,
)

logger = get_logger(__name__)

_KINDS = ("financial", "prices", "capital")


def _expected_report_date(today: date | None = None) -> str:
    """今日应已披露的最近法定报告期（yyyymmdd）。

    年报/一季报截止 4/30，半年报 8/31，三季报 10/31。
    """
    today = today or date.today()
    y, m, d = today.year, today.month, today.day
    if (m, d) >= (10, 31):
        return f"{y}0930"
    if (m, d) >= (8, 31):
        return f"{y}0630"
    if (m, d) >= (4, 30):
        return f"{y}0331"
    return f"{y - 1}1231"


@dataclass
class FullCollectStats:
    phase: str = ""
    total: int = 0
    done: int = 0
    ok: int = 0
    failed: int = 0
    skipped: int = 0
    current_code: str = ""
    failures: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "phase": self.phase,
            "total": self.total,
            "done": self.done,
            "ok": self.ok,
            "failed": self.failed,
            "skipped": self.skipped,
            "current_code": self.current_code,
            "failures": list(self.failures),
        }


class FullMarketCollector:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @staticmethod
    def _col(df, candidates: list[str]) -> list:
        for c in candidates:
            if c in getattr(df, "columns", []):
                return list(df[c])
        return []

    def _refresh_universe(self) -> int:
        """刷新全A票池：主用 akshare 全A代码表（快），失败/过少则回退行业板块遍历。

        仅落 code/name（market=A）；行业映射由 instruments/backfill 另行补全。
        """
        written = 0
        try:
            import akshare as ak

            df = ak.stock_info_a_code_name()
            codes = self._col(df, ["code", "代码"])
            names = self._col(df, ["name", "名称"])
            seen: dict[str, str] = {}
            for code, nm in zip(codes, names):
                code = str(code).strip()
                if len(code) == 6 and code.isdigit():
                    seen[code] = str(nm).strip()
            if seen:
                with session_scope() as s:
                    repo = InstrumentRepository(s)
                    for code, nm in seen.items():
                        repo.upsert(code, name=nm, short_name=nm, market="A")
                written = len(seen)
                logger.info("票池刷新（stock_info_a_code_name）：%d 只", written)
        except Exception as exc:  # noqa: BLE001
            logger.warning("票池刷新失败（stock_info_a_code_name）：%s", exc)

        if written < self.settings.batch_universe_min:
            # 回退：东财行业板块遍历（同时带行业映射）
            from invest_agent.collectors.akshare.instrument_collector import InstrumentBackfill

            try:
                stats = InstrumentBackfill(self.settings).collect()
                logger.info("票池刷新回退（行业板块）：%d 只", stats.instruments)
                written = max(written, stats.instruments)
            except Exception as exc:  # noqa: BLE001
                logger.warning("票池刷新回退失败：%s", exc)
        return written

    def _resolve_universe(self, force_refresh: bool = False) -> list[str]:
        with session_scope() as s:
            codes = InstrumentRepository(s).list_all_codes("A")
        if force_refresh or len(codes) < self.settings.batch_universe_min:
            self._refresh_universe()
            with session_scope() as s:
                codes = InstrumentRepository(s).list_all_codes("A")
        return codes

    @staticmethod
    def _latest_fin_date(code: str) -> str | None:
        with session_scope() as s:
            return FinancialRepository(s).latest_report_date(code)

    def _tdx_is_current(self, code: str) -> bool:
        """通达信源跳过判断：DB 最新交易日 == .day 最新交易日 则视为已最新。

        除权除息必发生在某交易日，那天本身即新日期 → 不会被跳过 → 照常全量重算，
        故前复权正确性不受影响。
        """
        if not (self.settings.tdx_enabled and self.settings.tdx_skip_if_current):
            return False
        import os

        from invest_agent.collectors.tdx import reader

        path = reader.day_path(self.settings.tdx_path, code)
        if not os.path.isfile(path):
            return False
        day_latest = reader.latest_day_date(path)
        if not day_latest:
            return False
        # 指数落库用小写全代码（如 sh000300），个股用原始 code（如 600000）
        db_code = code.lower() if code[:2].lower() in ("sh", "sz", "bj") else code
        with session_scope() as s:
            db_latest = DailyPriceRepository(s).latest_date(db_code)
        return bool(db_latest) and db_latest == day_latest

    def run(
        self,
        kinds: tuple[str, ...] = _KINDS,
        only_codes: list[str] | None = None,
        refresh_universe: bool = False,
        progress=None,
    ) -> dict:
        kinds = tuple(k for k in kinds if k in _KINDS)
        codes = (
            list(only_codes) if only_codes
            else self._resolve_universe(force_refresh=refresh_universe)
        )
        # 指数仅在通达信源 + 采集 prices 且非定向重采时一并纳入
        index_codes = (
            self.settings.tdx_index_list_list
            if (self.settings.tdx_enabled and "prices" in kinds and not only_codes)
            else []
        )
        stats = FullCollectStats(
            total=len(codes) * max(1, len(kinds)) + len(index_codes)
        )

        def _emit() -> None:
            if progress:
                try:
                    progress(stats.to_dict())
                except Exception:  # noqa: BLE001
                    pass

        from invest_agent.collectors.eastmoney.capital_collector import CapitalCollector
        from invest_agent.collectors.jianwei.financial_collector import FinancialCollector
        from invest_agent.collectors.price_source import get_price_collector

        fin = FinancialCollector(self.settings) if "financial" in kinds else None
        cap = CapitalCollector(self.settings) if "capital" in kinds else None
        price = get_price_collector(self.settings) if "prices" in kinds else None
        expected = _expected_report_date()

        try:
            # 北向：全市场只采一次
            if cap is not None:
                stats.phase = "north"
                _emit()
                try:
                    n = cap.collect_market_north()
                    logger.info("批处理·北向采集完成：%d 行", n)
                except Exception as exc:  # noqa: BLE001
                    stats.failures.append({"code": "MARKET", "kind": "north", "error": str(exc)})
                    logger.warning("批处理·北向采集失败：%s", exc)

            stats.phase = "collecting"
            _emit()
            for code in codes:
                stats.current_code = code
                for kind in kinds:
                    try:
                        if kind == "financial":
                            latest = self._latest_fin_date(code)
                            if latest and latest >= expected:
                                stats.skipped += 1
                            else:
                                fin.collect(code)
                                stats.ok += 1
                                time.sleep(self.settings.crawler_rate_limit_seconds)
                        elif kind == "prices":
                            if self._tdx_is_current(code):
                                stats.skipped += 1  # 已是最新交易日，跳过全量重算
                            else:
                                # 通达信源：全量重算+窗口落库（days=None 用 tdx_store_days）；
                                # akshare 源：按 lookback 增量
                                price_days = (
                                    None if self.settings.tdx_enabled
                                    else self.settings.batch_price_lookback_days
                                )
                                price.collect(code, days=price_days)
                                stats.ok += 1
                                time.sleep(self.settings.batch_market_sleep_seconds)
                        elif kind == "capital":
                            cap.collect(code, include_north=False)
                            stats.ok += 1
                            time.sleep(self.settings.batch_market_sleep_seconds)
                    except Exception as exc:  # noqa: BLE001
                        stats.failed += 1
                        stats.failures.append({"code": code, "kind": kind, "error": str(exc)})
                        logger.warning("批处理失败 %s/%s：%s", code, kind, exc)
                    finally:
                        stats.done += 1
                _emit()

            # 指数：通达信离线源一并采集
            if index_codes and price is not None:
                stats.phase = "index"
                _emit()
                for ic in index_codes:
                    stats.current_code = ic
                    try:
                        if self._tdx_is_current(ic):
                            stats.skipped += 1
                        else:
                            price.collect(ic)
                            stats.ok += 1
                    except Exception as exc:  # noqa: BLE001
                        stats.failed += 1
                        stats.failures.append({"code": ic, "kind": "prices", "error": str(exc)})
                        logger.warning("批处理·指数采集失败 %s：%s", ic, exc)
                    finally:
                        stats.done += 1
                    _emit()
        finally:
            if fin is not None:
                fin.close()
            if cap is not None:
                cap.close()

        stats.phase = "done"
        stats.current_code = ""
        _emit()
        logger.info(
            "批处理完成：total=%d ok=%d failed=%d skipped=%d",
            stats.total, stats.ok, stats.failed, stats.skipped,
        )
        return stats.to_dict()

    def run_failed(self, failures: list[dict], progress=None) -> dict:
        """仅重采上次失败的 (code, kind)。按 kind 归并后逐 kind 调 run。"""
        by_kind: dict[str, list[str]] = {}
        for f in failures or []:
            kind = f.get("kind")
            code = f.get("code")
            if kind in _KINDS and code and code != "MARKET":
                by_kind.setdefault(kind, []).append(code)

        agg = FullCollectStats(phase="collecting")
        if not by_kind:
            agg.phase = "done"
            if progress:
                progress(agg.to_dict())
            return agg.to_dict()

        for kind, kcodes in by_kind.items():
            res = self.run(kinds=(kind,), only_codes=kcodes, progress=progress)
            agg.total += res["total"]
            agg.done += res["done"]
            agg.ok += res["ok"]
            agg.failed += res["failed"]
            agg.skipped += res["skipped"]
            agg.failures.extend(res["failures"])

        agg.phase = "done"
        if progress:
            progress(agg.to_dict())
        return agg.to_dict()
