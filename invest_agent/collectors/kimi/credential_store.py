"""Kimi Code OAuth 凭证的本地缓存（单账号，JSON 文件）。

结构与官方 Kimi Code `credentials/kimi-code.json` 兼容，因此支持
从本机已登录的 Kimi Code CLI 直接导入凭证（import_local）。
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping

from invest_agent.logging_config import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class TokenInfo:
    access_token: str
    refresh_token: str
    expires_at: int
    expires_in: int
    token_type: str = "Bearer"
    scope: str = ""


def token_from_oauth_payload(payload: Mapping[str, Any], now: int) -> TokenInfo:
    access_token = payload.get("access_token")
    refresh_token = payload.get("refresh_token")
    if not isinstance(access_token, str) or not access_token:
        raise ValueError("OAuth 响应缺少 access_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        raise ValueError("OAuth 响应缺少 refresh_token")
    try:
        expires_in = int(payload.get("expires_in"))
    except (TypeError, ValueError):
        expires_in = 0
    if expires_in <= 0:
        raise ValueError("OAuth 响应缺少或非法的 expires_in")
    token_type = payload.get("token_type")
    scope = payload.get("scope")
    return TokenInfo(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=now + expires_in,
        expires_in=expires_in,
        token_type=token_type if isinstance(token_type, str) and token_type else "Bearer",
        scope=scope if isinstance(scope, str) else "",
    )


def token_from_credentials(credentials: Mapping[str, Any]) -> TokenInfo | None:
    if credentials.get("status") == "revoked":
        return None
    access_token = credentials.get("access_token")
    refresh_token = credentials.get("refresh_token")
    if not isinstance(access_token, str) or not access_token:
        return None
    if not isinstance(refresh_token, str) or not refresh_token:
        return None
    expires_at = credentials.get("expires_at")
    expires_in = credentials.get("expires_in")
    expires_at = int(expires_at) if isinstance(expires_at, (int, float)) else 0
    expires_in = int(expires_in) if isinstance(expires_in, (int, float)) else 0
    token_type = credentials.get("token_type")
    scope = credentials.get("scope")
    return TokenInfo(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        expires_in=expires_in,
        token_type=token_type if isinstance(token_type, str) and token_type else "Bearer",
        scope=scope if isinstance(scope, str) else "",
    )


def _local_credential_roots() -> list[Path]:
    """按官方顺序枚举可能存放 Kimi Code 凭证的目录。"""
    roots: list[Path] = []
    for env_key in ("KIMI_CODE_HOME", "KIMI_HOME"):
        raw = os.environ.get(env_key)
        if raw:
            roots.append(Path(raw).expanduser())
    home = Path.home()
    roots.append(home / ".kimi-code")
    roots.append(home / "Library" / "Application Support" / "kimi-code")
    roots.append(home / "Library" / "Application Support" / "Kimi Code")
    for env_key in ("APPDATA", "LOCALAPPDATA"):
        raw = os.environ.get(env_key)
        if raw:
            roots.append(Path(raw) / "kimi-code")
            roots.append(Path(raw) / "Kimi Code")
    roots.append(home / ".kimi-code")
    return roots


class KimiCredentialStore:
    def __init__(self, path: str) -> None:
        self.path = Path(path)

    # ---- 底层读写 ----
    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    # ---- 设备 ID ----
    def get_device_id(self) -> str:
        data = self._read()
        existing = data.get("device_id")
        if isinstance(existing, str) and existing.strip():
            return existing.strip()
        from invest_agent.collectors.kimi.identity import new_device_id

        device_id = new_device_id()
        data["device_id"] = device_id
        self._write(data)
        return device_id

    def save_device_id(self, device_id: str) -> None:
        cleaned = str(device_id).strip()
        if not cleaned:
            return
        data = self._read()
        data["device_id"] = cleaned
        self._write(data)

    # ---- token ----
    def load_token(self) -> TokenInfo | None:
        return token_from_credentials(self._read())

    def save_token(self, token: TokenInfo, *, device_id: str | None = None) -> None:
        data = self._read()
        payload = asdict(token)
        payload["status"] = "valid"
        payload["updated_at"] = int(time.time())
        if device_id:
            payload["device_id"] = device_id
        elif data.get("device_id"):
            payload["device_id"] = data["device_id"]
        self._write(payload)
        logger.info("已缓存 Kimi 凭证：%s", self.path)

    def mark_revoked(self) -> None:
        data = self._read()
        if not data:
            return
        data["status"] = "revoked"
        data["updated_at"] = int(time.time())
        self._write(data)

    # ---- 本机 Kimi Code 凭证导入 ----
    def import_local(self, root: str = "") -> str:
        """从本机 Kimi Code CLI 凭证导入。返回来源路径。"""
        candidates = [Path(root).expanduser()] if root else _local_credential_roots()
        for base in candidates:
            cred_path = base / "credentials" / "kimi-code.json"
            if not cred_path.exists():
                continue
            data = json.loads(cred_path.read_text(encoding="utf-8"))
            token = token_from_credentials(data) if isinstance(data, dict) else None
            if token is None:
                raise ValueError(f"{cred_path} 缺少可用 access_token / refresh_token")
            device_id_path = base / "device_id"
            device_id = None
            if device_id_path.exists():
                device_id = device_id_path.read_text(encoding="utf-8").strip() or None
            self.save_token(token, device_id=device_id or self.get_device_id())
            return str(cred_path)
        raise FileNotFoundError(
            "未找到本机 Kimi Code 凭证（credentials/kimi-code.json）。"
            "请先用 Kimi Code CLI 登录，或运行设备码登录。"
        )

    def status(self) -> dict[str, Any]:
        data = self._read()
        token = token_from_credentials(data)
        remaining = 0
        if token and token.expires_at:
            remaining = max(0, int(token.expires_at - time.time()))
        return {
            "exists": bool(data),
            "status": data.get("status", "none"),
            "has_token": token is not None,
            "expires_at": data.get("expires_at", 0),
            "remaining_seconds": remaining,
            "device_id": data.get("device_id", ""),
        }
