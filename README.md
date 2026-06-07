# 投研智能体系统（首期最小闭环）

基于本地知识库 + LLM 的投研报告生成系统。首期打通 **「文档 → 知识库 → 单模板报告」** 端到端主链路，作为后续完整系统的工程底座。

> 配套设计文档见 `docs/`：`投研需求.md`、`技术开发文档.md`、`部署方案文档.md`、`疑问记录文档.md`。

## 首期能力范围

- 文档上传（PDF / Word / TXT / HTML）→ 解析 → 清洗 → 语义分块
- 中文 Embedding 向量化 → 写入 Milvus（Lite）+ 元数据入关系库
- 单路向量召回（RAG）
- 「行业简报」单模板报告生成，带引用证据链，导出 Markdown / docx
- FastAPI 接口 + 端到端冒烟脚本

**首期未含**（后续期）：采集爬虫、多路召回/Rerank、4 套模板全、定时调度、三级审核流转、SSO、Web 前端、Celery 分布式、PDF 精排、MonoAgent 集成。详见 `docs/技术开发文档.md` 与 `docs/部署方案文档.md`。

## 技术栈（Python 3.10）

FastAPI · SQLAlchemy(SQLite) · Milvus Lite(pymilvus) · litellm(OpenAI 兼容) · PyMuPDF/python-docx · Jinja2

## 快速开始

```bash
# 1. 激活环境
source ~/rich/TradingAgents/tradingagents_env/bin/activate

# 2. 安装依赖
pip install -r requirements.txt

# 3. 配置
cp .env.example .env   # 填入 LLM_API_KEY、EMBEDDING_* 等

# 4. 启动服务
bash scripts/run_dev.sh
# 或：uvicorn invest_agent.main:app --reload

# 5. 端到端冒烟（上传样例 → 生成简报 → 导出）
python scripts/smoke_e2e.py
```

## 运行测试

```bash
# 纯逻辑 + 主链路冒烟测试（用 mock LLM，无需联网）
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q
```

> 说明：当前 venv 混入了 ROS 的 `launch_testing` pytest 插件（依赖缺失），故用 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` 禁用第三方插件自动加载。干净环境可直接 `pytest -q`。

## 主要接口

| 方法 | 路径 | 说明 |
|------|------|------|
| GET  | `/api/v1/health` | 健康检查 |
| POST | `/api/v1/ingest/upload` | 上传文档并入库 |
| GET  | `/api/v1/documents` | 按行业检索文档元数据 |
| POST | `/api/v1/reports` | 发起报告生成（行业/时间窗/模板） |
| GET  | `/api/v1/reports/{id}` | 查询报告状态/正文 |
| GET  | `/api/v1/reports/{id}/export?format=md\|docx` | 导出报告 |

## 目录结构

```text
invest_agent/
├── config.py / logging_config.py
├── llm/         # 模型路由：chat / embed
├── ingestion/   # 解析→清洗→分块→向量化→入库
├── retrieval/   # 向量库封装 + 召回
├── report/      # 模板/生成/引用/渲染
├── storage/     # ORM/仓储/原文存储
├── schemas/     # Pydantic DTO
└── api/         # FastAPI 路由
```
