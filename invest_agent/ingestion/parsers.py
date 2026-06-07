"""多格式文档解析：按扩展名路由到对应解析器，统一抽取为纯文本。

首期支持：PDF(.pdf) / Word(.docx) / 纯文本(.txt,.md) / HTML(.html,.htm)。
"""
from __future__ import annotations

from pathlib import Path


class UnsupportedFormatError(ValueError):
    """不支持的文件格式。"""


def parse_pdf(path: str) -> str:
    import fitz  # PyMuPDF

    parts: list[str] = []
    with fitz.open(path) as doc:
        for page in doc:
            parts.append(page.get_text("text"))
    return "\n".join(parts)


def parse_docx(path: str) -> str:
    from docx import Document

    doc = Document(path)
    parts = [p.text for p in doc.paragraphs]
    # 表格内容也抽取出来
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text for cell in row.cells]
            parts.append(" | ".join(cells))
    return "\n".join(parts)


def parse_text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="ignore")


def parse_html(path: str) -> str:
    from bs4 import BeautifulSoup

    html = Path(path).read_text(encoding="utf-8", errors="ignore")
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return soup.get_text(separator="\n")


_PARSERS = {
    ".pdf": parse_pdf,
    ".docx": parse_docx,
    ".txt": parse_text,
    ".md": parse_text,
    ".html": parse_html,
    ".htm": parse_html,
}


def supported_extensions() -> list[str]:
    return sorted(_PARSERS.keys())


def parse(path: str) -> str:
    """按扩展名解析文件为纯文本。"""
    suffix = Path(path).suffix.lower()
    parser = _PARSERS.get(suffix)
    if parser is None:
        raise UnsupportedFormatError(
            f"暂不支持的格式：{suffix}（支持：{', '.join(supported_extensions())}）"
        )
    return parser(path)
