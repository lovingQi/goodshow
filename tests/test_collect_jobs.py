"""采集任务注册表 + collect 进度回调测试（纯 mock，无 DB / 无网络 / 无浏览器）。"""
from __future__ import annotations

from types import SimpleNamespace

from invest_agent.collectors.yanbaocool.collector import YanbaocoolCollector
from invest_agent.collectors.yanbaocool.jobs import JobRegistry
from invest_agent.collectors.yanbaocool.models import ReportItem, SearchResult
from invest_agent.ingestion.pipeline import IngestResult


# ---------------- JobRegistry ----------------
def test_job_registry_lifecycle():
    reg = JobRegistry()
    jid = reg.create()
    assert reg.get(jid) is not None
    assert reg.snapshot(jid)["status"] == "running"

    reg.update(jid, status="done", ingested=3, failures=[{"id": 1, "error": "x"}])
    snap = reg.snapshot(jid)
    assert snap["status"] == "done"
    assert snap["ingested"] == 3
    assert snap["failures"] == [{"id": 1, "error": "x"}]
    assert snap["job_id"] == jid


def test_job_registry_unknown_id():
    reg = JobRegistry()
    assert reg.get("nope") is None
    assert reg.snapshot("nope") is None
    reg.update("nope", status="done")  # 不应抛错


# ---------------- collect 进度回调 ----------------
class FakeClient:
    def __init__(self, pages, downloads):
        self.pages = pages
        self.downloads = downloads

    def search(self, **kw) -> SearchResult:
        idx = kw.get("page_num", 1) - 1
        if idx < len(self.pages):
            return self.pages[idx]
        total = self.pages[0].total_count if self.pages else 0
        return SearchResult(total_count=total, items=[])

    def download_pdf(self, link: str) -> bytes:
        return self.downloads[link]


class FakeStore:
    def save_bytes(self, filename: str, data: bytes) -> tuple[str, str]:
        import hashlib
        return f"/tmp/{filename}", hashlib.sha256(data).hexdigest()


class FakePipeline:
    def ingest(self, file_path, content_hash, title="", industry="",
               publish_time="", source="upload") -> IngestResult:
        return IngestResult(document_id=1, chunk_count=1, reused=False)


def _settings():
    return SimpleNamespace(
        crawler_max_items=50,
        crawler_rate_limit_seconds=0,
        yanbaocool_base_url="https://yanbaocool.com",
    )


def _item(i, link):
    return ReportItem(id=i, date="2026/06/04", title=f"T{i}",
                      institution="国金证券", link=link)


def test_collect_emits_progress():
    pages = [SearchResult(total_count=2, items=[_item(1, "/p/1.pdf"), _item(2, "/p/2.pdf")])]
    downloads = {"/p/1.pdf": b"%PDF-1", "/p/2.pdf": b"%PDF-2"}
    collector = YanbaocoolCollector(
        settings=_settings(), client=FakeClient(pages, downloads),
        pipeline=FakePipeline(), store=FakeStore(),
    )
    req = SimpleNamespace(
        title_include="x", text_include="", company="", institution=[], industry="新能源",
        genre=[], date_start="", date_end="", max_items=20, page_size=20, sort_by="relativity",
    )

    events: list[dict] = []
    stats = collector.collect(req, on_progress=lambda u: events.append(u))

    # 1) 首页搜索后有一次含 matched/total 的回调
    matched_events = [e for e in events if "matched" in e and "total" in e]
    assert matched_events and matched_events[0]["matched"] == 2
    assert matched_events[0]["total"] == 2

    # 2) 每篇处理前有 current_title 回调
    titles = [e["current_title"] for e in events if "current_title" in e]
    assert titles == ["T1", "T2"]

    # 3) 每篇处理后有累计计数回调，最终累计与 stats 一致
    counted = [e for e in events if "attempted" in e and "ingested" in e]
    assert counted[-1]["attempted"] == 2
    assert counted[-1]["ingested"] == 2
    assert stats.ingested == 2
