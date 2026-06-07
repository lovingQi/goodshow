"""FastAPI 应用入口。"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from invest_agent.api.v1.router import api_router
from invest_agent.config import get_settings
from invest_agent.logging_config import get_logger, setup_logging
from invest_agent.scheduler import shutdown_scheduler, start_scheduler
from invest_agent.storage.database import init_db

settings = get_settings()
setup_logging(settings.log_level)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    start_scheduler(settings)
    logger.info("数据库已初始化；服务启动完成。")
    yield
    shutdown_scheduler()


app = FastAPI(
    title="投研智能体系统（首期）",
    version="0.1.0",
    description="文档 → 知识库 → 单模板报告 最小闭环",
    lifespan=lifespan,
)
app.include_router(api_router, prefix="/api/v1")

# 内嵌前端单页（同源，无需 CORS）：访问 /ui/
_static_dir = Path(__file__).resolve().parent / "static"
_static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/ui", StaticFiles(directory=str(_static_dir), html=True), name="ui")


@app.get("/")
def root() -> dict:
    return {"service": "invest-agent", "docs": "/docs", "api": "/api/v1", "ui": "/ui/"}
