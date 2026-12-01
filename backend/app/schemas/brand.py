from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class BrandBase(BaseModel):
    name: str = Field(max_length=120)
    name_en: str | None = Field(default=None, max_length=200)
    website_url: str | None = None
    description: str | None = None
    positioning: str | None = None
    industry: str | None = Field(default=None, max_length=120)
    target_market: str | None = Field(default=None, max_length=200)
    target_users: str | None = None
    core_values: str | None = None
    keywords: list[str] = Field(default_factory=list)
    contact: dict = Field(default_factory=dict)
    social_links: dict = Field(default_factory=dict)
    status: str = Field(default="active", pattern="^(active|paused|archived)$")


class BrandCreate(BrandBase):
    slug: str = Field(max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class BrandUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    name_en: str | None = Field(default=None, max_length=200)
    website_url: str | None = None
    description: str | None = None
    positioning: str | None = None
    industry: str | None = None
    target_market: str | None = None
    target_users: str | None = None
    core_values: str | None = None
    keywords: list[str] | None = None
    contact: dict | None = None
    social_links: dict | None = None
    status: str | None = Field(default=None, pattern="^(active|paused|archived)$")


class BrandOut(BrandBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    slug: str
    # 阶段 16.1（L6）：只读可信归属字段，值来自 DB 服务端关系，客户端不可伪造
    org_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime
