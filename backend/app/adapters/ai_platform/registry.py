"""AI 平台适配器注册表：平台 code → 适配器实例。"""
from __future__ import annotations

from functools import lru_cache

from app.adapters.ai_platform.base import ChatAdapter
from app.adapters.ai_platform.openai_compatible import ManualInputAdapter, OpenAICompatibleChatAdapter
from app.core.exceptions import ValidationError


@lru_cache
def get_chat_adapter(platform_code: str, adapter_key: str) -> ChatAdapter:
    if adapter_key == "openai-compatible":
        return OpenAICompatibleChatAdapter(platform_code)
    if adapter_key == "manual-input":
        return ManualInputAdapter(platform_code)
    raise ValidationError(f"未知的平台适配器类型: {adapter_key}")
