"""测试公共 fixture：临时 SQLite 库（替换全局 engine/SessionLocal）。"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import invest_agent.storage.database as db
import invest_agent.storage.models_market  # noqa: F401  注册结构化模型
import invest_agent.storage.models_user  # noqa: F401  注册个人助手模型
from invest_agent.storage.models import Base


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """把 database.engine / SessionLocal 指向临时库，session_scope 随之生效。"""
    dsn = f"sqlite:///{tmp_path / 'test.db'}"
    eng = create_engine(dsn, connect_args={"check_same_thread": False}, future=True)
    sl = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(db, "engine", eng)
    monkeypatch.setattr(db, "SessionLocal", sl)
    Base.metadata.create_all(bind=eng)
    yield sl
    eng.dispose()
