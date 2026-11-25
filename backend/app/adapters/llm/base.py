from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class LLMMessage:
    role: str
    content: str


@dataclass
class LLMResult:
    content: str
    model: str
    usage: dict = field(default_factory=dict)
    error: str | None = None


class LLMAdapter(ABC):
    @abstractmethod
    def is_configured(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def complete(self, messages: list[LLMMessage], *, temperature: float = 0.2,
                 max_tokens: int = 2500) -> LLMResult:
        raise NotImplementedError
