"""模型路由网关：对内提供统一 chat / embed，对外封装 litellm 多厂商。

首期：单 provider（OpenAI 兼容）。预留按任务路由、降级重试、token 计量。
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

import litellm
from tenacity import retry, stop_after_attempt, wait_exponential

from invest_agent.config import Settings, get_settings
from invest_agent.llm.providers import build_chat_spec, build_embed_spec
from invest_agent.logging_config import get_logger

logger = get_logger(__name__)

# token 计量回调签名：(model, prompt_tokens, completion_tokens) -> None
UsageHook = Callable[[str, int, int], None]


class LLMRouter:
    def __init__(
        self,
        settings: Settings | None = None,
        usage_hook: UsageHook | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.chat_spec = build_chat_spec(self.settings)
        self.embed_spec = build_embed_spec(self.settings)
        self.usage_hook = usage_hook
        # 降低 litellm 自身日志噪声
        litellm.suppress_debug_info = True

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        reraise=True,
    )
    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """调用 chat 模型，返回文本内容。"""
        resp: Any = litellm.completion(
            model=self.chat_spec.model,
            messages=messages,
            api_base=self.chat_spec.api_base,
            api_key=self.chat_spec.api_key,
            temperature=(
                temperature if temperature is not None else self.settings.llm_temperature
            ),
            max_tokens=max_tokens or self.settings.llm_max_tokens,
        )
        self._record_usage(resp)
        return resp.choices[0].message.content or ""

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        reraise=True,
    )
    def embed(self, texts: list[str]) -> list[list[float]]:
        """批量向量化，返回与输入等长的向量列表。"""
        if not texts:
            return []
        resp: Any = litellm.embedding(
            model=self.embed_spec.model,
            input=texts,
            api_base=self.embed_spec.api_base,
            api_key=self.embed_spec.api_key,
        )
        # litellm 返回 data 按输入顺序排列
        return [item["embedding"] for item in resp.data]

    def embed_one(self, text: str) -> list[float]:
        vectors = self.embed([text])
        return vectors[0] if vectors else []

    def _record_usage(self, resp: Any) -> None:
        if not self.usage_hook:
            return
        try:
            usage = getattr(resp, "usage", None)
            if usage is None:
                return
            self.usage_hook(
                self.chat_spec.model,
                int(getattr(usage, "prompt_tokens", 0) or 0),
                int(getattr(usage, "completion_tokens", 0) or 0),
            )
        except Exception as exc:  # 计量失败不应中断主流程
            logger.warning("记录 token 用量失败: %s", exc)
