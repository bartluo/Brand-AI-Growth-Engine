"""P4-M21 自动化规则效果诊断与优化建议模型。

本模块记录「自动化规则效果诊断结果」与「优化建议」及其人工审核生命周期。

边界（必须遵守）：
- 诊断只读 M17-M20 数据，绝不修改规则配置、触发条件、动作参数、规则状态，
  也不自动创建任务、投放、扣款、批准内容；规则调整必须沿用 M17/M18 生命周期；
- 诊断必须基于真实证据：每条诊断携带证据摘要与关联数据记录，数据不足时输出
  `insufficient_data` 或明确不可计算原因，不得强行给出好坏结论；
- 诊断结果追加式写入，**不得覆盖历史诊断记录**：同一
  (rule_id, rule_version, diagnosis_type, window_start, window_end) 只允许一行，
  重复诊断幂等返回既有记录；
- 建议必须可解释：每条建议携带问题、真实证据、影响范围、措施、原因、风险提示、
  数据充分性与规则版本；不接受建议不代表系统自动修改规则；
- 建议状态转换必须合法且有历史记录（`automation_diagnostic_recommendation_reviews`），
  人工接受建议不改变任何规则配置；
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

# 诊断类型（覆盖执行可靠性 / 任务表现 / 业务关联 / 数据质量）
DIAGNOSIS_TYPES = (
    "execution_reliability",  # A 执行可靠性
    "task_performance",       # B 任务执行表现
    "business_linkage",       # C 业务关联表现（按归因模型独立统计）
    "data_quality",           # D 数据质量
)

# 诊断结论状态
DIAGNOSIS_CONCLUSIONS = (
    "normal",          # 正常
    "attention",       # 需关注
    "critical",        # 严重
    "insufficient_data",  # 数据不足（不做好坏结论）
    "not_computable",      # 不可计算（明确原因）
)

# 严重程度
SEVERITY_LEVELS = ("info", "warning", "critical")

# 数据充分性
DATA_SUFFICIENCY = ("sufficient", "insufficient")

# 建议类型（全部为人工动作建议，系统不自动执行任何规则修改）
RECOMMENDATION_TYPES = (
    "check_trigger_conditions",          # 检查触发条件
    "check_execution_frequency",        # 检查规则执行频率
    "check_action_config",              # 检查动作配置
    "check_failure_reasons",            # 检查失败原因
    "check_task_assignment",            # 检查任务分配及处理流程
    "check_content_or_campaign_linkage",  # 检查内容资产或营销活动关联
    "check_rule_revalidation",          # 检查规则版本是否需要重新仿真
    "suggest_manual_pause",             # 建议人工暂停观察
    "suggest_rule_adjustment",          # 建议人工调整规则
)

# 建议状态（人工审核生命周期）
RECOMMENDATION_STATUSES = (
    "pending_review",  # 待审核
    "accepted",        # 已接受（不代表系统自动修改规则）
    "rejected",        # 已拒绝
    "implemented",     # 已实施（人工操作，记录操作人与规则版本）
    "dismissed",       # 已忽略
)

# 建议状态允许的合法转换（from → set(to)）
ALLOWED_RECOMMENDATION_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "pending_review": ("accepted", "rejected", "dismissed"),
    "accepted": ("implemented", "rejected", "dismissed"),
    "implemented": (),
    "rejected": ("pending_review",),   # 重新审核
    "dismissed": ("pending_review",),  # 重新审核
}


class AutomationDiagnostic(Base):
    """自动化规则效果诊断结果（追加式，幂等，不覆盖历史）。"""

    __tablename__ = "automation_diagnostics"
    __table_args__ = (
        # 同一规则版本在同一统计窗口下、同一诊断类型只允许一行（诊断幂等 + 不覆盖历史）
        UniqueConstraint(
            "rule_id",
            "rule_version",
            "diagnosis_type",
            "window_start",
            "window_end",
            name="uq_automation_diagnostics_rule_window",
        ),
        Index("ix_automation_diagnostics_brand_created", "brand_id", "created_at"),
        Index("ix_automation_diagnostics_rule_created", "rule_id", "created_at"),
        Index(
            "ix_automation_diagnostics_brand_status",
            "brand_id",
            "diagnosis_type",
            "conclusion_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    rule_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("growth_automation_rules.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # 诊断时的规则版本（固化，随诊断快照保存，规则后续更新不影响历史诊断）
    rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 诊断类型（DIAGNOSIS_TYPES）
    diagnosis_type: Mapped[str] = mapped_column(String(40), nullable=False)
    # 严重程度（info / warning / critical）
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="info")
    # 诊断结论状态（normal / attention / critical / insufficient_data / not_computable）
    conclusion_status: Mapped[str] = mapped_column(String(30), nullable=False)
    # 诊断结论（可解释文本，附真实证据，不表达已证明因果）
    conclusion: Mapped[str] = mapped_column(Text, nullable=False)
    # 证据摘要（统计指标 + 阈值 + 真实记录引用）
    evidence_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 关联数据记录（run_ids / task_ids / link_ids / conversion_event_ids / receipt_ids 等）
    linked_record_ids: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 数据充分性（sufficient / insufficient）
    data_sufficiency: Mapped[str] = mapped_column(String(20), nullable=False, default="sufficient")
    # 数据不足或不可计算时的明确原因
    insufficiency_reason: Mapped[str | None] = mapped_column(Text)
    # 统计窗口（固化，历史诊断保留当时的统计窗口）
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    offset_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=480)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AutomationDiagnosticRecommendation(Base):
    """优化建议（由诊断结果生成，可解释，人工审核后由人工执行）。"""

    __tablename__ = "automation_diagnostic_recommendations"
    __table_args__ = (
        # 同一诊断下同一类型只允许一条建议（重复诊断幂等）
        UniqueConstraint(
            "diagnostic_id",
            "recommendation_type",
            name="uq_automation_diagnostic_recommendation_type",
        ),
        Index(
            "ix_automation_diag_reco_brand_status_created",
            "brand_id",
            "status",
            "created_at",
        ),
        Index("ix_automation_diag_reco_rule_created", "rule_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    diagnostic_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_diagnostics.id", ondelete="CASCADE"),
        nullable=False,
    )
    rule_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("growth_automation_rules.id", ondelete="RESTRICT"),
        nullable=False,
    )
    rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 建议类型（RECOMMENDATION_TYPES）
    recommendation_type: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="info")
    # 发现的问题
    problem: Mapped[str] = mapped_column(Text, nullable=False)
    # 真实证据（结构化，引用真实记录 ID 与统计值）
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 影响范围
    impact: Mapped[str] = mapped_column(Text, nullable=False)
    # 建议采取的措施（由人工执行，系统不自动执行）
    action: Mapped[str] = mapped_column(Text, nullable=False)
    # 建议原因
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    # 风险提示
    risk_note: Mapped[str] = mapped_column(Text, nullable=False)
    # 数据充分性
    data_sufficiency: Mapped[str] = mapped_column(String(20), nullable=False, default="sufficient")
    # 状态（RECOMMENDATION_STATUSES）
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending_review")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AutomationDiagnosticRecommendationReview(Base):
    """建议审核历史（追加式，状态转换必须有历史记录）。"""

    __tablename__ = "automation_diagnostic_recommendation_reviews"
    __table_args__ = (
        Index("ix_automation_diag_review_reco_created", "recommendation_id", "created_at"),
        Index("ix_automation_diag_review_brand_created", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    recommendation_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_diagnostic_recommendations.id", ondelete="CASCADE"),
        nullable=False,
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
