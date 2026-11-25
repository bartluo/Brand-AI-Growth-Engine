from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    product_id: uuid.UUID | None
    title: str
    doc_type: str
    source_uri: str
    content_hash: str
    status: str
    error_detail: str | None
    embedding_model: str | None
    doc_version: int
    token_count: int | None
    created_at: datetime
    updated_at: datetime


class SearchRequest(BaseModel):
    brand_id: uuid.UUID
    query: str = Field(min_length=1, max_length=2000)
    product_id: uuid.UUID | None = None
    top_k: int = Field(default=5, ge=1, le=20)


class SearchHit(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    doc_version: int
    source_uri: str
    original_file: str
    chunk_index: int
    content: str
    similarity: float
    confidence: float


class SearchResponse(BaseModel):
    query: str
    provider: str
    model: str
    total: int
    hits: list[SearchHit]
