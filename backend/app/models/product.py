"""M01 产品模型。"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class Product(Base):
    __tablename__ = "products"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    core_features: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    advantages: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    use_cases: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    target_users: Mapped[str | None] = mapped_column(Text)
    pricing: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    version: Mapped[str | None] = mapped_column(String(60))
    product_url: Mapped[str | None] = mapped_column(Text)
    faq: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    brand = relationship("Brand", back_populates="products")
