"""Embedding 适配器注册表：按环境配置选择实现。"""
from __future__ import annotations

from functools import lru_cache

from app.adapters.embedding.base import EmbeddingAdapter
from app.core.config import settings


@lru_cache
def get_embedding_adapter() -> EmbeddingAdapter:
    provider = settings.embedding_provider
    if provider == "local-hashing":
        from app.adapters.embedding.local_hashing import LocalHashingEmbedding

        return LocalHashingEmbedding()
    if provider == "openai-compatible":
        from app.adapters.embedding.openai_compatible import OpenAICompatibleEmbedding

        return OpenAICompatibleEmbedding()
    raise ValueError(f"不支持的 Embedding 提供商: {provider}")
