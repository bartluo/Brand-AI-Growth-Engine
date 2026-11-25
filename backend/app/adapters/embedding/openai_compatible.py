"""OpenAI 兼容协议 Embedding 适配器（按需启用，密钥仅来自环境变量）。"""
from __future__ import annotations

import httpx

from app.adapters.embedding.base import EmbeddingAdapter
from app.core.config import settings
from app.core.exceptions import ValidationError


class OpenAICompatibleEmbedding(EmbeddingAdapter):
    name = "openai-compatible"

    def __init__(self) -> None:
        if not (settings.embedding_base_url and settings.embedding_model and settings.embedding_api_key):
            raise ValidationError("OpenAI 兼容 Embedding 未完整配置 EMBEDDING_BASE_URL/MODEL/API_KEY")
        self.base_url = settings.embedding_base_url.rstrip("/")
        self.model = settings.embedding_model
        self.dim = settings.embedding_dim

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        with httpx.Client(timeout=30) as client:
            resp = client.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {settings.embedding_api_key}"},
                json={"model": self.model, "input": texts},
            )
            resp.raise_for_status()
            data = resp.json()
        return [item["embedding"] for item in data["data"]]
