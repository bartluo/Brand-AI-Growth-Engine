"""Embedding 适配器统一接口。"""
from __future__ import annotations

from abc import ABC, abstractmethod


class EmbeddingAdapter(ABC):
    name: str
    model: str
    dim: int

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """把一批文本转换为 L2 归一化向量。"""
        raise NotImplementedError
