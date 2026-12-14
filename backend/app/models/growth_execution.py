"""P4-M16 增长执行编排与任务闭环模型。

边界（必须遵守）：
- 执行计划只能从 M15 已批准决策创建，并保存决策证据快照的只读副本
  （`decision_snapshot`），决策原文与证据快照在 M15 侧永不被本模块修改；
- 计划默认 `draft`：决策被批准 ≠ 执行开始，必须有人提交并显式启动；
- 任务只引用真实业务对象（内容资产/版本、M13 优化任务、活动、平台版本），
  不复制正文、不复制发布记录、不伪造发布结果；
- 本模块不提供任何预算修改、广告投放或扣款入口；
- 任务状态变化全部写入追加式历史（`growth_execution_task_history`），
  即使任务被取消也保留完整操作轨迹。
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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# 计划状态（后端唯一事实来源）
PLAN_STATUSES = (
    "draft",
    "pending_review",
    "in_progress",
    "completed",
    "cancelled",
)

# 任务类型
TASK_TYPES = (
    "content_research",
    "content_create",
    "content_revise",
    "seo_optimize",
    "geo_optimize",
    "content_review",
    "platform_adapt",
    "publish_prepare",
    "publish_execute",
    "analytics_review",
    "other",
)

# 任务状态
TASK_STATUSES = (
    "pending",
    "assigned",
    "in_progress",
    "blocked",
    "review_required",
    "completed",
    "cancelled",
)

TASK_PRIORITIES = ("high", "medium", "low")


class GrowthExecutionPlan(Base):
    """已批准增长决策的执行计划。"""

    __tablename__ = "growth_execution_plans"
    __table_args__ = (
        Index("ix_growth_exec_plans_brand_status", "brand_id", "status"),
        Index("ix_growth_exec_plans_brand_due", "brand_id", "due_at"),
        Index("ix_growth_exec_plans_brand_created", "brand_id", "created_at"),
        Index("ix_growth_exec_plans_decision", "decision_id"),
        Index("ix_growth_exec_plans_campaign", "campaign_id"),
        # 同一决策下同名计划不允许重复创建（取消后可重建同名计划）
        Index(
            "uq_growth_exec_plans_decision_name",
            "decision_id",
            "plan_name",
            unique=True,
            postgresql_where=text("status <> 'cancelled'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    # 来源决策：决策不可删除（RESTRICT），保证执行历史始终可追溯
    decision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_decisions.id", ondelete="RESTRICT"), nullable=False
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_campaigns.id", ondelete="SET NULL")
    )
    plan_name: Mapped[str] = mapped_column(String(200), nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 执行范围（content / seo_geo / data / mixed 等业务描述，不做枚举强校验）
    execution_scope: Mapped[str] = mapped_column(String(60), nullable=False, default="mixed")
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    # draft / pending_review / in_progress / completed / cancelled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # 创建时固化的决策只读副本（含 evidence_snapshot），本模块不提供任何修改入口
    decision_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    approved_by: Mapped[str | None] = mapped_column(String(120))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthExecutionPlanHistory(Base):
    """执行计划的追加式状态历史（提交/启动/完成/取消）。"""

    __tablename__ = "growth_execution_plan_history"
    __table_args__ = (
        Index("ix_growth_exec_plan_history_plan", "plan_id", "created_at"),
        Index("ix_growth_exec_plan_history_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_execution_plans.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthExecutionTask(Base):
    """执行计划下的具体工作任务，关联真实业务对象（不复制业务数据）。"""

    __tablename__ = "growth_execution_tasks"
    __table_args__ = (
        Index("ix_growth_exec_tasks_brand_status", "brand_id", "status"),
        Index("ix_growth_exec_tasks_plan_status", "execution_plan_id", "status"),
        Index("ix_growth_exec_tasks_brand_due", "brand_id", "due_at"),
        Index("ix_growth_exec_tasks_owner_status", "owner_user_id", "status"),
        Index("ix_growth_exec_tasks_brand_type", "brand_id", "task_type"),
        Index("ix_growth_exec_tasks_asset", "content_asset_id"),
        Index("ix_growth_exec_tasks_version", "content_version_id"),
        Index("ix_growth_exec_tasks_seo", "seo_optimization_task_id"),
        Index("ix_growth_exec_tasks_campaign", "campaign_id"),
        Index("ix_growth_exec_tasks_variant", "platform_variant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    execution_plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_execution_plans.id", ondelete="CASCADE"),
        nullable=False,
    )
    task_type: Mapped[str] = mapped_column(String(40), nullable=False, default="other")
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    # pending / assigned / in_progress / blocked / review_required / completed / cancelled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    # 允许暂时没有负责人；为空即“未分派”
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 关联真实业务对象；业务对象被删除时任务保留（关联置空），执行历史不受影响
    content_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="SET NULL")
    )
    content_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_versions.id", ondelete="SET NULL")
    )
    seo_optimization_task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seo_optimization_tasks.id", ondelete="SET NULL")
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_campaigns.id", ondelete="SET NULL")
    )
    platform_variant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_platform_variants.id", ondelete="SET NULL")
    )
    platform: Mapped[str | None] = mapped_column(String(40))
    # 外部系统标识（例如发布侧引用），仅记录真实值，不伪造回执
    external_reference: Mapped[str | None] = mapped_column(String(300))
    completion_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    result_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    blocked_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cancel_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 模板生成的建议任务标记（用户可编辑/删除，仅记录来源便于复盘）
    template_key: Mapped[str | None] = mapped_column(String(60))
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by: Mapped[str | None] = mapped_column(String(120))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthExecutionTaskHistory(Base):
    """任务状态/分派变化的追加式历史（含前后快照与操作人）。"""

    __tablename__ = "growth_execution_task_history"
    __table_args__ = (
        Index("ix_growth_exec_task_history_task", "task_id", "created_at"),
        Index("ix_growth_exec_task_history_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_execution_tasks.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
