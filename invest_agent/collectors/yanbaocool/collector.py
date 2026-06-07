"""yanbaocool 采集编排：检索 → 下载 PDF → 落盘 → 复用入库流水线。

复用现有 LocalObjectStore 与 IngestionPipeline，不重复造轮子。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, TypeVar

import httpx

from invest_agent.collectors.yanbaocool.auth import YanbaocoolAuth
from invest_agent.collectors.yanbaocool.client import YanbaocoolClient
from invest_agent.collectors.yanbaocool.models import SearchResult
from invest_agent.config import Settings, get_settings
from invest_agent.ingestion.pipeline import IngestionPipeline
from invest_agent.logging_config import get_logger
from invest_agent.storage.object_store import LocalObjectStore

if TYPE_CHECKING:
    from invest_agent.schemas.collect import CollectRequest

logger = get_logger(__name__)

_FILENAME_SANITIZE = re.compile(r'[\\/:*?"<>|\r\n\t]+')

T = TypeVar("T")


@dataclass
class CollectStats:
    matched: int = 0       # 命中总数（检索 totalCount）
    attempted: int = 0     # 实际尝试下载数
    ingested: int = 0      # 新入库
    skipped: int = 0       # 去重/失败跳过
    failures: list[dict] = field(default_factory=list)


class YanbaocoolCollector:
    def __init__(
        self,
        settings: Settings | None = None,
        client: YanbaocoolClient | None = None,
        pipeline: IngestionPipeline | None = None,
        store: LocalObjectStore | None = None,
        auth: YanbaocoolAuth | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._injected_client = client is not None
        self._auth = auth
        self.pipeline = pipeline or IngestionPipeline()
        self.store = store or LocalObjectStore()

    def _get_auth(self) -> YanbaocoolAuth:
        # 懒构造：注入了现成 client 的场景（如测试）无需鉴权依赖
        if self._auth is None:
            self._auth = YanbaocoolAuth(self.settings)
        return self._auth

    def _get_client(self) -> YanbaocoolClient:
        if self._client is None:
            http = self._get_auth().build_client()
            self._client = YanbaocoolClient(http, self.settings.yanbaocool_base_url)
        return self._client

    def _refresh_client(self) -> YanbaocoolClient:
        """登录态失效时自动登录刷新并重建 client。"""
        logger.info("登录态失效，自动登录刷新...")
        if self._client is not None:
            try:
                self._client.http.close()
            except Exception:
                pass
        http = self._get_auth().refresh_and_build_client()
        self._client = YanbaocoolClient(http, self.settings.yanbaocool_base_url)
        return self._client

    def _with_auth_retry(self, fn: Callable[[YanbaocoolClient], T]) -> T:
        """运行 fn(client)；遇 HTTP 401/403（鉴权失效）则自动登录刷新重建 client 重试一次。"""
        client = self._get_client()
        try:
            return fn(client)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (401, 403) or self._injected_client:
                raise
            logger.warning("操作遇到 HTTP %s，鉴权疑似失效", exc.response.status_code)
        client = self._refresh_client()
        return fn(client)

    def preview(self, req: "CollectRequest") -> SearchResult:
        """仅检索、不下载，返回命中列表供研究员确认。"""
        return self._with_auth_retry(
            lambda c: c.search(
                title_include=req.title_include,
                text_include=req.text_include,
                company=req.company,
                institution=req.institution or None,
                genre=req.genre or None,
                date_start=req.date_start,
                date_end=req.date_end,
                page_num=1,
                page_size=req.page_size,
                sort_by=req.sort_by,
            )
        )

    def collect(
        self,
        req: "CollectRequest",
        on_progress: Callable[[dict], None] | None = None,
    ) -> CollectStats:
        """检索 → 逐条下载入库。限速、按 yanbaocool id 去重、单篇失败不中断。

        on_progress：可选进度回调，每次收到一个字段字典（如 matched/total/
        current_title/attempted/ingested/skipped/failures），用于异步任务实时上报。
        """
        def _emit(**kw) -> None:
            if on_progress is not None:
                on_progress(kw)

        stats = CollectStats()
        max_items = min(req.max_items, self.settings.crawler_max_items)
        seen_ids: set[int] = set()
        page = 1
        first_page = True

        while stats.attempted < max_items:
            result = self._with_auth_retry(
                lambda c, pg=page: c.search(
                    title_include=req.title_include,
                    text_include=req.text_include,
                    company=req.company,
                    institution=req.institution or None,
                    genre=req.genre or None,
                    date_start=req.date_start,
                    date_end=req.date_end,
                    page_num=pg,
                    page_size=req.page_size,
                    sort_by=req.sort_by,
                )
            )
            stats.matched = result.total_count
            if first_page:
                first_page = False
                _emit(matched=result.total_count, total=min(max_items, result.total_count))
            if not result.items:
                break

            for item in result.items:
                if stats.attempted >= max_items:
                    break
                if item.id in seen_ids:
                    continue
                seen_ids.add(item.id)
                stats.attempted += 1
                _emit(current_title=item.title)
                try:
                    data = self._with_auth_retry(
                        lambda c, ln=item.link: c.download_pdf(ln)
                    )
                    path, content_hash = self.store.save_bytes(self._make_filename(item), data)
                    res = self.pipeline.ingest(
                        file_path=path,
                        content_hash=content_hash,
                        title=item.title,
                        industry=req.industry or item.institution,
                        publish_time=item.date,
                        source="yanbaocool",
                    )
                    if res.reused:
                        stats.skipped += 1
                    else:
                        stats.ingested += 1
                except Exception as exc:  # 单篇失败不影响整体
                    stats.skipped += 1
                    stats.failures.append(
                        {"id": item.id, "title": item.title, "error": str(exc)}
                    )
                    logger.warning("采集失败 id=%s：%s", item.id, exc)
                _emit(
                    attempted=stats.attempted,
                    ingested=stats.ingested,
                    skipped=stats.skipped,
                    failures=list(stats.failures),
                )
                time.sleep(self.settings.crawler_rate_limit_seconds)

            if page * req.page_size >= result.total_count:
                break
            page += 1

        logger.info(
            "采集完成：matched=%d attempted=%d ingested=%d skipped=%d",
            stats.matched, stats.attempted, stats.ingested, stats.skipped,
        )
        return stats

    @staticmethod
    def _make_filename(item) -> str:
        safe_title = _FILENAME_SANITIZE.sub("_", item.title).strip()[:80] or "report"
        return f"yanbaocool_{item.id}_{safe_title}.pdf"
