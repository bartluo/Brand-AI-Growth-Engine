from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class TopicBase(BaseModel):
    title: str = Field(max_length=300)
    content_type: str = Field(max_length=40)
    target_audience: str
    target_question: str
    search_intent: str = Field(pattern="^(informational|commercial|transactional|navigational|comparison)$")
    keywords: list[str] = Field(default_factory=list)
    cluster: str | None = None
    outline: list[str] = Field(default_factory=list)
    platform_suggestions: list[str] = Field(default_factory=list)
    priority: int = Field(default=3, ge=1, le=5)
    expected_effect: str
    planned_date: date | None = None


class TopicCreate(TopicBase):
    brand_id: uuid.UUID
    product_id: uuid.UUID | None = None


class TopicOut(TopicBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    priority_score: float
    priority_reasons: dict
    status: str
    created_at: datetime


class GenerateFromTopic(BaseModel):
    topic_id: uuid.UUID


class AssetUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    body: str | None = None
    outline: list[str] | None = None
    keywords: list[str] | None = None
    change_note: str | None = None


class ReviewAction(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    topic_id: uuid.UUID | None
    product_id: uuid.UUID | None
    title: str
    content_type: str
    target_audience: str
    target_question: str
    keywords: list[str]
    outline: list[str]
    body: str
    status: str
    current_version: int
    generation_meta: dict
    fact_check_report: dict
    quality_scores: dict
    reviewer_note: str | None
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    version: int
    title: str
    status: str
    change_note: str | None
    created_by: str
    created_at: datetime
