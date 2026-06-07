"""数据访问层（仓储）。封装对 ORM 模型的增查操作。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from invest_agent.storage.models import (
    Chunk,
    LLMUsage,
    RawDocument,
    Report,
    ReportCitation,
)


class DocumentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def find_by_hash(self, content_hash: str) -> RawDocument | None:
        stmt = select(RawDocument).where(RawDocument.content_hash == content_hash)
        return self.session.scalars(stmt).first()

    def create(self, **kwargs) -> RawDocument:
        doc = RawDocument(**kwargs)
        self.session.add(doc)
        self.session.flush()
        return doc

    def set_status(self, doc_id: int, status: str) -> None:
        doc = self.session.get(RawDocument, doc_id)
        if doc:
            doc.status = status

    def list(self, industry: str | None = None, limit: int = 100) -> list[RawDocument]:
        stmt = select(RawDocument).order_by(RawDocument.created_at.desc())
        if industry:
            stmt = stmt.where(RawDocument.industry == industry)
        stmt = stmt.limit(limit)
        return list(self.session.scalars(stmt).all())

    def get(self, doc_id: int) -> RawDocument | None:
        return self.session.get(RawDocument, doc_id)


class ChunkRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def bulk_create(self, chunks: list[Chunk]) -> list[Chunk]:
        self.session.add_all(chunks)
        self.session.flush()
        return chunks

    def get_many(self, chunk_ids: list[int]) -> list[Chunk]:
        if not chunk_ids:
            return []
        stmt = select(Chunk).where(Chunk.id.in_(chunk_ids))
        return list(self.session.scalars(stmt).all())


class ReportRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, **kwargs) -> Report:
        report = Report(**kwargs)
        self.session.add(report)
        self.session.flush()
        return report

    def get(self, report_id: int) -> Report | None:
        return self.session.get(Report, report_id)

    def list(self, limit: int = 50) -> list[Report]:
        stmt = select(Report).order_by(Report.created_at.desc()).limit(limit)
        return list(self.session.scalars(stmt).all())

    def update(self, report_id: int, **fields) -> None:
        report = self.session.get(Report, report_id)
        if report:
            for key, value in fields.items():
                setattr(report, key, value)

    def add_citations(self, report_id: int, citations: list[dict]) -> None:
        for c in citations:
            self.session.add(ReportCitation(report_id=report_id, **c))


class UsageRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def record(
        self,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        report_id: int = 0,
        cost: float = 0.0,
    ) -> None:
        self.session.add(
            LLMUsage(
                report_id=report_id,
                model=model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost=cost,
            )
        )
