from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

_SAFE_MODEL_CONFIG = ConfigDict(protected_namespaces=())


class PlatformOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    code: str
    name: str
    vendor: str | None
    adapter_key: str
    capabilities: dict
    status: str
    configured: bool


class RunCreate(BaseModel):
    model_config = _SAFE_MODEL_CONFIG

    brand_id: uuid.UUID
    platform_code: str
    test_type: str = Field(default="visibility", pattern="^(visibility|recommendation|citation)$")
    language: str = Field(default="zh-CN", pattern="^(zh-CN|en-US)$")
    web_search: bool = False
    model_name: str | None = None
    question_limit: int | None = Field(default=None, ge=1, le=200)
    categories: list[str] | None = None
    competitor_names: list[str] = Field(default_factory=list)


class ManualAnswerIn(BaseModel):
    model_config = _SAFE_MODEL_CONFIG

    answer: str = Field(min_length=1, max_length=20000)
    question_id: uuid.UUID
    model_name: str | None = None


class ReviewIn(BaseModel):
    review_status: str = Field(pattern="^(reviewed|disputed)$")
    reviewed_level: int | None = Field(default=None, ge=0, le=5)
    reviewer_note: str | None = Field(default=None, max_length=1000)


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())
    id: uuid.UUID
    brand_id: uuid.UUID
    platform_id: uuid.UUID
    test_type: str
    trigger_type: str
    status: str
    model_name: str | None
    language: str | None
    web_search: bool
    total_queries: int
    succeeded_queries: int
    failed_queries: int
    config: dict
    metrics: dict
    error_summary: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    run_id: uuid.UUID
    question_id: uuid.UUID | None
    query_text: str
    category: str | None
    language: str | None
    mentioned: bool
    product_introduced: bool
    has_brand_link: bool
    cites_official_site: bool
    cites_third_party: bool
    describes_advantages: bool
    recommends_brand: bool
    has_error_info: bool
    competitor_recommended: bool
    recommendation_level: int
    analysis: dict
    answer_excerpt: str | None
    raw_response_ref: str | None
    latency_ms: int | None
    token_usage: dict
    review_status: str
    reviewer_note: str | None
    reviewed_level: int | None
    created_at: datetime
