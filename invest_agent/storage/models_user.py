"""个人助手 / 运维 ORM：自选股、持仓、预警规则/事件、任务执行历史。

与五面结构化数据（models_market）解耦，共用同一 Base/metadata，由 init_db 统一建表。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from invest_agent.storage.models import Base


class Watchlist(Base):
    """自选股清单。"""

    __tablename__ = "watchlist"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    industry: Mapped[str] = mapped_column(String(64), default="")
    market: Mapped[str] = mapped_column(String(8), default="A")
    note: Mapped[str] = mapped_column(String(512), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class UserHolding(Base):
    """用户持仓（解锁决策类 P 模板的私有上下文）。"""

    __tablename__ = "user_holding"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    cost_price: Mapped[float] = mapped_column(Float, default=0.0)
    shares: Mapped[float] = mapped_column(Float, default=0.0)
    open_date: Mapped[str] = mapped_column(String(16), default="")
    note: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AlertRule(Base):
    """预警规则。scope_type: watchlist/code/industry/macro；rule_type: temp_jump/event_hit/dragon_tiger/main_inflow。"""

    __tablename__ = "alert_rule"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    scope_type: Mapped[str] = mapped_column(String(16), default="watchlist")
    scope_key: Mapped[str] = mapped_column(String(64), default="")
    rule_type: Mapped[str] = mapped_column(String(32), default="temp_jump")
    params: Mapped[str] = mapped_column(Text, default="")  # JSON：阈值等
    channel: Mapped[str] = mapped_column(String(16), default="log")  # none/log/webhook/email
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AlertEvent(Base):
    """预警命中记录。"""

    __tablename__ = "alert_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[int] = mapped_column(Integer, index=True, default=0)
    rule_type: Mapped[str] = mapped_column(String(32), default="")
    code: Mapped[str] = mapped_column(String(16), index=True, default="")
    name: Mapped[str] = mapped_column(String(128), default="")
    title: Mapped[str] = mapped_column(String(512), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    level: Mapped[str] = mapped_column(String(16), default="info")  # info/warn
    dedup_key: Mapped[str] = mapped_column(String(128), index=True, default="")
    triggered_at: Mapped[str] = mapped_column(String(32), index=True, default="")
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TaskRun(Base):
    """调度任务执行历史。"""

    __tablename__ = "task_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job: Mapped[str] = mapped_column(String(64), index=True, default="")
    status: Mapped[str] = mapped_column(String(16), default="running")  # running/done/failed
    started_at: Mapped[str] = mapped_column(String(32), default="")
    finished_at: Mapped[str] = mapped_column(String(32), default="")
    stats: Mapped[str] = mapped_column(Text, default="")  # JSON
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
