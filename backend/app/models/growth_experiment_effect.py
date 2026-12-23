"""P4-M29 实验结果采纳与增长执行闭环的持久化结构。

边界（必须遵守）：
- 本模块只新增两张**追加式**表，不修改 M07–M28 任何既有表结构或业务语义；
- `growth_execution_evidence`：执行任务与原始实验/结果快照/增长决策之间的
  服务端校验后固化的追溯关系。关联 ID 由服务端解析并校验品牌归属，绝不
  直接信任前端传入；重复请求由 (task_id, result_snapshot_id) 唯一约束兜底；
- `growth_execution_effect_reviews`：执行完成后的效果复盘。执行前基线取自
  创建时固化的不可变结果快照，执行后观测任务完成时间之后的实验事件，按同一口径
  （有效曝光为分母、转化访客为分子、按 visitor_id 去重）重新计算；
  观测窗口为任务完成时间至指定窗口结束时间，快照创建到任务完成之间的事件不计入；
  缺数据时状态为 unavailable / insufficient，不伪造任何结果；
- 复盘结果只描述观察窗口内的相关变化，不构成因果证明；
- 本模块不提供任何发布、投放或预算调整入口。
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

# 效果复盘结论（后端唯一事实来源）
EFFECT_OUTCOMES = (
    "success",
    "failure",
    "no_significant_change",
    "insufficient_evidence",
)

# 效果复盘可计算性状态
EFFECT_STATUSES = (
    "computed",
    "insufficient",
    "unavailable",
)

# 执行计划可创建性判定（由服务端根据快照证据推导，不接受前端指定）
PLAN_ELIGIBILITY = (
    "eligible",
    "observe",
    "investigate",
    "not_adopted",
    "evidence_insufficient",
)


class GrowthExecutionEvidence(Base):
    """执行任务 → 原始实验/结果快照/增长决策的固化追溯关系（追加式）。"""

    __tablename__ = "growth_execution_evidence"
    __table_args__ = (
        UniqueConstraint("task_id", "result_snapshot_id", name="uq_execution_evidence_task_snapshot"),
        Index("ix_execution_evidence_brand_created", "brand_id", "created_at"),
        Index("ix_execution_evidence_decision", "growth_decision_id"),
        Index("ix_execution_evidence_snapshot", "result_snapshot_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_execution_tasks.id", ondelete="CASCADE"), nullable=False
    )
    execution_plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_execution_plans.id", ondelete="CASCADE"), nullable=False
    )
    growth_decision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_decisions.id", ondelete="RESTRICT"), nullable=False
    )
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="RESTRICT"), nullable=False
    )
    result_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_result_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # 服务端从快照读取并固化的版本号，后续实验数据变化不得改变历史追溯
    snapshot_version: Mapped[int] = mapped_column(Integer, nullable=False)
    experiment_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 关联建立时的证据状态（sufficient / insufficient）与复核结论
    evidence_state: Mapped[str] = mapped_column(String(30), nullable=False, default="insufficient")
    review_decision: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    linked_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthExecutionEffectReview(Base):
    """执行效果复盘：执行前基线（来自不可变快照）+ 执行后观测（同口径重算）。"""

    __tablename__ = "growth_execution_effect_reviews"
    __table_args__ = (
        UniqueConstraint("task_id", name="uq_execution_effect_review_task"),
        Index("ix_execution_effect_reviews_brand_created", "brand_id", "created_at"),
        Index("ix_execution_effect_reviews_plan", "execution_plan_id"),
        Index("ix_execution_effect_reviews_decision", "growth_decision_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_execution_tasks.id", ondelete="CASCADE"), nullable=False
    )
    execution_plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_execution_plans.id", ondelete="CASCADE"), nullable=False
    )
    growth_decision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_decisions.id", ondelete="RESTRICT"), nullable=False
    )
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_experiments.id", ondelete="RESTRICT"), nullable=False
    )
    result_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_experiment_result_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # computed / insufficient / unavailable
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="unavailable")
    # success / failure / no_significant_change / insufficient_evidence
    outcome: Mapped[str] = mapped_column(String(30), nullable=False, default="insufficient_evidence")
    outcome_label: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    # 执行前基线（不可变快照复制的只读副本）
    baseline_metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 执行后观测指标
    observed_metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    metric_definitions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    observation_window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observation_window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 数据来源与口径（缺数据时明确写入缺失原因，不伪造）
    data_source: Mapped[str] = mapped_column(String(60), nullable=False, default="experiment_events")
    # 相关性 ≠ 因果：结论中必须显式声明
    causality_boundary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    limitations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    conclusion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reviewed_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
