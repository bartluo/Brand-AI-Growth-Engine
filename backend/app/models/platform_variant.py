"""P4-M09 多平台内容适配模型。

结构：主记录 + 不可变版本快照。
- ContentPlatformVariant：某原始内容在某平台上的适配主记录，指向当前版本；
- ContentPlatformVariantVersion：每次生成/编辑产生的平台版本快照，写入后不再修改。

历史不可变由代码保证（不提供覆盖写入口），且每次修改都新增版本。
source_version 记录生成该平台版本时原始 ContentAsset 的版本号，保证溯源。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func, Index
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class ContentPlatformVariant(Base):
    """平台适配主记录：一个原始内容在一个平台上一条，指向最新平台版本。"""

    __tablename__ = "content_platform_variants"
    __table_args__ = (
        UniqueConstraint("asset_id", "platform", name="uq_platform_variant_asset_platform"),
        Index("ix_cpv_asset_id", "asset_id"),
        Index("ix_cpv_brand_id", "brand_id"),
        Index("ix_cpv_platform", "platform"),
        Index("ix_cpv_review_status", "review_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False
    )
    # 与 asset.brand_id 保持一致；写入时从数据库读取，不接受客户端传值
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    platform: Mapped[str] = mapped_column(String(40), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 当前版本的审核状态（与当前版本快照一致，便于列表过滤）
    review_status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ContentPlatformVariantVersion(Base):
    """平台版本快照：生成或编辑一次即新增一条，历史只读、不可覆盖。"""

    __tablename__ = "content_platform_variant_versions"
    __table_args__ = (
        UniqueConstraint("variant_id", "version", name="uq_platform_variant_version"),
        Index("ix_cpvv_variant_id", "variant_id"),
        Index("ix_cpvv_asset_id", "asset_id"),
        Index("ix_cpvv_brand_id", "brand_id"),
        Index("ix_cpvv_platform", "platform"),
        Index("ix_cpvv_review_status", "review_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_platform_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    platform: Mapped[str] = mapped_column(String(40), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 溯源：生成该平台版本时原始内容所处的版本号
    source_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_title: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    adapted_title: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    adapted_body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    adapted_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    platform_meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    rule_check: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    review_status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    change_note: Mapped[str | None] = mapped_column(Text)
    # 产生方式：generated（规则适配生成）/ edited（人工编辑）
    origin: Mapped[str] = mapped_column(String(20), nullable=False, default="generated")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
