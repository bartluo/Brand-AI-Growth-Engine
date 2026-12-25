"""P4-M32 实验监控治理成效分析与人工优化建议模型。

数据边界：
- 仅新增治理反馈、建议、建议审核与报告快照数据；不重复保存 M30 巡检/健康检查/异常
  与 M31 策略版本/审批/发布数据，所有统计实时只读关联既有证据；
- 反馈、审核记录与报告快照为追加/不可变审计数据：禁止覆盖或删除；
- 建议仅作为人工决策材料，不带任何自动修改策略、流量、预算或实验状态的字段；
- 全部表强制 brand_id 隔离与外键完整性。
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

FEEDBACK_TYPES = (
    "confirmed",
    "false_positive",
    "needs_investigation",
    "insufficient_evidence",
    "resolved_with_action",
)

RECOMMENDATION_TYPES = (
    "unused_rule",
    "high_false_positive",
    "long_lasting_anomaly",
    "data_unavailable_by_version",
    "severity_review",
    "threshold_simulation",
)

RECOMMENDATION_STATUSES = ("pending_review", "accepted", "rejected", "implemented")
DATA_SUFFICIENCY_LEVELS = ("sufficient", "limited", "insufficient_data")


class GrowthExperimentMonitoringGovernanceFeedback(Base):
    """异常人工复盘反馈（追加式审计，更正必须以新事件记录）。"""

    __tablename__ = "growth_experiment_monitoring_governance_feedback"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "idempotency_key", name="uq_monitoring_governance_feedback_idem"
        ),
        Index("ix_monitoring_governance_feedback_brand_created", "brand_id", "created_at"),
        Index("ix_monitoring_governance_feedback_anomaly", "anomaly_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    anomaly_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_anomalies.id", ondelete="CASCADE"),
        nullable=False,
    )
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiments.id", ondelete="CASCADE"),
        nullable=False,
    )
    feedback_type: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    correction_of_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_governance_feedback.id", ondelete="RESTRICT"),
    )
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthExperimentMonitoringGovernanceReport(Base):
    """品牌级治理复盘报告快照（生成后不可被历史数据变化静默改写）。"""

    __tablename__ = "growth_experiment_monitoring_governance_reports"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "idempotency_key", name="uq_monitoring_governance_report_idem"
        ),
        Index("ix_monitoring_governance_report_brand_created", "brand_id", "generated_at"),
        Index("ix_monitoring_governance_report_window", "brand_id", "window_start", "window_end"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    generated_by: Mapped[str] = mapped_column(String(120), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    data_scope: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    definitions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(160))


class GrowthExperimentMonitoringGovernanceRecommendation(Base):
    """策略优化建议（仅人工决策材料，状态可追溯，证据不可改写）。"""

    __tablename__ = "growth_experiment_monitoring_governance_recommendations"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "evidence_fingerprint", name="uq_monitoring_governance_recommendation_fp"
        ),
        Index("ix_monitoring_governance_recommendation_brand_status", "brand_id", "status", "created_at"),
        Index("ix_monitoring_governance_recommendation_version", "brand_id", "strategy_id", "strategy_version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    recommendation_type: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy_id: Mapped[str | None] = mapped_column(String(64))
    strategy_version: Mapped[int | None] = mapped_column(Integer)
    policy_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policy_versions.id", ondelete="SET NULL"),
    )
    anomaly_type: Mapped[str | None] = mapped_column(String(40))
    rule_code: Mapped[str | None] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    data_sufficiency: Mapped[str] = mapped_column(String(24), nullable=False, default="insufficient_data")
    risks_and_limits: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending_review")
    evidence_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthExperimentMonitoringGovernanceRecommendationReview(Base):
    """建议生成与人工审核追加式审计（不可覆盖，不可删除）。"""

    __tablename__ = "growth_experiment_monitoring_governance_recommendation_reviews"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "action", "idempotency_key", name="uq_monitoring_governance_review_idem"
        ),
        Index("ix_monitoring_governance_review_recommendation", "recommendation_id", "created_at"),
        Index("ix_monitoring_governance_review_brand_created", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_governance_recommendations.id", ondelete="CASCADE"),
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str | None] = mapped_column(String(24))
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
