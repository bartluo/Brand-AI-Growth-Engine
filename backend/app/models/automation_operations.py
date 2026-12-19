"""P4-M25 / P4-M26 自动化执行基础设施可观测、追踪与故障恢复模型。

M25：
- Worker 运行实例与心跳（多实例识别、失联判定、任务计数）。
- 人工恢复操作审计（每次重试/恢复/忽略一条独立记录）。

M26（仅补齐追踪缺口，不复制业务表）：
- `automation_trace_contexts`：业务触发建立的追踪上下文根（追加式）。
- `automation_job_records`：每次 ARQ 入队尝试的持久化记录（Job ID ↔ Outbox ↔ 业务实体）。

失败任务、队列积压、Outbox 状态均从既有实体派生计算，不重复持久化。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text, func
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
    # P4-M27 真实执行能力：0 表示未申报，不伪造容量
    max_concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_succeeded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_job_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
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


# ============================================================
# P4-M26 追踪上下文与 ARQ Job 持久化
# ============================================================

# ARQ Job 入队/执行状态（一次入队尝试一条记录，状态只前进）
JOB_STATE_PENDING = "pending"          # 已登记，尚未向 Redis 入队
JOB_STATE_ENQUEUED = "enqueued"        # Redis 入队成功且 ARQ Job ID 已持久化
JOB_STATE_UNCERTAIN = "enqueue_uncertain"  # 入队结果不确定（需核对，禁止盲目重投）
JOB_STATE_ENQUEUE_FAILED = "enqueue_failed"  # 入队明确失败（Redis 拒绝）
JOB_STATE_STARTED = "started"          # Worker 已开始执行
JOB_STATE_SUCCEEDED = "succeeded"      # Worker 执行完成
JOB_STATE_FAILED = "failed"            # Worker 执行失败（含异常）
JOB_STATE_ABANDONED = "abandoned"      # 人工确认放弃（不重放）
JOB_STATES = (
    JOB_STATE_PENDING,
    JOB_STATE_ENQUEUED,
    JOB_STATE_UNCERTAIN,
    JOB_STATE_ENQUEUE_FAILED,
    JOB_STATE_STARTED,
    JOB_STATE_SUCCEEDED,
    JOB_STATE_FAILED,
    JOB_STATE_ABANDONED,
)

# 终态：不再变化
JOB_TERMINAL_STATES = (
    JOB_STATE_SUCCEEDED,
    JOB_STATE_FAILED,
    JOB_STATE_ABANDONED,
)


class AutomationTraceContext(Base):
    """业务触发建立的追踪上下文根（追加式，不修改）。

    一个业务触发 = 一个 `trace_id`；重试/恢复沿用同一 trace_id，
    子任务只派生新的 `causation_id`，不覆盖 trace_id。
    """

    __tablename__ = "automation_trace_contexts"
    __table_args__ = (
        Index("uq_automation_trace_contexts_trace", "trace_id", unique=True),
        Index("ix_automation_trace_contexts_brand", "brand_id", "created_at"),
        Index("ix_automation_trace_contexts_event", "outbox_event_id"),
        Index("ix_automation_trace_contexts_entity", "business_entity_type", "business_entity_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[str] = mapped_column(String(120), nullable=False)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    correlation_id: Mapped[str | None] = mapped_column(String(120))
    causation_id: Mapped[str | None] = mapped_column(String(120))
    outbox_event_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    business_entity_type: Mapped[str | None] = mapped_column(String(60))
    business_entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    # business_event / manual
    root_kind: Mapped[str] = mapped_column(String(40), nullable=False, default="business_event")
    root_reason: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AutomationJobRecord(Base):
    """一次 ARQ 入队尝试的持久化记录。

    覆盖 Redis 与 PostgreSQL 之间无分布式事务的事实：
    - 入队前先登记 `pending`（携带签名内 `enqueue_token` 作为可核对凭据）；
    - 入队成功后写回真实 ARQ Job ID（`arq_job_id` 唯一）；
    - 入队异常且无法判定结果时标记 `enqueue_uncertain`，需人工核对，禁止盲目重投；
    - Worker 执行期按 `arq_job_id` 反查记录并回写 `started/succeeded/failed`。
    """

    __tablename__ = "automation_job_records"
    __table_args__ = (
        Index("uq_automation_job_records_arq_job", "arq_job_id", unique=True),
        Index("uq_automation_job_records_token", "enqueue_token", unique=True),
        Index("ix_automation_job_records_trace", "trace_id"),
        Index("ix_automation_job_records_brand_state", "brand_id", "state", "created_at"),
        Index("ix_automation_job_records_entity", "business_entity_type", "business_entity_id"),
        Index("ix_automation_job_records_worker", "worker_instance_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    trace_id: Mapped[str] = mapped_column(String(120), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(120))
    causation_id: Mapped[str | None] = mapped_column(String(120))
    outbox_event_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    business_entity_type: Mapped[str] = mapped_column(String(60), nullable=False)
    business_entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    # ARQ 函数名与签名内的任务令牌（可核对凭据，不含凭据/请求体）
    job_name: Mapped[str] = mapped_column(String(80), nullable=False)
    enqueue_token: Mapped[str] = mapped_column(String(120), nullable=False)
    # 真实 ARQ Job ID：入队成功后写入；未确认前为空（禁止用令牌冒充）
    arq_job_id: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(30), nullable=False, default=JOB_STATE_PENDING)
    # 重试关系：同一业务动作的第 N 次入队尝试（原 Job 与新 Job 各自独立记录）
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    job_try: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 重试时指向被替代的原记录（强引用，不按时间推断）
    replaces_job_record_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("automation_job_records.id", ondelete="SET NULL")
    )
    worker_instance_id: Mapped[str | None] = mapped_column(String(200))
    last_error: Mapped[str | None] = mapped_column(Text)
    enqueued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
