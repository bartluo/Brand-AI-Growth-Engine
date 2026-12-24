"""P4-M30 增长实验运行监控与异常治理模型。

数据边界（必须遵守）：
- 监控只读取 M28 实验/分配/事件与 M29 决策执行数据，不修改 M28 不可变结果快照；
- 不提供自动调整流量、切换变体、宣布胜出、修改预算或执行投放的能力；
- 异常以 (brand_id, dedup_key) 数据库唯一约束去重，连续巡检更新原记录而非重复创建；
- 异常状态转换由服务端控制，每次动作追加不可覆盖的历史记录；
- 巡检失败与实验健康状态严格区分，失败只落巡检运行记录，不写健康结论。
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

HEALTH_STATUSES = (
    "healthy",
    "warning",
    "critical",
    "unavailable",
    "insufficient_data",
)

ANOMALY_TYPES = (
    "data_collection",
    "exposure",
    "conversion_data",
    "traffic_allocation",
    "sample_ratio",
    "metric_deviation",
    "data_delay",
    "experiment_state",
)

ANOMALY_SEVERITIES = ("critical", "high", "medium", "low", "info")

ANOMALY_STATUSES = ("open", "acknowledged", "investigating", "resolved", "reopened")

# 人工处理允许的状态迁移（键为当前状态，值为允许的动作）
ANOMALY_TRANSITIONS = {
    "open": ("acknowledge", "investigate", "resolve"),
    "acknowledged": ("investigate", "resolve"),
    "investigating": ("acknowledge", "resolve"),
    "resolved": (),
    "reopened": ("acknowledge", "investigate", "resolve"),
}

INSPECTION_STATUSES = (
    "pending",
    "running",
    "succeeded",
    "succeeded_with_anomalies",
    "insufficient_data",
    "failed",
)

INSPECTION_TRIGGERS = ("scheduled", "manual")

MONITORING_RULE_VERSION = "M30-R1"


class GrowthExperimentInspectionRun(Base):
    """实验运行巡检任务记录（幂等槽位 + 租约 + 失败恢复）。"""

    __tablename__ = "growth_experiment_inspection_runs"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "idempotency_key", name="uq_experiment_inspection_idempotency"
        ),
        Index("ix_experiment_inspection_brand_slot", "brand_id", "slot_at"),
        Index("ix_experiment_inspection_status_lease", "status", "lease_expires_at"),
        Index("ix_experiment_inspection_experiment", "experiment_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    experiment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="CASCADE")
    )
    slot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, default="scheduled")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    lease_token: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_id: Mapped[str | None] = mapped_column(String(120))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_message: Mapped[str | None] = mapped_column(Text)
    result_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    requested_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    rule_version: Mapped[str] = mapped_column(
        String(30), nullable=False, default=MONITORING_RULE_VERSION
    )
    # P4-M31：巡检开始时解析并固定的策略版本（历史记录不随新策略发布改写）
    strategy_id: Mapped[str | None] = mapped_column(String(64))
    strategy_version: Mapped[int | None] = mapped_column(Integer)
    policy_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policy_versions.id", ondelete="SET NULL"),
    )
    policy_source: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthExperimentHealthCheck(Base):
    """一次实验健康度评估结果（只读留痕，不回写 M28 结果快照）。"""

    __tablename__ = "growth_experiment_health_checks"
    __table_args__ = (
        Index("ix_experiment_health_brand_created", "brand_id", "created_at"),
        Index("ix_experiment_health_experiment_created", "experiment_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="CASCADE"), nullable=False
    )
    inspection_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_inspection_runs.id", ondelete="SET NULL"),
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    definitions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    limitations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    detected_codes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    rule_version: Mapped[str] = mapped_column(
        String(30), nullable=False, default=MONITORING_RULE_VERSION
    )
    strategy_id: Mapped[str | None] = mapped_column(String(64))
    strategy_version: Mapped[int | None] = mapped_column(Integer)
    data_source: Mapped[str] = mapped_column(
        String(60), nullable=False, default="growth_experiment_assignments_and_events"
    )
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthExperimentAnomaly(Base):
    """实验异常记录（同指纹持续更新，恢复后关闭，再现重新打开）。"""

    __tablename__ = "growth_experiment_anomalies"
    __table_args__ = (
        UniqueConstraint("brand_id", "dedup_key", name="uq_experiment_anomaly_dedup"),
        Index("ix_experiment_anomaly_brand_status", "brand_id", "status", "last_detected_at"),
        Index("ix_experiment_anomaly_experiment", "experiment_id", "status"),
        Index("ix_experiment_anomaly_type_severity", "anomaly_type", "severity"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="CASCADE"), nullable=False
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiment_variants.id", ondelete="SET NULL")
    )
    anomaly_type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="medium")
    anomaly_code: Mapped[str] = mapped_column(String(60), nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    first_detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_check_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_health_checks.id", ondelete="SET NULL"),
    )
    rule_version: Mapped[str] = mapped_column(
        String(30), nullable=False, default=MONITORING_RULE_VERSION
    )
    strategy_id: Mapped[str | None] = mapped_column(String(64))
    strategy_version: Mapped[int | None] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reopen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    resolution_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthExperimentAnomalyHistory(Base):
    """异常动作追加式历史（不可覆盖，含恢复验证与人工处理说明）。"""

    __tablename__ = "growth_experiment_anomaly_histories"
    __table_args__ = (
        Index("ix_experiment_anomaly_history_anomaly", "anomaly_id", "created_at"),
        Index("ix_experiment_anomaly_history_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    anomaly_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiment_anomalies.id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
