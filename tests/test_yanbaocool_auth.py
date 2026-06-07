"""yanbaocool 鉴权刷新路径测试（全程 mock，不起浏览器 / 不触网络）。

覆盖：
- token 优先级（缓存优先于 .env 种子）
- token 过期 + 配置账号密码 → 自动登录刷新并重试兑换、写入缓存
- 无任何凭据 → 报错
- token 过期且不可自动登录 → cookie 回退
- collector：运行期 401 → 刷新重建 client 重试一次
"""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from invest_agent.collectors.yanbaocool.auth import YanbaocoolAuth, YanbaocoolAuthError
from invest_agent.collectors.yanbaocool.collector import YanbaocoolCollector
from invest_agent.collectors.yanbaocool.models import ReportItem, SearchResult
from invest_agent.ingestion.pipeline import IngestResult


# ---------------- 测试替身 ----------------
class MemTokenStore:
    def __init__(self, token: str | None = None):
        self._token = token
        self.saved: str | None = None

    def load(self) -> str | None:
        return self._token

    def save(self, token: str) -> None:
        self.saved = token
        self._token = token


class FakeProvider:
    def __init__(self, token: str = "FRESH_TOKEN"):
        self.token = token
        self.calls = 0

    def fetch_token(self) -> str:
        self.calls += 1
        return self.token


def _auth_settings(**over):
    base = dict(
        yanbaocool_base_url="https://yanbaocool.com",
        crawler_timeout_seconds=5,
        jianwei_auth_token="",
        jianwei_phone="",
        jianwei_password="",
        yanbaocool_cookie="",
    )
    base.update(over)
    return SimpleNamespace(**base)


# ---------------- auth 优先级 / 刷新 ----------------
def test_cache_preferred_over_config_token(monkeypatch):
    auth = YanbaocoolAuth(
        settings=_auth_settings(jianwei_auth_token="CFG"),
        token_store=MemTokenStore("CACHED"),
        token_provider=FakeProvider(),
    )
    seen: list[str] = []
    monkeypatch.setattr(auth, "_exchange_token", lambda c, t: seen.append(t))
    client = auth.build_client()
    client.close()
    assert seen == ["CACHED"]


def test_refresh_on_expired_token(monkeypatch):
    provider = FakeProvider("FRESH")
    store = MemTokenStore("STALE")
    auth = YanbaocoolAuth(
        settings=_auth_settings(jianwei_phone="p", jianwei_password="w"),
        token_store=store,
        token_provider=provider,
    )
    seen: list[str] = []

    def fake_exchange(client, token):
        seen.append(token)
        if token == "STALE":
            raise YanbaocoolAuthError("token 过期")

    monkeypatch.setattr(auth, "_exchange_token", fake_exchange)
    client = auth.build_client()
    client.close()
    assert provider.calls == 1
    assert store.saved == "FRESH"
    assert seen == ["STALE", "FRESH"]


def test_no_credentials_raises():
    auth = YanbaocoolAuth(
        settings=_auth_settings(),
        token_store=MemTokenStore(None),
        token_provider=FakeProvider(),
    )
    with pytest.raises(YanbaocoolAuthError):
        auth.build_client()


def test_cookie_fallback_when_token_fails_and_no_autologin(monkeypatch):
    auth = YanbaocoolAuth(
        settings=_auth_settings(yanbaocool_cookie="JSESSIONID=abc"),
        token_store=MemTokenStore("STALE"),
        token_provider=FakeProvider(),
    )
    monkeypatch.setattr(
        auth, "_exchange_token",
        lambda c, t: (_ for _ in ()).throw(YanbaocoolAuthError("过期")),
    )
    injected: list[str] = []
    monkeypatch.setattr(auth, "_inject_cookie", lambda c, s: injected.append(s))
    client = auth.build_client()
    client.close()
    assert injected == ["JSESSIONID=abc"]


def test_refresh_and_build_client_requires_autologin():
    auth = YanbaocoolAuth(
        settings=_auth_settings(),
        token_store=MemTokenStore(None),
        token_provider=FakeProvider(),
    )
    with pytest.raises(YanbaocoolAuthError):
        auth.refresh_and_build_client()


# ---------------- collector 运行期 401 → 刷新重试 ----------------
class FakeAuth:
    """build_client 首次返回会对 /fuzzy 回 401 的 client；refresh 后返回正常 client。"""

    def __init__(self):
        self.build_calls = 0
        self.refresh_calls = 0

    def build_client(self) -> httpx.Client:
        self.build_calls += 1
        return httpx.Client(transport=httpx.MockTransport(self._unauth_handler))

    def refresh_and_build_client(self) -> httpx.Client:
        self.refresh_calls += 1
        return httpx.Client(transport=httpx.MockTransport(self._ok_handler))

    @staticmethod
    def _unauth_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/fuzzy"):
            return httpx.Response(401, json={})
        return httpx.Response(200, content=b"%PDF",
                              headers={"content-type": "application/pdf"})

    @staticmethod
    def _ok_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/fuzzy"):
            return httpx.Response(200, json={
                "totalCount": 1,
                "pageItems": [{"id": 1, "date": "2026/06/04", "title": "T1",
                               "institution": "国金证券", "link": "/p/1.pdf"}],
            })
        return httpx.Response(200, content=b"%PDF",
                              headers={"content-type": "application/pdf"})


class FakeStore:
    def save_bytes(self, filename: str, data: bytes) -> tuple[str, str]:
        import hashlib
        return f"/tmp/{filename}", hashlib.sha256(data).hexdigest()


class FakePipeline:
    def ingest(self, file_path, content_hash, title="", industry="",
               publish_time="", source="upload") -> IngestResult:
        return IngestResult(document_id=1, chunk_count=1, reused=False)


def _collector_settings():
    return SimpleNamespace(
        crawler_max_items=50,
        crawler_rate_limit_seconds=0,
        yanbaocool_base_url="https://yanbaocool.com",
    )


def _req():
    return SimpleNamespace(
        title_include="x", text_include="", company="", institution=[], industry="",
        genre=[], date_start="", date_end="", max_items=20, page_size=20, sort_by="relativity",
    )


def test_collector_refreshes_on_401():
    auth = FakeAuth()
    collector = YanbaocoolCollector(
        settings=_collector_settings(), auth=auth,
        pipeline=FakePipeline(), store=FakeStore(),
    )
    res = collector.preview(_req())
    assert auth.refresh_calls == 1
    assert res.total_count == 1
    assert res.items[0].id == 1
