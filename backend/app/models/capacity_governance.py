"""P4-M27 容量治理数据模型。

所有模型为容量治理可观测性/控制面记录，不承载业务状态；品牌维度外键统一
`ON DELETE CASCADE`，避免阻塞既有品牌删除流程。策略以 (scope, scope_key, version)
唯一约束保留完整历史版本，任何变更均追加新版本而非原地覆盖。
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# 容量策略作用域
SCOPE_GLOBAL = "global"
SCOPE_BRAND = "brand"
SCOPE_QUEUE = "queue"
SCOPE_WORKER = "worker"
POLICY_SCOPES = (SCOPE_GLOBAL, SCOPE_BRAND, SCOPE_QUEUE, SCOPE_WORKER)

# 队列压力状态
PRESSURE_NORMAL = "normal"
PRESSURE_ELEVATED = "elevated"
PRESSURE_OVERLOADED = "overloaded"
PRESSURE_RECOVERING = "recovering"
PRESSURE_UNAVAILABLE = "unavailable"
PRESSURE_STATES = (
    PRESSURE_NORMAL,
    PRESSURE_ELEVATED,
    PRESSURE_OVERLOADED,
    PRESSURE_RECOVERING,
    PRESSURE_UNAVAILABLE,
)

# Worker 容量状态
WORKER_CAPACITY_HEALTHY = "healthy"
WORKER_CAPACITY_BUSY = "busy"
WORKER_CAPACITY_SATURATED = "saturated"
WORKER_CAPACITY_STALE = "stale"
WORKER_CAPACITY_UNAVAILABLE = "unavailable"
WORKER_CAPACITY_STATES = (
    WORKER_CAPACITY_HEALTHY,
    WORKER_CAPACITY_BUSY,
    WORKER_CAPACITY_SATURATED,
    WORKER_CAPACITY_STALE,
    WORKER_CAPACITY_UNAVAILABLE,
)

# 调度决策
DECISION_ALLOW = "allow"
DECISION_DELAY = "delay"
DECISION_REJECT = "reject"
SCHEDULING_DECISIONS = (DECISION_ALLOW, DECISION_DELAY, DECISION_REJECT)

# 容量事件类型
EVENT_OVERLOAD_DETECTED = "overload_detected"
EVENT_PROTECTION_APPLIED = "protection_applied"
EVENT_RECOVERED = "recovered"
EVENT_POLICY_CHANGED = "policy_changed"
EVENT_SCHEDULING_DELAY = "scheduling_delay"
EVENT_SCHEDULING_REJECT = "scheduling_reject"


class AutomationCapacityPolicy(Base):
    """容量策略：每个 (scope, scope_key) 保留递增 version 的完整历史。"""

    __tablename__ = "automation_capacity_policies"
    __table_args__ = (
        UniqueConstraint("scope", "scope_key", "version", name="uq_capacity_policy_scope_key_version"),
        Index("ix_capacity_policy_brand", "brand_id", "created_at"),
        Index("ix_capacity_policy_enabled", "scope", "enabled"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=True
    )
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class AutomationCapacitySnapshot(Base):
    """容量快照：真实运行数据的时间序列，用于趋势与压力状态判定。"""

    __tablename__ = "automation_capacity_snapshots"
    __table_args__ = (Index("ix_capacity_snapshot_scope", "scope", "scope_key", "captured_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(120), nullable=False)
    pressure_state: Mapped[str] = mapped_column(String(20), nullable=False, default=PRESSURE_NORMAL)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class AutomationCapacityEvent(Base):
    """容量事件：过载检测、自动保护、恢复、策略变更与调度决策审计。"""

    __tablename__ = "automation_capacity_events"
    __table_args__ = (
        Index("ix_capacity_event_brand", "brand_id", "created_at"),
        Index("ix_capacity_event_type", "event_type", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    brand_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=True
    )
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AutomationSchedulingDecision(Base):
    """调度决策：每次 allow/delay/reject 均有持久化证据，可供审计与恢复。"""

    __tablename__ = "automation_scheduling_decisions"
    __table_args__ = (
        Index("ix_scheduling_decision_brand", "brand_id", "created_at"),
        Index("ix_scheduling_decision_kind", "decision", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    policy_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
