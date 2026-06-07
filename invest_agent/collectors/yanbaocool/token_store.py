"""见微 authtoken 的本地缓存（避免每次都重新登录）。"""
from __future__ import annotations

import os
from pathlib import Path

from invest_agent.logging_config import get_logger

logger = get_logger(__name__)


class TokenStore:
    def __init__(self, path: str) -> None:
        self.path = Path(path)

    def load(self) -> str | None:
        try:
            token = self.path.read_text(encoding="utf-8").strip()
        except (FileNotFoundError, OSError):
            return None
        return token or None

    def save(self, token: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(token.strip(), encoding="utf-8")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
        logger.info("已缓存见微 authtoken：%s", self.path)
