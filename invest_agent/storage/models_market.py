"""结构化市场数据 ORM 模型（五面：基本面/资金面/技术面/情绪面/题材面）。

双轨存储中的「结构化轨」：单独落库、生成报告时按需取。与文本向量轨（RawDocument/
Chunk）解耦，共用同一 Base/metadata，由 init_db 统一建表。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from invest_agent.storage.models import Base


class Instrument(Base):
    """标的主表：A 股为主，预留港股/美股。行业沿用见微分类。"""

    __tablename__ = "instrument"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    short_name: Mapped[str] = mapped_column(String(64), default="")
    market: Mapped[str] = mapped_column(String(8), default="A", index=True)  # A/HK/US
    board: Mapped[str] = mapped_column(String(32), default="")               # 主板/创业板/科创板...
    industry: Mapped[str] = mapped_column(String(64), index=True, default="")  # 见微行业
    sector: Mapped[str] = mapped_column(String(64), default="")
    list_date: Mapped[str] = mapped_column(String(16), default="")
    extra: Mapped[str] = mapped_column(Text, default="")                      # JSON 备用
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FinancialStatement(Base):
    """财务报表明细（见微 fin/dtls 展平）。一行 = 某标的某报表某科目某报告期。"""

    __tablename__ = "financial_statement"
    __table_args__ = (
        UniqueConstraint(
            "instrument_code", "statement_type", "account_code", "report_date",
            name="uq_fin_stmt",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_code: Mapped[str] = mapped_column(String(16), index=True)
    statement_type: Mapped[str] = mapped_column(String(8), index=True)  # bs/is/cs/dev
    account_code: Mapped[str] = mapped_column(String(64), default="")
    account_name: Mapped[str] = mapped_column(String(128), default="")
    report_date: Mapped[str] = mapped_column(String(16), index=True)    # yyyymmdd
    rpt_type: Mapped[str] = mapped_column(String(8), default="")        # Q1/Q2/Q3/Q4
    value: Mapped[float] = mapped_column(Float, default=0.0)
    yoy: Mapped[float] = mapped_column(Float, default=0.0)
    qoq: Mapped[float] = mapped_column(Float, default=0.0)
    unit: Mapped[str] = mapped_column(String(16), default="")
    currency: Mapped[str] = mapped_column(String(8), default="")
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DailyPrice(Base):
    """日线行情（见微 dayPrices）。"""

    __tablename__ = "daily_price"
    __table_args__ = (
        UniqueConstraint("instrument_code", "trade_date", name="uq_daily_price"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_code: Mapped[str] = mapped_column(String(16), index=True)
    trade_date: Mapped[str] = mapped_column(String(16), index=True)  # yyyymmdd
    open: Mapped[float] = mapped_column(Float, default=0.0)
    high: Mapped[float] = mapped_column(Float, default=0.0)
    low: Mapped[float] = mapped_column(Float, default=0.0)
    close: Mapped[float] = mapped_column(Float, default=0.0)
    pre_close: Mapped[float] = mapped_column(Float, default=0.0)
    volume: Mapped[float] = mapped_column(Float, default=0.0)
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    change_pct: Mapped[float] = mapped_column(Float, default=0.0)
    turnover: Mapped[float] = mapped_column(Float, default=0.0)
    adj: Mapped[float] = mapped_column(Float, default=1.0)            # 前复权因子
    float_shares: Mapped[float] = mapped_column(Float, default=0.0)   # 流通股
    float_mktcap: Mapped[float] = mapped_column(Float, default=0.0)   # 流通市值
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TechnicalIndicator(Base):
    """技术指标（长表：name 一行一值，便于扩展 MACD/RSI/MA/EMA）。"""

    __tablename__ = "technical_indicator"
    __table_args__ = (
        UniqueConstraint(
            "instrument_code", "trade_date", "name", name="uq_tech_indicator",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_code: Mapped[str] = mapped_column(String(16), index=True)
    trade_date: Mapped[str] = mapped_column(String(16), index=True)
    name: Mapped[str] = mapped_column(String(32), index=True)  # macd/macds/macdh/rsi_6/ma_5/ema_12...
    value: Mapped[float] = mapped_column(Float, default=0.0)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CapitalFlow(Base):
    """资金流向：主力净流入（akshare）。"""

    __tablename__ = "capital_flow"
    __table_args__ = (
        UniqueConstraint("instrument_code", "trade_date", name="uq_capital_flow"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_code: Mapped[str] = mapped_column(String(16), index=True)
    trade_date: Mapped[str] = mapped_column(String(16), index=True)
    main_net_inflow: Mapped[float] = mapped_column(Float, default=0.0)
    main_net_ratio: Mapped[float] = mapped_column(Float, default=0.0)
    super_large_net: Mapped[float] = mapped_column(Float, default=0.0)
    large_net: Mapped[float] = mapped_column(Float, default=0.0)
    medium_net: Mapped[float] = mapped_column(Float, default=0.0)
    small_net: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = mapped_column(String(32), default="akshare")
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DragonTiger(Base):
    """龙虎榜（akshare）。一行 = 某标的某日某上榜原因。"""

    __tablename__ = "dragon_tiger"
    __table_args__ = (
        UniqueConstraint(
            "instrument_code", "trade_date", "reason", name="uq_dragon_tiger",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_code: Mapped[str] = mapped_column(String(16), index=True)
    trade_date: Mapped[str] = mapped_column(String(16), index=True)
    reason: Mapped[str] = mapped_column(String(256), default="")
    buy_amount: Mapped[float] = mapped_column(Float, default=0.0)
    sell_amount: Mapped[float] = mapped_column(Float, default=0.0)
    net_amount: Mapped[float] = mapped_column(Float, default=0.0)
    change_pct: Mapped[float] = mapped_column(Float, default=0.0)
    seats: Mapped[str] = mapped_column(Text, default="")  # JSON：买卖席位明细
    source: Mapped[str] = mapped_column(String(32), default="akshare")
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class NorthCapital(Base):
    """北向资金（akshare）。instrument_code='MARKET' 表示市场级净流入。"""

    __tablename__ = "north_capital"
    __table_args__ = (
        UniqueConstraint("instrument_code", "trade_date", name="uq_north_capital"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_code: Mapped[str] = mapped_column(String(16), index=True)
    trade_date: Mapped[str] = mapped_column(String(16), index=True)
    net_buy_amount: Mapped[float] = mapped_column(Float, default=0.0)  # 市场级：当日净买入
    hold_shares: Mapped[float] = mapped_column(Float, default=0.0)
    hold_amount: Mapped[float] = mapped_column(Float, default=0.0)
    hold_ratio: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = mapped_column(String(32), default="akshare")
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SentimentNews(Base):
    """全网舆情条目（见微 news-list）。instrument_code 可空（行业/宏观级）。"""

    __tablename__ = "sentiment_news"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    external_id: Mapped[str] = mapped_column(String(64), index=True, default="")  # 见微条目 id，去重用
    instrument_code: Mapped[str] = mapped_column(String(16), index=True, default="")
    industry: Mapped[str] = mapped_column(String(64), index=True, default="")
    level: Mapped[str] = mapped_column(String(16), default="company")  # company/industry/macro
    title: Mapped[str] = mapped_column(String(512), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(64), default="")
    url: Mapped[str] = mapped_column(String(1024), default="")
    publish_time: Mapped[str] = mapped_column(String(32), index=True, default="")
    tags: Mapped[str] = mapped_column(Text, default="")  # JSON：见微情绪标签
    sentiment_label: Mapped[str] = mapped_column(String(16), default="")  # pos/neg/neu
    sentiment_value: Mapped[float] = mapped_column(Float, default=0.0)    # [-1,1]
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SentimentScore(Base):
    """情绪温度分（加权 + 时间衰减 + 分层）。一行 = 某层某主体某日一条温度。"""

    __tablename__ = "sentiment_score"
    __table_args__ = (
        UniqueConstraint(
            "scope_level", "scope_key", "score_date", name="uq_sentiment_score",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope_level: Mapped[str] = mapped_column(String(16), index=True)  # company/industry/macro
    scope_key: Mapped[str] = mapped_column(String(64), index=True)    # code / 行业名 / 'MACRO'
    score_date: Mapped[str] = mapped_column(String(16), index=True)   # yyyymmdd
    temperature: Mapped[float] = mapped_column(Float, default=0.0)    # 温度分 [0,100]
    pos_count: Mapped[int] = mapped_column(Integer, default=0)
    neg_count: Mapped[int] = mapped_column(Integer, default=0)
    neu_count: Mapped[int] = mapped_column(Integer, default=0)
    sample_size: Mapped[int] = mapped_column(Integer, default=0)
    components: Mapped[str] = mapped_column(Text, default="")  # JSON：各维度加权明细
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EventOpportunity(Base):
    """事件驱动机会（见微 RecommendPage / recommend/event）。题材面。"""

    __tablename__ = "event_opportunity"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    external_id: Mapped[str] = mapped_column(String(64), index=True, default="")
    title: Mapped[str] = mapped_column(String(512), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    market: Mapped[str] = mapped_column(String(8), default="A", index=True)
    industry: Mapped[str] = mapped_column(String(64), index=True, default="")
    related_codes: Mapped[str] = mapped_column(Text, default="")  # JSON：关联标的
    related_chain: Mapped[str] = mapped_column(Text, default="")  # JSON：产业链/间接受益股 [{name,code,market}]
    heat: Mapped[float] = mapped_column(Float, default=0.0)
    report_count: Mapped[int] = mapped_column(Integer, default=0)  # 相关报道数（见微 count）
    first_report_time: Mapped[str] = mapped_column(String(32), default="")
    latest_report_time: Mapped[str] = mapped_column(String(32), index=True, default="")
    sentiment: Mapped[str] = mapped_column(String(16), default="")
    url: Mapped[str] = mapped_column(String(1024), default="")
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
