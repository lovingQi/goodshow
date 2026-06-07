"""yanbaocool 登录态获取。

认证优先级（token 过期可自动刷新）：
1. token（缓存优先，其次 .env 的 JIANWEI_AUTH_TOKEN）：调 yanbaocool SSO 兑换接口换登录态 cookie。
2. 兑换失败且配置了见微账号密码：Playwright 无头浏览器自动登录刷新 token，写入缓存后重试兑换。
3. YANBAOCOOL_COOKIE：直接注入浏览器导出的登录态 cookie（最后回退）。
"""
from __future__ import annotations

from http.cookies import SimpleCookie

import httpx

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger

from .login import JianweiLoginError, JianweiTokenProvider
from .token_store import TokenStore

logger = get_logger(__name__)

AUTHORIZE_PATH = "/api/user/check/authorize"

_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


class YanbaocoolAuthError(RuntimeError):
    """登录态获取失败（未配置凭据 / token 过期且无法刷新 / 兑换失败）。"""


class YanbaocoolAuth:
    def __init__(
        self,
        settings: Settings | None = None,
        token_store: TokenStore | None = None,
        token_provider: JianweiTokenProvider | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.token_store = token_store or TokenStore(self.settings.token_cache_path_resolved)
        self.token_provider = token_provider or JianweiTokenProvider(self.settings)

    def build_client(self) -> httpx.Client:
        """构建已带 yanbaocool 登录态的 httpx.Client。"""
        client = self._new_client()
        try:
            self._authenticate(client)
        except Exception:
            client.close()
            raise
        return client

    def refresh_and_build_client(self) -> httpx.Client:
        """强制自动登录刷新 token 后重建已鉴权 client（供运行期鉴权失效重试用）。"""
        if not self._can_auto_login():
            raise YanbaocoolAuthError("未配置见微账号密码，无法自动刷新登录态")
        token = self._auto_login_refresh()
        client = self._new_client()
        try:
            self._exchange_token(client, token)
        except Exception:
            client.close()
            raise
        return client

    def _new_client(self) -> httpx.Client:
        base = self.settings.yanbaocool_base_url.rstrip("/")
        return httpx.Client(
            timeout=self.settings.crawler_timeout_seconds,
            follow_redirects=True,
            headers={
                "User-Agent": _DEFAULT_UA,
                "Referer": base + "/",
                "Origin": base,
            },
        )

    def _authenticate(self, client: httpx.Client) -> None:
        s = self.settings
        # 缓存优先（最新刷新的 token），其次 .env 初始种子 token
        token = self.token_store.load() or s.jianwei_auth_token

        if token:
            try:
                self._exchange_token(client, token)
                return
            except YanbaocoolAuthError as exc:
                logger.warning("现有 token 兑换失败：%s", exc)
                if self._try_refresh_and_exchange(client):
                    return
        elif self._try_refresh_and_exchange(client):
            return

        if s.yanbaocool_cookie:
            self._inject_cookie(client, s.yanbaocool_cookie)
            return

        raise YanbaocoolAuthError(
            "未配置可用登录态：请设置 JIANWEI_AUTH_TOKEN、见微账号密码（自动登录）或 YANBAOCOOL_COOKIE"
        )

    def _try_refresh_and_exchange(self, client: httpx.Client) -> bool:
        """配置了账号密码则自动登录刷新 token 并兑换；成功返回 True，否则 False。"""
        if not self._can_auto_login():
            return False
        try:
            token = self._auto_login_refresh()
            self._exchange_token(client, token)
            return True
        except (JianweiLoginError, YanbaocoolAuthError) as exc:
            logger.warning("自动登录刷新失败：%s", exc)
            return False

    def _can_auto_login(self) -> bool:
        return bool(self.settings.jianwei_phone and self.settings.jianwei_password)

    def _auto_login_refresh(self) -> str:
        logger.info("token 不可用，尝试自动登录刷新...")
        token = self.token_provider.fetch_token()
        self.token_store.save(token)
        return token

    def _exchange_token(self, client: httpx.Client, token: str) -> None:
        """用 JIANWEI_AUTH_TOKEN 调 SSO 兑换接口，使 client 获得 yanbaocool 登录 cookie。"""
        base = self.settings.yanbaocool_base_url.rstrip("/")
        resp = client.get(f"{base}{AUTHORIZE_PATH}", params={"authorization": token})
        if resp.status_code != 200:
            raise YanbaocoolAuthError(f"authtoken 兑换失败：HTTP {resp.status_code}")
        try:
            data = resp.json() or {}
        except ValueError:
            data = {}
        if not data.get("uid"):
            raise YanbaocoolAuthError("authtoken 兑换未返回有效用户（token 可能已过期）")
        logger.info("yanbaocool 登录态就绪：uid=%s", data.get("uid"))

    def _inject_cookie(self, client: httpx.Client, cookie_str: str) -> None:
        """把 'k=v; k2=v2' 形式的 cookie 注入到 yanbaocool 域。"""
        host = httpx.URL(self.settings.yanbaocool_base_url).host
        jar = SimpleCookie()
        jar.load(cookie_str)
        count = 0
        for key, morsel in jar.items():
            client.cookies.set(key, morsel.value, domain=host)
            count += 1
        if count == 0:
            raise YanbaocoolAuthError("YANBAOCOOL_COOKIE 解析为空")
        logger.info("已注入 yanbaocool cookie：%d 项", count)
