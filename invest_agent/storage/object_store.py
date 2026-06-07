"""原始文件存储（首期：本地文件系统；预留 MinIO 切换接口）。"""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from invest_agent.config import get_settings


class LocalObjectStore:
    """把上传的原始文件落到本地目录，返回存储路径与内容哈希。"""

    def __init__(self, base_dir: str | None = None) -> None:
        settings = get_settings()
        self.base_dir = Path(base_dir or settings.raw_file_dir_resolved)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def compute_hash(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def save_bytes(self, filename: str, data: bytes) -> tuple[str, str]:
        """保存字节内容。返回 (存储路径, content_hash)。

        以内容哈希为前缀避免重名覆盖，同时保留原始扩展名。
        """
        content_hash = self.compute_hash(data)
        suffix = Path(filename).suffix
        safe_name = f"{content_hash[:16]}_{Path(filename).name}"
        dest = self.base_dir / safe_name
        if not dest.exists():
            dest.write_bytes(data)
        return str(dest), content_hash

    def save_file(self, src_path: str) -> tuple[str, str]:
        """从已有文件路径导入。返回 (存储路径, content_hash)。"""
        data = Path(src_path).read_bytes()
        content_hash = self.compute_hash(data)
        suffix = Path(src_path).suffix
        safe_name = f"{content_hash[:16]}_{Path(src_path).name}"
        dest = self.base_dir / safe_name
        if not dest.exists():
            shutil.copy2(src_path, dest)
        return str(dest), content_hash
