"""yanbaocool 采集器测试：检索解析、下载校验、编排（去重/失败处理）。

全程 mock，不触真实网络 / LLM / Milvus。
"""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from invest_agent.collectors.yanbaocool.client import (
    YanbaocoolClient,
    YanbaocoolDownloadError,
)
from invest_agent.collectors.yanbaocool.collector import YanbaocoolCollector
from invest_agent.collectors.yanbaocool.models import ReportItem, SearchResult
from invest_agent.ingestion.pipeline import IngestResult


# ---------------- client.search 解析 ----------------
def test_search_parsing():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/fuzzy")
        return httpx.Response(
            200,
            json={
                "totalCount": 2,
                "pageItems": [
                    {"id": 1, "date": "2026/06/04", "title": "T1",
                     "institution": "国金证券", "link": "/api/pdf/a.pdf"},
                    {"id": 2, "date": "2026/06/03", "title": "T2",
                     "institution": "东吴证券", "link": "/api/pdf/b.pdf"},
                ],
            },
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = YanbaocoolClient(http, "https://yanbaocool.com")
    res = client.search(title_include="x")
    assert res.total_count == 2
    assert len(res.items) == 2
    assert res.items[0].id == 1
    assert res.items[0].link == "/api/pdf/a.pdf"


# ---------------- client.download_pdf 校验 ----------------
def test_download_validates_content_type():
    def handler(request: httpx.Request) -> httpx.Response:
        if "good" in str(request.url):
            return httpx.Response(200, content=b"%PDF-1.4 data",
                                  headers={"content-type": "application/pdf"})
        return httpx.Response(200, content=b"<html>login</html>",
                              headers={"content-type": "text/html"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = YanbaocoolClient(http, "https://yanbaocool.com")
    assert client.download_pdf("/api/pdf/good.pdf") == b"%PDF-1.4 data"
    with pytest.raises(YanbaocoolDownloadError):
        client.download_pdf("/api/pdf/bad.pdf")


# ---------------- 测试替身 ----------------
class FakeClient:
    def __init__(self, pages: list[SearchResult], downloads: dict[str, object]):
        self.pages = pages
        self.downloads = downloads

    def search(self, **kw) -> SearchResult:
        idx = kw.get("page_num", 1) - 1
        if idx < len(self.pages):
            return self.pages[idx]
        total = self.pages[0].total_count if self.pages else 0
        return SearchResult(total_count=total, items=[])

    def download_pdf(self, link: str) -> bytes:
        val = self.downloads.get(link)
        if isinstance(val, Exception):
            raise val
        return val  # type: ignore[return-value]


class FakeStore:
    def save_bytes(self, filename: str, data: bytes) -> tuple[str, str]:
        import hashlib
        return f"/tmp/{filename}", hashlib.sha256(data).hexdigest()


class FakePipeline:
    def __init__(self):
        self.calls: list[dict] = []
        self._seen: set[str] = set()

    def ingest(self, file_path, content_hash, title="", industry="",
               publish_time="", source="upload") -> IngestResult:
        self.calls.append({"title": title, "industry": industry,
                           "publish_time": publish_time, "source": source})
        reused = content_hash in self._seen
        self._seen.add(content_hash)
        return IngestResult(document_id=len(self.calls), chunk_count=1, reused=reused)


def _settings():
    return SimpleNamespace(
        crawler_max_items=50,
        crawler_rate_limit_seconds=0,
        yanbaocool_base_url="https://yanbaocool.com",
    )


def _item(i: int, link: str) -> ReportItem:
    return ReportItem(id=i, date="2026/06/04", title=f"T{i}",
                      institution="国金证券", link=link)


# ---------------- collector 编排 ----------------
def test_collect_happy_path():
    pages = [SearchResult(total_count=2, items=[_item(1, "/p/1.pdf"), _item(2, "/p/2.pdf")])]
    downloads = {"/p/1.pdf": b"%PDF-1", "/p/2.pdf": b"%PDF-2"}
    pipe = FakePipeline()
    collector = YanbaocoolCollector(
        settings=_settings(), client=FakeClient(pages, downloads),
        pipeline=pipe, store=FakeStore(),
    )
    req = SimpleNamespace(
        title_include="x", text_include="", company="", institution=[], industry="新能源",
        genre=[], date_start="", date_end="", max_items=20, page_size=20, sort_by="relativity",
    )
    stats = collector.collect(req)
    assert stats.matched == 2
    assert stats.attempted == 2
    assert stats.ingested == 2
    assert stats.skipped == 0
    assert pipe.calls[0]["source"] == "yanbaocool"
    assert pipe.calls[0]["industry"] == "新能源"


def test_collect_dedup_same_content():
    # 两条不同 id 但内容相同 → 第二条 content_hash 命中 reused → 计入 skipped
    pages = [SearchResult(total_count=2, items=[_item(1, "/p/1.pdf"), _item(2, "/p/2.pdf")])]
    downloads = {"/p/1.pdf": b"%PDF-SAME", "/p/2.pdf": b"%PDF-SAME"}
    collector = YanbaocoolCollector(
        settings=_settings(), client=FakeClient(pages, downloads),
        pipeline=FakePipeline(), store=FakeStore(),
    )
    req = SimpleNamespace(
        title_include="x", text_include="", company="", institution=[], industry="",
        genre=[], date_start="", date_end="", max_items=20, page_size=20, sort_by="relativity",
    )
    stats = collector.collect(req)
    assert stats.attempted == 2
    assert stats.ingested == 1
    assert stats.skipped == 1


def test_collect_download_failure_does_not_stop():
    pages = [SearchResult(total_count=2, items=[_item(1, "/p/1.pdf"), _item(2, "/p/2.pdf")])]
    downloads = {"/p/1.pdf": YanbaocoolDownloadError("会员墙"), "/p/2.pdf": b"%PDF-2"}
    collector = YanbaocoolCollector(
        settings=_settings(), client=FakeClient(pages, downloads),
        pipeline=FakePipeline(), store=FakeStore(),
    )
    req = SimpleNamespace(
        title_include="x", text_include="", company="", institution=[], industry="",
        genre=[], date_start="", date_end="", max_items=20, page_size=20, sort_by="relativity",
    )
    stats = collector.collect(req)
    assert stats.attempted == 2
    assert stats.ingested == 1
    assert stats.skipped == 1
    assert len(stats.failures) == 1
    assert stats.failures[0]["id"] == 1


def test_collect_respects_max_items():
    pages = [SearchResult(total_count=3, items=[
        _item(1, "/p/1.pdf"), _item(2, "/p/2.pdf"), _item(3, "/p/3.pdf"),
    ])]
    downloads = {"/p/1.pdf": b"%PDF-1", "/p/2.pdf": b"%PDF-2", "/p/3.pdf": b"%PDF-3"}
    collector = YanbaocoolCollector(
        settings=_settings(), client=FakeClient(pages, downloads),
        pipeline=FakePipeline(), store=FakeStore(),
    )
    req = SimpleNamespace(
        title_include="x", text_include="", company="", institution=[], industry="",
        genre=[], date_start="", date_end="", max_items=2, page_size=20, sort_by="relativity",
    )
    stats = collector.collect(req)
    assert stats.attempted == 2
    assert stats.ingested == 2
