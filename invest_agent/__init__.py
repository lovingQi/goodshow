"""投研知识库 + 智能体报告生成系统（首期最小闭环）。

模块划分：
- config / logging_config：配置与日志
- llm：LLM 接入与模型路由（chat / embed）
- storage：关系库 ORM、仓储、原始文件存储
- ingestion：文档解析 → 清洗 → 分块 → 向量化 → 入库
- retrieval：向量库封装与 RAG 召回
- report：报告模板、生成、引用证据链、渲染导出
- api：FastAPI 接口层
"""

__version__ = "0.1.0"
