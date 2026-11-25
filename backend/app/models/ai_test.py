"""M02/M08 AI 可见性与推荐测试模型。"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, SmallInteger, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class AIPlatform(Base):
    """AI 平台字典（全局表，无 brand_id），仅字典种子初始化。"""

    __tablename__ = "ai_platforms"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    vendor: Mapped[str | None] = mapped_column(String(120))
    adapter_key: Mapped[str] = mapped_column(String(80), nullable=False)
    capabilities: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    configured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class QueryQuestion(Base):
    """测试问题库：8 类问题，支持中英文，品牌内可编辑。"""

    __tablename__ = "query_questions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="zh-CN")
    category: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    context: Mapped[str | None] = mapped_column(String(120))
    frequency: Mapped[str] = mapped_column(String(20), nullable=False, default="weekly")
    priority: Mapped[SmallInteger] = mapped_column(SmallInteger, nullable=False, default=3)
    is_template: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AITestRun(Base):
    """一次测试运行：一个平台/模型 × 一批问题。"""

    __tablename__ = "ai_test_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    platform_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_platforms.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    test_type: Mapped[str] = mapped_column(String(30), nullable=False, default="visibility")
    trigger_type: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    model_name: Mapped[str | None] = mapped_column(String(150))
    language: Mapped[str | None] = mapped_column(String(10))
    web_search: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    total_queries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    succeeded_queries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_queries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error_summary: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    results = relationship("AITestResult", back_populates="run", cascade="all, delete-orphan")


class AITestResult(Base):
    """单题测试结果：原始回答 + 自动分析 + 人工复核。"""

    __tablename__ = "ai_test_results"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_test_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    question_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("query_questions.id", ondelete="SET NULL"), index=True
    )
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(String(30), index=True)
    language: Mapped[str | None] = mapped_column(String(10))
    mentioned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    product_introduced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_brand_link: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cites_official_site: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cites_third_party: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    describes_advantages: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recommends_brand: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    has_error_info: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    competitor_recommended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recommendation_level: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, index=True)
    analysis: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    answer_excerpt: Mapped[str | None] = mapped_column(Text)
    answer_hash: Mapped[str | None] = mapped_column(String(64))
    raw_response_ref: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    token_usage: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    review_status: Mapped[str] = mapped_column(String(20), nullable=False, default="auto", index=True)
    reviewer_note: Mapped[str | None] = mapped_column(Text)
    reviewed_level: Mapped[int | None] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    run = relationship("AITestRun", back_populates="results")
    citations = relationship("Citation", back_populates="result", cascade="all, delete-orphan")


class Citation(Base):
    """回答中出现的引用来源。"""

    __tablename__ = "citations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    result_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_test_results.id", ondelete="CASCADE"), nullable=False, index=True
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_domain: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    title: Mapped[str | None] = mapped_column(String(300))
    citation_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    url_type: Mapped[str] = mapped_column(String(30), nullable=False, default="other")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    result = relationship("AITestResult", back_populates="citations")
