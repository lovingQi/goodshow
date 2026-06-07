"""文档上传与检索端点。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from invest_agent.api.deps import get_db, verify_api_key
from invest_agent.ingestion import parsers
from invest_agent.ingestion.pipeline import IngestionPipeline
from invest_agent.schemas.document import DocumentOut, IngestResponse
from invest_agent.storage.object_store import LocalObjectStore
from invest_agent.storage.repositories import DocumentRepository

router = APIRouter()


@router.post("/ingest/upload", response_model=IngestResponse, dependencies=[Depends(verify_api_key)])
async def upload_document(
    file: UploadFile = File(...),
    industry: str = Form(""),
    title: str = Form(""),
    publish_time: str = Form(""),
) -> IngestResponse:
    suffix = "." + (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else ""
    if suffix not in parsers.supported_extensions():
        raise HTTPException(
            status_code=415,
            detail=f"不支持的格式：{suffix or '未知'}（支持：{', '.join(parsers.supported_extensions())}）",
        )
    data = await file.read()
    store = LocalObjectStore()
    path, content_hash = store.save_bytes(file.filename or "upload.bin", data)

    pipeline = IngestionPipeline()
    try:
        result = pipeline.ingest(
            file_path=path,
            content_hash=content_hash,
            title=title or (file.filename or ""),
            industry=industry,
            publish_time=publish_time,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"入库失败：{exc}") from exc

    return IngestResponse(
        document_id=result.document_id,
        chunk_count=result.chunk_count,
        reused=result.reused,
    )


@router.get("/documents", response_model=list[DocumentOut], dependencies=[Depends(verify_api_key)])
def list_documents(
    industry: str | None = None,
    limit: int = 100,
    db: Session = Depends(get_db),
) -> list[DocumentOut]:
    docs = DocumentRepository(db).list(industry=industry, limit=limit)
    return [DocumentOut.model_validate(d) for d in docs]
