"""采集任务的进程内内存注册表（异步采集 + 实时进度）。

说明：状态保存在进程内存，进程重启即丢失；适用于单 worker 开发/演示态。
若后续需要多 worker 或持久化，可替换为数据库表实现。
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field


@dataclass
class CollectJob:
    id: str
    status: str = "running"        # running / done / failed
    matched: int = 0               # 站内命中总数
    total: int = 0                 # 本次计划采集篇数
    attempted: int = 0
    ingested: int = 0
    skipped: int = 0
    current_title: str = ""
    failures: list[dict] = field(default_factory=list)
    error: str = ""
    created_at: float = field(default_factory=time.time)


class JobRegistry:
    def __init__(self) -> None:
        self._jobs: dict[str, CollectJob] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        job_id = uuid.uuid4().hex
        with self._lock:
            self._jobs[job_id] = CollectJob(id=job_id)
        return job_id

    def get(self, job_id: str) -> CollectJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **fields) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for key, value in fields.items():
                if hasattr(job, key):
                    setattr(job, key, value)

    def snapshot(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return {
                "job_id": job.id,
                "status": job.status,
                "matched": job.matched,
                "total": job.total,
                "attempted": job.attempted,
                "ingested": job.ingested,
                "skipped": job.skipped,
                "current_title": job.current_title,
                "failures": list(job.failures),
                "error": job.error,
            }


registry = JobRegistry()
