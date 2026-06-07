"""见微数据自动登录：用 Playwright 无头浏览器跑通真实登录流程，取回 JIANWEI_AUTH_TOKEN。

流程（已实测）：
1. 打开 jianweidata 登录页，账号密码登录（前端加密由真实页面完成）。
2. 登录成功后，jianweidata 在自身 localStorage 写入 `token`（URL 编码）。
3. URL 解码该值即为 yanbaocool 的 JIANWEI_AUTH_TOKEN（同一 token，仅编码不同），
   也即 collector SSO 兑换接口所需的 authorization 值，直接返回。

说明：yanbaocool 的 JIANWEI_AUTH_TOKEN 是通过"研究报告"跳转链接以 URL 参数传入的，
直接导航 yanbaocool 主页不会写入；而 jianweidata 的 `token` 解码后与之等价，取此更稳。
"""
from __future__ import annotations

import urllib.parse

from invest_agent.config import Settings, get_settings
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

JIANWEI_LOGIN_URL = "https://www.jianweidata.com/SearchMainFiling"


class JianweiLoginError(RuntimeError):
    """自动登录失败（未配置账号 / 未安装 playwright / 登录超时 / 验证码拦截等）。"""


class JianweiTokenProvider:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def fetch_token(self) -> str:
        s = self.settings
        if not s.jianwei_phone or not s.jianwei_password:
            raise JianweiLoginError(
                "未配置 JIANWEI_PHONE / JIANWEI_PASSWORD，无法自动登录刷新 token"
            )
        try:
            from playwright.sync_api import TimeoutError as PWTimeout
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover - 依赖缺失路径
            raise JianweiLoginError(
                "未安装 playwright，无法自动登录；"
                "请先 `pip install playwright` 并 `playwright install chromium`"
            ) from exc

        timeout_ms = int(s.jianwei_login_timeout_seconds * 1000)
        logger.info("启动无头浏览器自动登录见微数据（headless=%s）", s.jianwei_login_headless)
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=s.jianwei_login_headless)
            try:
                context = browser.new_context()
                page = context.new_page()
                page.goto(JIANWEI_LOGIN_URL, wait_until="domcontentloaded", timeout=timeout_ms)

                try:
                    self._open_login_modal(page, timeout_ms)
                    page.fill("#username", s.jianwei_phone)
                    page.fill("#password", s.jianwei_password)
                    page.click("#login button.btn-default.pull-left")
                    encoded = self._wait_token(page, timeout_ms)
                except PWTimeout as exc:
                    raise JianweiLoginError(
                        "见微数据登录超时（账号密码错误 / 触发验证码 / 网络异常），无法自动刷新 token"
                    ) from exc
            finally:
                browser.close()

        token = urllib.parse.unquote(encoded) if encoded else ""
        if not token:
            raise JianweiLoginError("自动登录取到的 token 为空")
        logger.info("自动登录成功，已获取新的 JIANWEI_AUTH_TOKEN（长度 %d）", len(token))
        return token

    def _open_login_modal(self, page, timeout_ms: int) -> None:
        """确保登录弹窗可见：优先等待，未出现则用页面自带 jQuery 主动弹出。"""
        try:
            page.wait_for_selector("#username", state="visible", timeout=4000)
            return
        except Exception:
            pass
        page.evaluate(
            "() => { if (window.jQuery && jQuery('#modal_login').length) "
            "{ jQuery('#modal_login').modal('show'); } }"
        )
        page.wait_for_selector("#username", state="visible", timeout=timeout_ms)

    @staticmethod
    def _wait_token(page, timeout_ms: int) -> str:
        """登录成功判据：jianweidata 在 localStorage 写入 `token`（URL 编码）。"""
        page.wait_for_function(
            "() => { const t = localStorage.getItem('token'); return !!t && t.length > 20; }",
            timeout=timeout_ms,
        )
        return page.evaluate("() => localStorage.getItem('token')")
