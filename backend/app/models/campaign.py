"""P4-M11 增长活动工作台模型。

增长活动只保存业务计划与真实实体关联，不复制内容正文、不复制排期与发布记录，
也不生成任何虚构的流量/转化数据。所有品牌归属均由服务端从授权上下文和数据库资源推导。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class GrowthCampaign(Base):
    """围绕业务目标组织内容生产、适配、发布与执行跟踪的增长活动。"""

    __tablename__ = "growth_campaigns"
    __table_args__ = (
        Index("ix_growth_campaigns_brand_status", "brand_id", "status"),
        Index("ix_growth_campaigns_brand_start", "brand_id", "start_at"),
        Index("ix_growth_campaigns_type", "campaign_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    campaign_type: Mapped[str] = mapped_column(String(40), nullable=False, default="custom")
    objective: Mapped[str] = mapped_column(Text, nullable=False, default="")
    target_audience: Mapped[str] = mapped_column(Text, nullable=False, default="")
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Shanghai")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    budget_amount: Mapped[float | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(10))
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # 计划与执行分离：以下两项属于计划，实际统计一律从关联真实数据计算
    planned_content_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    platforms: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CampaignContent(Base):
    """活动与真实内容资产/版本/平台版本/排期的关联，不保存正文副本。"""

    __tablename__ = "campaign_contents"
    __table_args__ = (
        Index("ix_campaign_contents_campaign", "campaign_id"),
        Index("ix_campaign_contents_brand_status", "brand_id", "status"),
        Index("ix_campaign_contents_asset", "content_asset_id"),
        Index("ix_campaign_contents_schedule", "content_schedule_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_campaigns.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    content_asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="RESTRICT"), nullable=False
    )
    content_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_versions.id", ondelete="RESTRICT"), nullable=False
    )
    platform_variant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_platform_variants.id", ondelete="RESTRICT")
    )
    platform_variant_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_platform_variant_versions.id", ondelete="RESTRICT")
    )
    content_schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_schedules.id", ondelete="SET NULL")
    )
    content_role: Mapped[str] = mapped_column(String(30), nullable=False, default="primary")
    planned_publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CampaignMetric(Base):
    """活动 KPI 记录。PATCH 不覆盖历史，而是新增 supersedes_id 指向旧记录的修正记录。"""

    __tablename__ = "campaign_metrics"
    __table_args__ = (
        Index("ix_campaign_metrics_campaign_current", "campaign_id", "is_current"),
        Index("ix_campaign_metrics_brand_type", "brand_id", "metric_type"),
        Index("ix_campaign_metrics_supersedes", "supersedes_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_campaigns.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    metric_name: Mapped[str] = mapped_column(String(120), nullable=False)
    metric_type: Mapped[str] = mapped_column(String(50), nullable=False)
    target_value: Mapped[float | None] = mapped_column(Numeric(18, 4))
    actual_value: Mapped[float | None] = mapped_column(Numeric(18, 4))
    statistics_period: Mapped[str | None] = mapped_column(String(80))
    # system 指标由真实数据实时计算，不落库；manual / external 才写本表
    source_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    data_source: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    entered_by: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaign_metrics.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CampaignTrackingLink(Base):
    """活动 UTM 追踪链接。只生成合法 URL，不假装已经获得点击或转化数据。"""

    __tablename__ = "campaign_tracking_links"
    __table_args__ = (
        Index("ix_campaign_tracking_links_campaign", "campaign_id"),
        Index("ix_campaign_tracking_links_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_campaigns.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    generated_url: Mapped[str] = mapped_column(Text, nullable=False)
    utm_source: Mapped[str] = mapped_column(String(120), nullable=False)
    utm_medium: Mapped[str] = mapped_column(String(120), nullable=False)
    utm_campaign: Mapped[str] = mapped_column(String(200), nullable=False)
    utm_content: Mapped[str | None] = mapped_column(String(200))
    utm_term: Mapped[str | None] = mapped_column(String(200))
    content_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="SET NULL")
    )
    platform: Mapped[str | None] = mapped_column(String(40))
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
