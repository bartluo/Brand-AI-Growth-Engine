"""P4-M13 SEO/GEO 内容优化 API 契约。

写请求只接受"意图"（扫描、编辑建议、审批、创建版本、关闭），
不接受任务状态、评分、证据快照这类由服务端计算/冻结的字段。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

OpportunityType = Literal[
    "low_ctr", "ranking_opportunity", "content_gap", "performance_decline", "geo_coverage_gap"
]


class OpportunityQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    date_from: date | None = None
    date_to: date | None = None
    opportunity_types: list[OpportunityType] | None = None


class OpportunityScanIn(OpportunityQuery):
    pass


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    content_asset_id: uuid.UUID
    opportunity_type: OpportunityType
    date_from: date | None = None
    date_to: date | None = None


class TaskUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendation: str | None = Field(default=None, max_length=4000)
    suggested_title: str | None = Field(default=None, max_length=300)
    suggested_keywords: list[str] | None = None
    suggested_outline: list[str] | None = None
    suggested_body: str | None = Field(default=None, max_length=60000)
    geo_suggestions: list[dict[str, Any]] | None = None
    unverified_flags: list[str] | None = None
    assigned_to: str | None = Field(default=None, max_length=120)
    review_note: str | None = Field(default=None, max_length=4000)


class ActionNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=4000)


class RejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=4000)


class CloseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=4000)


class TaskSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="allow")

    id: uuid.UUID
    brand_id: uuid.UUID
    content_asset_id: uuid.UUID
    opportunity_type: str
    priority: str
    task_status: str
    score: float | None = None
    resulting_version: int | None = None
    version_created_at: datetime | None = None
    published_at: datetime | None = None
    created_at: datetime


class TaskListOut(BaseModel):
    items: list[dict[str, Any]]
    total: int
    page: int
    page_size: int
