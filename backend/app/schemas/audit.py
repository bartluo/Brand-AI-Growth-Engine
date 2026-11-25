from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AuditCreate(BaseModel):
    brand_id: uuid.UUID
    target_url: str = Field(min_length=10, max_length=2000)
    max_depth: int = Field(default=1, ge=0, le=3)
    max_pages: int = Field(default=10, ge=1, le=50)


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    target_url: str
    root_domain: str
    max_depth: int
    max_pages: int
    status: str
    score: float | None
    score_breakdown: dict
    report: dict
    error_detail: str | None
    adapter_version: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    url: str
    depth: int
    status_code: int | None
    title: str | None
    meta_description: str | None
    canonical: str | None
    headings: dict
    schema_types: list
    internal_links: int
    external_links: int
    images_total: int
    images_missing_alt: int
    mobile_friendly: bool | None
    indexable: bool
    noindex_reason: str | None
    word_count: int
    render_mode: str


class AuditHistoryPoint(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    status: str
    score: float | None
    score_breakdown: dict
