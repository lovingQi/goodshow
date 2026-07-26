"""Kimi Datasource 客户端测试（全 mock，不触网 / 不耗额度）。

覆盖：请求体形态、result.user 文本提取、401→刷新→重试、files 落盘、
额度守护、to_kimi_ticker、天眼查/财务采集器的参数装配。
"""
from __future__ import annotations

import time

import httpx
import pytest

from invest_agent.collectors.kimi.client import (
    KimiDataError,
    KimiDatasourceClient,
    KimiQuotaError,
    to_kimi_ticker,
)
from invest_agent.collectors.kimi.credential_store import KimiCredentialStore, TokenInfo
from invest_agent.collectors.kimi.finance_collector import FinanceCollector
from invest_agent.collectors.kimi.quota import KimiQuotaGuard
from invest_agent.collectors.kimi.tianyancha_collector import TianyanchaCollector
from invest_agent.config import Settings


class _StubOAuth:
    """离线 OAuth：ensure_fresh 直接返回固定 token，记录 force 次数。"""

    def __init__(self) -> None:
        self.force_calls = 0

    def ensure_fresh(self, *, force: bool = False) -> str:
        if force:
            self.force_calls += 1
            return "token-refreshed"
        return "token-initial"

    def close(self) -> None:
        pass


def _settings(tmp_path) -> Settings:
    return Settings(
        kimi_datasource_api_url="https://api.kimi.com/coding/v1/tools",
        kimi_datasource_version="3.0.0",
        raw_file_dir=str(tmp_path / "raw"),
        kimi_quota_path=str(tmp_path / "quota.json"),
        kimi_credential_path=str(tmp_path / "cred.json"),
        kimi_monthly_call_limit=5000,
    )


def _client(tmp_path, handler, *, limit: int = 5000, oauth=None) -> KimiDatasourceClient:
    settings = _settings(tmp_path)
    store = KimiCredentialStore(settings.kimi_credential_path_resolved)
    quota = KimiQuotaGuard(settings.kimi_quota_path_resolved, limit)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return KimiDatasourceClient(
        settings=settings,
        store=store,
        oauth=oauth or _StubOAuth(),
        http=http,
        quota=quota,
    )


def _ok_response(text: str) -> dict:
    return {"is_success": True, "result": {"user": [{"type": "text", "text": text}]}}


# ---------------- to_kimi_ticker ----------------
@pytest.mark.parametrize(
    "code,expected",
    [
        ("600519", "600519.SH"),
        ("688111", "688111.SH"),
        ("605001", "605001.SH"),
        ("000001", "000001.SZ"),
        ("300750", "300750.SZ"),
        ("830799", "830799.BJ"),
        ("430047", "430047.BJ"),
        ("600519.SH", "600519.SH"),
        ("aapl.us", "AAPL.US"),
    ],
)
def test_to_kimi_ticker(code, expected):
    assert to_kimi_ticker(code) == expected


def test_to_kimi_ticker_empty():
    with pytest.raises(KimiDataError):
        to_kimi_ticker("")


# ---------------- 请求体形态 + 文本提取 ----------------
def test_call_shape_and_extract(tmp_path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_ok_response("# tianyancha desc"))

    cli = _client(tmp_path, handler)
    try:
        res = cli.get_data_source_desc("tianyancha")
    finally:
        cli.close()

    assert res["text"] == "# tianyancha desc"
    assert seen["url"] == "https://api.kimi.com/coding/v1/tools"
    assert seen["auth"] == "Bearer token-initial"
    assert seen["body"]["method"] == "get_data_source_desc"
    assert seen["body"]["params"] == {"name": "tianyancha"}


# ---------------- 401 → 刷新 → 重试一次 ----------------
def test_401_triggers_refresh_and_retry(tmp_path):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(401, text="unauthorized")
        return httpx.Response(200, json=_ok_response("ok"))

    oauth = _StubOAuth()
    cli = _client(tmp_path, handler, oauth=oauth)
    try:
        res = cli.call_kimi_tool("get_data_source_desc", {"name": "tianyancha"})
    finally:
        cli.close()

    assert res["text"] == "ok"
    assert calls["n"] == 2  # 首次 401 + 重试成功
    assert oauth.force_calls == 1  # 强制刷新一次


