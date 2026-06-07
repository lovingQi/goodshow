"""个人助手 / 运维仓储：自选股、持仓、预警、任务历史。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from invest_agent.storage.models_user import (
    AlertEvent,
    AlertRule,
    TaskRun,
    UserHolding,
    Watchlist,
)


class WatchlistRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(self) -> list[Watchlist]:
        stmt = select(Watchlist).order_by(Watchlist.sort_order.asc(), Watchlist.created_at.asc())
        return list(self.session.scalars(stmt).all())

    def get(self, code: str) -> Watchlist | None:
        return self.session.scalars(select(Watchlist).where(Watchlist.code == code)).first()

    def add(self, code: str, **fields) -> Watchlist:
        existing = self.get(code)
        if existing is not None:
            for k, v in fields.items():
                if v not in (None, ""):
                    setattr(existing, k, v)
            return existing
        item = Watchlist(code=code, **fields)
        self.session.add(item)
        self.session.flush()
        return item

    def update(self, code: str, **fields) -> Watchlist | None:
        item = self.get(code)
        if item is None:
            return None
        for k, v in fields.items():
            if v is not None:
                setattr(item, k, v)
        self.session.flush()
        return item

    def remove(self, code: str) -> bool:
        item = self.get(code)
        if item is None:
            return False
        self.session.delete(item)
        self.session.flush()
        return True


class UserHoldingRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(self) -> list[UserHolding]:
        return list(self.session.scalars(select(UserHolding).order_by(UserHolding.created_at.asc())).all())

    def get(self, code: str) -> UserHolding | None:
        return self.session.scalars(select(UserHolding).where(UserHolding.code == code)).first()

    def upsert(self, code: str, **fields) -> UserHolding:
        item = self.get(code)
        if item is None:
            item = UserHolding(code=code, **fields)
            self.session.add(item)
            self.session.flush()
            return item
        for k, v in fields.items():
            if v is not None:
                setattr(item, k, v)
        return item

    def remove(self, code: str) -> bool:
        item = self.get(code)
        if item is None:
            return False
        self.session.delete(item)
        self.session.flush()
        return True


class AlertRuleRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(self, enabled_only: bool = False) -> list[AlertRule]:
        stmt = select(AlertRule).order_by(AlertRule.created_at.desc())
        if enabled_only:
            stmt = stmt.where(AlertRule.enabled.is_(True))
        return list(self.session.scalars(stmt).all())

    def get(self, rule_id: int) -> AlertRule | None:
        return self.session.get(AlertRule, rule_id)

    def create(self, **fields) -> AlertRule:
        rule = AlertRule(**fields)
        self.session.add(rule)
        self.session.flush()
        return rule

    def remove(self, rule_id: int) -> bool:
        rule = self.session.get(AlertRule, rule_id)
        if rule is None:
            return False
        self.session.delete(rule)
        self.session.flush()
        return True


class AlertEventRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def exists(self, dedup_key: str) -> bool:
        if not dedup_key:
            return False
        return self.session.scalars(
            select(AlertEvent.id).where(AlertEvent.dedup_key == dedup_key).limit(1)
        ).first() is not None

    def add(self, **fields) -> AlertEvent:
        ev = AlertEvent(**fields)
        self.session.add(ev)
        self.session.flush()
        return ev

    def list(self, limit: int = 100, unread_only: bool = False) -> list[AlertEvent]:
        stmt = select(AlertEvent).order_by(AlertEvent.is_read.asc(), AlertEvent.triggered_at.desc()).limit(limit)
        if unread_only:
            stmt = select(AlertEvent).where(AlertEvent.is_read.is_(False)).order_by(
                AlertEvent.triggered_at.desc()
            ).limit(limit)
        return list(self.session.scalars(stmt).all())

    def unread_count(self) -> int:
        from sqlalchemy import func

        return int(
            self.session.scalar(
                select(func.count()).select_from(AlertEvent).where(AlertEvent.is_read.is_(False))
            )
            or 0
        )

    def mark_read(self, event_id: int) -> bool:
        ev = self.session.get(AlertEvent, event_id)
        if ev is None:
            return False
        ev.is_read = True
        self.session.flush()
        return True


class TaskRunRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def start(self, job: str) -> int:
        run = TaskRun(job=job, status="running", started_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self.session.add(run)
        self.session.flush()
        return run.id

    def finish(self, run_id: int, status: str, stats: str = "", error: str = "") -> None:
        run = self.session.get(TaskRun, run_id)
        if run is None:
            return
        run.status = status
        run.stats = stats
        run.error = error
        run.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.session.flush()

    def list(self, limit: int = 50) -> list[TaskRun]:
        return list(
            self.session.scalars(select(TaskRun).order_by(TaskRun.id.desc()).limit(limit)).all()
        )

    def latest(self, job: str) -> TaskRun | None:
        return self.session.scalars(
            select(TaskRun).where(TaskRun.job == job).order_by(TaskRun.id.desc()).limit(1)
        ).first()
