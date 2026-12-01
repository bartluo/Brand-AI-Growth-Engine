"""M05 GEO 内容工厂模型：选题规划、内容资产、版本快照。"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class ContentTopic(Base):
    """GEO 内容选题与内容日历。"""

    __tablename__ = "content_topics"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), index=True
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    content_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    target_audience: Mapped[str] = mapped_column(Text, nullable=False)
    target_question: Mapped[str] = mapped_column(Text, nullable=False)
    search_intent: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    keywords: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    cluster: Mapped[str | None] = mapped_column(String(120), index=True)
    # —— M12 新增字段 ——
    cluster_type: Mapped[str | None] = mapped_column(String(30), index=True)
    gap_covered: Mapped[bool] = mapped_column(Integer, nullable=False, default=0)
    outline: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    platform_suggestions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    priority_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    priority_reasons: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    expected_effect: Mapped[str] = mapped_column(Text, nullable=False)
    planned_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    assets = relationship("ContentAsset", back_populates="topic")


class ContentAsset(Base):
    """生成后的内容资产，状态严格按 draft/reviewing/approved/rejected/published 流转。"""

    __tablename__ = "content_assets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    topic_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_topics.id", ondelete="SET NULL"), index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), index=True
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    content_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    target_audience: Mapped[str] = mapped_column(Text, nullable=False, default="")
    target_question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    keywords: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    outline: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    generation_meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    fact_check_report: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    quality_scores: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    reviewer_note: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # —— M12 新增字段 ——
    canonical_url: Mapped[str | None] = mapped_column(Text)
    primary_platform: Mapped[str | None] = mapped_column(String(40), index=True)
    performance_status: Mapped[str] = mapped_column(String(20), nullable=False, default="NOT_FETCHED", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    topic = relationship("ContentTopic", back_populates="assets")
    versions = relationship(
        "ContentVersion", back_populates="asset", cascade="all, delete-orphan", passive_deletes=True
    )


class ContentVersion(Base):
    """内容版本与审核流转记录。"""

    __tablename__ = "content_versions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    outline: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    fact_check_report: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    quality_scores: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    change_note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    asset = relationship("ContentAsset", back_populates="versions")
