# 投研智能体系统 —— 运行镜像（Python 3.10）
FROM python:3.10-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# 最小系统依赖（部分轮子在 slim 上需编译工具）
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install -r requirements.txt

# 见微自动登录（Playwright）为可选能力：如需启用，取消下行注释以预装浏览器
# RUN python -m playwright install --with-deps chromium

COPY . .

# 运行期数据与产物目录（compose 中挂载为卷以持久化）
RUN mkdir -p data reports

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1

CMD ["uvicorn", "invest_agent.main:app", "--host", "0.0.0.0", "--port", "8000"]
