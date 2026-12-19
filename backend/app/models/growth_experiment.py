"""P4-M28 增长实验与 A/B 测试管理。

数据边界（必须遵守）：
- 实验分配只依据稳定哈希 + 实验盐值，禁止使用随机请求结果作为分组依据；
- 曝光/转化事件通过 (experiment_id, event_type, event_id) 幂等，重复上报不重复计数；
- 结果快照生成后不可变；已启动实验的配置变更形成新的版本快照，不静默覆盖历史配置；
- 系统只负责记录、统计与提示，不自动修改生产内容、不自动发布、不自动投放、不自动扣款；
- 品牌归属一律由服务端从授权上下文与数据库资源推导，浏览器传入的 brand_id/variant_id 不视为授权。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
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

EXPERIMENT_STATUSES = ("draft", "scheduled", "running", "paused", "completed", "cancelled")

# 实验状态机：不允许通过普通编辑绕过；只有这些合法转换可执行
EXPERIMENT_TRANSITIONS = {
    "draft": ("scheduled", "running", "cancelled"),
    "scheduled": ("running", "paused", "cancelled"),
    "running": ("paused", "completed", "cancelled"),
    "paused": ("running", "completed", "cancelled"),
    "completed": (),
    "cancelled": (),
}

EXPERIMENT_TYPES = ("ab_test", "multivariate", "feature_rollout")

REVIEW_DECISIONS = ("adopt", "reject", "continue", "inconclusive")

EXPERIMENT_EVENT_TYPES = ("experiment_exposure", "experiment_conversion", "experiment_exclusion")

MIN_VARIANT_WEIGHT_TOTAL = 1


class GrowthExperiment(Base):
    """一个增长实验：定义、目标、指标、计划与状态机。"""

    __tablename__ = "growth_experiments"
    __table_args__ = (
        Index("ix_growth_experiments_brand_status", "brand_id", "status"),
        Index("ix_growth_experiments_brand_created", "brand_id", "created_at"),
        Index("ix_growth_experiments_campaign", "campaign_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_campaigns.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    objective: Mapped[str] = mapped_column(Text, nullable=False, default="")
    hypothesis: Mapped[str] = mapped_column(Text, nullable=False, default="")
    experiment_type: Mapped[str] = mapped_column(String(30), nullable=False, default="ab_test")
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # draft / scheduled / running / paused / completed / cancelled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    target_metrics: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    guardrail_metrics: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    target_sample_size: Mapped[int | None] = mapped_column(Integer)
    traffic_fraction: Mapped[float | None] = mapped_column(Float)
    observation_window_minutes: Mapped[int | None] = mapped_column(Integer)
    # 每个实验独立的盐值，保证不同实验之间分组互不影响、同一访客同一实验结果稳定
    salt: Mapped[str] = mapped_column(String(64), nullable=False)
    # 当前配置版本；历史配置保存在 growth_experiment_versions
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GrowthExperimentVersion(Base):
    """实验配置不可变快照。已启动实验的配置变更会新增版本，不覆盖历史。"""

    __tablename__ = "growth_experiment_versions"
    __table_args__ = (
        UniqueConstraint("experiment_id", "version", name="uq_experiment_version_number"),
        Index("ix_experiment_versions_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 该版本下的完整实验定义 + 变体配置快照（供历史分析还原当时的实验定义）
    config_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthExperimentVariant(Base):
    """实验变体：每个实验至少一个对照组；权重总和由服务端校验。"""

    __tablename__ = "growth_experiment_variants"
    __table_args__ = (
        UniqueConstraint("experiment_id", "name", name="uq_experiment_variant_name"),
        Index("ix_experiment_variants_brand", "brand_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 配置快照（实验组实际配置），不可变；变更走新版本
    config_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    traffic_weight: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_control: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthExperimentAssignment(Base):
    """一次访客分配结果。幂等：(experiment_id, visitor_id) 唯一。"""

    __tablename__ = "growth_experiment_assignments"
    __table_args__ = (
        UniqueConstraint("experiment_id", "visitor_id", name="uq_experiment_assignment_visitor"),
        Index("ix_experiment_assignments_brand_created", "brand_id", "created_at"),
        Index("ix_experiment_assignments_experiment_variant", "experiment_id", "variant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="CASCADE"), nullable=False
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiment_variants.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    visitor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(200))
    # 稳定分组指纹：sha256(salt|visitor_id) 截断；用于审计与一致性排查
    assignment_key: Mapped[str] = mapped_column(String(64), nullable=False)
    # sdk / manual / exclusion
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="sdk")
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthExperimentEvent(Base):
    """实验第一方事件事实表：曝光 / 转化 / 排除。事件幂等，重复上报不新增行。"""

    __tablename__ = "growth_experiment_events"
    __table_args__ = (
        UniqueConstraint(
            "experiment_id", "event_type", "event_id", name="uq_experiment_event_idempotent"
        ),
        Index("ix_experiment_events_brand_time", "brand_id", "event_time"),
        Index("ix_experiment_events_experiment_time", "experiment_id", "event_type", "event_time"),
        Index("ix_experiment_events_experiment_visitor", "experiment_id", "visitor_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="CASCADE"), nullable=False
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiment_variants.id", ondelete="SET NULL")
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    # experiment_exposure / experiment_conversion / experiment_exclusion
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    visitor_id: Mapped[str] = mapped_column(String(200), nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(200))
    event_id: Mapped[str] = mapped_column(String(200), nullable=False)
    # 曝光时的实验配置版本（历史还原用）
    config_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="sdk")
    context: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    consent_state: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown")
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthExperimentResultSnapshot(Base):
    """实验结束后生成的不可变结果快照。"""

    __tablename__ = "growth_experiment_result_snapshots"
    __table_args__ = (
        UniqueConstraint("experiment_id", "version", name="uq_experiment_result_version"),
        Index("ix_experiment_results_brand_created", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 生成时实验状态
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    # 实验定义 + 变体配置快照（不可变）
    config_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 流量分配情况
    assignment_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 指标与统计结果（与 analytics 接口同构，便于还原）
    metric_results: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 数据完整性
    data_completeness: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    limitations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    conclusion: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    recommendation: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    # 人工审核字段
    review_decision: Mapped[str | None] = mapped_column(String(20))
    decided_by: Mapped[str | None] = mapped_column(String(120))
    decision_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    growth_decision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_decisions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthExperimentReview(Base):
    """实验结论人工审核历史（追加式，不覆盖）。"""

    __tablename__ = "growth_experiment_reviews"
    __table_args__ = (
        Index("ix_experiment_reviews_brand_created", "brand_id", "created_at"),
        Index("ix_experiment_reviews_experiment", "experiment_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    result_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiment_result_snapshots.id", ondelete="SET NULL")
    )
    # adopt / reject / continue / inconclusive
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    create_growth_decision: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    growth_decision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_decisions.id", ondelete="SET NULL")
    )
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthExperimentHistory(Base):
    """实验操作与状态流转历史（追加式，不覆盖）。"""

    __tablename__ = "growth_experiment_history"
    __table_args__ = (
        Index("ix_experiment_history_brand_created", "brand_id", "created_at"),
        Index("ix_experiment_history_experiment", "experiment_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
