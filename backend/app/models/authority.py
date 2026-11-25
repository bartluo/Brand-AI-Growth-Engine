"""M06 权威信源模型：信源档案 + 公开页面监测历史。"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class AuthoritySource(Base):
    __tablename__ = "authority_sources"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    trust_level: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False, default=0.5)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    # 最近一次检查的缓存信号
    last_mentioned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_product_mentioned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_has_brand_link: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_fact_consistent: Mapped[bool | None] = mapped_column(Boolean)
    last_status_code: Mapped[int | None] = mapped_column()
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    checks = relationship(
        "SourceCheck", back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )


class SourceCheck(Base):
    """公开页面检查历史，每次检查一行，形成时间序列。"""

    __tablename__ = "source_checks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("authority_sources.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    status_code: Mapped[int | None] = mapped_column()
    page_alive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mentioned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    product_mentioned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_brand_link: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fact_consistent: Mapped[bool | None] = mapped_column(Boolean)
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error_detail: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    source = relationship("AuthoritySource", back_populates="checks")
