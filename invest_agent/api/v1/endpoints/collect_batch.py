"""全A结构化数据批处理采集端点（异步 job + 实时进度 + 失败重采）。"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from invest_agent.api.deps import verify_api_key
from invest_agent.collectors.batch.full_market import FullMarketCollector
from invest_agent.collectors.batch.jobs import registry
from invest_agent.logging_config import get_logger
from invest_agent.schemas.collect import FullCollectJobOut, FullCollectRequest

logger = get_logger(__name__)
router = APIRouter()


def _run_full_job(job_id: str, kinds: list[str], refresh_universe: bool) -> None:
    try:
        result = FullMarketCollector().run(
            kinds=tuple(kinds),
            refresh_universe=refresh_universe,
            progress=lambda u: registry.update(job_id, **u),
        )
        registry.update(job_id, status="done", **result)
        logger.info("全A采集任务完成：job_id=%s ok=%s failed=%s", job_id, result["ok"], result["failed"])
    except Exception as exc:  # noqa: BLE001
        registry.update(job_id, status="failed", error=str(exc))
        logger.exception("全A采集任务失败：job_id=%s", job_id)


def _run_retry_job(job_id: str, failures: list[dict]) -> None:
    try:
        result = FullMarketCollector().run_failed(
            failures, progress=lambda u: registry.update(job_id, **u)
        )
        registry.update(job_id, status="done", **result)
        logger.info("全A失败重采完成：job_id=%s ok=%s failed=%s", job_id, result["ok"], result["failed"])
    except Exception as exc:  # noqa: BLE001
        registry.update(job_id, status="failed", error=str(exc))
        logger.exception("全A失败重采失败：job_id=%s", job_id)


@router.post(
    "/collect/all",
    response_model=FullCollectJobOut,
    dependencies=[Depends(verify_api_key)],
)
def create_full_job(req: FullCollectRequest, background: BackgroundTasks) -> FullCollectJobOut:
    """发起全A增量采集任务，立即返回 job_id；前端轮询 /collect/all/jobs/{job_id}。"""
    job_id = registry.create()
    background.add_task(_run_full_job, job_id, req.kinds, req.refresh_universe)
    return FullCollectJobOut(**registry.snapshot(job_id))


@router.get(
    "/collect/all/jobs/{job_id}",
    response_model=FullCollectJobOut,
    dependencies=[Depends(verify_api_key)],
)
def get_full_job(job_id: str) -> FullCollectJobOut:
    snapshot = registry.snapshot(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="采集任务不存在")
    return FullCollectJobOut(**snapshot)


@router.post(
    "/collect/all/jobs/{job_id}/retry",
    response_model=FullCollectJobOut,
    dependencies=[Depends(verify_api_key)],
)
def retry_full_job(job_id: str, background: BackgroundTasks) -> FullCollectJobOut:
    """重采上一任务的失败项（按 code×kind）。"""
    snapshot = registry.snapshot(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="采集任务不存在")
    failures = snapshot.get("failures") or []
    if not failures:
        raise HTTPException(status_code=400, detail="该任务无失败项可重采")
    new_id = registry.create()
    background.add_task(_run_retry_job, new_id, failures)
    return FullCollectJobOut(**registry.snapshot(new_id))
