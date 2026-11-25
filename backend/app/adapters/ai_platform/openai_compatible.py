"""OpenAI 兼容 Chat Completions 适配器（ARK / OpenRouter 等均可复用）。

密钥仅来自环境变量/ .env，代码不内置任何密钥；
内置超时与指数退避重试，原始响应完整保留。
"""
from __future__ import annotations

import time

import httpx

from app.adapters.ai_platform.base import (
    ChatAdapter,
    ChatRequest,
    ChatResponse,
    PlatformNotConfiguredError,
)
from app.core.config import settings
from app.core.exceptions import ValidationError


class OpenAICompatibleChatAdapter(ChatAdapter):
    adapter_key = "openai-compatible"

    def __init__(self, platform_code: str, max_retries: int = 2, timeout: int = 90) -> None:
        self.platform_code = platform_code
        self.max_retries = max_retries
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(settings.llm_provider == "openai-compatible"
                    and settings.llm_base_url and settings.llm_model and settings.llm_api_key)

    def chat(self, request: ChatRequest) -> ChatResponse:
        if not self.is_configured():
            raise PlatformNotConfiguredError(
                f"平台 {self.platform_code} 未配置 LLM_BASE_URL/LLM_MODEL/LLM_API_KEY"
            )
        model = request.model or settings.llm_model
        messages = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.question})
        payload: dict = {"model": model, "messages": messages, "max_tokens": 1200}
        # 联网开关仅在供应商支持时透传，不支持的供应商忽略该字段
        if request.web_search:
            payload["web_search_options"] = {"search_context_size": "medium"}

        url = settings.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {settings.llm_api_key}", "Content-Type": "application/json"}
        started = time.perf_counter()
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                resp = httpx.post(url, json=payload, headers=headers, timeout=self.timeout)
                if resp.status_code in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                    time.sleep(1.5 ** attempt)
                    continue
                resp.raise_for_status()
                data = resp.json()
                latency = int((time.perf_counter() - started) * 1000)
                content = data["choices"][0]["message"].get("content") or ""
                return ChatResponse(
                    content=content,
                    model=data.get("model", model),
                    platform_code=self.platform_code,
                    web_search=request.web_search,
                    latency_ms=latency,
                    token_usage=data.get("usage", {}),
                    raw=data,
                )
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(1.5 ** attempt)
        latency = int((time.perf_counter() - started) * 1000)
        return ChatResponse(
            content="", model=model, platform_code=self.platform_code,
            web_search=request.web_search, latency_ms=latency,
            error=f"{last_error.__class__.__name__}: {str(last_error)[:200]}",
        )


class ManualInputAdapter(ChatAdapter):
    """无官方 API 平台的人工录入通道：不绕过任何访问控制，只接收人工粘贴的回答。"""

    adapter_key = "manual-input"
    supports_manual_input = True

    def __init__(self, platform_code: str) -> None:
        self.platform_code = platform_code

    def is_configured(self) -> bool:
        return True  # 人工通道始终可用，但不会自动发起调用

    def chat(self, request: ChatRequest) -> ChatResponse:
        raise ValidationError(
            f"平台 {self.platform_code} 无官方 API，不支持自动调用；请使用人工测试录入接口提交回答"
        )
