"""数据库 engine / session 管理。"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from invest_agent.config import get_settings
from invest_agent.storage.models import Base

_settings = get_settings()

# SQLite 需要 check_same_thread=False 以配合 FastAPI 多线程
_connect_args = {}
if _settings.db_dsn_resolved.startswith("sqlite"):
    _connect_args = {"check_same_thread": False}
    # 确保 sqlite 文件所在目录存在
    db_file = _settings.db_dsn_resolved.replace("sqlite:///", "")
    Path(db_file).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    _settings.db_dsn_resolved,
    connect_args=_connect_args,
    future=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


# 新增列的非破坏式迁移（create_all 不会给已存在表加列）：(表, 列, DDL 片段)
_COLUMN_MIGRATIONS: list[tuple[str, str, str]] = [
    ("report", "is_favorite", "is_favorite BOOLEAN DEFAULT 0"),
    ("report", "tags", "tags VARCHAR(256) DEFAULT ''"),
    ("event_opportunity", "related_chain", "related_chain TEXT DEFAULT ''"),
    ("daily_price", "adj", "adj FLOAT DEFAULT 1.0"),
    ("daily_price", "float_shares", "float_shares FLOAT DEFAULT 0.0"),
    ("daily_price", "float_mktcap", "float_mktcap FLOAT DEFAULT 0.0"),
]


def _ensure_columns() -> None:
    """对 SQLite 已存在表补齐新增列（幂等）。"""
    if not _settings.db_dsn_resolved.startswith("sqlite"):
        return
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    with engine.begin() as conn:
        for table, column, ddl in _COLUMN_MIGRATIONS:
            if table not in existing_tables:
                continue
            cols = {c["name"] for c in insp.get_columns(table)}
            if column not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))


def init_db() -> None:
    """建表（幂等）。"""
    # 导入以把结构化市场数据 / 个人助手模型注册到同一 Base.metadata
    import invest_agent.storage.models_market  # noqa: F401
    import invest_agent.storage.models_user  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_columns()


@contextmanager
def session_scope() -> Iterator[Session]:
    """事务性 session 上下文。"""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI 依赖注入用的 session 生成器。"""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
