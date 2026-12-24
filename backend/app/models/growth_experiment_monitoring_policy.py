"""P4-M31 实验监控策略与不可变版本治理模型。

边界：
- 品牌级策略隔离，每个品牌同一时刻最多一个 active 版本（数据库部分唯一索引保证）；
- 已发布版本不可原地修改（数据库触发器 + 服务层双重约束），修改必须创建新版本；
- 回滚通过创建新版本引用历史版本实现，不改写历史版本与历史巡检证据；
- 所有策略操作写入追加式审计记录，审批身份只由服务端 AuthContext 决定。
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

POLICY_VERSION_STATUSES = ("draft", "pending_review", "active", "archived")
REVIEW_DECISIONS = ("approved", "rejected")
POLICY_SOURCES = ("active", "fallback_default")

# 关键数据完整性保护：禁止关闭或降级
PROTECTED_RULE_TOGGLES = ("data_collection", "data_integrity")
PROTECTED_SEVERITY_MINIMUMS = {
    "COLLECTION_MISSING": "critical",
    "EXPOSURE_NOT_BOUND_TO_ASSIGNMENT": "critical",
    "SRM_CHI_SQUARE": "high",
    "EXPOSURE_MISSING": "high",
}
SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


class GrowthExperimentMonitoringPolicy(Base):
    """品牌级监控策略容器（strategy_id 是该品牌策略族稳定标识）。"""

    __tablename__ = "growth_experiment_monitoring_policies"
    __table_args__ = (
        UniqueConstraint("brand_id", "strategy_id", name="uq_monitoring_policy_brand_strategy"),
        Index("ix_monitoring_policy_brand_created", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthExperimentMonitoringPolicyVersion(Base):
    """不可变策略版本（仅 draft 可编辑；状态流转字段由服务端控制）。"""

    __tablename__ = "growth_experiment_monitoring_policy_versions"
    __table_args__ = (
        UniqueConstraint("policy_id", "version", name="uq_monitoring_policy_version"),
        Index(
            "uq_monitoring_policy_active_per_brand",
            "brand_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_monitoring_policy_version_brand_status", "brand_id", "status", "created_at"),
        Index("ix_monitoring_policy_version_policy", "policy_id", "version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policies.id", ondelete="CASCADE"),
        nullable=False,
    )
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    change_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    review_decision: Mapped[str | None] = mapped_column(String(20))
    reviewer_id: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    submitted_by: Mapped[str | None] = mapped_column(String(120))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by: Mapped[str | None] = mapped_column(String(120))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rollback_from_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policy_versions.id", ondelete="SET NULL"),
    )
    rollback_to_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policy_versions.id", ondelete="SET NULL"),
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(160))
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthExperimentMonitoringPolicyAudit(Base):
    """策略操作追加式审计记录（不可覆盖，品牌范围严格约束）。"""

    __tablename__ = "growth_experiment_monitoring_policy_audits"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "action", "idempotency_key", name="uq_monitoring_policy_audit_idempotency"
        ),
        Index("ix_monitoring_policy_audit_brand_created", "brand_id", "created_at"),
        Index("ix_monitoring_policy_audit_version", "version_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    policy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policies.id", ondelete="CASCADE"),
    )
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_monitoring_policy_versions.id", ondelete="SET NULL"),
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