def test_401_twice_raises_auth_error(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="forbidden")

    from invest_agent.collectors.kimi.client import KimiAuthError

    cli = _client(tmp_path, handler)
    try:
        with pytest.raises(KimiAuthError):
            cli.call_kimi_tool("get_data_source_desc", {"name": "x"})
    finally:
        cli.close()


# ---------------- files 落盘 ----------------
def test_files_saved(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "is_success": True,
                "result": {"user": [{"type": "text", "text": "done"}]},
                "files": [{"name": "data.csv", "content": "a,b\n1,2\n", "encoding": "text"}],
            },
        )

    cli = _client(tmp_path, handler)
    try:
        res = cli.call_kimi_tool("call_data_source_tool", {})
    finally:
        cli.close()

    assert len(res["files"]) == 1
    saved = res["files"][0]
    assert saved.endswith(".csv")
    from pathlib import Path

    assert Path(saved).read_text(encoding="utf-8") == "a,b\n1,2\n"


# ---------------- 工具执行失败 ----------------
def test_tool_failure_raises(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"is_success": False, "error": {"user": [{"type": "text", "text": "boom"}]}},
        )

    cli = _client(tmp_path, handler)
    try:
        with pytest.raises(KimiDataError):
            cli.call_kimi_tool("call_data_source_tool", {})
    finally:
        cli.close()


# ---------------- 额度守护 ----------------
def test_quota_exceeded_blocks_call(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ok_response("should not reach"))

    cli = _client(tmp_path, handler, limit=0)
    try:
        with pytest.raises(KimiQuotaError):
            cli.call_kimi_tool("get_data_source_desc", {"name": "x"})
    finally:
        cli.close()


def test_quota_counts_and_snapshot(tmp_path):
    guard = KimiQuotaGuard(str(tmp_path / "q.json"), 3)
    assert guard.snapshot()["remaining"] == 3
    guard.check_and_incr()
    guard.check_and_incr()
    snap = guard.snapshot()
    assert snap["count"] == 2
    assert snap["remaining"] == 1


# ---------------- 天眼查参数装配 ----------------
def test_tianyancha_fetch_params(tmp_path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_ok_response("tyc"))

    cli = _client(tmp_path, handler)
    tc = TianyanchaCollector(client=cli)
    try:
        tc.fetch("tianyancha_get_base_info", "北京百度网讯科技有限公司", extra_params={"pageNum": 1})
    finally:
        tc.close()

    body = seen["body"]
    assert body["method"] == "call_data_source_tool"
    p = body["params"]
    assert p["data_source_name"] == "tianyancha"
    assert p["api_name"] == "tianyancha_api_call"
    assert p["params"]["api_call_name"] == "tianyancha_get_base_info"
    assert p["params"]["api_call_params"]["keyword"] == "北京百度网讯科技有限公司"
    assert p["params"]["api_call_params"]["pageNum"] == 1
    assert "file_path" in p["params"]


# ---------------- 财务采集器 ticker 装配 ----------------
def test_finance_statements_params(tmp_path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_ok_response("fin"))

    cli = _client(tmp_path, handler)
    fc = FinanceCollector(client=cli)
    try:
        fc.financial_statements("600519,000001", "20241231", statement="all")
    finally:
        fc.close()

    p = seen["body"]["params"]
    assert p["api_name"] == "stock_finance_data_get_financial_statements"
    assert p["params"]["ticker"] == "600519.SH,000001.SZ"
    assert p["params"]["statement"] == "all"
    assert p["params"]["financial_parameter"] == "20241231"
    assert "file_path" in p["params"]


def test_finance_announcement_params(tmp_path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_ok_response("ann"))

    cli = _client(tmp_path, handler)
    fc = FinanceCollector(client=cli)
    try:
        fc.announcement("600519", "2024-01-01", "2024-12-31")
    finally:
        fc.close()

    p = seen["body"]["params"]
    assert p["api_name"] == "stock_finance_data_get_stock_announcement"
    assert p["params"]["ticker"] == "600519.SH"
    assert p["params"]["start_date"] == "2024-01-01"
    assert p["params"]["end_date"] == "2024-12-31"
    assert "file_path" in p["params"]


def test_finance_index_invalid_category(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ok_response("x"))

    cli = _client(tmp_path, handler)
    fc = FinanceCollector(client=cli)
    try:
        with pytest.raises(KimiDataError):
            fc.financial_index("600519", "20241231", "not_a_category")
    finally:
        fc.close()
