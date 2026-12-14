"""P4-M09 多平台适配 Schema。

所有请求体 extra="forbid"：客户端不能携带 brand_id / source_version / review_status
等由服务端决定的字段。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PlatformRuleOut(BaseModel):
    platform: str
    target_length: list[int]
    title_max_len: int
    format: str
    paragraph_max: int | None = None
    needs_citations: bool = False
    needs_disclaimer: bool = False
    call_to_action: bool = False
    meta: dict = Field(default_factory=dict)
    # 真实发布连接器：本阶段仅“官网博客”接 WordPress，其余为 None（未接通）
    publish_connector: str | None = None


class VariantGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str = Field(min_length=1, max_length=40)


class VariantBatchGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platforms: list[str] = Field(min_length=1, max_length=7)


class VariantEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_version: int = Field(ge=1, description="基于哪个平台版本编辑")
    title: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, max_length=200_000)
    summary: str | None = Field(default=None, max_length=2000)
    change_note: str | None = Field(default=None, max_length=500)


class VariantReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(pattern="^(submit|approve|reject)$")
    note: str | None = Field(default=None, max_length=1000)


class VariantVersionOut(BaseModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    asset_id: uuid.UUID
    platform: str
    version: int
    source_version: int
    source_title: str
    adapted_title: str
    adapted_body: str
    adapted_summary: str
    platform_meta: dict = Field(default_factory=dict)
    rule_check: dict = Field(default_factory=dict)
    review_status: str
    review_note: str | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    change_note: str | None = None
    origin: str
    created_by: str
    created_at: datetime
    is_current: bool = False


class VariantSummaryOut(BaseModel):
    """列表项：主记录 + 当前版本摘要。"""
    variant_id: uuid.UUID
    asset_id: uuid.UUID
    platform: str
    current_version: int
    review_status: str
    review_note: str | None = None
    adapted_title: str
    adapted_summary: str
    source_version: int
    rule_all_passed: bool
    rule_failed_checks: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class VariantDetailOut(BaseModel):
    variant_id: uuid.UUID
    asset_id: uuid.UUID
    platform: str
    current_version: int
    review_status: str
    current: VariantVersionOut
    asset_title: str
    asset_status: str
    asset_version: int


class VariantFieldDiff(BaseModel):
    field: str
    base: str
    target: str
    changed: bool


class VariantLineDiff(BaseModel):
    kind: str
    text: str


class VariantCompareOut(BaseModel):
    variant_id: uuid.UUID
    base_version: int
    target_version: int
    fields: list[VariantFieldDiff]
    body_diff: list[VariantLineDiff]
    rule_check_changed: bool
    review_status: dict
