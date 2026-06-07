"""全局配置：从环境变量 / .env 加载（pydantic-settings）。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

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
    milvus_uri: str = "./data/milvus_lite.db"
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
    def db_dsn_resolved(self) -> str:
        # 把 sqlite 相对路径锚定到项目根，避免随工作目录变化
        prefix = "sqlite:///"
        if self.db_dsn.startswith(prefix):
            rel = self.db_dsn[len(prefix):]
            if not rel.startswith("/"):
                return prefix + self._resolve(rel)
        return self.db_dsn

    @property
    def effective_embedding_api_key(self) -> str:
        return self.embedding_api_key or self.llm_api_key

    @property
    def effective_embedding_base_url(self) -> str:
        return self.embedding_base_url or self.llm_base_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
