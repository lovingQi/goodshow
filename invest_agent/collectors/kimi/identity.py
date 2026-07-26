"""Kimi 请求所需的设备身份头（X-Msh-*）。

移植自官方插件协议（同步版）。datasource 与 oauth 端点均校验这组头。
"""
from __future__ import annotations

import os
import platform
import socket
from uuid import uuid4

_OAUTH_PLATFORM = "kimi_code_cli"
_DATASOURCE_PLATFORM = "kimi-code-cli"


def new_device_id() -> str:
    return str(uuid4())


def _ascii_header(value: object, fallback: str = "unknown") -> str:
    cleaned = "".join(ch for ch in str(value) if 0x20 <= ord(ch) <= 0x7E).strip()
    return cleaned or fallback


def _device_name() -> str:
    return _ascii_header(socket.gethostname())


def _device_model() -> str:
    system = platform.system() or platform.platform() or "unknown"
    release = platform.release()
    machine = platform.machine()
    if system == "Darwin":
        return _ascii_header(f"macOS {release} {machine}")
    if system == "Windows":
        return _ascii_header(f"Windows {release} {machine}")
    return _ascii_header(f"{system} {release} {machine}")


def _device_os_version() -> str:
    return _ascii_header(platform.release(), "unknown")


def oauth_device_headers(device_id: str, version: str) -> dict[str, str]:
    return {
        "X-Msh-Platform": _OAUTH_PLATFORM,
        "X-Msh-Version": _ascii_header(version),
        "X-Msh-Device-Name": _device_name(),
        "X-Msh-Device-Model": _device_model(),
        "X-Msh-Os-Version": _device_os_version(),
        "X-Msh-Device-Id": _ascii_header(device_id),
    }


def datasource_headers(token: str, device_id: str, version: str) -> dict[str, str]:
    env = os.environ
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-Msh-Tool-Call-Id": str(uuid4()),
        "X-Msh-Platform": _ascii_header(env.get("KIMI_MSH_PLATFORM", _DATASOURCE_PLATFORM)),
        "X-Msh-Version": _ascii_header(env.get("KIMI_MSH_VERSION", version)),
        "X-Msh-Device-Name": _device_name(),
        "X-Msh-Device-Model": _device_model(),
        "X-Msh-Os-Version": _device_os_version(),
        "X-Msh-Device-Id": _ascii_header(env.get("KIMI_MSH_DEVICE_ID", device_id)),
        "User-Agent": f"kimi-datasource/{version}",
    }
