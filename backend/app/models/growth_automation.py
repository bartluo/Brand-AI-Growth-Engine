"""P4-M17 增长执行自动化与触发编排模型。

边界（必须遵守）：
- 规则触发与动作执行只允许白名单动作（创建/拆解 M16 任务、提醒、依赖检查等），
  任何动作不得触及广告投放、扣款、预算修改、自动批准决策/内容、
  绕过 M08 审核、M10 排期审批、M07 发布权限，也不得伪造发布回执；
- 规则修改必须形成版本快照（`growth_automation_rule_versions`），
  运行实例保留触发时的规则版本，版本记录不可覆盖；
- 事件通过 Transactional Outbox 投递：业务事务内同事务写入
  `growth_automation_events` 行（status=pending），Worker 周期扫描领取，
  事件不随任何业务事务失败而丢失；重复事件按唯一键去重；
- 运行实例每次状态变化写追加式历史（`growth_automation_run_history`），
  人工接管与重执行保留全部历史；
- 所有表品牌隔离 + 外键 + 索引。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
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

# 规则状态
RULE_STATUSES = ("active", "paused", "disabled")

# 事件处理状态
EVENT_STATUSES = ("pending", "claimed", "processed", "skipped", "failed", "expired")

# 运行实例状态
RUN_STATUSES = (
    "pending",
    "evaluating",
    "waiting",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    "manual_review",
)

# 暂停控制范围
PAUSE_SCOPES = ("global", "brand", "rule")


class GrowthAutomationRule(Base):
    """自动化规则：定义事件 → 条件 → 动作的映射。"""

    __tablename__ = "growth_automation_rules"
    __table_args__ = (
        Index("ix_growth_automation_rules_brand_status", "brand_id", "status"),
        Index("ix_growth_automation_rules_brand_created", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    # 规则标识
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 触发配置（结构化，禁止任意代码执行）
    trigger_event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    trigger_conditions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    precondition: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 动作配置（白名单动作类型 + 参数）
    action_type: Mapped[str] = mapped_column(String(60), nullable=False, default="create_task")
    action_params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 优先级与重试策略
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    retry_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    # 生效时间范围（None 表示不限）
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 状态
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    # 版本控制
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 创建/更新审计
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    updated_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthAutomationRuleVersion(Base):
    """规则版本快照（追加式，不可覆盖）。"""

    __tablename__ = "growth_automation_rule_versions"
    __table_args__ = (
        Index(
            "uq_growth_automation_rule_version",
            "rule_id",
            "version",
            unique=True,
        ),
        Index("ix_growth_automation_rule_versions_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    rule_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_automation_rules.id", ondelete="CASCADE"),
        nullable=False,
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # 规则快照（完整字段，运行实例保留触发时版本）
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthAutomationEvent(Base):
    """Transactional Outbox 事件行。"""

    __tablename__ = "growth_automation_events"
    __table_args__ = (
        Index("ix_growth_automation_events_brand_status", "brand_id", "status"),
        Index("ix_growth_automation_events_brand_created", "brand_id", "created_at"),
        # 事件去重唯一键
        Index(
            "uq_growth_automation_events_dedup",
            "event_type",
            "brand_id",
            "object_type",
            "object_id",
            "dedup_key",
            unique=True,
            postgresql_where=text("dedup_key IS NOT NULL"),
        ),
        Index("ix_growth_automation_events_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    object_type: Mapped[str] = mapped_column(String(60), nullable=False)
    # 关联业务对象 ID（具体表按 object_type 解析，不做硬 FK 避免跨表耦合）
    object_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    # 结构化 payload（不允许任意代码）
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 去重键（业务侧生成，用于幂等投递）
    dedup_key: Mapped[str | None] = mapped_column(String(200))
    # 处理状态
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    # 重试
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    # 领取
    claimed_by: Mapped[str | None] = mapped_column(String(120))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 时间
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthAutomationRun(Base):
    """自动化运行实例。"""

    __tablename__ = "growth_automation_runs"
    __table_args__ = (
        Index("ix_growth_automation_runs_brand_status", "brand_id", "status"),
        Index("ix_growth_automation_runs_brand_created", "brand_id", "created_at"),
        # 幂等键唯一
        Index("uq_growth_automation_runs_idempotent", "idempotent_key", unique=True),
        Index("ix_growth_automation_runs_event", "event_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    rule_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_automation_rules.id", ondelete="RESTRICT"),
        nullable=False,
    )
    rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    rule_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_automation_events.id", ondelete="SET NULL"),
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    # 关联 M16 计划/任务（可选）
    execution_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_execution_plans.id", ondelete="SET NULL"),
    )
    execution_task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_execution_tasks.id", ondelete="SET NULL"),
    )
    # 运行状态
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    # 前置条件检查结果
    precondition_result: Mapped[dict | None] = mapped_column(JSONB)
    # 计划/实际动作
    planned_action: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    actual_action: Mapped[dict | None] = mapped_column(JSONB)
    # 幂等
    idempotent_key: Mapped[str] = mapped_column(String(200), nullable=False)
    # 重试
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 租约
    lease_token: Mapped[str | None] = mapped_column(String(120))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 时间
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 失败
    failure_reason: Mapped[str | None] = mapped_column(Text)
    failure_class: Mapped[str | None] = mapped_column(String(40))
    # 人工接管
    manual_review_reason: Mapped[str | None] = mapped_column(Text)
    manual_review_by: Mapped[str | None] = mapped_column(String(120))
    manual_review_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthAutomationRunHistory(Base):
    """运行实例追加式历史。"""

    __tablename__ = "growth_automation_run_history"
    __table_args__ = (
        Index("ix_growth_automation_run_history_run", "run_id", "created_at"),
        Index("ix_growth_automation_run_history_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_automation_runs.id", ondelete="CASCADE"),
        nullable=False,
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


class GrowthAutomationDependency(Base):
    """任务依赖关系（跨品牌拒绝由业务层保证）。"""

    __tablename__ = "growth_automation_dependencies"
    __table_args__ = (
        Index(
            "uq_growth_automation_dependencies",
            "run_id",
            "depends_on_run_id",
            unique=True,
        ),
        Index("ix_growth_automation_dependencies_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_automation_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    depends_on_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_automation_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    # 依赖类型：all_completed / any_completed / cancelled
    dependency_type: Mapped[str] = mapped_column(String(40), nullable=False, default="all_completed")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthAutomationActionReceipt(Base):
    """动作执行回执。"""

    __tablename__ = "growth_automation_action_receipts"
    __table_args__ = (
        Index("ix_growth_automation_receipts_run", "run_id", "created_at"),
        Index("ix_growth_automation_receipts_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("growth_automation_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    action_type: Mapped[str] = mapped_column(String(60), nullable=False)
    action_params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 结果
    result: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    # 幂等
    idempotent_key: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthAutomationPause(Base):
    """暂停控制（全局/品牌/规则级）。"""

    __tablename__ = "growth_automation_pauses"
    __table_args__ = (
        Index(
            "uq_growth_automation_pauses",
            "scope",
            "scope_id",
            unique=True,
        ),
        Index("ix_growth_automation_pauses_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scope: Mapped[str] = mapped_column(String(20), nullable=False)  # global / brand / rule
    # scope_id 按 scope 区分：global=None、brand=brand_id、rule=rule_id
    # R1 修正：不再对 brands.id 建外键（规则级暂停需要存 rule_id）
    scope_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    brand_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT")
    )
    # 暂停原因与操作人
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    paused_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    paused_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # 恢复
    resumed_by: Mapped[str | None] = mapped_column(String(120))
    resumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
