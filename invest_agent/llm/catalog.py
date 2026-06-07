"""模型目录与路由规则（首期：简单按任务类型选模型）。

后续可扩展为按成本/可用性/模板路由，并接入多 provider。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ModelSpec:
    """一个可调用模型的规格。"""

    model: str          # 传给 litellm 的模型名（OpenAI 兼容用 "openai/<model>"）
    api_base: str
    api_key: str
    kind: str           # "chat" | "embed"


# 任务类型 -> 用途说明（首期主笔与校验都用同一 chat 模型，预留区分位）
TASK_ROUTING = {
    "report_section": "chat",   # 报告分章节生成
    "intent": "chat",           # 意图理解
    "embed": "embed",           # 向量化
}
