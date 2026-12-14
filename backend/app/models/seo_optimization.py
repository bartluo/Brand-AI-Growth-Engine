"""P4-M13 SEO/GEO 内容优化任务模型。

设计约束：
- 证据快照（`evidence_snapshot` / `baseline_metrics`）在任务创建时冻结，
  后续 Google 数据同步发生变化时不会被静默覆盖；
- 任务只引用真实内容资产与真实页面关联（`analytics_page_mappings`），不存内容副本；
- 新版本只通过 `resulting_content_version_id` 关联到既有 `ContentVersion`，
  历史版本行永远不被修改；
- 同一内容 + 同一机会类型在同一时间只允许一个"未完成任务"（部分唯一索引 + 服务层去重）。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# 机会类型
OPPORTUNITY_TYPES = (
    "low_ctr",
    "ranking_opportunity",
    "content_gap",
    "performance_decline",
    "geo_coverage_gap",
)

# 任务状态（后端唯一事实来源）
TASK_STATUSES = (
    "suggested",
    "pending_review",
    "approved",
    "rejected",
    "version_created",
    "content_review",
    "scheduled",
    "published",
    "monitoring",
    "completed",
    "closed",
)

# "未完成"状态集合：用于部分唯一索引与去重
OPEN_TASK_STATUS_SQL = (
    "task_status IN ('suggested','pending_review','approved','version_created',"
    "'content_review','scheduled','published','monitoring')"
)


class SEOOptimizationTask(Base):
    __tablename__ = "seo_optimization_tasks"
    __table_args__ = (
        # 同一内容 + 同一机会类型只允许一个未完成任务（数据库层兜底）
        Index(
            "uq_seo_optimization_tasks_open",
            "brand_id", "content_asset_id", "opportunity_type",
            unique=True,
            postgresql_where=text(OPEN_TASK_STATUS_SQL),
        ),
        Index("ix_seo_tasks_brand_status", "brand_id", "task_status"),
        Index("ix_seo_tasks_brand_type", "brand_id", "opportunity_type"),
        Index("ix_seo_tasks_asset", "content_asset_id"),
        Index("ix_seo_tasks_priority", "brand_id", "priority"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    content_asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False
    )
    # 可追溯到真实页面关联；关联被删除时任务仍保留（历史证据不丢）
    source_mapping_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analytics_page_mappings.id", ondelete="SET NULL")
    )
    source_page_url: Mapped[str | None] = mapped_column(Text)

    opportunity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    # high / medium / low
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    task_status: Mapped[str] = mapped_column(String(30), nullable=False, default="suggested")

    # 数据不足时为 NULL，不生成伪评分
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    score_breakdown: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    evidence_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    baseline_metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    date_from: Mapped[date | None] = mapped_column(Date)
    date_to: Mapped[date | None] = mapped_column(Date)
    source_connection_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    source_data_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    recommendation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    suggested_title: Mapped[str | None] = mapped_column(String(300))
    suggested_keywords: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    suggested_outline: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    suggested_body: Mapped[str | None] = mapped_column(Text)
    geo_suggestions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 需要人工核实的事实/数据/引用提示
    unverified_flags: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    ai_generation_meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    baseline_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_versions.id", ondelete="SET NULL")
    )
    baseline_version: Mapped[int | None] = mapped_column(Integer)
    resulting_content_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_versions.id", ondelete="SET NULL")
    )
    resulting_version: Mapped[int | None] = mapped_column(Integer)
    version_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_by: Mapped[str | None] = mapped_column(String(120))
    assigned_to: Mapped[str | None] = mapped_column(String(120))
    approved_by: Mapped[str | None] = mapped_column(String(120))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_by: Mapped[str | None] = mapped_column(String(120))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    close_reason: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SEOOptimizationTaskHistory(Base):
    """任务操作历史（追加式，不覆盖）。"""

    __tablename__ = "seo_optimization_task_history"
    __table_args__ = (
        Index("ix_seo_task_history_task", "task_id", "created_at"),
        Index("ix_seo_task_history_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seo_optimization_tasks.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str | None] = mapped_column(String(30))
    actor: Mapped[str | None] = mapped_column(String(120))
    note: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
