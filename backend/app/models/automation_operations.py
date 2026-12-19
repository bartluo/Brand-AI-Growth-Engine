"""P4-M25 自动化执行基础设施可观测与故障恢复模型。

只新增底层执行基础设施所需的持久化：
- Worker 运行实例与心跳（多实例识别、失联判定、任务计数）。
- 人工恢复操作审计（每次重试/恢复/忽略一条独立记录）。

失败任务、队列积压、Outbox 状态均从既有实体派生计算，不重复持久化。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# Worker 状态
WORKER_STATUS_RUNNING = "running"
WORKER_STATUS_STOPPED = "stopped"

# 人工恢复状态机
RECOVERY_PENDING_REVIEW = "pending_review"
RECOVERY_RETRY_ELIGIBLE = "retry_eligible"
RECOVERY_RETRYING = "retrying"
RECOVERY_RECOVERED = "recovered"
RECOVERY_PERMANENTLY_FAILED = "permanently_failed"
RECOVERY_IGNORED = "ignored"
RECOVERY_STATUSES = (
    RECOVERY_PENDING_REVIEW,
    RECOVERY_RETRY_ELIGIBLE,
    RECOVERY_RETRYING,
    RECOVERY_RECOVERED,
    RECOVERY_PERMANENTLY_FAILED,
    RECOVERY_IGNORED,
)

# 恢复操作类型
RECOVERY_ACTION_RETRY = "retry"
RECOVERY_ACTION_MARK_RECOVERED = "mark_recovered"
RECOVERY_ACTION_IGNORE = "ignore"
RECOVERY_ACTION_MARK_FAILED = "mark_permanently_failed"

# 失败来源实体（统一运维视图的 failure 前缀）
FAILURE_ENTITY_AUTOMATION_RUN = "automation_run"
FAILURE_ENTITY_OUTBOX_EVENT = "outbox_event"
FAILURE_ENTITY_GOVERNANCE_RUN = "governance_run"
FAILURE_ENTITIES = (
    FAILURE_ENTITY_AUTOMATION_RUN,
    FAILURE_ENTITY_OUTBOX_EVENT,
    FAILURE_ENTITY_GOVERNANCE_RUN,
)


class WorkerHeartbeat(Base):
    """Worker 运行实例与心跳。每次进程启动创建一条新实例记录。"""

    __tablename__ = "worker_heartbeats"
    __table_args__ = (
        Index("uq_worker_heartbeats_instance", "instance_id", unique=True),
        Index("ix_worker_heartbeats_status_beat", "status", "last_heartbeat_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # 进程级唯一实例标识：host:pid:boot_uuid
    instance_id: Mapped[str] = mapped_column(String(200), nullable=False)
    hostname: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    pid: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 可选逻辑分组（部署环境/队列名），便于多实例分组展示
    queue_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=WORKER_STATUS_RUNNING)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 任务计数
    jobs_started: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    jobs_succeeded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    jobs_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AutomationRecoveryAction(Base):
    """人工恢复操作审计。每次操作一条独立记录，追加式不可修改。"""

    __tablename__ = "automation_recovery_actions"
    __table_args__ = (
        Index("ix_automation_recovery_actions_brand", "brand_id", "created_at"),
        Index("ix_automation_recovery_actions_entity", "entity_type", "entity_id"),
        Index("ix_automation_recovery_actions_trace", "trace_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    # 操作前后恢复状态
    status_before: Mapped[str | None] = mapped_column(String(40))
    status_after: Mapped[str] = mapped_column(String(40), nullable=False)
    result: Mapped[str] = mapped_column(String(20), nullable=False, default="succeeded")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    operator_user_id: Mapped[str | None] = mapped_column(String(120))
    # 关联追踪
    trace_id: Mapped[str | None] = mapped_column(String(120))
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
