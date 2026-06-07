"""见微 static 数据接口 HTTP 客户端。

实测（见 docs/见微接口契约.md）：
- ashr 系列公开，去掉 credentials 即可（服务端 httpx 不受浏览器 CORS 限制），
  携带浏览器拟态头（UA/Referer/Origin/Accept）即可直连。
- syq 系列在阶段2/3 接入时按需补鉴权（可选注入见微会话 cookie）。
"""
from __future__ import annotations

import urllib.parse
from typing import Any

import httpx

from invest_agent.collectors.yanbaocool.token_store import TokenStore
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class JianweiDataError(RuntimeError):
    """见微数据接口返回异常（非 2xx / 解析失败 / 空数据）。"""


class JianweiAuthError(JianweiDataError):
    """syq 接口鉴权失败（token 缺失/过期）。"""


class JianweiDataClient:
    def __init__(
        self,
        settings: Settings | None = None,
        http: httpx.Client | None = None,
        token_store: TokenStore | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._owns_http = http is None
        self.http = http or self._new_client()
        self.token_store = token_store or TokenStore(self.settings.token_cache_path_resolved)

    def _new_client(self) -> httpx.Client:
        origin = self.settings.jianwei_base_url.rstrip("/")
        return httpx.Client(
            timeout=self.settings.jianwei_data_timeout_seconds,
            follow_redirects=True,
            headers={
                "User-Agent": _DEFAULT_UA,
                "Referer": origin + "/",
                "Origin": origin,
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json",
            },
        )

    def close(self) -> None:
        if self._owns_http:
            try:
                self.http.close()
            except Exception:
                pass

    def __enter__(self) -> "JianweiDataClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- 底层请求 ----
    def _post(self, base: str, path: str, body: dict[str, Any]) -> dict[str, Any] | None:
        url = f"{base}{path}"
        resp = self.http.post(url, json=body)
        if resp.status_code == 204:
            return None  # 无内容（参数不全/无数据）
        if resp.status_code != 200:
            raise JianweiDataError(f"{path} HTTP {resp.status_code}")
        try:
            return resp.json()
        except ValueError as exc:
            raise JianweiDataError(f"{path} 响应非 JSON：{exc}") from exc

    def _get(self, base: str, path: str, params: dict[str, Any]) -> dict[str, Any] | None:
        url = f"{base}{path}"
        resp = self.http.get(url, params=params)
        if resp.status_code == 204:
            return None
        if resp.status_code != 200:
            raise JianweiDataError(f"{path} HTTP {resp.status_code}")
        try:
            return resp.json()
        except ValueError as exc:
            raise JianweiDataError(f"{path} 响应非 JSON：{exc}") from exc

    def post_ashr(self, path: str, body: dict[str, Any]) -> dict[str, Any] | None:
        return self._post(self.settings.jianwei_ashr_base, path, body)

    # ---- syq 鉴权 ----
    def _load_token(self) -> str:
        return self.token_store.load() or self.settings.jianwei_auth_token

    def _syq_headers(self) -> dict[str, str]:
        token = self._load_token()
        if not token:
            raise JianweiAuthError(
                "未配置见微 token（JIANWEI_AUTH_TOKEN 或缓存），无法访问 syq 舆情/事件接口"
            )
        return {
            "Authorization": "jianweidatauser",
            "User-Key": urllib.parse.quote(token, safe=""),
            "Source": "jianwei",
        }

    def post_syq(self, path: str, body: dict[str, Any]) -> dict[str, Any] | None:
        url = f"{self.settings.jianwei_syq_base}{path}"
        resp = self.http.post(url, json=body, headers=self._syq_headers())
        return self._handle_syq_resp(path, resp)

    def get_syq(self, path: str, params: dict[str, Any]) -> dict[str, Any] | None:
        url = f"{self.settings.jianwei_syq_base}{path}"
        resp = self.http.get(url, params=params, headers=self._syq_headers())
        return self._handle_syq_resp(path, resp)

    def _handle_syq_resp(self, path: str, resp: httpx.Response) -> dict[str, Any] | None:
        if resp.status_code == 401:
            raise JianweiAuthError(f"{path} 鉴权失败（401）：见微 token 可能已过期")
        if resp.status_code == 204:
            return None
        if resp.status_code != 200:
            raise JianweiDataError(f"{path} HTTP {resp.status_code}")
        try:
            return resp.json()
        except ValueError as exc:
            raise JianweiDataError(f"{path} 响应非 JSON：{exc}") from exc

    # ---- 业务接口（基本面/行情）----
    def get_corp_detail(self, stock_code: str) -> dict[str, Any]:
        """公司基本信息。"""
        data = self.post_ashr("/corp/dtl", {"stockCode": stock_code})
        info = (data or {}).get("corpInfo")
        if not info:
            raise JianweiDataError(f"corp/dtl 未返回 corpInfo：{stock_code}")
        return info

    def get_financials(
        self,
        stock_code: str,
        year: int | None = None,
        report_types: list[str] | None = None,
        latest: bool = True,
    ) -> dict[str, Any]:
        """财务报表（一次返回 bs/is/cs/dev 四张表的时间序列）。"""
        body = {
            "stockCode": stock_code,
            "year": year or self.settings.jianwei_fin_years,
            "reportTypes": report_types or ["4"],
            "latest": latest,
        }
        data = self.post_ashr("/fin/dtls", body)
        info = (data or {}).get("finInfo")
        if not info:
            raise JianweiDataError(f"fin/dtls 未返回 finInfo：{stock_code}")
        return info

    def get_day_prices(self, stock_code: str, extra: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """日线行情（精确参数在阶段5 实测确认；此处预留 extra 透传）。"""
        body: dict[str, Any] = {"stockCode": stock_code}
        if extra:
            body.update(extra)
        return self.post_ashr("/corp/dayPrices", body)

    # ---- 业务接口（舆情，syq）----
    def get_news_list(
        self,
        market: str = "A股",
        page_size: int = 20,
        earliest_news_id: int = -1,
        earliest_date_num: int = -1,
        positive: list[str] | None = None,
        negative: list[str] | None = None,
        source_genre: str = "全部来源",
    ) -> dict[str, Any]:
        """全网舆情一页。翻页：把上一页最后一条的 newsId/dateNum 作为 earliest_* 游标。"""
        body = {
            "pageNum": 1,
            "pageSize": min(max(1, page_size), 40),  # 服务端上限约 40，超过返回 500
            "market": market,
            "positive": positive or [],
            "negative": negative or [],
            "sourceGenre": source_genre,
            "earliestNewsId": earliest_news_id,
            "latestDateNum": -1,
            "earliestDateNum": earliest_date_num,
            "date": [],
        }
        return self.post_syq("/news-list", body) or {"totalCount": 0, "result": []}

    def get_news_tags(self, type_: str = "all", company: str = "") -> dict[str, Any]:
        """舆情标签体系。"""
        return self.get_syq("/news-list-tag", {"type": type_, "company": company}) or {}

    # ---- 业务接口（事件 / 热度，syq）----
    def get_recommend_events(
        self,
        page_num: int = 1,
        event_id: int = -1,
        order: str = "heat",
        page_size: int = 20,
    ) -> list[dict[str, Any]]:
        """事件机会（题材面，见微 RecommendPage）。

        见 docs/见微接口契约.md 2.4：snake_case 请求体，响应为事件对象数组。
        翻页：event_id 取上一页最后一条 event_id 作游标，page_num 递增；首页 event_id=-1。
        """
        body = {"page_num": page_num, "page_size": page_size, "order": order, "event_id": event_id}
        data = self.post_syq("/recommend/event", body)
        return data if isinstance(data, list) else []

    def get_company_rank(
        self,
        market: str = "A股",
        page_num: int = 1,
        page_size: int = 20,
        order: str = "heat",
    ) -> list[dict[str, Any]]:
        """公司热度榜（见微 rank/company）。

        注：请求/响应字段尚未抓包实测，执行期需以浏览器抓包校准（见 docs/见微接口契约.md）。
        当前以 snake_case 通用参数尝试；返回结果数组，异常/空时返回 []。
        """
        body = {"market": market, "page_num": page_num, "page_size": page_size, "order": order}
        try:
            data = self.post_syq("/rank/company", body)
        except JianweiDataError as exc:
            logger.warning("rank/company 请求失败（字段待实测）：%s", exc)
            return []
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for k in ("result", "data", "list", "rank"):
                v = data.get(k)
                if isinstance(v, list):
                    return v
        return []
