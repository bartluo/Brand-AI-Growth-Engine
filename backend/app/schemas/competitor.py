from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CompetitorCreate(BaseModel):
    brand_id: uuid.UUID
    name: str = Field(max_length=200)
    website_url: str | None = None
    positioning: str | None = None
    target_users: str | None = None
    products: list[dict] = Field(default_factory=list)
    pricing: dict = Field(default_factory=dict)
    features: list[str] = Field(default_factory=list)
    content_themes: list[str] = Field(default_factory=list)
    public_sources: list[dict] = Field(default_factory=list)
    notes: str | None = None


class CompetitorUpdate(BaseModel):
    name: str | None = None
    website_url: str | None = None
    positioning: str | None = None
    target_users: str | None = None
    products: list[dict] | None = None
    pricing: dict | None = None
    features: list[str] | None = None
    content_themes: list[str] | None = None
    public_sources: list[dict] | None = None
    notes: str | None = None
    status: str | None = Field(default=None, pattern="^(active|archived)$")


class CompetitorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    name: str
    website_url: str | None
    positioning: str | None
    target_users: str | None
    products: list
    pricing: dict
    features: list
    content_themes: list
    public_sources: list
    notes: str | None
    status: str
    created_at: datetime
    updated_at: datetime
