"""P4-M07-WP1：发布连接与发布记录 API 契约。

凭证字段只接受写入、绝不回显；响应里只有 `credential_configured` 与指纹前缀。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ConnectionCreate(BaseModel):
    brand_id: uuid.UUID
    name: str = Field(min_length=1, max_length=120)
    site_url: str = Field(min_length=1, max_length=500)
    username: str = Field(min_length=1, max_length=200)
    application_password: str = Field(min_length=1, max_length=500)
    default_publish_mode: Literal["draft", "publish"] = "draft"


class ConnectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    site_url: str | None = Field(default=None, min_length=1, max_length=500)
    username: str | None = Field(default=None, min_length=1, max_length=200)
    application_password: str | None = Field(default=None, min_length=1, max_length=500)
    default_publish_mode: Literal["draft", "publish"] | None = None
    status: Literal["active", "disabled"] | None = None


class ConnectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    brand_id: uuid.UUID
    platform: str
    name: str
    site_url: str
    username: str
    status: str
    default_publish_mode: str
    credential_configured: bool = False
    credential_fingerprint: str | None = None
    last_test_status: str
    last_test_at: datetime | None = None
    last_test_error: str | None = None
    created_at: datetime
    updated_at: datetime


class ConnectionTestOut(BaseModel):
    ok: bool
    status: str
    message: str
    site_user: str | None = None


class PublishRequest(BaseModel):
    """发起发布：只接受站点与模式，审批状态与品牌归属由服务端判定。

    `extra="forbid"`：客户端若试图夹带 `approved=true` 之类的声明字段，
    请求直接 422 拒绝，不存在"payload 自行声明已审批"的入口。
    """

    model_config = ConfigDict(extra="forbid")

    publishing_connection_id: uuid.UUID
    publish_mode: Literal["draft", "publish"] = "draft"
    title_override: str | None = Field(default=None, max_length=300)


class RecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    brand_id: uuid.UUID
    content_asset_id: uuid.UUID | None = None
    content_version_id: uuid.UUID | None = None
    publishing_connection_id: uuid.UUID | None = None
    connection_name: str | None = None
    connection_site_url: str | None = None
    content_title: str | None = None
    platform: str
    publish_mode: str
    external_post_id: str | None = None
    external_url: str | None = None
    external_slug: str | None = None
    publish_status: str
    idempotency_key: str
    request_id: str | None = None
    published_at: datetime | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None
    attempts: int
    last_attempt_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
