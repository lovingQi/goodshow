"""根据配置构造模型规格（首期单 provider，OpenAI 兼容）。"""
from __future__ import annotations

from invest_agent.config import Settings, get_settings
from invest_agent.llm.catalog import ModelSpec


def build_chat_spec(settings: Settings | None = None) -> ModelSpec:
    s = settings or get_settings()
    return ModelSpec(
        model=f"openai/{s.llm_chat_model}",
        api_base=s.llm_base_url,
        api_key=s.llm_api_key,
        kind="chat",
    )


def build_embed_spec(settings: Settings | None = None) -> ModelSpec:
    s = settings or get_settings()
    return ModelSpec(
        model=f"openai/{s.embedding_model}",
        api_base=s.effective_embedding_base_url,
        api_key=s.effective_embedding_api_key,
        kind="embed",
    )
