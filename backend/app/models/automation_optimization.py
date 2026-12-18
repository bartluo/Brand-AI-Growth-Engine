"""P4-M22 自动化优化建议实施验证与效果复盘模型。

本模块记录「M21 优化建议的人工实施记录」「实施前后效果复盘快照」与
「复盘人工决策历史」，形成 诊断 → 建议 → 接受 → 人工实施 → 复盘 → 人工处置 闭环。

边界（必须遵守）：
- 只记录人工操作与真实统计数据：系统绝不自动修改规则、触发条件、动作参数，
  不自动启停/发布/回退规则，不自动投放、扣款、调整预算或批准内容；
- 实施是否真实完成必须由可信版本证据判定：规则版本快照
  （`growth_automation_rule_versions`）中存在目标版本、其内容与该建议对应的
  原版本不同，且版本号与规则当前版本一致时才记为 `verified`，否则
  `pending_verification`（待核实），绝不凭用户提交的版本号伪造实施完成；
- 复盘快照为客观指标观察，不是因果结论：样本不足输出 `insufficient_data`，
  无法计算输出 `not_computable`，绝不强行给出优化成功/失败；
- 快照追加式写入，不覆盖历史；同一 (implementation, baseline, after) 窗口只允许
  一行（幂等），复盘状态变化通过人工复核记录追加，不覆盖旧快照；
- 所有表品牌隔离 + 外键 + 索引。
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# 实施状态（人工记录，不代表系统执行了规则变更）
IMPLEMENTATION_STATUSES = (
    "pending_verification",  # 已记录实施，等待可信版本证据核实
    "verified",              # 版本证据可信，实施已核实
    "observing",             # 已开始实施后观察
    "reviewed",              # 已有复盘快照（客观观察，非因果结论）
)

# 实施 → 目标状态（由系统根据版本证据自动推进，仅限上述无副作用状态）
ALLOWED_IMPLEMENTATION_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "pending_verification": ("verified",),
    "verified": ("observing", "reviewed"),
    "observing": ("reviewed",),
    "reviewed": (),
}

# 复盘对比结论状态（客观指标观察结果，不是因果结论）
COMPARISON_STATUSES = (
    "pending_review",     # 等待人工复核
    "improved",           # 指标改善
    "unchanged",          # 没有明显变化
    "degraded",           # 指标恶化
    "insufficient_data",  # 数据不足（不做好坏结论）
    "not_computable",     # 不可计算（明确原因）
)

# 人工决策（系统只记录决定，不执行规则修改或回退）
REVIEW_DECISIONS = ("keep", "observe", "rollback", "reject")

# 复盘维度（与 M21 四类诊断维度一致）
COMPARISON_DIMENSIONS = (
    "execution_reliability",
    "task_performance",
    "business_linkage",
    "data_quality",
)


class AutomationOptimizationImplementation(Base):
    """优化建议人工实施记录（追加式；创建时不修改任何规则）。"""

    __tablename__ = "automation_optimization_implementations"
    __table_args__ = (
        # 同一建议 + 同一规则只允许一条实施记录（防重复 / 冲突实施）
        UniqueConstraint(
            "recommendation_id",
            "rule_id",
            name="uq_automation_optimization_impl_reco_rule",
        ),
        Index("ix_automation_optimization_impl_brand_created", "brand_id", "created_at"),
        Index("ix_automation_optimization_impl_rule_created", "rule_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    recommendation_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_diagnostic_recommendations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    diagnostic_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_diagnostics.id", ondelete="RESTRICT"),
        nullable=False,
    )
    rule_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("growth_automation_rules.id", ondelete="RESTRICT"),
        nullable=False,
    )
    diagnosis_type: Mapped[str] = mapped_column(String(40), nullable=False)
    recommendation_type: Mapped[str] = mapped_column(String(60), nullable=False)
    # 建议对应的原始规则版本（固化，来自 M21 建议）
    original_rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 人工申报的实施后规则版本（必须真实存在且内容有变化）
    implemented_rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 可信版本证据：rule_version_id / released_at / content_changed / verified_at
    version_evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    implementation_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending_verification"
    )
    implemented_by: Mapped[str] = mapped_column(String(120), nullable=False)
    implemented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    implementation_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 实际采取的措施（人工填写）
    measures: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 实施证据（人工提交的可追溯记录 ID / 说明，原样保存）
    implementation_evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 复盘计划：观察天数（默认 7）、实施前窗口、实施后窗口、时区偏移
    review_plan: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    observation_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    baseline_window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    baseline_window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    after_window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    after_window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    offset_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=480)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AutomationOptimizationComparison(Base):
    """实施前后效果复盘快照（追加式，幂等，不覆盖历史）。"""

    __tablename__ = "automation_optimization_comparisons"
    __table_args__ = (
        UniqueConstraint(
            "implementation_id",
            "baseline_window_start",
            "baseline_window_end",
            "after_window_start",
            "after_window_end",
            name="uq_automation_optimization_comparison_window",
        ),
        Index("ix_automation_optimization_cmp_brand_created", "brand_id", "created_at"),
        Index("ix_automation_optimization_cmp_impl_created", "implementation_id", "created_at"),
        Index(
            "ix_automation_optimization_cmp_brand_status",
            "brand_id",
            "comparison_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    implementation_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_optimization_implementations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    recommendation_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    diagnostic_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    rule_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    diagnosis_type: Mapped[str] = mapped_column(String(40), nullable=False)
    original_rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    implemented_rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 统计窗口（固化）
    baseline_window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    baseline_window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    after_window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    after_window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    offset_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=480)
    # 指标定义及分母（口径固化，保证前后可比）
    metric_definitions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 四类指标快照：{dimension: {baseline: {...}, after: {...}, changes: {...}}}
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 前后样本数量与数据充分性
    sample_sizes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    data_sufficiency: Mapped[str] = mapped_column(String(20), nullable=False, default="sufficient")
    insufficiency_reason: Mapped[str | None] = mapped_column(Text)
    # 证据记录 ID（run_ids / task_ids / link_ids 等，前后分别）
    linked_record_ids: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 不可计算原因（按维度）
    not_computable_reasons: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 复盘结论状态（COMPARISON_STATUSES，客观观察非因果结论）
    comparison_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending_review"
    )
    conclusion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    thresholds: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AutomationOptimizationReviewDecision(Base):
    """复盘人工决策历史（追加式；系统只记录决定，绝不执行规则修改或回退）。"""

    __tablename__ = "automation_optimization_review_decisions"
    __table_args__ = (
        Index("ix_automation_optimization_review_impl_created", "implementation_id", "created_at"),
        Index("ix_automation_optimization_review_brand_created", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    implementation_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_optimization_implementations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    comparison_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_optimization_comparisons.id", ondelete="RESTRICT"),
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    # 建议的复盘状态调整（人工确认 pending_review → improved/unchanged/... ）
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
