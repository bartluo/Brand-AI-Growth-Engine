from __future__ import annotations

from functools import lru_cache

from app.adapters.llm.base import LLMAdapter
from app.core.config import settings


@lru_cache
def get_llm() -> LLMAdapter:
    if settings.llm_provider == "openai-compatible":
        from app.adapters.llm.openai_compatible import OpenAICompatibleLLM

        return OpenAICompatibleLLM()
    from app.adapters.llm.openai_compatible import OpenAICompatibleLLM

    return OpenAICompatibleLLM()
