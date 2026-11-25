from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class FactBase(BaseModel):
    fact_type: str = Field(max_length=40, pattern="^(profile|claim|statistic|contact|faq|pricing|other)$")
    content: str
    product_id: uuid.UUID | None = None
    source_name: str | None = Field(default=None, max_length=200)
    source_url: str | None = None
    confidence: float = Field(default=0.5, ge=0, le=1)
    review_status: str = Field(default="pending", pattern="^(verified|pending|speculation)$")


class FactCreate(FactBase):
    brand_id: uuid.UUID


class FactUpdate(BaseModel):
    fact_type: str | None = None
    content: str | None = None
    product_id: uuid.UUID | None = None
    source_name: str | None = None
    source_url: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    review_status: str | None = Field(default=None, pattern="^(verified|pending|speculation)$")
    fact_version: int | None = Field(default=None, ge=1)


class FactOut(FactBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    fact_version: int
    verified_at: datetime | None
    created_at: datetime
    updated_at: datetime
