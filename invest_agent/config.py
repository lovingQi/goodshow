"""全局配置：从环境变量 / .env 加载（pydantic-settings）。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录（goodshow/），用于把相对路径锚定到固定位置
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- LLM（生成）----
    llm_provider: str = "deepseek"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_chat_model: str = "deepseek-chat"
    llm_temperature: float = 0.2
    llm_max_tokens: int = 4096

    # ---- Embedding ----
    embedding_api_key: str = ""
    embedding_base_url: str = ""
    embedding_model: str = "text-embedding-v3"
    embedding_dim: int = 1024

    # ---- 向量库 ----
    # 注意：环境键用 MILVUS_LITE_URI 而非 MILVUS_URI —— pymilvus 3.x 会在 import 期
    # 自动读取 .env 的 MILVUS_URI 并按远程地址校验，Lite 本地 .db 路径会导致其崩溃。
    milvus_uri: str = Field("./data/milvus_lite.db", validation_alias="MILVUS_LITE_URI")
    milvus_collection: str = "invest_chunks"

    # ---- 关系库 ----
    db_dsn: str = "sqlite:///./data/app.db"

    # ---- 原始文件存储 ----
    raw_file_dir: str = "./data/raw_files"

    # ---- 合规开关（A-03）----
    data_egress_mode: str = "cloud"  # cloud / masked / local

    # ---- 采集：yanbaocool ----
    # 认证优先级：缓存/配置的 jianwei_auth_token（兑换 cookie）> jianwei_phone/password
    # 自动登录刷新 token（Playwright 无头浏览器，token 过期时自动重登）> yanbaocool_cookie（直接注入回退）。
    yanbaocool_base_url: str = "https://yanbaocool.com"
    jianwei_base_url: str = "https://www.jianweidata.com"
    jianwei_auth_token: str = ""      # 见微 localStorage 的 JIANWEI_AUTH_TOKEN，换取 yanbaocool 登录态
    yanbaocool_cookie: str = ""       # 回退：手动导出的 yanbaocool 登录态 cookie
    jianwei_phone: str = ""           # 自动登录（Playwright）账号
    jianwei_password: str = ""
    jianwei_login_headless: bool = True
    jianwei_login_timeout_seconds: float = 25.0
    token_cache_path: str = "./data/.jianwei_token"
    crawler_rate_limit_seconds: float = 2.0
    crawler_max_items: int = 50
    crawler_timeout_seconds: float = 30.0

    # ---- 见微 static 数据接口（五面结构化数据源）----
    jianwei_static_base_url: str = "https://static.jianweidata.com"
    jianwei_ashr_prefix: str = "/ashr/api/v1"   # 基本面/行情（公开）
    jianwei_syq_prefix: str = "/syq/v1/api"      # 舆情/事件/热度
    jianwei_data_timeout_seconds: float = 20.0
    jianwei_fin_years: int = 5                    # 财务报表取近 N 年

    # ---- 题材面（见微 recommend/event）----
    jianwei_event_order: str = "heat"             # 排序：heat=事件热度
    jianwei_event_page_size: int = 20             # 每页条数
    jianwei_event_max_pages: int = 5              # 每次采集翻页上限（约 100 事件）

    # ---- Kimi Datasource（会员专业数据库：stock_finance_data / tianyancha 等）----
    # 通过 Kimi Code OAuth 凭证直连 datasource 工具端点，用会员额度调用（无需各数据商账号）。
    kimi_datasource_enabled: bool = False
    kimi_datasource_api_url: str = "https://api.kimi.com/coding/v1/tools"
    kimi_oauth_host: str = "https://auth.kimi.com"
    kimi_client_id: str = "17e5f671-d194-4dfb-9706-5516cb48c098"
    kimi_datasource_version: str = "3.0.0"
    kimi_credential_path: str = "./data/.kimi_credentials.json"
    kimi_request_timeout_seconds: float = 30.0
    kimi_monthly_call_limit: int = 5000          # 会员档位月度调用额度（Allegretto=5000）
    kimi_quota_path: str = "./data/.kimi_quota.json"  # 本地月度调用计数

    # ---- 资金面（akshare）----
    akshare_enabled: bool = True
    akshare_timeout_seconds: float = 30.0

    # ---- 技术面 ----
    technical_indicators: str = "macd,rsi,ma,ema"  # 启用的指标族
    technical_ma_windows: str = "5,10,20,60"        # 均线窗口
    technical_history_days: int = 250               # 计算指标回溯交易日

    # ---- 情绪温度分（加权 + 时间衰减 + 分层）----
    # 维度权重：财务/资金类权重更高
    sentiment_weight_financial: float = 1.5
    sentiment_weight_capital: float = 1.3
    sentiment_weight_event: float = 1.0
    sentiment_weight_news: float = 0.8
    sentiment_decay_half_life_days: float = 3.0     # 时间衰减半衰期（天）
    sentiment_window_days: int = 30                  # 温度分计算窗口

    # ---- 各面召回 / 取数规模 ----
    face_text_top_k: int = 6                         # 各面 RAG 文本召回条数
    face_event_top_k: int = 20
    face_news_top_k: int = 50

    # ---- 调度（APScheduler）----
    scheduler_enabled: bool = False                  # 默认关闭，部署时显式开启
    scheduler_daily_cron: str = "0 18 * * 1-5"       # 交易日 18:00 采集
    scheduler_timezone: str = "Asia/Shanghai"

    # ---- 市场雷达实时刷新（高频轻量采集）----
    scheduler_radar_enabled: bool = False            # 开启后每 N 分钟轻量采集舆情/事件
    scheduler_radar_interval_minutes: int = 5        # 刷新间隔（分钟）
    radar_collect_max_items: int = 80                # 单次高频采集舆情上限（缓解接口压力）

    # ---- 全A结构化数据批处理（一键采集全A + 每日增量）----
    scheduler_full_enabled: bool = False             # 开启后每交易日定时全A增量采集
    scheduler_full_cron: str = "30 17 * * 1-5"       # 收盘后、舆情(18:00)前
    batch_price_lookback_days: int = 7               # 日线增量回看天数（幂等覆盖，自愈缺口）
    batch_market_sleep_seconds: float = 0.3          # akshare/eastmoney 每只限速（见微财务用 crawler_rate_limit_seconds）
    batch_universe_min: int = 1000                   # 票池少于此值视为不完整 → 采集前刷新全A

    # ---- 技术面日线源：通达信离线 .day（前复权流水线）----
    tdx_enabled: bool = True                          # True=通达信离线日线源；False=回退 akshare
    tdx_path: str = "/mnt/c/new_tdx"                  # 通达信安装目录（含 vipdoc / T0002）
    tdx_cw_dir: str = "/mnt/d/TDXdata/cw"            # cw 专业财务 pkl 缓存目录（对应老 csv_cw）
    tdx_gbbq_path: str = ""                           # gbbq 文件路径（空=默认 {tdx_path}/T0002/hq_cache/gbbq）
    tdx_index_list: str = "sh999999,sh000300,sz399001"  # 纳入的指数（tdx 代码，逗号分隔）
    tdx_store_days: int = 600                         # 每只写入 DailyPrice 的最近交易日窗口数
    tdx_skip_if_current: bool = True                  # 批处理：DB 最新交易日==.day 最新交易日 则跳过该票

    # ---- 预警 / 盯盘 ----
    scheduler_alert_enabled: bool = False            # 开启后周期评估自选股预警规则
    scheduler_alert_interval_minutes: int = 10       # 预警评估间隔（分钟）
    alert_webhook_url: str = ""                       # 命中/失败通知 webhook（channel=webhook 时用）
    alert_temp_jump_threshold: float = 15.0          # 情绪温度突变阈值（分）
    alert_main_inflow_threshold: float = 100000000.0  # 主力净流入阈值（元，默认 1 亿）

    # ---- 每日盘前速览 ----
    scheduler_morning_enabled: bool = False          # 开启后每交易日定时生成盘前速览
    scheduler_morning_cron: str = "30 8 * * 1-5"     # 交易日 08:30 生成

    # ---- 分块 / 检索 ----
    chunk_size: int = 800
    chunk_overlap: int = 120
    retrieval_top_k: int = 8

    # ---- API 鉴权 ----
    api_key: str = ""

    # ---- 日志 ----
    log_level: str = "INFO"

    # ---- 派生属性：把相对路径解析为绝对路径 ----
    def _resolve(self, value: str) -> str:
        p = Path(value)
        return str(p if p.is_absolute() else (PROJECT_ROOT / p))

    @property
    def milvus_uri_resolved(self) -> str:
        # Milvus Lite 需要本地文件路径；远程 URI（http://）保持原样
        if "://" in self.milvus_uri and not self.milvus_uri.endswith(".db"):
            return self.milvus_uri
        return self._resolve(self.milvus_uri)

    @property
    def raw_file_dir_resolved(self) -> str:
        return self._resolve(self.raw_file_dir)

    @property
    def token_cache_path_resolved(self) -> str:
        return self._resolve(self.token_cache_path)

    @property
    def kimi_credential_path_resolved(self) -> str:
        return self._resolve(self.kimi_credential_path)

    @property
    def kimi_quota_path_resolved(self) -> str:
        return self._resolve(self.kimi_quota_path)

    @property
    def db_dsn_resolved(self) -> str:
        # 把 sqlite 相对路径锚定到项目根，避免随工作目录变化
        prefix = "sqlite:///"
        if self.db_dsn.startswith(prefix):
            rel = self.db_dsn[len(prefix):]
            if not rel.startswith("/"):
                return prefix + self._resolve(rel)
        return self.db_dsn

    @property
    def jianwei_ashr_base(self) -> str:
        return self.jianwei_static_base_url.rstrip("/") + self.jianwei_ashr_prefix

    @property
    def jianwei_syq_base(self) -> str:
        return self.jianwei_static_base_url.rstrip("/") + self.jianwei_syq_prefix

    @property
    def technical_ma_windows_list(self) -> list[int]:
        out: list[int] = []
        for part in self.technical_ma_windows.split(","):
            part = part.strip()
            if part.isdigit():
                out.append(int(part))
        return out or [5, 10, 20, 60]

    @property
    def technical_indicators_list(self) -> list[str]:
        return [p.strip().lower() for p in self.technical_indicators.split(",") if p.strip()]

    @property
    def tdx_index_list_list(self) -> list[str]:
        return [p.strip().lower() for p in self.tdx_index_list.split(",") if p.strip()]

    @property
    def tdx_gbbq_path_resolved(self) -> str:
        if self.tdx_gbbq_path:
            return self.tdx_gbbq_path
        import os
        return os.path.join(self.tdx_path, "T0002", "hq_cache", "gbbq")

    @property
    def effective_embedding_api_key(self) -> str:
        return self.embedding_api_key or self.llm_api_key

    @property
    def effective_embedding_base_url(self) -> str:
        return self.embedding_base_url or self.llm_base_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
