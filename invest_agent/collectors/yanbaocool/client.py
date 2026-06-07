"""yanbaocool API 客户端：检索与 PDF 下载。

依据实测接口：
- 检索：POST /api/search/research_report_title_and_text/fuzzy
- 下载：GET {link}（检索结果直接给出相对路径）
- 身份：GET /api/user/basic_info（role != "Vistor" 即已登录）
"""
from __future__ import annotations

import httpx

from invest_agent.collectors.yanbaocool.models import ReportItem, SearchResult
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

SEARCH_PATH = "/api/search/research_report_title_and_text/fuzzy"
BASIC_INFO_PATH = "/api/user/basic_info"


class YanbaocoolDownloadError(RuntimeError):
    """下载未返回 PDF（如会员墙、登录失效返回 HTML）。"""


class YanbaocoolClient:
    def __init__(self, http: httpx.Client, base_url: str) -> None:
        self.http = http
        self.base_url = base_url.rstrip("/")

    def is_logged_in(self) -> bool:
        """role != 'Vistor' 视为已登录。"""
        resp = self.http.get(f"{self.base_url}{BASIC_INFO_PATH}")
        if resp.status_code != 200:
            return False
        try:
            role = (resp.json() or {}).get("role", "Vistor")
        except ValueError:
            return False
        return role != "Vistor"

    def search(
        self,
        *,
        title_include: str = "",
        text_include: str = "",
        company: str = "",
        genre: list[str] | None = None,
        category: list[str] | None = None,
        institution: list[str] | None = None,
        industry: list[str] | None = None,
        date_start: str = "",
        date_end: str = "",
        page_num: int = 1,
        page_size: int = 20,
        sort_by: str = "relativity",
    ) -> SearchResult:
        """检索研报。返回 total_count 与本页 ReportItem 列表。"""
        date_block: dict[str, str] = {}
        if date_start:
            date_block["start"] = date_start
        if date_end:
            date_block["end"] = date_end

        body = {
            "company": company,
            "title": {"include": title_include, "exclude": ""},
            "text": {"include": text_include, "exclude": ""},
            "date": date_block,
            "genre": genre or [],
            "category": category or [],
            "institution": institution or [],
            "industry": industry or [],
            "pdfSize": {},
            "pageNum": page_num,
            "pageSize": page_size,
            "sortBy": sort_by,
        }
        resp = self.http.post(f"{self.base_url}{SEARCH_PATH}", json=body)
        resp.raise_for_status()
        data = resp.json() or {}
        items = [
            ReportItem(
                id=int(it.get("id", 0)),
                date=str(it.get("date", "")),
                title=str(it.get("title", "")),
                institution=str(it.get("institution", "")),
                link=str(it.get("link", "")),
            )
            for it in (data.get("pageItems") or [])
        ]
        return SearchResult(total_count=int(data.get("totalCount", 0)), items=items)

    def download_pdf(self, link: str) -> bytes:
        """下载单篇 PDF。校验 content-type 为 PDF，否则抛 YanbaocoolDownloadError。"""
        url = link if link.startswith("http") else f"{self.base_url}{link}"
        resp = self.http.get(url)
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "").lower()
        if "pdf" not in content_type and "octet-stream" not in content_type:
            raise YanbaocoolDownloadError(
                f"下载未返回 PDF（content-type={content_type or '未知'}），可能受会员限制或登录失效"
            )
        return resp.content
