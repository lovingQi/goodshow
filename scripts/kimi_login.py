"""Kimi Datasource 登录 / 凭证管理命令行脚本。

用会员账号登录一次即可缓存凭证（含 refresh_token，自动续期），
之后 goodshow 即可用会员额度直连 stock_finance_data / tianyancha 等数据源。

用法：
    source ~/rich/TradingAgents/tradingagents_env/bin/activate

    # 方式一：设备码登录（打印授权链接，浏览器打开完成授权）
    python scripts/kimi_login.py login

    # 方式二：导入本机已登录的 Kimi Code CLI 凭证
    python scripts/kimi_login.py import-local
    python scripts/kimi_login.py import-local --root ~/.kimi-code

    # 查看当前凭证状态
    python scripts/kimi_login.py status
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from invest_agent.collectors.kimi.credential_store import KimiCredentialStore  # noqa: E402
from invest_agent.collectors.kimi.oauth import DeviceAuthorization, KimiOAuthClient  # noqa: E402
from invest_agent.config import get_settings  # noqa: E402
from invest_agent.logging_config import setup_logging  # noqa: E402


def _print_prompt(auth: DeviceAuthorization) -> None:
    print("\n===== Kimi 设备码登录 =====")
    print(f"请在浏览器打开授权链接完成登录：\n  {auth.verification_uri_complete}")
    if auth.verification_uri and auth.user_code:
        print(f"（备用）访问 {auth.verification_uri} 并输入验证码：{auth.user_code}")
    print("授权完成后无需操作，本脚本会自动检测并保存凭证……\n")


def cmd_login(store: KimiCredentialStore, timeout: int) -> int:
    oauth = KimiOAuthClient(store)
    try:
        oauth.login_device_flow(timeout_seconds=timeout, on_prompt=_print_prompt)
    finally:
        oauth.close()
    print("登录成功，凭证已缓存：", store.path)
    return 0


def cmd_import_local(store: KimiCredentialStore, root: str) -> int:
    src = store.import_local(root)
    print(f"已从本机 Kimi Code 凭证导入：{src}")
    print("凭证已缓存：", store.path)
    return 0


def cmd_status(store: KimiCredentialStore) -> int:
    info = store.status()
    print("Kimi 凭证状态：")
    for key, value in info.items():
        print(f"  {key}: {value}")
    return 0


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    parser = argparse.ArgumentParser(description="Kimi Datasource 登录 / 凭证管理")
    sub = parser.add_subparsers(dest="command", required=True)

    p_login = sub.add_parser("login", help="设备码登录")
    p_login.add_argument("--timeout", type=int, default=900, help="登录等待总时长（秒）")

    p_import = sub.add_parser("import-local", help="导入本机 Kimi Code CLI 凭证")
    p_import.add_argument("--root", default="", help="Kimi Code 凭证根目录（留空自动探测）")

    sub.add_parser("status", help="查看当前凭证状态")

    args = parser.parse_args(argv)
    settings = get_settings()
    store = KimiCredentialStore(settings.kimi_credential_path_resolved)

    if args.command == "login":
        return cmd_login(store, args.timeout)
    if args.command == "import-local":
        return cmd_import_local(store, args.root)
    if args.command == "status":
        return cmd_status(store)
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
