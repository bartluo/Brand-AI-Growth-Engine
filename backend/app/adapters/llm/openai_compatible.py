"""OpenAI 兼容 LLM 适配器：超时、重试、用量记录。"""
from __future__ import annotations

import time

import httpx

from app.adapters.llm.base import LLMAdapter, LLMMessage, LLMResult
from app.core.config import settings


class OpenAICompatibleLLM(LLMAdapter):
    def __init__(self, max_retries: int = 2, timeout: int = 120) -> None:
        self.max_retries = max_retries
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(settings.llm_base_url and settings.llm_model and settings.llm_api_key)

    def complete(self, messages: list[LLMMessage], *, temperature: float = 0.2,
                 max_tokens: int = 2500) -> LLMResult:
        if not self.is_configured():
            return LLMResult(content="", model=settings.llm_model, error="LLM 未配置")
        url = settings.llm_base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": settings.llm_model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {"Authorization": f"Bearer {settings.llm_api_key}", "Content-Type": "application/json"}
        last_error: Exception | None = None
        started = time.perf_counter()
        for attempt in range(self.max_retries + 1):
            try:
                response = httpx.post(url, json=payload, headers=headers, timeout=self.timeout)
                if response.status_code in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                    time.sleep(1.5 ** attempt)
                    continue
                response.raise_for_status()
                data = response.json()
                return LLMResult(
                    content=data["choices"][0]["message"]["content"] or "",
                    model=data.get("model", settings.llm_model),
                    usage=data.get("usage", {}),
                )
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(1.5 ** attempt)
        return LLMResult(
            content="",
            model=settings.llm_model,
            usage={"latency_ms": int((time.perf_counter() - started) * 1000)},
            error=f"{last_error.__class__.__name__}: {str(last_error)[:200]}",
        )
