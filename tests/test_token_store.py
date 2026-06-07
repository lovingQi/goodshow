"""TokenStore 测试：读写、缺失返回 None、文件权限 0600。"""
from __future__ import annotations

import os
import stat

from invest_agent.collectors.yanbaocool.token_store import TokenStore


def test_load_missing_returns_none(tmp_path):
    store = TokenStore(str(tmp_path / "nope"))
    assert store.load() is None


def test_save_then_load_roundtrip(tmp_path):
    path = tmp_path / "tok"
    store = TokenStore(str(path))
    store.save("  ABC123+def  ")
    assert store.load() == "ABC123+def"  # 去除首尾空白


def test_save_creates_parent_and_sets_0600(tmp_path):
    path = tmp_path / "sub" / "dir" / "tok"
    store = TokenStore(str(path))
    store.save("TOKEN")
    assert path.exists()
    mode = stat.S_IMODE(os.stat(path).st_mode)
    assert mode == 0o600


def test_load_empty_file_returns_none(tmp_path):
    path = tmp_path / "tok"
    path.write_text("   \n", encoding="utf-8")
    store = TokenStore(str(path))
    assert store.load() is None
