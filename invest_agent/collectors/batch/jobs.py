"""全A批处理采集的进程内内存任务表（异步执行 + 实时进度）。

状态保存在进程内存，进程重启即丢失；适用于单 worker 部署。手动一键采集走此注册表
（实时进度条）；每日定时采集走 scheduler 的 TaskRun 历史。
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field


@dataclass
class FullCollectJob:
    id: str
    status: str = "running"        # running / done / failed
    phase: str = ""               # north / collecting / done
    total: int = 0                # 计划处理单元数（代码×类目）
    done: int = 0
    ok: int = 0
    failed: int = 0
    skipped: int = 0
    current_code: str = ""
    failures: list[dict] = field(default_factory=list)
    error: str = ""
    created_at: float = field(default_factory=time.time)


class FullJobRegistry:
    def __init__(self) -> None:
        self._jobs: dict[str, FullCollectJob] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        job_id = uuid.uuid4().hex
        with self._lock:
            self._jobs[job_id] = FullCollectJob(id=job_id)
        return job_id

    def get(self, job_id: str) -> FullCollectJob | None:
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
                "phase": job.phase,
                "total": job.total,
                "done": job.done,
                "ok": job.ok,
                "failed": job.failed,
                "skipped": job.skipped,
                "current_code": job.current_code,
                "failures": list(job.failures),
                "error": job.error,
            }


registry = FullJobRegistry()
