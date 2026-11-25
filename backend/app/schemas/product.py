from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProductBase(BaseModel):
    name: str = Field(max_length=200)
    description: str | None = None
    core_features: list[str] = Field(default_factory=list)
    advantages: list[str] = Field(default_factory=list)
    use_cases: list[str] = Field(default_factory=list)
    target_users: str | None = None
    pricing: dict = Field(default_factory=dict)
    version: str | None = Field(default=None, max_length=60)
    product_url: str | None = None
    faq: list[dict] = Field(default_factory=list)
    status: str = Field(default="active", pattern="^(active|discontinued)$")


class ProductCreate(ProductBase):
    brand_id: uuid.UUID


class ProductUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    core_features: list[str] | None = None
    advantages: list[str] | None = None
    use_cases: list[str] | None = None
    target_users: str | None = None
    pricing: dict | None = None
    version: str | None = None
    product_url: str | None = None
    faq: list[dict] | None = None
    status: str | None = Field(default=None, pattern="^(active|discontinued)$")


class ProductOut(ProductBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
