"""P4-M24 治理预警自动巡检与通知闭环模型。

把 P4-M23 的治理扫描能力转变为持续运营机制：

  巡检计划 → 巡检执行（ARQ Worker）→ M23 正式扫描 → 风险变化识别
  → 站内预警通知 → 人工查看/确认/忽略 → SLA 超期升级提醒

边界（硬约束，必须遵守）：
- **自动发现、自动提醒、人工治理**：本模块只记录巡检、变化、通知与订阅，
  绝不修改规则、触发条件、动作参数，不启用/暂停/禁用规则，不创建规则版本，
  不发布/回退规则，不绕过 M18 仿真，不投放广告、不扣款、不调整预算，
  不自动批准内容或增长决策，不执行任意用户代码；
- 扫描调用 M23 正式服务（`app.automation_governance.scans.run_scan`），
  不复制任何冲突检测算法；
- 扫描失败或数据不足**不得**被解释为风险消失；
- 通知生成与扫描结果同事务；通知发送幂等（唯一 dedup_key）；
- 订阅只是通知偏好，**不构成品牌访问授权**，通知只投递给可访问该品牌的用户；
- 历史记录追加式，不可覆盖。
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
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# ============================================================
# 巡检频率（预设值，服务端校验，防止过高频率压垮数据库）
# ============================================================
SCHEDULE_FREQUENCIES: dict[str, int] = {
    "hourly": 60,
    "every_6_hours": 360,
    "daily": 1440,
    "weekly": 10080,
}

SCHEDULE_FREQUENCY_LABELS: dict[str, str] = {
    "hourly": "每小时",
    "every_6_hours": "每 6 小时",
    "daily": "每日",
    "weekly": "每周",
}

# 调度粒度（秒）：Worker 每 60 秒检查一次到期计划
SCHEDULE_TICK_SECONDS = 60
# 同一品牌最小巡检间隔（分钟），防止配置过密
MIN_BRAND_INTERVAL_MINUTES = 60
# 单个计划允许的最多待执行积压数（超出说明 Worker 异常，需要人工介入）
MAX_PENDING_BACKLOG = 3

SCHEDULE_STATUSES = ("active", "paused")

RUN_STATUSES = (
    "pending",    # 已生成，等待领取
    "running",    # 已被 Worker 原子领取
    "succeeded",  # 扫描成功
    "failed",     # 扫描失败（可重试）
    "abandoned",  # 达到重试上限，进入人工处理
    "cancelled",  # 计划暂停/配置变更导致终止，未产生扫描
)

RUN_STATUS_LABELS: dict[str, str] = {
    "pending": "待执行",
    "running": "执行中",
    "succeeded": "成功",
    "failed": "失败（可重试）",
    "abandoned": "失败（需人工处理）",
    "cancelled": "已取消",
}

# 有限重试上限（与 ARQ max_tries 对齐）
RUN_MAX_ATTEMPTS = 3
# 领取租约（秒）：Worker 崩溃后租约到期可被重新领取
RUN_LEASE_SECONDS = 900
# 配置变更后旧执行的结果不再覆盖新配置
SUPERSEDED_STATUSES = ("pending", "failed")

# ============================================================
# 风险变化类型
# ============================================================
CHANGE_TYPES = (
    "new",          # 新发现风险
    "escalated",    # 风险等级升高
    "persistent",   # 风险持续存在
    "resolved",     # 有充分证据确认风险消失
    "reopened",     # 已处理问题重新出现
    "dismissed",    # 人工标记误报
    "scan_failed",  # 治理扫描失败
)

CHANGE_TYPE_LABELS: dict[str, str] = {
    "new": "新发现风险",
    "escalated": "风险升级",
    "persistent": "风险持续",
    "resolved": "风险消失（证据充分）",
    "reopened": "风险重新出现",
    "dismissed": "人工标记误报",
    "scan_failed": "治理扫描失败",
}

# ============================================================
# 通知
# ============================================================
NOTIFICATION_TYPES = (
    "new_risk",           # 新风险通知
    "escalated_risk",     # 高风险升级通知
    "persistent_risk",    # 持续风险提醒
    "reopened_risk",      # 风险重新出现通知
    "resolved_risk",      # 风险消失通知
    "dismissed_risk",     # 误报确认通知
    "scan_failed",        # 治理扫描失败通知
    "consecutive_failure",  # 连续巡检失败提醒
    "sla_due_soon",       # 即将超期提醒
    "sla_overdue",        # 已超期提醒
    "sla_stale_ack",      # 已确认但长期未处理提醒
)

NOTIFICATION_TYPE_LABELS: dict[str, str] = {
    "new_risk": "新风险",
    "escalated_risk": "风险升级",
    "persistent_risk": "持续风险提醒",
    "reopened_risk": "风险重新出现",
    "resolved_risk": "风险已消失",
    "dismissed_risk": "风险已判定误报",
    "scan_failed": "治理扫描失败",
    "consecutive_failure": "连续巡检失败",
    "sla_due_soon": "治理问题即将超期",
    "sla_overdue": "治理问题已超期",
    "sla_stale_ack": "已确认但长期未处理",
}

# 可由订阅控制的类型 → 订阅开关字段
SUBSCRIPTION_GATED_TYPES: dict[str, str] = {
    "persistent_risk": "persistent_enabled",
    "scan_failed": "scan_failed_enabled",
    "consecutive_failure": "scan_failed_enabled",
    "sla_due_soon": "sla_due_soon_enabled",
    "sla_overdue": "sla_overdue_enabled",
    "sla_stale_ack": "sla_overdue_enabled",
    "resolved_risk": "resolved_enabled",
    "dismissed_risk": "resolved_enabled",
}

NOTIFICATION_STATUSES = (
    "pending",       # 待投递
    "sent",          # 已投递（站内）
    "failed",        # 投递失败（可重试）
    "read",          # 已读
    "acknowledged",  # 已确认
    "dismissed",     # 已忽略
)

NOTIFICATION_STATUS_LABELS: dict[str, str] = {
    "pending": "待投递",
    "sent": "已送达",
    "failed": "投递失败",
    "read": "已读",
    "acknowledged": "已确认",
    "dismissed": "已忽略",
}

# 用户可以改变的状态（不可伪造投递状态）
USER_ACTIONABLE_STATUSES = ("sent", "read")

# 默认接收风险等级（critical / high 必须通知；low / informational 默认不发高频通知）
DEFAULT_RISK_LEVELS = ("critical", "high", "medium")

# 默认静默窗口（分钟）：相同风险在窗口内不重复轰炸
DEFAULT_QUIET_WINDOW_MINUTES = 360
MAX_QUIET_WINDOW_MINUTES = 10080

# ============================================================
# SLA（系统默认策略，品牌管理员可在合理范围内配置）
# ============================================================
DEFAULT_SLA_HOURS: dict[str, int | None] = {
    "critical": 4,
    "high": 24,
    "medium": 72,
    "low": 336,
    "informational": None,
}

SLA_MIN_HOURS: dict[str, int] = {
    "critical": 1,
    "high": 2,
    "medium": 4,
    "low": 24,
}

SLA_MAX_HOURS: dict[str, int] = {
    "critical": 24,
    "high": 168,
    "medium": 336,
    "low": 1440,
}

SLA_DUE_SOON_RATIO = 0.8
SLA_REPEAT_MINUTES = 720
SLA_STALE_ACK_HOURS = 24

SLA_BUCKETS = ("due_soon", "overdue", "stale_acknowledged")


class AutomationGovernanceSchedule(Base):
    """治理巡检计划（品牌维度，同配置不得重复创建）。"""

    __tablename__ = "automation_governance_schedules"
    __table_args__ = (
        UniqueConstraint(
            "brand_id",
            "config_fingerprint",
            name="uq_automation_governance_schedule_config",
        ),
        Index("ix_automation_governance_schedules_due", "status", "next_run_at"),
        Index("ix_automation_governance_schedules_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="默认治理巡检计划")
    frequency: Mapped[str] = mapped_column(String(30), nullable=False, default="daily")
    interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=1440)
    timezone_offset_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=480)
    window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    scan_scope: Mapped[str] = mapped_column(String(20), nullable=False, default="brand")
    scope_rule_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    thresholds: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    sla_policy: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    # 配置指纹（品牌 + 频率 + 范围 + 窗口 + 时区 + 阈值），用于阻止重复配置
    config_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    # 版本号：每次配置变更 +1，旧执行结果不得覆盖新配置
    config_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_run_status: Mapped[str | None] = mapped_column(String(20))
    last_success_run_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    last_success_scan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("automation_governance_scans.id", ondelete="RESTRICT")
    )
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AutomationGovernanceScheduleRun(Base):
    """巡检执行记录（追加式历史，含租约 fencing 与重试计数）。"""

    __tablename__ = "automation_governance_schedule_runs"
    __table_args__ = (
        UniqueConstraint(
            "schedule_id",
            "scheduled_for",
            name="uq_automation_governance_run_slot",
        ),
        Index("ix_automation_governance_runs_status_created", "status", "created_at"),
        Index("ix_automation_governance_runs_brand_created", "brand_id", "created_at"),
        Index("ix_automation_governance_runs_schedule", "schedule_id", "created_at"),
        Index("ix_automation_governance_runs_trace", "trace_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    schedule_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_schedules.id", ondelete="CASCADE"),
        nullable=False,
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    # 执行时点的计划配置快照（配置变更后旧执行结果不覆盖新配置）
    config_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    config_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, default="scheduled")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_token: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_id: Mapped[str | None] = mapped_column(String(120))
    scan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("automation_governance_scans.id", ondelete="RESTRICT")
    )
    scan_created: Mapped[bool | None] = mapped_column(Boolean)
    change_counts: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    notification_counts: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    superseded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_message: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # P4-M26 追踪：一次巡检运行一个 trace_id（历史记录为 NULL，保持未关联标记）
    trace_id: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AutomationGovernanceChange(Base):
    """风险变化事件（同一扫描 + 同一问题 + 同一变化类型只生成一次）。"""

    __tablename__ = "automation_governance_changes"
    __table_args__ = (
        UniqueConstraint(
            "brand_id",
            "dedup_key",
            name="uq_automation_governance_change_dedup",
        ),
        Index("ix_automation_governance_changes_brand_created", "brand_id", "created_at"),
        Index("ix_automation_governance_changes_scan", "scan_id"),
        Index("ix_automation_governance_changes_issue", "issue_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_schedules.id", ondelete="SET NULL"),
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_schedule_runs.id", ondelete="SET NULL"),
    )
    scan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("automation_governance_scans.id", ondelete="RESTRICT")
    )
    previous_scan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("automation_governance_scans.id", ondelete="RESTRICT")
    )
    issue_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_issues.id", ondelete="CASCADE"),
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    risk_type: Mapped[str | None] = mapped_column(String(40))
    change_type: Mapped[str] = mapped_column(String(30), nullable=False)
    previous_level: Mapped[str | None] = mapped_column(String(20))
    current_level: Mapped[str | None] = mapped_column(String(20))
    previous_rule_versions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    current_rule_versions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    data_sufficiency: Mapped[str | None] = mapped_column(String(20))
    dedup_key: Mapped[str] = mapped_column(String(120), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AutomationGovernanceNotification(Base):
    """站内治理预警通知（幂等去重 + 投递状态 + 用户动作）。"""

    __tablename__ = "automation_governance_notifications"
    __table_args__ = (
        UniqueConstraint(
            "brand_id",
            "dedup_key",
            name="uq_automation_governance_notification_dedup",
        ),
        Index("ix_automation_governance_notifications_user", "recipient_user_id", "status", "created_at"),
        Index("ix_automation_governance_notifications_brand", "brand_id", "created_at"),
        Index("ix_automation_governance_notifications_issue", "issue_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    recipient_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_schedules.id", ondelete="SET NULL"),
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_schedule_runs.id", ondelete="SET NULL"),
    )
    scan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("automation_governance_scans.id", ondelete="RESTRICT")
    )
    issue_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_issues.id", ondelete="SET NULL"),
    )
    change_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_changes.id", ondelete="SET NULL"),
    )
    notification_type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="medium")
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 结构化通知内容（品牌 / 风险等级 / 规则 / 证据摘要 / 跳转地址等）
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    target_path: Mapped[str | None] = mapped_column(String(300))
    dedup_key: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    delivery_error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    action_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AutomationGovernanceSubscription(Base):
    """用户 × 品牌通知订阅（只是通知偏好，不是品牌访问授权）。"""

    __tablename__ = "automation_governance_subscriptions"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "brand_id",
            name="uq_automation_governance_subscription_user_brand",
        ),
        Index("ix_automation_governance_subscriptions_brand", "brand_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    scope: Mapped[str] = mapped_column(String(20), nullable=False, default="user")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    risk_levels: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    risk_types: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    persistent_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    scan_failed_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sla_due_soon_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sla_overdue_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    resolved_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    quiet_window_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=360)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
