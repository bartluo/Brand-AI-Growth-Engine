"""P4-M07-WP1：内容发布连接与发布记录模型。

安全边界：
- 站点凭证只保存服务端密文（`credential_ciphertext`），不保存明文，
  也不在 API 响应/日志中出现；
- 发布记录保留 `brand_id` 独立隔离，站点被删除时记录通过 `SET NULL` 保留历史。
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
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class PublishingConnection(Base):
    """品牌维度的外部发布站点连接（当前仅 WordPress）。"""

    __tablename__ = "publishing_connections"
    __table_args__ = (
        UniqueConstraint("brand_id", "site_url", name="uq_publishing_connections_brand_site"),
        Index("ix_publishing_connections_brand_status", "brand_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(String(30), nullable=False, default="wordpress")
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    site_url: Mapped[str] = mapped_column(Text, nullable=False)
    username: Mapped[str] = mapped_column(String(200), nullable=False)
    # 密文 + 指纹；凭证明文只存在于请求内存与适配器调用栈中
    credential_ciphertext: Mapped[str | None] = mapped_column(Text)
    credential_fingerprint: Mapped[str | None] = mapped_column(String(64))
    credential_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # active / disabled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)
    # unknown / ok / failed
    last_test_status: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown")
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_test_error: Mapped[str | None] = mapped_column(Text)
    # draft / publish：默认先存草稿，正式发布需用户显式选择
    default_publish_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    created_by: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class PublishingRecord(Base):
    """一次内容版本 → 外部站点的发布尝试与最终结果。"""

    __tablename__ = "publishing_records"
    __table_args__ = (
        Index("ix_publishing_records_brand_created", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    content_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="SET NULL"), index=True
    )
    content_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_versions.id", ondelete="SET NULL")
    )
    # P4-M10：平台版本定时发布溯源（为空表示原有 ContentAsset 发布流程）
    platform_variant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_platform_variants.id", ondelete="SET NULL"),
        index=True,
    )
    platform_variant_version: Mapped[int | None] = mapped_column(Integer)
    # 站点删除后保留历史记录（凭证与站点信息一并清空，但记录不丢）
    publishing_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("publishing_connections.id", ondelete="SET NULL"), index=True
    )
    platform: Mapped[str] = mapped_column(String(30), nullable=False, default="wordpress")
    publish_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    external_post_id: Mapped[str | None] = mapped_column(String(64))
    external_url: Mapped[str | None] = mapped_column(Text)
    external_slug: Mapped[str | None] = mapped_column(String(300))
    # pending / publishing / published / draft_created / unknown / failed
    publish_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
    )
    # 幂等键：同一内容版本 + 站点 + 模式只允许一条记录
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    request_id: Mapped[str | None] = mapped_column(String(64))
    job_id: Mapped[str | None] = mapped_column(String(64))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(50))
    last_error_message: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
