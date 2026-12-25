"""P4-M33 治理建议实施追踪与效果复验模型。

证据链边界：
- M32 优化建议 → 人工接受 → M31 策略变更 → 新策略版本发布 → 实施证据登记 →
  复验数据采集 → 效果复验 → 人工确认结论；
- M31 继续作为唯一策略变更权威来源，本阶段仅只读关联其策略版本与发布审计；
- 实施记录更正、复验人工复核均以追加式审计事件保留历史，复验快照不可变；
- 所有业务表强制 brand_id 隔离与外键完整性。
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
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

IMPLEMENTATION_STATUSES = (
    "planned",
    "awaiting_policy_release",
    "awaiting_verification",
    "verified",
    "insufficient_evidence",
    "rejected",
    "cancelled",
)
EVIDENCE_STATUSES = ("incomplete", "complete", "insufficient_evidence")
VERIFICATION_CONCLUSIONS = (
    "observed_improvement",
    "no_observed_improvement",
    "observed_regression",
    "inconclusive",
    "insufficient_data",
)
HUMAN_REVIEW_STATUSES = ("pending_review", "confirmed", "rejected")


class GrowthExperimentMonitoringGovernanceImplementation(Base):
    """治理建议实施记录（证据字段不可静默覆盖，状态更正须新增审计事件）。"""

    __tablename__ = "growth_experiment_monitoring_governance_implementations"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "implementation_code", name="uq_monitoring_implementation_brand_code"
        ),
        UniqueConstraint(
            "brand_id", "idempotency_key", name="uq_monitoring_implementation_idem"
        ),
        Index("ix_monitoring_implementation_brand_created", "brand_id", "created_at"),
        Index("ix_monitoring_implementation_recommendation", "recommendation_id", "created_at"),
        Index("ix_monitoring_implementation_status", "brand_id", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    recommendation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_governance_recommendations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    implementation_code: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    owner_actor: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    policy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policies.id", ondelete="RESTRICT"),
    )
    before_policy_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policy_versions.id", ondelete="RESTRICT"),
    )
    before_version: Mapped[int | None] = mapped_column(Integer)
    after_policy_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policy_versions.id", ondelete="RESTRICT"),
    )
    after_version: Mapped[int | None] = mapped_column(Integer)
    publish_audit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policy_audits.id", ondelete="RESTRICT"),
    )
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="planned")
    evidence_status: Mapped[str] = mapped_column(String(24), nullable=False, default="incomplete")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthExperimentMonitoringGovernanceImplementationAudit(Base):
    """实施记录追加式审计（创建、策略关联、状态流转、证据更正）。"""

    __tablename__ = "growth_experiment_monitoring_governance_implementation_audits"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "action", "idempotency_key", name="uq_monitoring_implementation_audit_idem"
        ),
        Index("ix_monitoring_implementation_audit_record", "implementation_id", "created_at"),
        Index("ix_monitoring_implementation_audit_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    implementation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_governance_implementations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str | None] = mapped_column(String(24))
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthExperimentMonitoringGovernanceVerification(Base):
    """不可变效果复验快照（历史结果不受后续数据变化影响）。"""

    __tablename__ = "growth_experiment_monitoring_governance_verifications"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "idempotency_key", name="uq_monitoring_verification_idem"
        ),
        Index("ix_monitoring_verification_implementation", "implementation_id", "executed_at"),
        Index("ix_monitoring_verification_brand_created", "brand_id", "executed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    implementation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_governance_implementations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    before_window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    before_window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    after_window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    after_window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    before_policy_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policy_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    after_policy_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policy_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    before_strategy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    before_version: Mapped[int] = mapped_column(Integer, nullable=False)
    after_strategy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    after_version: Mapped[int] = mapped_column(Integer, nullable=False)
    data_sufficiency: Mapped[str] = mapped_column(String(24), nullable=False)
    comparison_status: Mapped[str] = mapped_column(String(24), nullable=False)
    conclusion: Mapped[str] = mapped_column(String(32), nullable=False)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    definitions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    data_scope: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    cohort_info: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    sample_sizes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    numerator_denominator: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    evidence_refs: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    missing_evidence: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    limitations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    evidence_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    executed_by: Mapped[str] = mapped_column(String(120), nullable=False)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)


class GrowthExperimentMonitoringGovernanceVerificationReview(Base):
    """复验人工复核追加式审计（复核身份仅来自服务端 AuthContext）。"""

    __tablename__ = "growth_experiment_monitoring_governance_verification_reviews"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "action", "idempotency_key", name="uq_monitoring_verification_review_idem"
        ),
        Index("ix_monitoring_verification_review_verification", "verification_id", "created_at"),
        Index("ix_monitoring_verification_review_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    verification_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_governance_verifications.id", ondelete="RESTRICT"),
        nullable=False,
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_human_review_status: Mapped[str | None] = mapped_column(String(24))
    to_human_review_status: Mapped[str] = mapped_column(String(24), nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
