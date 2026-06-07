"""报告发起、查询、导出端点。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy.orm import Session

from invest_agent.api.deps import get_db, verify_api_key
from invest_agent.config import PROJECT_ROOT
from invest_agent.logging_config import get_logger
from invest_agent.report.generator import ReportGenerator
from invest_agent.report.renderer import export_docx
from invest_agent.schemas.report import (
    ReportCreateRequest,
    ReportCreateResponse,
    ReportListItem,
    ReportOut,
)
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories import ReportRepository, UsageRepository

logger = get_logger(__name__)
router = APIRouter()


def _run_generation(report_id: int, industry: str, time_window: str, template: str) -> None:
    """后台任务：生成报告并回写。"""
    try:
        generator = ReportGenerator()
        result = generator.generate(industry, time_window, template)
        with session_scope() as session:
            repo = ReportRepository(session)
            repo.update(report_id, status="done", content=result.content)
            repo.add_citations(
                report_id,
                [
                    {
                        "chunk_id": c.chunk_id,
                        "document_id": c.document_id,
                        "position": str(c.index),
                    }
                    for c in result.citations
                ],
            )
            usage_repo = UsageRepository(session)
            for model, ptok, ctok in result.usage:
                usage_repo.record(model, ptok, ctok, report_id=report_id)
        logger.info("报告生成完成：report_id=%d", report_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("报告生成失败：report_id=%d", report_id)
        with session_scope() as session:
            ReportRepository(session).update(report_id, status="failed", error=str(exc))


@router.post("/reports", response_model=ReportCreateResponse, dependencies=[Depends(verify_api_key)])
def create_report(req: ReportCreateRequest, background: BackgroundTasks) -> ReportCreateResponse:
    with session_scope() as session:
        report = ReportRepository(session).create(
            template_type=req.template,
            industry=req.industry,
            time_window=req.time_window,
            status="pending",
        )
        report_id = report.id
    background.add_task(_run_generation, report_id, req.industry, req.time_window, req.template)
    return ReportCreateResponse(report_id=report_id, status="pending")


@router.get("/reports", response_model=list[ReportListItem], dependencies=[Depends(verify_api_key)])
def list_reports(db: Session = Depends(get_db)) -> list[ReportListItem]:
    """历史报告列表（按创建时间倒序）。"""
    return [ReportListItem.model_validate(r) for r in ReportRepository(db).list()]


@router.get("/reports/{report_id}", response_model=ReportOut, dependencies=[Depends(verify_api_key)])
def get_report(report_id: int, db: Session = Depends(get_db)) -> ReportOut:
    report = ReportRepository(db).get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")
    return ReportOut.model_validate(report)


@router.get("/reports/{report_id}/export", dependencies=[Depends(verify_api_key)])
def export_report(report_id: int, format: str = "md", db: Session = Depends(get_db)):
    report = ReportRepository(db).get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")
    if report.status != "done":
        raise HTTPException(status_code=409, detail=f"报告尚未就绪（状态：{report.status}）")

    if format == "md":
        return PlainTextResponse(content=report.content, media_type="text/markdown")
    if format == "docx":
        out_dir = PROJECT_ROOT / "reports"
        out_path = str(out_dir / f"report_{report_id}.docx")
        export_docx(report.content, out_path)
        return FileResponse(
            out_path,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=f"report_{report_id}.docx",
        )
    raise HTTPException(status_code=400, detail="format 仅支持 md | docx")
