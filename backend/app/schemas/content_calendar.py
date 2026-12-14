"""P4-M10 内容日历 API 契约。

所有写请求禁止夹带审批状态字段；brand_id 仅用于显式核对，服务端始终从内容资产读取真实归属。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ScheduleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 可选：若客户端传入，必须与资产真实 brand_id 一致；不作为授权依据。
    brand_id: uuid.UUID | None = None
    content_asset_id: uuid.UUID
    content_version: int = Field(ge=1)
    platform: str = Field(min_length=1, max_length=40)
    platform_variant_id: uuid.UUID | None = None
    platform_variant_version: int | None = Field(default=None, ge=1)
    publishing_connection_id: uuid.UUID | None = None
    scheduled_at: datetime
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    publish_mode: Literal["draft", "publish", "manual"] = "publish"


class ScheduleBatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ScheduleCreate] = Field(min_length=1, max_length=100)
    interval_minutes: int | None = Field(default=None, ge=1, le=10080)
    start_date: date | None = None
    daily_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class SchedulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheduled_at: datetime | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    publish_mode: Literal["draft", "publish", "manual"] | None = None
    publishing_connection_id: uuid.UUID | None = None


class ScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    brand_id: uuid.UUID
    content_asset_id: uuid.UUID | None
    content_version: int
    content_version_id: uuid.UUID | None
    platform_variant_id: uuid.UUID | None
    platform_variant_version: int | None
    platform: str
    publishing_connection_id: uuid.UUID | None
    scheduled_at: datetime
    timezone: str
    schedule_status: str
    publish_mode: str
    publishing_record_id: uuid.UUID | None
    last_error_code: str | None
    last_error_message: str | None
    execution_attempt: int
    worker_job_id: str | None
    created_by: str
    updated_by: str
    created_at: datetime
    updated_at: datetime
    dispatched_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    # 服务端计算的可读摘要，不来自客户端
    asset_title: str | None = None
    asset_review_status: str | None = None
    version_review_status: str | None = None
    variant_review_status: str | None = None
    publish_status: str | None = None
    external_url: str | None = None
    can_retry: bool = False
    auto_publish_supported: bool = False


class CalendarEventOut(BaseModel):
    id: uuid.UUID
    asset_id: uuid.UUID | None
    title: str
    platform: str
    scheduled_at: datetime
    timezone: str
    review_status: str
    schedule_status: str
    publish_status: str
    publish_mode: str
    needs_manual_publish: bool
    publishing_record_id: uuid.UUID | None = None
    external_url: str | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None


class CalendarQueryOut(BaseModel):
    events: list[CalendarEventOut]
    start: datetime
    end: datetime
    timezone: str


class CalendarSummaryOut(BaseModel):
    total: int
    scheduled: int
    in_progress: int
    published: int
    failed: int
    needs_review: int


class AvailabilitySlotOut(BaseModel):
    schedule_id: uuid.UUID
    title: str
    platform: str
    scheduled_at: datetime
    schedule_status: str


class AvailabilityOut(BaseModel):
    start: datetime
    end: datetime
    timezone: str
    platform: str | None
    slots: list[AvailabilitySlotOut]
    conflicts: list[AvailabilitySlotOut]


class BatchItemResult(BaseModel):
    index: int
    success: bool
    schedule: ScheduleOut | None = None
    error_code: str | None = None
    error_message: str | None = None


class BatchResultOut(BaseModel):
    results: list[BatchItemResult]
    success_count: int
    failed_count: int
