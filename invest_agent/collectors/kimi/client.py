"""Kimi Datasource 工具客户端（同步 httpx）。

端点：POST {kimi_datasource_api_url}，请求体 {"method": <工具名>, "params": {...}}。
封装三个方法：
- get_data_source_desc(name)         获取某数据源的 API 文档（侦察用）
- call_data_source_tool(name, api, params)  按文档调用具体 API
- get_stock_realtime_price(ticker, type)    股票行情/技术/摘要快捷入口

鉴权：Authorization: Bearer <access_token> + X-Msh-* 设备头；401/403 时刷新后重试一次。
响应正文取 result.user[].text；response.files[] 落盘到 raw_file_dir。
"""
from __future__ import annotations

import base64
import json
import re
import uuid
from pathlib import Path
from typing import Any

import httpx

from invest_agent.collectors.kimi.credential_store import KimiCredentialStore
from invest_agent.collectors.kimi.identity import datasource_headers
from invest_agent.collectors.kimi.oauth import KimiAuthError, KimiOAuthClient
from invest_agent.collectors.kimi.quota import KimiQuotaExceeded as KimiQuotaError
from invest_agent.collectors.kimi.quota import KimiQuotaGuard
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

KNOWN_DATA_SOURCES = [
    "stock_finance_data",
    "yahoo_finance",
    "world_bank_open_data",
    "tianyancha",
    "arxiv",
    "scholar",
]

VALID_STOCK_QUERY_TYPES = [
    "realtime_price",
    "realtime_tech",
    "open_summary",
    "close_summary",
]


class KimiDataError(RuntimeError):
    """Kimi datasource 返回异常（非 2xx / 工具执行失败 / 解析失败）。"""


def to_kimi_ticker(code: str) -> str:
    """A 股裸代码 -> stock_finance_data ticker（带交易所后缀）。

    已带后缀（含 '.'）则原样返回。规则：
    6/9/688/605 开头 → .SH；4/8 开头（北交所）→ .BJ；其余 → .SZ。
    """
    code = (code or "").strip().upper()
    if not code:
        raise KimiDataError("code 不能为空")
    if "." in code:
        return code
    if code[:1] in ("6", "9") or code.startswith(("688", "605")):
        return f"{code}.SH"
    if code[:1] in ("4", "8"):
        return f"{code}.BJ"
    return f"{code}.SZ"


__all__ = [
    "KimiDatasourceClient",
    "KimiDataError",
    "KimiAuthError",
    "KimiQuotaError",
    "KNOWN_DATA_SOURCES",
    "VALID_STOCK_QUERY_TYPES",
    "to_kimi_ticker",
]


