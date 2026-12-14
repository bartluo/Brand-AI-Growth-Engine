"""P4-M14 第一方追踪 API 契约。

公开采集入口只接受最小行为字段：不接受文件、不接受任意嵌套结构、
不接受敏感字段（密码/支付/证件/联系方式），metadata 由服务端二次清洗。
管理入口只接受配置意图，不接受服务端计算出的统计值。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.tracking.privacy import MetadataRejected, sanitize_metadata

EventType = Literal["page_view", "session_start", "custom", "conversion"]
ConsentState = Literal["granted", "denied", "unknown"]
ConversionType = Literal["lead", "signup", "purchase", "contact", "download", "custom"]
AttributionModel = Literal["first_touch", "last_non_direct", "last_touch", "direct"]
TrackingStatus = Literal["active", "disabled"]
ValueMode = Literal["none", "fixed", "from_event"]


class UtmPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str | None = Field(default=None, max_length=200)
    medium: str | None = Field(default=None, max_length=200)
    campaign: str | None = Field(default=None, max_length=200)
    content: str | None = Field(default=None, max_length=200)
    term: str | None = Field(default=None, max_length=200)


class TrackedEventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str | None = Field(default=None, max_length=64)
    event_name: str = Field(min_length=1, max_length=120)
    event_type: EventType | None = None
    visitor_id: str = Field(min_length=8, max_length=64)
    session_id: str = Field(min_length=8, max_length=64)
    event_time: datetime | None = None
    page_url: str | None = Field(default=None, max_length=2000)
    page_path: str | None = Field(default=None, max_length=2000)
    referrer: str | None = Field(default=None, max_length=2000)
    utm: UtmPayload | None = None
    metadata: dict[str, Any] | None = None
    consent: ConsentState | None = None
    conversion_value: float | None = Field(default=None, ge=0, le=1_000_000_000)

    @field_validator("event_name", "visitor_id", "session_id")
    @classmethod
    def _no_control_chars(cls, value: str) -> str:
        if any(ord(ch) < 0x20 for ch in value):
            raise ValueError("不允许包含控制字符")
        return value

    @field_validator("event_id")
    @classmethod
    def _event_id_pattern(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value or len(value) > 64:
            raise ValueError("event_id 长度必须在 1-64 之间")
        if any(ord(ch) < 0x21 for ch in value):
            raise ValueError("event_id 不允许包含空白或控制字符")
        return value

    @field_validator("metadata")
    @classmethod
    def _metadata_allowed(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        """在入口就先拒绝敏感字段与超限结构（服务层仍会二次清洗）。"""
        if value is None:
            return None
        try:
            return sanitize_metadata(value)
        except MetadataRejected as exc:
            raise ValueError(str(exc))


class EventIn(TrackedEventIn):
    tracking_key: str = Field(min_length=8, max_length=64)


class EventBatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tracking_key: str = Field(min_length=8, max_length=64)
    events: list[TrackedEventIn] = Field(min_length=1, max_length=50)


class PropertyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    property_name: str = Field(min_length=1, max_length=200)
    allowed_domains: list[str] = Field(default_factory=list, max_length=20)
    configuration: dict[str, Any] = Field(default_factory=dict)
    tracking_status: TrackingStatus = "active"

    @field_validator("allowed_domains")
    @classmethod
    def _clean_domains(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            domain = str(item).strip().lower().lstrip(".").rstrip(".")
            if not domain:
                continue
            if "/" in domain or " " in domain or ":" in domain:
                raise ValueError(f"域名格式不合法: {item}")
            cleaned.append(domain)
        return cleaned


class PropertyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    property_name: str | None = Field(default=None, min_length=1, max_length=200)
    tracking_status: TrackingStatus | None = None
    allowed_domains: list[str] | None = Field(default=None, max_length=20)
    configuration: dict[str, Any] | None = None

    @field_validator("allowed_domains")
    @classmethod
    def _clean_domains(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned: list[str] = []
        for item in value:
            domain = str(item).strip().lower().lstrip(".").rstrip(".")
            if not domain:
                continue
            if "/" in domain or " " in domain or ":" in domain:
                raise ValueError(f"域名格式不合法: {item}")
            cleaned.append(domain)
        return cleaned


class ValueConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: ValueMode = "none"
    fixed_value: float | None = Field(default=None, ge=0, le=1_000_000_000)
    currency: str | None = Field(default=None, max_length=10)


class ConversionDefinitionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    event_name: str = Field(min_length=1, max_length=120)
    display_name: str = Field(min_length=1, max_length=200)
    conversion_type: ConversionType = "custom"
    value_configuration: ValueConfiguration = Field(default_factory=ValueConfiguration)
    is_active: bool = True


class ConversionDefinitionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    conversion_type: ConversionType | None = None
    value_configuration: ValueConfiguration | None = None
    is_active: bool | None = None


class RotateKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class VisitorDeleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visitor_id: str = Field(min_length=8, max_length=64)
    reason: str | None = Field(default=None, max_length=500)
