"""离线本地 Embedding：jieba 分词 + 特征哈希（HashingVectorizer）。

这是真实的文本向量化与余弦相似度检索，不依赖外部 API、不含任何密钥；
与 pgvector 配合完成语义近邻搜索。生产可切换为 openai-compatible 适配器。
"""
from __future__ import annotations

import jieba
from sklearn.feature_extraction.text import HashingVectorizer

from app.adapters.embedding.base import EmbeddingAdapter
from app.core.config import settings


def _tokenize(text: str) -> list[str]:
    # 英文按小写词、中文按 jieba 切词；单字与空白被过滤
    return [t.strip().lower() for t in jieba.lcut(text) if t.strip()]


class LocalHashingEmbedding(EmbeddingAdapter):
    name = "local-hashing"

    def __init__(self) -> None:
        self.dim = settings.embedding_dim
        self.model = f"hashing-vectorizer-dim{self.dim}"
        self._vectorizer = HashingVectorizer(
            n_features=self.dim,
            alternate_sign=False,
            norm="l2",
            tokenizer=_tokenize,
            token_pattern=None,
            ngram_range=(1, 2),
        )

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        matrix = self._vectorizer.transform(texts)
        return matrix.toarray().astype("float32").tolist()
