from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

SOURCE_TYPES = (
    "media", "industry_site", "directory", "independent_review",
    "community", "customer_case", "partner", "other",
)


class SourceCreate(BaseModel):
    brand_id: uuid.UUID
    product_id: uuid.UUID | None = None
    name: str = Field(max_length=200)
    url: str = Field(max_length=2000)
    source_type: str = Field(pattern=f"^({'|'.join(SOURCE_TYPES)})$")
    trust_level: float = Field(default=0.5, ge=0, le=1)
    notes: str | None = None


class SourceUpdate(BaseModel):
    name: str | None = None
    source_type: str | None = Field(default=None, pattern=f"^({'|'.join(SOURCE_TYPES)})$")
    trust_level: float | None = Field(default=None, ge=0, le=1)
    notes: str | None = None
    status: str | None = Field(default=None, pattern="^(active|archived)$")


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    product_id: uuid.UUID | None
    name: str
    url: str
    domain: str
    source_type: str
    trust_level: float
    status: str
    notes: str | None
    last_mentioned: bool
    last_product_mentioned: bool
    last_has_brand_link: bool
    last_fact_consistent: bool | None
    last_status_code: int | None
    last_checked_at: datetime | None


class CheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    source_id: uuid.UUID
    status_code: int | None
    page_alive: bool
    mentioned: bool
    product_mentioned: bool
    has_brand_link: bool
    fact_consistent: bool | None
    evidence: dict
    error_detail: str | None
    checked_at: datetime
