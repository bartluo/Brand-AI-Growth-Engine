"""AI 平台聊天适配器统一契约。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class ChatRequest:
    question: str
    model: str
    web_search: bool = False
    language: str = "zh-CN"
    system_prompt: str | None = None


@dataclass
class ChatResponse:
    content: str
    model: str
    platform_code: str
    web_search: bool
    latency_ms: int
    token_usage: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)
    error: str | None = None


class PlatformNotConfiguredError(RuntimeError):
    """平台缺少 API 配置时抛出，前端必须明确显示"未配置"。"""


class ChatAdapter(ABC):
    platform_code: str
    adapter_key: str
    supports_manual_input: bool = False

    @abstractmethod
    def is_configured(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def chat(self, request: ChatRequest) -> ChatResponse:
        raise NotImplementedError
