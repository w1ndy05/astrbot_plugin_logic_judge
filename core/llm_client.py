from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass
from typing import Any


class LLMCallError(RuntimeError):
    pass


@dataclass(slots=True)
class LLMResponse:
    text: str
    provider_id: str


class AstrBotLLMClient:
    """Small adapter around AstrBot's provider API without persona/history."""

    def __init__(self, context: Any, *, timeout: int = 120, retries: int = 1) -> None:
        self.context = context
        self.timeout = max(10, int(timeout))
        self.retries = max(0, int(retries))

    async def provider_for(self, event: Any, configured: str = "") -> str:
        if configured:
            return configured
        getter = getattr(self.context, "get_current_chat_provider_id", None)
        if getter:
            value = getter(event.unified_msg_origin)
            if inspect.isawaitable(value):
                value = await value
            if value:
                return str(value)
        raise LLMCallError("未配置可用的 AstrBot LLM 提供商。")

    async def generate(
        self,
        event: Any,
        *,
        prompt: str,
        system_prompt: str,
        provider_id: str = "",
    ) -> LLMResponse:
        selected = await self.provider_for(event, provider_id)
        error: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                response = await asyncio.wait_for(
                    self.context.llm_generate(
                        chat_provider_id=selected,
                        prompt=prompt,
                        system_prompt=system_prompt,
                        contexts=[],
                    ),
                    timeout=self.timeout,
                )
                text = getattr(response, "completion_text", None) or getattr(response, "text", None)
                if not text:
                    text = str(response)
                if not text.strip():
                    raise LLMCallError("模型返回了空结果。")
                return LLMResponse(text=text, provider_id=selected)
            except Exception as exc:
                error = exc
                if attempt < self.retries:
                    await asyncio.sleep(min(2**attempt, 4))
        raise LLMCallError(f"模型调用失败：{error}") from error
