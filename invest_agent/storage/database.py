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


def init_db() -> None:
    """建表（幂等）。"""
    # 导入以把结构化市场数据模型注册到同一 Base.metadata
    import invest_agent.storage.models_market  # noqa: F401

    Base.metadata.create_all(bind=engine)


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
