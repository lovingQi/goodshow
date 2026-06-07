"""文本清洗：去除多余空白、控制字符，规范换行。"""
from __future__ import annotations

import re

_MULTI_BLANKLINE = re.compile(r"\n{3,}")
_TRAILING_SPACE = re.compile(r"[ \t]+\n")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def clean(text: str) -> str:
    if not text:
        return ""
    text = _CONTROL_CHARS.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _TRAILING_SPACE.sub("\n", text)
    text = _MULTI_BLANKLINE.sub("\n\n", text)
    return text.strip()
