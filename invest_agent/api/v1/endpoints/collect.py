"""yanbaocool 采集端点：检索预览与采集入库。"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from invest_agent.api.deps import verify_api_key
from invest_agent.collectors.yanbaocool.auth import YanbaocoolAuthError
from invest_agent.collectors.yanbaocool.collector import YanbaocoolCollector
from invest_agent.collectors.yanbaocool.jobs import registry
from invest_agent.logging_config import get_logger
from invest_agent.schemas.collect import (
    CollectJobOut,
    CollectRequest,
    CollectResponse,
    ReportPreview,
)

logger = get_logger(__name__)
router = APIRouter()


@router.get(
    "/collect/yanbaocool/preview",
    response_model=list[ReportPreview],
    dependencies=[Depends(verify_api_key)],
)
def preview_yanbaocool(
    title_include: str = "",
    text_include: str = "",
    company: str = "",
    institution: list[str] = Query(default_factory=list),
    date_start: str = "",
    date_end: str = "",
    page_size: int = 20,
    sort_by: str = "relativity",
) -> list[ReportPreview]:
    """仅检索、不下载，返回命中列表供研究员确认。"""
    req = CollectRequest(
        title_include=title_include,
        text_include=text_include,
        company=company,
        institution=institution,
        date_start=date_start,
        date_end=date_end,
        page_size=page_size,
        sort_by=sort_by,
    )
    try:
        result = YanbaocoolCollector().preview(req)
    except YanbaocoolAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"检索失败：{exc}") from exc
    return [
        ReportPreview(id=i.id, date=i.date, title=i.title, institution=i.institution)
        for i in result.items
    ]


@router.post(
    "/collect/yanbaocool",
    response_model=CollectResponse,
    dependencies=[Depends(verify_api_key)],
)
def collect_yanbaocool(req: CollectRequest) -> CollectResponse:
    """检索 → 下载 → 入库。同步执行（受 max_items 与限速约束），返回采集统计。"""
    try:
        stats = YanbaocoolCollector().collect(req)
    except YanbaocoolAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return CollectResponse(
        matched=stats.matched,
        attempted=stats.attempted,
        ingested=stats.ingested,
        skipped=stats.skipped,
        failures=stats.failures,
    )


def _run_collect_job(job_id: str, req: CollectRequest) -> None:
    """后台任务：执行采集并把进度/结果实时写入任务注册表。"""
    try:
        stats = YanbaocoolCollector().collect(
            req, on_progress=lambda u: registry.update(job_id, **u)
        )
        registry.update(
            job_id,
            status="done",
            matched=stats.matched,
            attempted=stats.attempted,
            ingested=stats.ingested,
            skipped=stats.skipped,
            failures=stats.failures,
        )
        logger.info("采集任务完成：job_id=%s ingested=%d", job_id, stats.ingested)
    except YanbaocoolAuthError as exc:
        registry.update(job_id, status="failed", error=f"登录态获取失败：{exc}")
        logger.warning("采集任务鉴权失败：job_id=%s：%s", job_id, exc)
    except Exception as exc:  # noqa: BLE001
        registry.update(job_id, status="failed", error=str(exc))
        logger.exception("采集任务失败：job_id=%s", job_id)


@router.post(
    "/collect/yanbaocool/jobs",
    response_model=CollectJobOut,
    dependencies=[Depends(verify_api_key)],
)
def create_collect_job(req: CollectRequest, background: BackgroundTasks) -> CollectJobOut:
    """发起异步采集任务，立即返回 job_id；前端轮询 jobs/{job_id} 查看进度。"""
    job_id = registry.create()
    background.add_task(_run_collect_job, job_id, req)
    return CollectJobOut(**registry.snapshot(job_id))


@router.get(
    "/collect/yanbaocool/jobs/{job_id}",
    response_model=CollectJobOut,
    dependencies=[Depends(verify_api_key)],
)
def get_collect_job(job_id: str) -> CollectJobOut:
    snapshot = registry.snapshot(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="采集任务不存在")
    return CollectJobOut(**snapshot)
