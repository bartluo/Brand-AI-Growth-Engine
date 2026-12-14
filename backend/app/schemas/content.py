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
    """编辑器保存：只允许改内容字段，状态与版本由服务端状态机维护。"""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=300)
    body: str | None = None
    outline: list[str] | None = None
    keywords: list[str] | None = None
    change_note: str | None = Field(default=None, max_length=500)


class ReviewAction(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class PublishLinkOut(BaseModel):
    """内容与外部发布状态的联动视图（只读聚合，不改发布记录）。"""

    record_id: uuid.UUID
    connection_id: uuid.UUID | None = None
    connection_name: str | None = None
    site_url: str | None = None
    publish_mode: str
    publish_status: str
    external_url: str | None = None
    published_at: datetime | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None
    attempts: int = 0
    retry_allowed: bool = False
    # unknown：结果不确定，必须人工到站点核对，禁止自动重试
    needs_manual_review: bool = False
    created_at: datetime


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
    canonical_url: str | None = None
    primary_platform: str | None = None
    created_at: datetime
    updated_at: datetime
    # —— M08 聚合字段（服务端计算，非数据库列） ——
    last_publish: PublishLinkOut | None = None


class VersionOut(BaseModel):
    """版本历史列表项：只读，不包含正文全文。"""

    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    version: int
    title: str
    status: str
    change_note: str | None
    created_by: str
    created_at: datetime
    quality_overall: float | None = None
    unverifiable_count: int | None = None
    is_current: bool = False


class VersionDetailOut(VersionOut):
    """单个历史版本正文与大纲（只读）。"""

    asset_id: uuid.UUID
    body: str
    outline: list[str]


class VersionCompareOut(BaseModel):
    """当前版本与历史版本的字段级对比。"""

    asset_id: uuid.UUID
    base_version: int
    target_version: int
    fields: list["VersionFieldDiff"]
    body_diff: list["VersionLineDiff"]


class VersionFieldDiff(BaseModel):
    field: str
    base: str | None = None
    target: str | None = None
    changed: bool


class VersionLineDiff(BaseModel):
    kind: str  # equal / added / removed
    base_line: int | None = None
    target_line: int | None = None
    text: str


class ReviewEntryOut(BaseModel):
    """审核记录：来自不可变的内容版本快照，删除入口不存在。"""

    version_id: uuid.UUID
    version: int
    status: str
    action: str
    created_by: str
    created_at: datetime
    note: str | None
    quality_overall: float | None = None
    unverifiable_count: int | None = None


class ReviewOut(BaseModel):
    asset_id: uuid.UUID
    asset_status: str
    current_version: int
    reviewer_note: str | None
    publish_blockers: list[str]
    entries: list[ReviewEntryOut]


VersionCompareOut.model_rebuild()
