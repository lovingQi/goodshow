"""关系库 ORM 模型（首期精简，复用《技术开发文档》§5）。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class RawDocument(Base):
    """原始文档元数据。"""

    __tablename__ = "raw_document"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(128), default="upload")
    title: Mapped[str] = mapped_column(String(512), default="")
    file_path: Mapped[str] = mapped_column(String(1024), default="")
    content_hash: Mapped[str] = mapped_column(String(64), index=True, default="")
    industry: Mapped[str] = mapped_column(String(64), index=True, default="")
    publish_time: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(32), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class Chunk(Base):
    """文档分块与向量映射。"""

    __tablename__ = "chunk"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("raw_document.id", ondelete="CASCADE"), index=True
    )
    section: Mapped[str] = mapped_column(String(256), default="")
    chunk_index: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text, default="")
    vector_id: Mapped[int] = mapped_column(Integer, index=True, default=0)
    keywords: Mapped[str] = mapped_column(String(512), default="")

    document: Mapped["RawDocument"] = relationship(back_populates="chunks")


class Report(Base):
    """报告记录。"""

    __tablename__ = "report"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    template_type: Mapped[str] = mapped_column(String(32), default="brief")
    industry: Mapped[str] = mapped_column(String(64), index=True, default="")
    time_window: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(32), default="pending")
    file_path: Mapped[str] = mapped_column(String(1024), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    tags: Mapped[str] = mapped_column(String(256), default="")  # 逗号分隔标签
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    citations: Mapped[list["ReportCitation"]] = relationship(
        back_populates="report", cascade="all, delete-orphan"
    )


class ReportCitation(Base):
    """引用证据链：报告 -> 分块/文档。"""

    __tablename__ = "report_citation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("report.id", ondelete="CASCADE"), index=True
    )
    chunk_id: Mapped[int] = mapped_column(Integer, default=0)
    document_id: Mapped[int] = mapped_column(Integer, default=0)
    position: Mapped[str] = mapped_column(String(128), default="")

    report: Mapped["Report"] = relationship(back_populates="citations")


class LLMUsage(Base):
    """token 计费统计。"""

    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(Integer, index=True, default=0)
    model: Mapped[str] = mapped_column(String(128), default="")
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
