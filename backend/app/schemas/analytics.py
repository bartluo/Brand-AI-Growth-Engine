"""P4-M12 SEO/GEO 数据分析 API 契约。

写请求只接受"配置信息"（属性、URL、关联内容、同步范围），
不接受任何外部指标、连接状态或授权结果 —— 这些只能由服务端写入。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Provider = Literal["google_search_console", "google_analytics_4"]


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    provider: Provider
    property_id: str = Field(min_length=1, max_length=300)
    property_name: str = Field(default="", max_length=300)


class ConnectionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    property_name: str = Field(default=None, max_length=300)


class ConnectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    brand_id: uuid.UUID
    provider: str
    provider_label: str
    property_id: str
    property_name: str
    connection_status: str
    # 只暴露"是否已配置"，绝不返回任何凭证内容
    credential_configured: bool
    credential_fingerprint: str | None = None
    last_sync_at: datetime | None = None
    last_error: str | None = None
    last_error_at: datetime | None = None
    created_by: str | None = None
    created_at: datetime
    updated_at: datetime


class AuthorizeOut(BaseModel):
    connection_id: uuid.UUID
    provider: str
    authorize_url: str
    state_expires_at: datetime | None = None


class OAuthCallbackIn(BaseModel):
    """Google 授权回调载荷：state 一次性校验，code 仅在服务端换取 token。"""

    model_config = ConfigDict(extra="forbid")

    state: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=1, max_length=2000)


class SyncTrigger(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date_from: date | None = None
    date_to: date | None = None


class SyncJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    connection_id: uuid.UUID
    brand_id: uuid.UUID
    provider: str
    date_from: date
    date_to: date
    sync_status: str
    started_at: datetime | None = None
    completed_at: datetime | None = None
    rows_received: int
    rows_written: int
    error_code: str | None = None
    error_message: str | None = None
    retry_count: int
    triggered_by: str | None = None
    created_at: datetime
    updated_at: datetime


class SearchPerformanceOut(BaseModel):
    brand_id: uuid.UUID
    provider: str
    source: str
    date_from: date
    date_to: date
    group_by: str
    # ok / no_data / not_connected
    data_state: str
    data_delay_note: str | None = None
    totals: dict[str, Any]
    items: list[dict[str, Any]]
    last_sync_at: datetime | None = None
    connections: list[ConnectionOut]


class WebAnalyticsOut(BaseModel):
    brand_id: uuid.UUID
    provider: str
    source: str
    date_from: date
    date_to: date
    group_by: str
    data_state: str
    totals: dict[str, Any]
    items: list[dict[str, Any]]
    last_sync_at: datetime | None = None
    connections: list[ConnectionOut]
    conversions_note: str


class OverviewOut(BaseModel):
    brand_id: uuid.UUID
    date_from: date
    date_to: date
    connections: list[ConnectionOut]
    search: dict[str, Any]
    web: dict[str, Any]
    updated_at: datetime


class PageMappingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    content_asset_id: uuid.UUID
    content_version_id: uuid.UUID | None = None
    url: str = Field(min_length=1, max_length=2000)
    note: str = Field(default="", max_length=1000)


class PageMappingPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_asset_id: uuid.UUID | None = None
    content_version_id: uuid.UUID | None = None
    match_status: Literal["confirmed", "rejected"] | None = None
    note: str | None = Field(default=None, max_length=1000)


class PageMappingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    brand_id: uuid.UUID
    content_asset_id: uuid.UUID
    content_version_id: uuid.UUID | None = None
    publishing_record_id: uuid.UUID | None = None
    asset_title: str | None = None
    url: str
    normalized_url: str
    match_source: str
    match_status: str
    note: str
    created_by: str | None = None
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class PagesOut(BaseModel):
    brand_id: uuid.UUID
    date_from: date
    date_to: date
    items: list[dict[str, Any]]
    summary: dict[str, Any]
    data_delay_note: str


class ContentPerformanceOut(BaseModel):
    brand_id: uuid.UUID
    date_from: date
    date_to: date
    items: list[dict[str, Any]]
    unmatched_page_count: int
    data_state: str
    note: str
