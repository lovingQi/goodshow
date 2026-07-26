"""Kimi Code OAuth 客户端（同步 httpx）：设备码登录 + token 刷新。

移植自官方插件协议：
- 设备授权：POST {oauth_host}/api/oauth/device_authorization
- 换/刷新 token：POST {oauth_host}/api/oauth/token
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from invest_agent.collectors.kimi.credential_store import (
    KimiCredentialStore,
    TokenInfo,
    token_from_oauth_payload,
)
from invest_agent.collectors.kimi.identity import oauth_device_headers
from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

_RETRYABLE_REFRESH_STATUSES = {429, 500, 502, 503, 504}
_MIN_REFRESH_THRESHOLD_SECONDS = 300
_REFRESH_THRESHOLD_RATIO = 0.5
_DEFAULT_POLL_INTERVAL = 5


class KimiOAuthError(RuntimeError):
    """OAuth 流程异常。"""


class KimiAuthError(KimiOAuthError):
    """凭证未授权/已失效，需要重新登录。"""


@dataclass(frozen=True)
class DeviceAuthorization:
    user_code: str
    device_code: str
    verification_uri: str
    verification_uri_complete: str
    expires_in: int | None
    interval: int


class KimiOAuthClient:
    def __init__(
        self,
        store: KimiCredentialStore,
        settings: Settings | None = None,
        http: httpx.Client | None = None,
    ) -> None:
        self.store = store
        self.settings = settings or get_settings()
        self.oauth_host = self.settings.kimi_oauth_host.rstrip("/")
        self.client_id = self.settings.kimi_client_id
        self.version = self.settings.kimi_datasource_version
        self.timeout = self.settings.kimi_request_timeout_seconds
        self._owns_http = http is None
        self.http = http or httpx.Client(timeout=self.timeout, follow_redirects=True)

    def close(self) -> None:
        if self._owns_http:
            try:
                self.http.close()
            except Exception:
                pass

    def __enter__(self) -> "KimiOAuthClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- 底层 form POST ----
    def _post_form(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        device_id = self.store.get_device_id()
        headers = {
            **oauth_device_headers(device_id, self.version),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }
        resp = self.http.post(f"{self.oauth_host}{path}", data=urlencode(params), headers=headers)
        try:
            payload = resp.json()
        except ValueError:
            payload = {}
        return resp.status_code, payload if isinstance(payload, dict) else {}

    # ---- 设备码登录 ----
    def request_device_authorization(self) -> DeviceAuthorization:
        status, data = self._post_form(
            "/api/oauth/device_authorization", {"client_id": self.client_id}
        )
        if status != 200:
            raise KimiOAuthError(f"设备授权失败（HTTP {status}）：{_pick_error(data)}")
        user_code = data.get("user_code")
        device_code = data.get("device_code")
        uri_complete = data.get("verification_uri_complete")
        if not (isinstance(user_code, str) and user_code):
            raise KimiOAuthError("设备授权响应缺少 user_code")
        if not (isinstance(device_code, str) and device_code):
            raise KimiOAuthError("设备授权响应缺少 device_code")
        if not (isinstance(uri_complete, str) and uri_complete):
            raise KimiOAuthError("设备授权响应缺少 verification_uri_complete")
        verification_uri = data.get("verification_uri")
        interval = _to_int(data.get("interval")) or _DEFAULT_POLL_INTERVAL
        return DeviceAuthorization(
            user_code=user_code,
            device_code=device_code,
            verification_uri=verification_uri if isinstance(verification_uri, str) else "",
            verification_uri_complete=uri_complete,
            expires_in=_to_int(data.get("expires_in")),
            interval=interval,
        )

    def poll_device_token(self, device_code: str) -> TokenInfo | None:
        """轮询一次：返回 TokenInfo（成功）/ None（待授权）；失败抛异常。"""
        status, data = self._post_form(
            "/api/oauth/token",
            {
                "client_id": self.client_id,
                "device_code": device_code,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            },
        )
        if status == 200 and isinstance(data.get("access_token"), str):
            return token_from_oauth_payload(data, _now())
        if status >= 500:
            raise KimiOAuthError(f"轮询 token 服务端错误（HTTP {status}）：{_pick_error(data)}")
        error_code = data.get("error") if isinstance(data.get("error"), str) else "unknown_error"
        if error_code in {"authorization_pending", "slow_down"}:
            return None
        if error_code == "expired_token":
            raise KimiOAuthError("设备码已过期，请重新发起登录")
        if error_code == "access_denied":
            raise KimiAuthError("用户拒绝了授权")
        raise KimiOAuthError(f"轮询 token 失败（HTTP {status}）：{error_code} {_pick_error(data)}")

    def login_device_flow(
        self,
        timeout_seconds: int = 900,
        on_prompt=None,
    ) -> TokenInfo:
        """完整设备码登录：发起授权 → 打印链接 → 轮询直到成功/超时，并落盘凭证。"""
        auth = self.request_device_authorization()
        if on_prompt is not None:
            on_prompt(auth)
        deadline = _now() + timeout_seconds
        interval = max(1, auth.interval)
        while _now() < deadline:
            token = self.poll_device_token(auth.device_code)
            if token is not None:
                self.store.save_token(token, device_id=self.store.get_device_id())
                return token
            time.sleep(interval)
        raise KimiOAuthError("设备码登录超时，请重试")

    # ---- 刷新 ----
    def refresh_access_token(self, refresh_token: str) -> TokenInfo:
        last_error: Exception | None = None
        for attempt in range(3):
            status, data = self._post_form(
                "/api/oauth/token",
                {
                    "client_id": self.client_id,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
            )
            if status == 200 and isinstance(data.get("access_token"), str):
                return token_from_oauth_payload(data, _now())
            if status in {401, 403} or data.get("error") == "invalid_grant":
                raise KimiAuthError(_pick_error(data) or "刷新 token 未授权")
            if status in _RETRYABLE_REFRESH_STATUSES and attempt < 2:
                last_error = KimiOAuthError(_pick_error(data) or f"刷新失败（HTTP {status}）")
                time.sleep(2**attempt)
                continue
            raise KimiOAuthError(_pick_error(data) or f"刷新 token 失败（HTTP {status}）")
        raise KimiOAuthError(str(last_error or "刷新 token 失败"))

    def ensure_fresh(self, *, force: bool = False) -> str:
        """返回可用 access_token；必要时用 refresh_token 刷新并落盘。"""
        token = self.store.load_token()
        if token is None:
            raise KimiAuthError(
                "未找到有效 Kimi 凭证，请运行 `python scripts/kimi_login.py` 登录"
            )
        if not self._should_refresh(token, force):
            return token.access_token
        if not token.refresh_token:
            raise KimiAuthError("凭证缺少 refresh_token，需重新登录")
        try:
            refreshed = self.refresh_access_token(token.refresh_token)
        except KimiAuthError:
            self.store.mark_revoked()
            raise
        self.store.save_token(refreshed, device_id=self.store.get_device_id())
        return refreshed.access_token

    def _should_refresh(self, token: TokenInfo, force: bool) -> bool:
        if force:
            return True
        if token.expires_at == 0:
            return False
        threshold = max(_MIN_REFRESH_THRESHOLD_SECONDS, token.expires_in * _REFRESH_THRESHOLD_RATIO)
        return token.expires_at - _now() < threshold


def _pick_error(data: dict[str, Any]) -> str:
    for key in ("message", "error_description", "error", "detail"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    return "unknown"


def _to_int(value: Any) -> int | None:
    try:
        result = int(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def _now() -> int:
    return int(time.time())
