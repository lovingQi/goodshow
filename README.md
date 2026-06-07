# 投研智能体系统（五面闭环）

基于本地知识库 + 多源结构化数据 + LLM 的投研报告系统。围绕股票投资研究的 **五个面**——
**基本面 / 题材面 / 情绪面 / 资金面 / 技术面**——构建可独立闭环、可组合编排的 Agent 体系，
支持 **个股** 与 **行业** 两种粒度，并以现代 SPA 前端一站式呈现。

> 配套设计文档见 `docs/`：`见微接口契约.md`、`技术开发文档.md`、`部署方案文档.md`、`疑问记录文档.md`。

## 能力总览

- **五面 Agent（`invest_agent/faces/`）**：每个面独立采集→落库→加工→构图→LLM 小结闭环
  - 基本面：见微财务数据（公司画像 + 报表）+ 研报 RAG，行业级支持成分股聚合
  - 题材面：见微全网舆情衍生的事件驱动机会（公司 / 行业 / 全市场）
  - 情绪面：舆情加工为「情绪温度分」（维度加权 + 时间衰减，公司 / 行业 / 宏观分层曲线）
  - 资金面：东方财富主力净流入 / 龙虎榜 / 北向（部分源不可达时降级展示）
  - 技术面：akshare（新浪源）日线 + stockstats 计算 MACD / RSI / 均线(MA/EMA)
- **报告编排（`report/orchestrator.py` + `template_registry.py`）**：按模板蓝图（P1–P15）
  调度所需面，聚合为结构化载荷 + LLM 合成正文，导出 Markdown / docx
- **双轨存储**：结构化市场数据入关系库（SQLite/可切 PostgreSQL，按需取）；研报文本向量化入 Milvus Lite（RAG）
- **现代前端 SPA**（`invest_agent/static/`，Vue3 + ECharts，免构建、同源 `/ui/`）：
  研究台 / 报告（正文 + 分面图表）/ 历史 / 数据采集 四视图
- **定时调度**（`scheduler.py`，APScheduler，默认关闭）：交易日定时采集舆情/事件 + 重算温度分

## 技术栈（Python 3.10）

FastAPI · SQLAlchemy(SQLite) · Milvus Lite(pymilvus) · litellm(OpenAI 兼容) ·
httpx · akshare · stockstats / pandas · cryptography · APScheduler · 前端 Vue3 + ECharts(vendored)

## 快速开始

```bash
# 1. 激活环境
source ~/rich/TradingAgents/tradingagents_env/bin/activate

# 2. 安装依赖
pip install -r requirements.txt

# 3. 配置
cp .env.example .env   # 填入 LLM_API_KEY、EMBEDDING_*、JIANWEI_AUTH_TOKEN 等

# 4. 启动服务（含前端）
uvicorn invest_agent.main:app --host 127.0.0.1 --port 8000
# 浏览器打开前端工作台：
#   http://127.0.0.1:8000/ui/
```

> 定时调度默认关闭，部署时在 `.env` 设 `SCHEDULER_ENABLED=true`（可选 `SCHEDULER_DAILY_CRON`）开启。

## 主要接口

| 方法 | 路径 | 说明 |
|------|------|------|
| GET  | `/api/v1/health` | 健康检查 |
| GET  | `/api/v1/templates[?include_disabled=]` | 报告模板蓝图（P1–P15） |
| GET  | `/api/v1/faces` | 已实现的面列表 |
| POST | `/api/v1/faces/{key}/run` | 单面试跑（含图表，调试/前端按面取数） |
| POST | `/api/v1/reports/extended` | 按模板编排五面，生成个股/行业报告 |
| GET  | `/api/v1/reports/{id}` | 报告状态/正文 |
| GET  | `/api/v1/reports/{id}/data` | 报告结构化载荷（含分面图表） |
| GET  | `/api/v1/reports/{id}/export?format=md\|docx` | 导出报告 |
| GET  | `/api/v1/instruments/search?q=` | 标的检索 |
| GET  | `/api/v1/industries` | 已入库行业（含成分股数） |
| POST | `/api/v1/collect/jianwei/financial` | 采集个股基本面（见微） |
| POST | `/api/v1/collect/prices?code=` | 采集日线行情（技术面，akshare） |
| POST | `/api/v1/collect/capital?code=` | 采集资金面（东方财富） |
| POST | `/api/v1/collect/jianwei/sentiment` | 采集全网舆情 + 重算温度分 |
| POST | `/api/v1/collect/jianwei/events` | 提炼事件机会（题材面） |

## 报告模板（P1–P15）

已解锁（输入完全来自五面数据）：
- 个股：`P1` 初始调研、`P2` PVE/PVP、`P3` 事件博弈、`P4` 关注清单、`P8` 宏观敏感度、`P9` 估值泡沫、`P15` 事件深度洞察
- 行业：`P14` 行业板块研究
- 市场：`P13` 市场扫描

暂未解锁（依赖用户私有上下文：持仓/成交/期权/纪律）：`P5` `P6` `P7` `P10` `P11` `P12`。

## 目录结构

```text
invest_agent/
├── config.py / logging_config.py / scheduler.py
├── llm/            # 模型路由：chat / embed
├── ingestion/      # 研报解析→清洗→分块→向量化→入库
├── retrieval/      # 向量库封装 + 召回（RAG）
├── collectors/     # jianwei / akshare / eastmoney 数据采集
├── faces/          # 五面 Agent（base/registry + 5 个面 + 情绪温度分）
├── report/         # 模板蓝图 / 编排器 / 渲染 / 导出
├── storage/        # ORM（含 models_market）/ 仓储 / 原文存储
├── schemas/        # Pydantic DTO
├── api/            # FastAPI 路由
└── static/         # 前端 SPA（Vue3 + ECharts，免构建）
```
