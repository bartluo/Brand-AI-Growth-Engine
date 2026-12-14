"""P4-M14 第一方用户行为追踪与转化归因模型。

设计边界（必须遵守）：
- 只保存第一方采集到的行为事实，不保存密码、表单内容、支付信息、完整 IP 或设备指纹；
- 公开 tracking key 只用于标识品牌/追踪配置，不是认证凭证；
- `event_id` 在属性维度唯一，用于幂等去重，重复上报不重复计数；
- 归因结果以快照形式固化，后续 UTM 变化不改变历史归因；
- 同一转化在多个归因模型下各存一行，但汇总时只在单一模型内计数，禁止跨模型累加。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

TRACKING_STATUSES = ("active", "disabled")
EVENT_TYPES = ("page_view", "session_start", "custom", "conversion")
CONVERSION_TYPES = ("lead", "signup", "purchase", "contact", "download", "custom")
ATTRIBUTION_MODELS = ("first_touch", "last_non_direct", "last_touch", "direct")
CONSENT_STATES = ("granted", "denied", "unknown")
VALUE_MODES = ("none", "fixed", "from_event")


class TrackingProperty(Base):
    """品牌维度的一方可嵌入追踪属性。"""

    __tablename__ = "tracking_properties"
    __table_args__ = (
        UniqueConstraint("public_tracking_key", name="uq_tracking_properties_public_key"),
        Index("ix_tracking_properties_brand_status", "brand_id", "tracking_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    property_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # 公开标识：可被任意访客看到，只用于定位品牌与追踪配置，不授予任何管理权限
    public_tracking_key: Mapped[str] = mapped_column(String(64), nullable=False)
    # active / disabled
    tracking_status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    # 允许上报的站点域名（主机名，支持子域后缀匹配）；为空表示未配置，上报会被拒绝
    allowed_domains: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # consent_mode / retention_days / track_page_views / track_sessions 等可解释配置
    configuration: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TrackingVisitor(Base):
    """匿名访客标识。用于跨会话归因与"删除指定访客数据"。

    只是一枚随机 UUID，不含任何设备/浏览器特征，不做指纹识别。
    """

    __tablename__ = "tracking_visitors"
    __table_args__ = (
        UniqueConstraint("property_id", "visitor_id", name="uq_tracking_visitors_property_visitor"),
        Index("ix_tracking_visitors_brand_seen", "brand_id", "last_seen_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    property_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tracking_properties.id", ondelete="CASCADE"), nullable=False
    )
    visitor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 首次触点快照（跨会话归因依据）
    first_touch: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # granted / denied / unknown
    consent_state: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TrackingSession(Base):
    """一次真实访问会话，指标由事件累计，不写入任何推测值。"""

    __tablename__ = "tracking_sessions"
    __table_args__ = (
        UniqueConstraint("property_id", "session_id", name="uq_tracking_sessions_property_session"),
        Index("ix_tracking_sessions_brand_started", "brand_id", "started_at"),
        Index("ix_tracking_sessions_brand_visitor", "brand_id", "visitor_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    property_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tracking_properties.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    visitor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    landing_page: Mapped[str] = mapped_column(Text, nullable=False, default="")
    landing_referrer: Mapped[str] = mapped_column(Text, nullable=False, default="")
    landing_referrer_host: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    utm_source: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    utm_medium: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    utm_campaign: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    utm_content: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    utm_term: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    # 会话级触点快照，便于归因解释与回溯
    first_touch: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    last_non_direct_touch: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    last_touch: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    page_views: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    conversion_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TrackingEvent(Base):
    """第一方行为事件事实表。event_id 幂等，重复上报不新增行。"""

    __tablename__ = "tracking_events"
    __table_args__ = (
        UniqueConstraint("property_id", "event_id", name="uq_tracking_events_property_event"),
        Index("ix_tracking_events_brand_time", "brand_id", "event_time"),
        Index("ix_tracking_events_brand_name", "brand_id", "event_name"),
        Index("ix_tracking_events_brand_session", "brand_id", "session_id"),
        Index("ix_tracking_events_brand_visitor", "brand_id", "visitor_id"),
        Index("ix_tracking_events_asset", "content_asset_id"),
        Index("ix_tracking_events_campaign", "campaign_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    property_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tracking_properties.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_name: Mapped[str] = mapped_column(String(120), nullable=False)
    # page_view / session_start / custom / conversion
    event_type: Mapped[str] = mapped_column(String(20), nullable=False, default="custom")
    visitor_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    page_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    page_path: Mapped[str] = mapped_column(Text, nullable=False, default="")
    referrer: Mapped[str] = mapped_column(Text, nullable=False, default="")
    referrer_host: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    utm_source: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    utm_medium: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    utm_campaign: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    utm_content: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    utm_term: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    content_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="SET NULL")
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_campaigns.id", ondelete="SET NULL")
    )
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    consent_state: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown")
    is_conversion: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # 业务转化价值；未配置时为 NULL，绝不折算成 0
    conversion_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ConversionDefinition(Base):
    """品牌级业务转化目标。页面浏览不会被当成转化。"""

    __tablename__ = "conversion_definitions"
    __table_args__ = (
        UniqueConstraint("brand_id", "event_name", name="uq_conversion_definitions_brand_event"),
        Index("ix_conversion_definitions_brand_active", "brand_id", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    event_name: Mapped[str] = mapped_column(String(120), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # lead / signup / purchase / contact / download / custom
    conversion_type: Mapped[str] = mapped_column(String(20), nullable=False, default="custom")
    # {"mode": "none|fixed|from_event", "fixed_value": number|null, "currency": "CNY"}
    value_configuration: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ConversionAttribution(Base):
    """一次转化的归因快照。每个归因模型一行，汇总时不得跨模型累加。"""

    __tablename__ = "conversion_attributions"
    __table_args__ = (
        UniqueConstraint(
            "conversion_event_id", "attribution_model", name="uq_conversion_attributions_event_model"
        ),
        Index("ix_conversion_attributions_brand_model", "brand_id", "attribution_model"),
        Index("ix_conversion_attributions_brand_source", "brand_id", "attributed_source"),
        Index("ix_conversion_attributions_asset", "content_asset_id"),
        Index("ix_conversion_attributions_campaign", "campaign_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    conversion_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tracking_events.id", ondelete="CASCADE"), nullable=False
    )
    visitor_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    content_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="SET NULL")
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_campaigns.id", ondelete="SET NULL")
    )
    # first_touch / last_non_direct / last_touch / direct
    attribution_model: Mapped[str] = mapped_column(String(30), nullable=False)
    attributed_source: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    attributed_medium: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    attributed_campaign: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    attributed_content: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    attributed_term: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    attributed_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    attribution_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
