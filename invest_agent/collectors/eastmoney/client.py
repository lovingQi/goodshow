"""eastmoney 数据接口 httpx 客户端（资金面：主力净流入/龙虎榜/北向）。"""
from __future__ import annotations

from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
_UT = "b2884a393a59ad64002292a3e90d46a5"


def to_secid(code: str) -> str:
    """A 股代码 -> eastmoney secid（1.=沪，0.=深/北）。"""
    code = (code or "").strip()
    if code[:1] in ("6", "9") or code.startswith("688") or code.startswith("605"):
        return f"1.{code}"
    return f"0.{code}"


class EastmoneyError(RuntimeError):
    pass


class EastmoneyClient:
    def __init__(self, http: httpx.Client | None = None, timeout: float = 20.0) -> None:
        self._owns = http is None
        self.http = http or httpx.Client(
            timeout=timeout,
            headers={"User-Agent": _UA, "Referer": "https://data.eastmoney.com/"},
        )

    def close(self) -> None:
        if self._owns:
            try:
                self.http.close()
            except Exception:
                pass

    def __enter__(self) -> "EastmoneyClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=0.6, max=6),
        reraise=True,
    )
    def _get_json(self, url: str, params: dict[str, Any]) -> dict:
        # eastmoney 经本地代理偶发 Server disconnected，重试以增强稳健性
        r = self.http.get(url, params=params)
        if r.status_code != 200:
            raise EastmoneyError(f"{url} HTTP {r.status_code}")
        return r.json()

    # ---- 主力净流入（个股日线）----
    def fund_flow_daykline(self, code: str, lmt: int = 0) -> list[list]:
        """返回 [[date, 主力, 小单, 中单, 大单, 超大单, 主力占比, ...占比, 收盘, 涨跌幅], ...]。"""
        j = self._get_json(
            "https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get",
            {
                "lmt": str(lmt), "klt": "101",
                "fields1": "f1,f2,f3,f7",
                "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65",
                "secid": to_secid(code), "ut": _UT,
            },
        )
        klines = ((j.get("data") or {}).get("klines")) or []
        return [line.split(",") for line in klines]

    # ---- 龙虎榜（个股，区间）----
    def dragon_tiger(self, code: str, start_date: str, end_date: str, page_size: int = 50) -> list[dict]:
        """start/end: 'YYYY-MM-DD'。返回该股区间内龙虎榜明细。"""
        flt = (
            f"(SECURITY_CODE=\"{code}\")"
            f"(TRADE_DATE>='{start_date}')(TRADE_DATE<='{end_date}')"
        )
        j = self._get_json(
            "https://datacenter-web.eastmoney.com/api/data/v1/get",
            {
                "reportName": "RPT_DAILYBILLBOARD_DETAILS", "columns": "ALL",
                "filter": flt, "pageNumber": "1", "pageSize": str(page_size),
                "sortColumns": "TRADE_DATE", "sortTypes": "-1",
                "source": "WEB", "client": "WEB",
            },
        )
        return ((j.get("result") or {}).get("data")) or []

    # ---- 北向资金（市场级日度净流入）----
    def north_flow(self, lmt: int = 30) -> list[tuple[str, float]]:
        """返回 [(date, 北向净流入合计(亿元/或元，视接口)), ...]。
        注：北向日度数据自 2024-08 起停止披露，多数日期为 0。"""
        j = self._get_json(
            "https://push2his.eastmoney.com/api/qt/kamt.kline/get",
            {"fields1": "f1,f3,f5", "fields2": "f51,f52", "klt": "101",
             "lmt": str(lmt), "ut": _UT},
        )
        data = j.get("data") or {}
        out: dict[str, float] = {}
        for key in ("hk2sh", "hk2sz"):
            for item in data.get(key) or []:
                parts = item.split(",")
                if len(parts) >= 2:
                    d = parts[0]
                    try:
                        out[d] = out.get(d, 0.0) + float(parts[1])
                    except ValueError:
                        continue
        return sorted(out.items())
