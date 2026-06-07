#!/usr/bin/env bash
# 启动开发服务器
set -e
cd "$(dirname "$0")/.."
exec uvicorn invest_agent.main:app --host 0.0.0.0 --port 8000 --reload
