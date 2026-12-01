"""OpenAI 兼容 LLM 适配器（重构版：统一走 http_client）。"""
from __future__ import annotations

import logging
import time

from app.adapters.http_client import call_provider, extract_success_fields
from app.adapters.provider_error import ProviderError
from app.adapters.llm.base import LLMAdapter, LLMMessage, LLMResult
from app.core.config import settings
from app.security.prompt_injection import scan_messages

logger = logging.getLogger("adapters.llm.openai_compatible")


class OpenAICompatibleLLM(LLMAdapter):
    """content_factory / growth 等内部服务使用的 LLM 适配器。

    外部 AI 调用统一走 call_provider()，自动处理：
    - Retry-After header 读取
    - 429 error.code 分类（quota 耗尽不可重试，限流可退避）
    - 指数退避（封顶 60s）
    - 不可重试错误直接返回明确指引
    """

    def __init__(self, max_retries: int = 2, timeout: int = 120) -> None:
        self.max_retries = max_retries
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(settings.llm_base_url and settings.llm_model and settings.llm_api_key)

    def complete(self, messages: list[LLMMessage], *, temperature: float = 0.2,
                 max_tokens: int = 2500) -> LLMResult:
        started = time.perf_counter()
        if not self.is_configured():
            return LLMResult(content="", model=settings.llm_model,
                             error="LLM 未配置（LLM_BASE_URL / LLM_MODEL / LLM_API_KEY）")

        # —— Prompt Injection 基础扫描（只 WARNING，不拦截）——
        try:
            raw_msgs = [{"role": m.role, "content": m.content} for m in messages]
            suspects = scan_messages(raw_msgs)
            if suspects:
                logger.warning("prompt_injection: %d suspicious message(s) detected", len(suspects))
                for s in suspects:
                    logger.warning("  role=%s patterns=%s preview=%s",
                                   s["role"], s["matched_patterns"], s["content_preview"])
        except Exception as exc:
            logger.debug("prompt_injection scan failed: %s", exc)

        url = settings.llm_base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": settings.llm_model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        latency_ms = int((time.perf_counter() - started) * 1000)

        try:
            data = call_provider(
                url, payload, headers,
                provider=_detect_provider(settings.llm_base_url),
                model=settings.llm_model,
                max_retries=self.max_retries,
                base_timeout=self.timeout,
            )
            fields = extract_success_fields(data, default_model=settings.llm_model)
            latency_ms = int((time.perf_counter() - started) * 1000)
            usage = fields["usage"] or {}
            usage.setdefault("latency_ms", latency_ms)
            return LLMResult(
                content=fields["content"],
                model=fields["model"],
                usage=usage,
                error=None,
            )
        except ProviderError as pe:
            latency_ms = latency_ms or pe.latency_ms
            return LLMResult(
                content="",
                model=settings.llm_model,
                usage={"latency_ms": latency_ms},
                error=f"{pe.front_code}: {pe.message}",
            )


def _detect_provider(base_url: str) -> str:
    host = base_url.lower()
    if "ark" in host or "volces" in host:
        return "doubao"
    if "openrouter" in host:
        return "openrouter"
    if "openai" in host:
        return "openai"
    if "deepseek" in host:
        return "deepseek"
    return "unknown"
