"""P4-M34 增长闭环端到端集成模型。

只新增本阶段必要的信号、流程、步骤、审计、复测与 n8n 回写对象；
所有业务实体仍归属于 M07-M33 原有 Service，本模块只做编排与证据关联。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

SIGNAL_SOURCE_TYPES = (
    "seo_geo",
    "content_performance",
    "growth_campaign",
    "experiment_monitoring",
    "governance_analysis",
    "implementation_verification",
)
SIGNAL_DATA_STATES = ("available", "insufficient", "stale", "unavailable")

FLOW_STATUSES = (
    "draft",
    "running",
    "awaiting_human",
    "paused",
    "failed",
    "completed",
    "cancelled",
)
STEP_STATUSES = (
    "pending",
    "running",
    "awaiting_human",
    "succeeded",
    "failed",
    "dead_letter",
    "cancelled",
)
STEP_EXECUTOR_KINDS = ("service", "human")
RETEST_OUTCOMES = (
    "insufficient_data",
    "no_observed_improvement",
    "observed_improvement",
    "observed_regression",
    "inconclusive",
)
HUMAN_REVIEW_STATUSES = ("pending_review", "confirmed", "rejected")
N8N_EXECUTION_STATUSES = ("received", "processed", "failed")

FLOW_STEP_DEFINITIONS = (
    ("signal_intake", 1, "增长信号校验", "service"),
    ("decision_material", 2, "形成人工决策材料", "service"),
    ("human_decision", 3, "人工增长决策", "human"),
    ("execution_plan", 4, "执行计划与任务拆解", "service"),
    ("content_production", 5, "内容生产与事实核查", "service"),
    ("human_content_approval", 6, "内容人工审批与排期", "human"),
    ("publish", 7, "发布执行与结果回写", "service"),
    ("retest", 8, "效果复测与口径计算", "service"),
    ("human_retest_review", 9, "复测结论人工复核", "human"),
)


class GrowthLoopSignal(Base):
    __tablename__ = "growth_loop_signals"
    __table_args__ = (
        UniqueConstraint("brand_id", "dedup_key", name="uq_growth_loop_signal_dedup"),
        UniqueConstraint("brand_id", "idempotency_key", name="uq_growth_loop_signal_idem"),
        Index("ix_growth_loop_signal_brand_observed", "brand_id", "observed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_ref: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evidence_refs: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    raw_payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    data_state: Mapped[str] = mapped_column(String(20), nullable=False, default="available", index=True)
    dedup_key: Mapped[str] = mapped_column(String(200), nullable=False)
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthLoopFlow(Base):
    __tablename__ = "growth_loop_flows"
    __table_args__ = (
        UniqueConstraint("brand_id", "flow_code", name="uq_growth_loop_flow_code"),
        UniqueConstraint("brand_id", "idempotency_key", name="uq_growth_loop_flow_idem"),
        Index("ix_growth_loop_flow_brand_status", "brand_id", "status", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    flow_code: Mapped[str] = mapped_column(String(80), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="draft", index=True)
    current_step_key: Mapped[str | None] = mapped_column(String(60))
    signal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_loop_signals.id", ondelete="RESTRICT")
    )
    decision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_decisions.id", ondelete="RESTRICT")
    )
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_execution_plans.id", ondelete="RESTRICT")
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_execution_tasks.id", ondelete="RESTRICT")
    )
    content_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="RESTRICT")
    )
    content_version: Mapped[int | None] = mapped_column(Integer)
    publishing_record_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("publishing_records.id", ondelete="RESTRICT")
    )
    created_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    approved_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    pause_reason: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_message: Mapped[str | None] = mapped_column(Text)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GrowthLoopFlowStep(Base):
    __tablename__ = "growth_loop_flow_steps"
    __table_args__ = (
        UniqueConstraint("flow_id", "step_key", name="uq_growth_loop_flow_step_key"),
        Index("ix_growth_loop_step_claim", "status", "next_retry_at", "lease_expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    flow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_loop_flows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_key: Mapped[str] = mapped_column(String(60), nullable=False)
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_name: Mapped[str] = mapped_column(String(120), nullable=False)
    executor_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="service")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending", index=True)
    correlation_id: Mapped[str] = mapped_column(String(120), nullable=False)
    causation_id: Mapped[str | None] = mapped_column(String(120))
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[str | None] = mapped_column(String(80))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    worker_instance_id: Mapped[str | None] = mapped_column(String(120))
    input_ref: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    output_ref: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthLoopFlowAudit(Base):
    __tablename__ = "growth_loop_flow_audits"
    __table_args__ = (
        UniqueConstraint("brand_id", "action", "idempotency_key", name="uq_growth_loop_audit_idem"),
        Index("ix_growth_loop_audit_flow", "flow_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    flow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_loop_flows.id", ondelete="CASCADE"), nullable=False
    )
    step_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_loop_flow_steps.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str | None] = mapped_column(String(30))
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    trace_id: Mapped[str] = mapped_column(String(120), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthLoopRetest(Base):
    __tablename__ = "growth_loop_retests"
    __table_args__ = (
        UniqueConstraint("flow_id", name="uq_growth_loop_retest_flow"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    flow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_loop_flows.id", ondelete="CASCADE"), nullable=False
    )
    step_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_loop_flow_steps.id", ondelete="SET NULL")
    )
    signal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_loop_signals.id", ondelete="RESTRICT")
    )
    decision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_decisions.id", ondelete="RESTRICT")
    )
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_execution_plans.id", ondelete="RESTRICT")
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_execution_tasks.id", ondelete="RESTRICT")
    )
    content_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="RESTRICT")
    )
    content_version: Mapped[int | None] = mapped_column(Integer)
    publishing_record_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("publishing_records.id", ondelete="RESTRICT")
    )
    before_window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    before_window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    after_window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    after_window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metric_definitions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    comparison_meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    before_metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    after_metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    sample_sizes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    data_sources: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    missing_data: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    data_sufficiency: Mapped[str] = mapped_column(String(30), nullable=False)
    outcome: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    conclusion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    limitations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    causality_boundary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    executed_by: Mapped[str] = mapped_column(String(80), nullable=False)
    human_review_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending_review", index=True
    )
    reviewer: Mapped[str | None] = mapped_column(String(80))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthLoopN8nExecution(Base):
    __tablename__ = "growth_loop_n8n_executions"
    __table_args__ = (
        UniqueConstraint("brand_id", "workflow_id", "execution_id", name="uq_growth_loop_n8n_exec"),
        UniqueConstraint("brand_id", "idempotency_key", name="uq_growth_loop_n8n_idem"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    flow_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_loop_flows.id", ondelete="SET NULL")
    )
    step_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_loop_flow_steps.id", ondelete="SET NULL")
    )
    workflow_id: Mapped[str] = mapped_column(String(120), nullable=False)
    execution_id: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="received")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
