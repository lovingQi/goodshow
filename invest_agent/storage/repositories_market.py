"""结构化市场数据仓储：upsert（按唯一键去重）+ 按需查询。

各采集器写入用 upsert_many；各面 Agent 读取用 latest/range 查询。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from invest_agent.storage.models_market import (
    CapitalFlow,
    DailyPrice,
    DragonTiger,
    EventOpportunity,
    FinancialStatement,
    Instrument,
    NorthCapital,
    SentimentNews,
    SentimentScore,
    TechnicalIndicator,
)


class InstrumentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, code: str) -> Instrument | None:
        return self.session.scalars(
            select(Instrument).where(Instrument.code == code)
        ).first()

    def upsert(self, code: str, **fields) -> Instrument:
        inst = self.get(code)
        if inst is None:
            inst = Instrument(code=code, **fields)
            self.session.add(inst)
            self.session.flush()
            return inst
        for k, v in fields.items():
            if v not in (None, ""):
                setattr(inst, k, v)
        return inst

    def search(self, keyword: str, limit: int = 20) -> list[Instrument]:
        kw = f"%{keyword}%"
        stmt = (
            select(Instrument)
            .where((Instrument.code.like(kw)) | (Instrument.name.like(kw)) | (Instrument.short_name.like(kw)))
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())

    def list_by_industry(self, industry: str, limit: int = 500) -> list[Instrument]:
        stmt = select(Instrument).where(Instrument.industry == industry).limit(limit)
        return list(self.session.scalars(stmt).all())

    def list_industries(self) -> list[str]:
        stmt = select(Instrument.industry).where(Instrument.industry != "").distinct()
        return [row for row in self.session.scalars(stmt).all() if row]

    def list_all_codes(self, market: str | None = "A") -> list[str]:
        """全标的 code（默认仅 A 股）；全A批处理的票池来源。"""
        stmt = select(Instrument.code).distinct()
        if market:
            stmt = stmt.where(Instrument.market == market)
        return [c for c in self.session.scalars(stmt).all() if c]

    def industry_counts(self) -> list[tuple[str, int]]:
        """各行业已入库成分股数量（降序）。"""
        from sqlalchemy import func

        stmt = (
            select(Instrument.industry, func.count())
            .where(Instrument.industry != "")
            .group_by(Instrument.industry)
            .order_by(func.count().desc())
        )
        return [(ind, cnt) for ind, cnt in self.session.execute(stmt).all() if ind]


class _UpsertRepo:
    """通用 upsert 基类：按模型 __table_args__ 唯一键覆盖写。"""

    model = None
    key_fields: tuple[str, ...] = ()

    def __init__(self, session: Session) -> None:
        self.session = session

    def _find(self, row: dict):
        conds = [getattr(self.model, k) == row.get(k) for k in self.key_fields]
        stmt = select(self.model)
        for c in conds:
            stmt = stmt.where(c)
        return self.session.scalars(stmt).first()

    def upsert_many(self, rows: list[dict]) -> int:
        n = 0
        for row in rows:
            existing = self._find(row) if self.key_fields else None
            if existing is None:
                self.session.add(self.model(**row))
            else:
                for k, v in row.items():
                    setattr(existing, k, v)
            n += 1
        self.session.flush()
        return n


class FinancialRepository(_UpsertRepo):
    model = FinancialStatement
    key_fields = ("instrument_code", "statement_type", "account_code", "report_date")

    def latest(self, code: str, statement_type: str | None = None) -> list[FinancialStatement]:
        stmt = select(FinancialStatement).where(FinancialStatement.instrument_code == code)
        if statement_type:
            stmt = stmt.where(FinancialStatement.statement_type == statement_type)
        stmt = stmt.order_by(FinancialStatement.report_date.desc())
        return list(self.session.scalars(stmt).all())

    def latest_report_date(self, code: str) -> str | None:
        stmt = (
            select(FinancialStatement.report_date)
            .where(FinancialStatement.instrument_code == code)
            .order_by(FinancialStatement.report_date.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def series(self, code: str, account_code: str) -> list[FinancialStatement]:
        """某科目的时间序列（按报告期升序）。"""
        stmt = (
            select(FinancialStatement)
            .where(
                FinancialStatement.instrument_code == code,
                FinancialStatement.account_code == account_code,
            )
            .order_by(FinancialStatement.report_date.asc())
        )
        return list(self.session.scalars(stmt).all())


class DailyPriceRepository(_UpsertRepo):
    model = DailyPrice
    key_fields = ("instrument_code", "trade_date")

    def latest_date(self, code: str) -> str | None:
        """该标的已落库的最新交易日（yyyymmdd），无则 None。"""
        return self.session.scalars(
            select(DailyPrice.trade_date)
            .where(DailyPrice.instrument_code == code)
            .order_by(DailyPrice.trade_date.desc())
            .limit(1)
        ).first()

    def range(self, code: str, limit: int = 250) -> list[DailyPrice]:
        stmt = (
            select(DailyPrice)
            .where(DailyPrice.instrument_code == code)
            .order_by(DailyPrice.trade_date.desc())
            .limit(limit)
        )
        rows = list(self.session.scalars(stmt).all())
        rows.reverse()  # 升序返回，便于指标计算
        return rows


class TechnicalRepository(_UpsertRepo):
    model = TechnicalIndicator
    key_fields = ("instrument_code", "trade_date", "name")

    def latest(self, code: str, names: list[str] | None = None) -> list[TechnicalIndicator]:
        latest_date = self.session.scalars(
            select(TechnicalIndicator.trade_date)
            .where(TechnicalIndicator.instrument_code == code)
            .order_by(TechnicalIndicator.trade_date.desc())
            .limit(1)
        ).first()
        if not latest_date:
            return []
        stmt = select(TechnicalIndicator).where(
            TechnicalIndicator.instrument_code == code,
            TechnicalIndicator.trade_date == latest_date,
        )
        if names:
            stmt = stmt.where(TechnicalIndicator.name.in_(names))
        return list(self.session.scalars(stmt).all())


class CapitalFlowRepository(_UpsertRepo):
    model = CapitalFlow
    key_fields = ("instrument_code", "trade_date")

    def range(self, code: str, limit: int = 30) -> list[CapitalFlow]:
        stmt = (
            select(CapitalFlow)
            .where(CapitalFlow.instrument_code == code)
            .order_by(CapitalFlow.trade_date.desc())
            .limit(limit)
        )
        rows = list(self.session.scalars(stmt).all())
        rows.reverse()
        return rows


class DragonTigerRepository(_UpsertRepo):
    model = DragonTiger
    key_fields = ("instrument_code", "trade_date", "reason")

    def recent(self, code: str, limit: int = 10) -> list[DragonTiger]:
        stmt = (
            select(DragonTiger)
            .where(DragonTiger.instrument_code == code)
            .order_by(DragonTiger.trade_date.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())


class NorthCapitalRepository(_UpsertRepo):
    model = NorthCapital
    key_fields = ("instrument_code", "trade_date")

    def range(self, code: str, limit: int = 30) -> list[NorthCapital]:
        stmt = (
            select(NorthCapital)
            .where(NorthCapital.instrument_code == code)
            .order_by(NorthCapital.trade_date.desc())
            .limit(limit)
        )
        rows = list(self.session.scalars(stmt).all())
        rows.reverse()
        return rows


class SentimentNewsRepository(_UpsertRepo):
    model = SentimentNews
    key_fields = ("external_id",)

    def upsert_many(self, rows: list[dict]) -> int:
        # external_id 可能为空（无去重键）时直接插入
        n = 0
        for row in rows:
            ext = row.get("external_id")
            existing = None
            if ext:
                existing = self.session.scalars(
                    select(SentimentNews).where(SentimentNews.external_id == ext)
                ).first()
            if existing is None:
                self.session.add(SentimentNews(**row))
            else:
                for k, v in row.items():
                    setattr(existing, k, v)
            n += 1
        self.session.flush()
        return n

    def query(
        self,
        *,
        instrument_code: str | None = None,
        industry: str | None = None,
        level: str | None = None,
        since: str | None = None,
        limit: int = 50,
    ) -> list[SentimentNews]:
        stmt = select(SentimentNews)
        if instrument_code:
            stmt = stmt.where(SentimentNews.instrument_code == instrument_code)
        if industry:
            stmt = stmt.where(SentimentNews.industry == industry)
        if level:
            stmt = stmt.where(SentimentNews.level == level)
        if since:
            stmt = stmt.where(SentimentNews.publish_time >= since)
        stmt = stmt.order_by(SentimentNews.publish_time.desc()).limit(limit)
        return list(self.session.scalars(stmt).all())

    def for_company(self, code: str, limit: int = 30) -> list[SentimentNews]:
        """主关联或 tags 内提及该代码的舆情。"""
        stmt = (
            select(SentimentNews)
            .where(
                (SentimentNews.instrument_code == code)
                | (SentimentNews.tags.like(f'%"{code}"%'))
            )
            .order_by(SentimentNews.publish_time.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())

    def recent_count(self, since: str) -> int:
        from sqlalchemy import func

        return int(
            self.session.scalar(
                select(func.count()).select_from(SentimentNews).where(
                    SentimentNews.publish_time >= since
                )
            )
            or 0
        )


class SentimentScoreRepository(_UpsertRepo):
    model = SentimentScore
    key_fields = ("scope_level", "scope_key", "score_date")

    def latest(self, scope_level: str, scope_key: str) -> SentimentScore | None:
        stmt = (
            select(SentimentScore)
            .where(
                SentimentScore.scope_level == scope_level,
                SentimentScore.scope_key == scope_key,
            )
            .order_by(SentimentScore.score_date.desc())
            .limit(1)
        )
        return self.session.scalars(stmt).first()

    def curve(self, scope_level: str, scope_key: str, limit: int = 30) -> list[SentimentScore]:
        stmt = (
            select(SentimentScore)
            .where(
                SentimentScore.scope_level == scope_level,
                SentimentScore.scope_key == scope_key,
            )
            .order_by(SentimentScore.score_date.desc())
            .limit(limit)
        )
        rows = list(self.session.scalars(stmt).all())
        rows.reverse()
        return rows


class EventOpportunityRepository(_UpsertRepo):
    model = EventOpportunity
    key_fields = ("external_id",)

    def upsert_many(self, rows: list[dict]) -> int:
        n = 0
        for row in rows:
            ext = row.get("external_id")
            existing = None
            if ext:
                existing = self.session.scalars(
                    select(EventOpportunity).where(EventOpportunity.external_id == ext)
                ).first()
            if existing is None:
                self.session.add(EventOpportunity(**row))
            else:
                for k, v in row.items():
                    setattr(existing, k, v)
            n += 1
        self.session.flush()
        return n

    def query(
        self,
        *,
        industry: str | None = None,
        market: str | None = None,
        code: str | None = None,
        limit: int = 20,
    ) -> list[EventOpportunity]:
        stmt = select(EventOpportunity)
        if industry:
            stmt = stmt.where(EventOpportunity.industry == industry)
        if market:
            stmt = stmt.where(EventOpportunity.market == market)
        if code:
            stmt = stmt.where(EventOpportunity.related_codes.like(f"%{code}%"))
        stmt = stmt.order_by(EventOpportunity.latest_report_time.desc()).limit(limit)
        return list(self.session.scalars(stmt).all())
