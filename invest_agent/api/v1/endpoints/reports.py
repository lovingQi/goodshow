"""报告发起、查询、导出端点。"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy.orm import Session

from invest_agent.api.deps import get_db, verify_api_key
from invest_agent.config import PROJECT_ROOT
from invest_agent.faces.base import FaceTarget
from invest_agent.logging_config import get_logger
from invest_agent.report.generator import ReportGenerator
from invest_agent.report.orchestrator import ReportOrchestrator
from invest_agent.report.renderer import export_docx, export_pdf
from invest_agent.report.template_registry import get_blueprint
from invest_agent.schemas.report import (
    ReportCreateRequest,
    ReportCreateResponse,
    ReportListItem,
    ReportOut,
    ReportPatch,
)
from invest_agent.schemas.template import ExtendedReportRequest
from invest_agent.storage.database import session_scope
from invest_agent.storage.repositories import ReportRepository, UsageRepository

logger = get_logger(__name__)
router = APIRouter()


def _write_brief_payload(report_id: int, industry: str, time_window: str, result) -> str:
    """把行业简报也写成结构化载荷（faces 为空），统一 /reports/{id}/data 接口。"""
    import datetime as _dt

    payload = {
        "template_id": "brief",
        "template_name": "行业简报",
        "generated_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "target": {"level": "industry", "code": "", "name": industry,
                   "industry": industry, "market": "A"},
        "content": result.content,
        "faces": [],
        "references": [
            {"index": c.index, "title": c.title, "publish_time": c.publish_time}
            for c in result.citations
        ],
    }
    out_dir = PROJECT_ROOT / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    data_path = str(out_dir / f"report_{report_id}.json")
    Path(data_path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return data_path


def _run_generation(report_id: int, industry: str, time_window: str, template: str) -> None:
    """后台任务：生成报告并回写。"""
    try:
        generator = ReportGenerator()
        result = generator.generate(industry, time_window, template)
        data_path = _write_brief_payload(report_id, industry, time_window, result)
        with session_scope() as session:
            repo = ReportRepository(session)
            repo.update(report_id, status="done", content=result.content, file_path=data_path)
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


def _run_extended_generation(report_id: int, req_data: dict) -> None:
    """后台任务：五面体系报告（按模板蓝图编排）。"""
    try:
        target = FaceTarget(
            level=req_data["level"], code=req_data["code"], name=req_data["name"],
            industry=req_data["industry"], market=req_data["market"],
        )
        orchestrator = ReportOrchestrator()
        result = orchestrator.orchestrate(
            template_id=req_data["template_id"],
            target=target,
            time_window=req_data["time_window"],
            faces_override=req_data["faces_override"] or None,
        )
        out_dir = PROJECT_ROOT / "reports"
        out_dir.mkdir(parents=True, exist_ok=True)
        data_path = str(out_dir / f"report_{report_id}.json")
        Path(data_path).write_text(
            json.dumps(result.to_payload(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        with session_scope() as session:
            ReportRepository(session).update(
                report_id, status="done", content=result.content, file_path=data_path
            )
            usage_repo = UsageRepository(session)
            for model, ptok, ctok in result.usage:
                usage_repo.record(model, ptok, ctok, report_id=report_id)
        logger.info("扩展报告生成完成：report_id=%d 模板=%s", report_id, req_data["template_id"])
    except Exception as exc:  # noqa: BLE001
        logger.exception("扩展报告生成失败：report_id=%d", report_id)
        with session_scope() as session:
            ReportRepository(session).update(report_id, status="failed", error=str(exc))


@router.post("/reports/extended", response_model=ReportCreateResponse, dependencies=[Depends(verify_api_key)])
def create_extended_report(req: ExtendedReportRequest, background: BackgroundTasks) -> ReportCreateResponse:
    """按模板蓝图（P1…）编排五面，生成个股/行业报告。"""
    blueprint = get_blueprint(req.template_id)
    if blueprint is None:
        raise HTTPException(status_code=404, detail=f"未知或未启用的模板蓝图：{req.template_id}")
    display = req.name or req.code or req.industry
    with session_scope() as session:
        report = ReportRepository(session).create(
            template_type=req.template_id,
            industry=display,
            time_window=req.time_window,
            status="pending",
        )
        report_id = report.id
    background.add_task(_run_extended_generation, report_id, req.model_dump())
    return ReportCreateResponse(report_id=report_id, status="pending")


@router.get("/reports/{report_id}/data", dependencies=[Depends(verify_api_key)])
def get_report_data(report_id: int, db: Session = Depends(get_db)) -> dict:
    """扩展报告的结构化载荷（含五面图表），供前端可视化。"""
    report = ReportRepository(db).get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")
    if not report.file_path or not Path(report.file_path).exists():
        raise HTTPException(status_code=404, detail="该报告无结构化数据（可能为旧版行业简报）")
    return json.loads(Path(report.file_path).read_text(encoding="utf-8"))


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


@router.patch("/reports/{report_id}", response_model=ReportOut, dependencies=[Depends(verify_api_key)])
def patch_report(report_id: int, body: ReportPatch, db: Session = Depends(get_db)) -> ReportOut:
    """更新报告收藏标记 / 标签。"""
    repo = ReportRepository(db)
    report = repo.get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")
    fields = {}
    if body.is_favorite is not None:
        fields["is_favorite"] = body.is_favorite
    if body.tags is not None:
        fields["tags"] = body.tags.strip()
    repo.update(report_id, **fields)
    db.commit()
    return ReportOut.model_validate(repo.get(report_id))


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
    if format == "pdf":
        out_dir = PROJECT_ROOT / "reports"
        out_path = str(out_dir / f"report_{report_id}.pdf")
        try:
            export_pdf(report.content, out_path)
        except ImportError as exc:
            raise HTTPException(status_code=501, detail=f"PDF 导出依赖未安装：{exc}") from exc
        return FileResponse(out_path, media_type="application/pdf", filename=f"report_{report_id}.pdf")
    raise HTTPException(status_code=400, detail="format 仅支持 md | docx | pdf")