class KimiDatasourceClient:
    def __init__(
        self,
        settings: Settings | None = None,
        store: KimiCredentialStore | None = None,
        oauth: KimiOAuthClient | None = None,
        http: httpx.Client | None = None,
        quota: KimiQuotaGuard | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.store = store or KimiCredentialStore(self.settings.kimi_credential_path_resolved)
        self._owns_http = http is None
        self.http = http or httpx.Client(
            timeout=self.settings.kimi_request_timeout_seconds, follow_redirects=True
        )
        self._owns_oauth = oauth is None
        self.oauth = oauth or KimiOAuthClient(self.store, self.settings, http=self.http)
        self.quota = quota or KimiQuotaGuard(
            self.settings.kimi_quota_path_resolved,
            self.settings.kimi_monthly_call_limit,
        )

    def close(self) -> None:
        if self._owns_oauth:
            self.oauth.close()
        if self._owns_http:
            try:
                self.http.close()
            except Exception:
                pass

    def __enter__(self) -> "KimiDatasourceClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- 底层工具调用 ----
    def _post(self, method: str, params: dict[str, Any], *, force_refresh: bool = False) -> Any:
        token = self.oauth.ensure_fresh(force=force_refresh)
        device_id = self.store.get_device_id()
        headers = datasource_headers(token, device_id, self.settings.kimi_datasource_version)
        resp = self.http.post(
            self.settings.kimi_datasource_api_url,
            json={"method": method, "params": params},
            headers=headers,
        )
        if resp.status_code in (401, 403):
            if force_refresh:
                self.store.mark_revoked()
                raise KimiAuthError(f"{method} 鉴权失败（HTTP {resp.status_code}），需重新登录")
            return self._post(method, params, force_refresh=True)
        if resp.status_code != 200:
            raise KimiDataError(f"{method} HTTP {resp.status_code}: {resp.text[:200]}")
        try:
            return resp.json()
        except ValueError:
            return resp.text

    def call_kimi_tool(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.quota.check_and_incr()
        response = self._post(method, params)
        text = _extract_text(response)
        files = self._save_files(response)
        return {"text": text, "files": files, "raw": response}

    # ---- 业务方法 ----
    def get_data_source_desc(self, name: str) -> dict[str, Any]:
        return self.call_kimi_tool("get_data_source_desc", {"name": _required(name, "name")})

    def call_data_source_tool(
        self, data_source_name: str, api_name: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return self.call_kimi_tool(
            "call_data_source_tool",
            {
                "data_source_name": _required(data_source_name, "data_source_name"),
                "api_name": _required(api_name, "api_name"),
                "params": params or {},
            },
        )

    def get_stock_realtime_price(
        self,
        ticker: str,
        query_type: str = "realtime_price",
        query_time: str = "",
        file_path: str = "",
    ) -> dict[str, Any]:
        ticker = _required(ticker, "ticker")
        tickers = [t.strip() for t in ticker.split(",") if t.strip()]
        if not tickers:
            raise KimiDataError("ticker 不能为空")
        if len(tickers) > 3:
            raise KimiDataError("ticker 最多支持 3 个（逗号分隔）")
        query_type = (query_type or "realtime_price").strip()
        if query_type not in VALID_STOCK_QUERY_TYPES:
            raise KimiDataError(f"type 必须是 {VALID_STOCK_QUERY_TYPES} 之一，收到：{query_type}")
        params: dict[str, Any] = {
            "ticker": ticker,
            "type": query_type,
            "file_path": file_path or _default_stock_file_path(ticker, query_type),
        }
        if query_time.strip():
            params["time"] = query_time.strip()
        return self.call_kimi_tool("get_stock_realtime_price", params)

    # ---- 文件落盘 ----
    def _save_files(self, response: Any) -> list[str]:
        if not isinstance(response, dict):
            return []
        files = response.get("files")
        if not isinstance(files, list):
            return []
        target_dir = Path(self.settings.raw_file_dir_resolved) / "kimi"
        target_dir.mkdir(parents=True, exist_ok=True)
        saved: list[str] = []
        for index, item in enumerate(files, start=1):
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if not isinstance(content, str):
                continue
            name = _safe_filename(str(item.get("name") or f"file_{index}"))
            target = _unique_path(target_dir / name)
            if item.get("encoding") == "base64":
                target.write_bytes(base64.b64decode(content))
            else:
                target.write_text(content, encoding="utf-8")
            saved.append(str(target))
        return saved


def _extract_text(response: Any) -> str:
    if isinstance(response, str):
        return response
    if not isinstance(response, dict):
        return str(response)
    if response.get("is_success") is False:
        message = _extract_role_text(response.get("error"), "user") or json.dumps(
            response, ensure_ascii=False
        )
        raise KimiDataError(f"工具执行失败：{message}")
    result = response.get("result")
    text = _extract_role_text(result, "user")
    if text:
        return text
    return json.dumps(response, ensure_ascii=False)


def _extract_role_text(value: Any, role: str) -> str | None:
    if not isinstance(value, dict):
        return None
    parts = value.get(role)
    if not isinstance(parts, list):
        return None
    text = "\n\n".join(
        item["text"]
        for item in parts
        if isinstance(item, dict)
        and item.get("type") == "text"
        and isinstance(item.get("text"), str)
        and item["text"]
    )
    return text or None


def _required(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise KimiDataError(f"缺少必填参数：{field}")
    return value.strip()


def _default_stock_file_path(ticker: str, query_type: str) -> str:
    safe = ticker.replace(",", "_").replace(".", "_")
    return f"/tmp/kimi_stock_{safe}_{query_type}.csv"


def _safe_filename(name: str) -> str:
    base = Path(name).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned or f"file_{uuid.uuid4().hex[:8]}"


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(1, 10_000):
        candidate = path.with_name(f"{path.stem}_{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    return path.with_name(f"{path.stem}_{uuid.uuid4().hex[:8]}{path.suffix}")
