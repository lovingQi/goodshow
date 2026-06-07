"""akshare 通用工具：代码 ↔ 交易所前缀、日期规整。"""
from __future__ import annotations


def to_sina_symbol(code: str) -> str:
    """'600519' -> 'sh600519'；'000001' -> 'sz000001'；'830xxx/8/4' -> 'bj...'。"""
    code = (code or "").strip()
    if len(code) != 6 or not code.isdigit():
        return code
    if code[0] in ("6", "9") or code.startswith("688") or code.startswith("605"):
        return "sh" + code
    if code[0] in ("0", "3", "2"):
        return "sz" + code
    if code[0] in ("4", "8"):
        return "bj" + code
    return "sh" + code


def market_of(code: str) -> str:
    """沪/深/北，用于部分 akshare 接口。"""
    s = to_sina_symbol(code)
    return s[:2]  # sh / sz / bj


def norm_date(value) -> str:
    """datetime.date / 'YYYY-MM-DD' / 'YYYYMMDD' -> 'YYYYMMDD'。"""
    if value is None:
        return ""
    s = str(value)
    if "-" in s:
        s = s.split(" ")[0].replace("-", "")
    return s[:8]
