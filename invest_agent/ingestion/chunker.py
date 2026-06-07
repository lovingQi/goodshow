"""语义分块：优先按段落聚合到目标长度，超长段落按字符切分，块间带 overlap。

首期面向中文研报：以"段落（空行分隔）"为基本单位聚合，保留近似 section 提示。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TextChunk:
    text: str
    chunk_index: int
    section: str = ""
    keywords: str = ""


def _split_paragraphs(text: str) -> list[str]:
    paras = [p.strip() for p in text.split("\n\n")]
    return [p for p in paras if p]


def _hard_split(paragraph: str, size: int, overlap: int) -> list[str]:
    """对超长段落按字符窗口切分（带 overlap）。"""
    pieces: list[str] = []
    start = 0
    step = max(1, size - overlap)
    while start < len(paragraph):
        pieces.append(paragraph[start : start + size])
        start += step
    return pieces


def chunk_text(
    text: str,
    chunk_size: int = 800,
    chunk_overlap: int = 120,
) -> list[TextChunk]:
    """把清洗后的文本切成若干块。

    策略：累积段落直到接近 chunk_size；遇到超长段落先 hard split。
    相邻块之间用尾部 overlap 字符衔接，降低"切断语义"的风险。
    """
    if not text:
        return []

    paragraphs = _split_paragraphs(text)
    raw_pieces: list[str] = []
    buffer = ""

    for para in paragraphs:
        if len(para) > chunk_size:
            if buffer:
                raw_pieces.append(buffer)
                buffer = ""
            raw_pieces.extend(_hard_split(para, chunk_size, chunk_overlap))
            continue
        if len(buffer) + len(para) + 1 <= chunk_size:
            buffer = f"{buffer}\n{para}" if buffer else para
        else:
            if buffer:
                raw_pieces.append(buffer)
            buffer = para
    if buffer:
        raw_pieces.append(buffer)

    # 应用块间 overlap（用前一块尾部补到当前块头部）
    chunks: list[TextChunk] = []
    prev_tail = ""
    for idx, piece in enumerate(raw_pieces):
        body = (prev_tail + piece) if prev_tail else piece
        chunks.append(TextChunk(text=body, chunk_index=idx))
        prev_tail = piece[-chunk_overlap:] if chunk_overlap > 0 else ""

    return chunks
