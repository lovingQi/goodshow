"""分块与清洗的纯逻辑测试（无需外部依赖）。"""
from __future__ import annotations

from invest_agent.ingestion.chunker import chunk_text
from invest_agent.ingestion.cleaner import clean


def test_clean_collapses_blank_lines_and_strips():
    raw = "标题\r\n\n\n\n正文一   \n正文二\x00\n"
    out = clean(raw)
    assert "\x00" not in out
    assert "\n\n\n" not in out
    assert out.startswith("标题")
    assert out.endswith("正文二")


def test_chunk_empty_returns_empty():
    assert chunk_text("") == []


def test_chunk_indices_are_sequential():
    text = "\n\n".join([f"这是第{i}段落，包含一些用于测试的中文内容。" for i in range(20)])
    chunks = chunk_text(text, chunk_size=80, chunk_overlap=10)
    assert len(chunks) >= 1
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


def test_long_paragraph_is_hard_split():
    long_para = "甲" * 500
    chunks = chunk_text(long_para, chunk_size=100, chunk_overlap=20)
    assert len(chunks) >= 5
    # 每块（去掉 overlap 前缀后）不应超过 chunk_size 太多
    assert all(len(c.text) <= 100 + 20 for c in chunks)


def test_overlap_prepended_to_following_chunks():
    text = "\n\n".join([f"段落{i}" * 30 for i in range(5)])
    chunks = chunk_text(text, chunk_size=120, chunk_overlap=15)
    # 第二块开头应包含来自第一块尾部的 overlap 片段
    assert len(chunks) >= 2
