"""A 股标的↔行业映射补全：akshare 东财行业板块 → 落库 Instrument。

为事件「受益板块」聚合、行业情绪、P14 行业报告提供 code→industry 基础映射。
行业 taxonomy 采用东财行业分类（与情绪面见微分类可能不完全一致，作为既定取舍）。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories_market import InstrumentRepository

logger = get_logger(__name__)


@dataclass
class InstrumentBackfillStats:
    industries: int = 0
    instruments: int = 0
    errors: dict = field(default_factory=dict)


class InstrumentBackfill:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def collect(self, max_industries: int | None = None) -> InstrumentBackfillStats:
        import akshare as ak

        stats = InstrumentBackfillStats()
        try:
            name_df = ak.stock_board_industry_name_em()
        except Exception as exc:  # noqa: BLE001  行业列表失败则整体放弃
            stats.errors["industry_list"] = str(exc)
            logger.exception("行业板块列表获取失败")
            return stats

        ind_names = self._col(name_df, ["板块名称", "名称"])
        seen: dict[str, tuple[str, str]] = {}  # code -> (name, industry)
        for i, ind_name in enumerate(ind_names):
            ind_name = str(ind_name).strip()
            if not ind_name:
                continue
            if max_industries and i >= max_industries:
                break
            try:
                cons = ak.stock_board_industry_cons_em(symbol=ind_name)
            except Exception as exc:  # noqa: BLE001  单行业失败跳过
                stats.errors[ind_name] = str(exc)
                logger.warning("行业成分股获取失败 %s：%s", ind_name, exc)
                continue
            codes = self._col(cons, ["代码", "股票代码"])
            names = self._col(cons, ["名称", "股票名称"])
            for code, nm in zip(codes, names):
                code = str(code).strip()
                if len(code) != 6 or not code.isdigit():
                    continue
                seen[code] = (str(nm).strip(), ind_name)
            stats.industries += 1
            time.sleep(self.settings.crawler_rate_limit_seconds)

        with session_scope() as session:
            repo = InstrumentRepository(session)
            for code, (nm, ind) in seen.items():
                repo.upsert(code, name=nm, short_name=nm, market="A", industry=ind, sector=ind)
        stats.instruments = len(seen)
        logger.info("行业映射补全完成：行业=%s 标的=%s 错误=%s",
                    stats.industries, stats.instruments, len(stats.errors))
        return stats

    @staticmethod
    def _col(df, candidates: list[str]) -> list:
        for c in candidates:
            if c in getattr(df, "columns", []):
                return list(df[c])
        return []
