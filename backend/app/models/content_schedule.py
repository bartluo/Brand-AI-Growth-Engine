"""P4-M10 内容排期模型。

ContentSchedule 是内容日历的事实来源：所有状态迁移都由服务端写入，Redis/ARQ 只负责
按时触发执行。每条排期绑定明确的内容版本（以及可选的平台版本），不覆盖历史执行结果。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class ContentSchedule(Base):
    """一条内容在某个平台上的计划发布时间与执行状态。"""

    __tablename__ = "content_schedules"
    __table_args__ = (
        Index("ix_cs_brand_scheduled", "brand_id", "scheduled_at"),
        Index("ix_cs_brand_status", "brand_id", "schedule_status"),
        Index("ix_cs_platform_scheduled", "platform", "scheduled_at"),
        Index("ix_cs_claim_token", "claim_token"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    content_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="SET NULL")
    )
    content_version: Mapped[int] = mapped_column(Integer, nullable=False)
    content_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_versions.id", ondelete="SET NULL")
    )

    platform_variant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_platform_variants.id", ondelete="SET NULL")
    )
    platform_variant_version: Mapped[int | None] = mapped_column(Integer)
    platform_variant_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_platform_variant_versions.id", ondelete="SET NULL")
    )
    platform: Mapped[str] = mapped_column(String(40), nullable=False)
    publishing_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("publishing_connections.id", ondelete="SET NULL")
    )

    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    schedule_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="scheduled", index=True
    )
    # draft / publish 走 WordPress；manual 只进入日历提醒，不创建外部文章
    publish_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="publish")

    publishing_record_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("publishing_records.id", ondelete="SET NULL")
    )
    last_error_code: Mapped[str | None] = mapped_column(String(50))
    last_error_message: Mapped[str | None] = mapped_column(Text)

    # 每次重试递增，使幂等键指向新的发布尝试；历史 PublishingRecord 不覆盖
    execution_attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # ARQ fencing：dispatch 写入 claim_token，任务执行时校验一致才继续
    claim_token: Mapped[str | None] = mapped_column(String(80))
    worker_job_id: Mapped[str | None] = mapped_column(String(80))

    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
