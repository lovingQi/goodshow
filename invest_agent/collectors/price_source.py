"""日线源工厂：按配置选择通达信离线源或 akshare 源。

两者 collect(code, days) 接口一致，调用方无需感知差异。
"""
from __future__ import annotations

from invest_agent.config import Settings, get_settings


def get_price_collector(settings: Settings | None = None):
    settings = settings or get_settings()
    if settings.tdx_enabled:
        from invest_agent.collectors.tdx.price_collector import TdxPriceCollector
        return TdxPriceCollector(settings)
    from invest_agent.collectors.akshare.price_collector import PriceCollector
    return PriceCollector(settings)
