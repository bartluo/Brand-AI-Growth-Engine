"""OpenAI 兼容 Chat Completions 适配器（重构版：统一走 http_client）。

密钥仅来自环境变量/ .env，代码不内置任何密钥；
错误处理、重试、退避全部下沉到 http_client.call_provider()。
"""
from __future__ import annotations

import time

from app.adapters.http_client import call_provider, extract_success_fields
from app.adapters.provider_error import ProviderError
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
        messages: list[dict] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.question})
        payload: dict = {"model": model, "messages": messages, "max_tokens": 1200}
        if request.web_search:
            payload["web_search_options"] = {"search_context_size": "medium"}

        url = settings.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        started = time.perf_counter()

        try:
            data = call_provider(
                url, payload, headers,
                provider=self.platform_code,
                model=model,
                max_retries=self.max_retries,
                base_timeout=self.timeout,
            )
            latency = int((time.perf_counter() - started) * 1000)
            fields = extract_success_fields(data, default_model=model)
            return ChatResponse(
                content=fields["content"],
                model=fields["model"],
                platform_code=self.platform_code,
                web_search=request.web_search,
                latency_ms=latency,
                token_usage=fields["usage"],
                raw=data,
            )
        except ProviderError as pe:
            latency = int((time.perf_counter() - started) * 1000)
            return ChatResponse(
                content="", model=model, platform_code=self.platform_code,
                web_search=request.web_search, latency_ms=latency,
                # 面向 pipeline / 用户的错误摘要
                error=f"{pe.front_code}: {pe.message}",
                raw={
                    "error_code": pe.error_code,
                    "vendor_message": pe.vendor_message[:500],
                    "latency_ms": latency,
                },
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
