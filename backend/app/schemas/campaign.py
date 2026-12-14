"""P4-M11 增长活动 API 契约。

写请求禁止夹带 brand_id、审核状态、发布结果等服务端事实；
brand_id 仅在活动创建时作为授权范围内的显式品牌选择，服务端仍要查库核验。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

CampaignType = Literal[
    "brand_awareness",
    "product_promotion",
    "lead_conversion",
    "seo_geo_growth",
    "seasonal",
    "brand_event",
    "custom",
]
CampaignStatus = Literal["draft", "planned", "active", "paused", "completed", "cancelled", "archived"]
ContentRole = Literal["primary", "supporting", "social", "faq", "product_knowledge", "landing_page", "other"]
MetricType = Literal[
    "content_output",
    "approved_content",
    "published_count",
    "publish_success_rate",
    "plan_completion_rate",
    "leads",
    "conversions",
    "impressions",
    "clicks",
    "custom",
]


class CampaignCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    campaign_type: CampaignType = "custom"
    objective: str = Field(default="", max_length=5000)
    target_audience: str = Field(default="", max_length=2000)
    start_at: datetime
    end_at: datetime
    timezone: str = Field(default="Asia/Shanghai", min_length=1, max_length=64)
    status: Literal["draft", "planned"] = "draft"
    budget_amount: Decimal | None = None
    currency: str | None = Field(default=None, max_length=10)
    owner_id: uuid.UUID | None = None
    planned_content_count: int = Field(default=0, ge=0, le=100000)
    platforms: list[str] = Field(default_factory=list, max_length=30)


class CampaignPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    campaign_type: CampaignType | None = None
    objective: str | None = Field(default=None, max_length=5000)
    target_audience: str | None = Field(default=None, max_length=2000)
    start_at: datetime | None = None
    end_at: datetime | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    budget_amount: Decimal | None = None
    currency: str | None = Field(default=None, max_length=10)
    owner_id: uuid.UUID | None = None
    planned_content_count: int | None = Field(default=None, ge=0, le=100000)
    platforms: list[str] | None = Field(default=None, max_length=30)
    status: CampaignStatus | None = None


class CampaignOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    brand_id: uuid.UUID
    brand_name: str | None = None
    name: str
    description: str
    campaign_type: str
    objective: str
    target_audience: str
    start_at: datetime
    end_at: datetime
    timezone: str
    status: str
    budget_amount: Decimal | None
    currency: str | None
    owner_id: uuid.UUID | None
    planned_content_count: int
    platforms: list[str]
    created_by: str
    updated_by: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    cancelled_at: datetime | None
    archived_at: datetime | None
    content_count: int = 0
    completion_rate: float = 0.0


class CampaignListOut(BaseModel):
    items: list[CampaignOut]
    total: int
    page: int
    page_size: int


class ScheduleDetailOut(BaseModel):
    id: uuid.UUID | None = None
    scheduled_at: datetime | None = None
    timezone: str | None = None
    schedule_status: str | None = None
    publish_mode: str | None = None
    publish_status: str | None = None
    external_url: str | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None


class CampaignContentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_asset_id: uuid.UUID
    content_version_id: uuid.UUID
    platform_variant_id: uuid.UUID | None = None
    platform_variant_version_id: uuid.UUID | None = None
    content_schedule_id: uuid.UUID | None = None
    content_role: ContentRole = "primary"
    planned_publish_at: datetime | None = None
    status: Literal["planned", "in_progress", "completed", "blocked"] = "planned"


class CampaignContentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_role: ContentRole | None = None
    content_schedule_id: uuid.UUID | None = None
    planned_publish_at: datetime | None = None
    status: Literal["planned", "in_progress", "completed", "blocked"] | None = None


class CampaignContentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    campaign_id: uuid.UUID
    brand_id: uuid.UUID
    content_asset_id: uuid.UUID
    asset_title: str | None = None
    asset_status: str | None = None
    content_version_id: uuid.UUID
    content_version: int | None = None
    version_status: str | None = None
    platform_variant_id: uuid.UUID | None
    platform: str | None = None
    platform_variant_version_id: uuid.UUID | None
    platform_variant_version: int | None = None
    platform_review_status: str | None = None
    content_schedule_id: uuid.UUID | None
    schedule: ScheduleDetailOut | None = None
    content_role: str
    planned_publish_at: datetime | None
    status: str
    created_at: datetime
    updated_at: datetime


class CampaignMetricCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_name: str = Field(min_length=1, max_length=120)
    metric_type: MetricType
    target_value: Decimal | None = None
    actual_value: Decimal | None = None
    statistics_period: str | None = Field(default=None, max_length=80)
    data_source: str = Field(min_length=1, max_length=120)
    recorded_at: datetime | None = None
    notes: str = Field(default="", max_length=2000)


class CampaignMetricPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_name: str | None = Field(default=None, min_length=1, max_length=120)
    target_value: Decimal | None = None
    actual_value: Decimal | None = None
    statistics_period: str | None = Field(default=None, max_length=80)
    data_source: str | None = Field(default=None, min_length=1, max_length=120)
    recorded_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=2000)


class CampaignMetricOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID | None = None
    campaign_id: uuid.UUID
    brand_id: uuid.UUID | None = None
    metric_name: str
    metric_type: str
    target_value: Decimal | None = None
    actual_value: Decimal | None = None
    statistics_period: str | None = None
    source_kind: str
    data_source: str
    recorded_at: datetime | None = None
    entered_by: str | None = None
    notes: str = ""
    is_current: bool = True
    supersedes_id: uuid.UUID | None = None
    created_at: datetime | None = None


class CampaignTrackingLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str = Field(min_length=1, max_length=2000)
    utm_source: str = Field(min_length=1, max_length=120)
    utm_medium: str = Field(min_length=1, max_length=120)
    utm_campaign: str | None = Field(default=None, max_length=200)
    utm_content: str | None = Field(default=None, max_length=200)
    utm_term: str | None = Field(default=None, max_length=200)
    content_asset_id: uuid.UUID | None = None
    platform: str | None = Field(default=None, max_length=40)


class CampaignTrackingLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    campaign_id: uuid.UUID
    brand_id: uuid.UUID
    base_url: str
    generated_url: str
    utm_source: str
    utm_medium: str
    utm_campaign: str
    utm_content: str | None
    utm_term: str | None
    content_asset_id: uuid.UUID | None
    platform: str | None
    created_by: str
    created_at: datetime


class CampaignOverviewOut(BaseModel):
    campaign_id: uuid.UUID
    plan: dict[str, Any]
    actual: dict[str, Any]
    metrics: list[CampaignMetricOut]
    platform_distribution: list[dict[str, Any]]
    # P4-M12：真实搜索/站点表现；未连接数据源时为 not_connected
    search_performance: dict[str, Any] = Field(default_factory=dict)


class CampaignDetailOut(CampaignOut):
    overview: CampaignOverviewOut
    contents: list[CampaignContentOut]
    metrics: list[CampaignMetricOut]
    tracking_links: list[CampaignTrackingLinkOut]
    activity: list[dict[str, Any]]
