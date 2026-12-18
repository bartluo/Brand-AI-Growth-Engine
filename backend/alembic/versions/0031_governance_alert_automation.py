"""P4-M24 治理预警自动巡检与通知闭环。

Revision ID: 0031
Revises: 0030

新增：
- `automation_governance_schedules`：治理巡检计划（品牌维度，配置指纹去重）；
- `automation_governance_schedule_runs`：巡检执行记录（追加式历史，租约 fencing + 重试）；
- `automation_governance_changes`：风险变化事件（幂等去重）；
- `automation_governance_notifications`：站内预警通知（投递状态 + 用户动作）；
- `automation_governance_subscriptions`：用户 × 品牌通知订阅（通知偏好，非访问授权）。

约束：
- 品牌隔离 + 外键完整性（brands RESTRICT，治理扫描 / 问题 RESTRICT）；
- 计划去重：`uq_automation_governance_schedule_config`（brand_id + config_fingerprint）；
- 调度幂等：`uq_automation_governance_run_slot`（schedule_id + scheduled_for）；
- 变化幂等：`uq_automation_governance_change_dedup`（brand_id + dedup_key）；
- 通知幂等：`uq_automation_governance_notification_dedup`（brand_id + dedup_key）；
- 订阅唯一：`uq_automation_governance_subscription_user_brand`（user_id + brand_id）；
- 时间字段统一带时区；本迁移不触碰 0030 及更早的历史迁移，不修改任何自动化规则表。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

_JSONB_OBJ = sa.text("'{}'::jsonb")
_JSONB_ARR = sa.text("'[]'::jsonb")


def upgrade() -> None:
    op.create_table(
        "automation_governance_schedules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(200), nullable=False, server_default="默认治理巡检计划"),
        sa.Column("frequency", sa.String(30), nullable=False, server_default="daily"),
        sa.Column("interval_minutes", sa.Integer(), nullable=False, server_default="1440"),
        sa.Column("timezone_offset_minutes", sa.Integer(), nullable=False, server_default="480"),
        sa.Column("window_days", sa.Integer(), nullable=False, server_default="14"),
        sa.Column("scan_scope", sa.String(20), nullable=False, server_default="brand"),
        sa.Column("scope_rule_ids", postgresql.JSONB(), nullable=False, server_default=_JSONB_ARR),
        sa.Column("thresholds", postgresql.JSONB(), nullable=False, server_default=_JSONB_OBJ),
        sa.Column("sla_policy", postgresql.JSONB(), nullable=False, server_default=_JSONB_OBJ),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("config_fingerprint", sa.String(64), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_run_status", sa.String(20), nullable=True),
        sa.Column("last_success_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "last_success_scan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("updated_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.UniqueConstraint(
            "brand_id", "config_fingerprint", name="uq_automation_governance_schedule_config"
        ),
    )
    op.create_index(
        "ix_automation_governance_schedules_due",
        "automation_governance_schedules",
        ["status", "next_run_at"],
    )
    op.create_index(
        "ix_automation_governance_schedules_brand",
        "automation_governance_schedules",
        ["brand_id", "created_at"],
    )

    op.create_table(
        "automation_governance_schedule_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "schedule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_schedules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("config_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("config_snapshot", postgresql.JSONB(), nullable=False, server_default=_JSONB_OBJ),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False, server_default="scheduled"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_token", sa.String(64), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("worker_id", sa.String(120), nullable=True),
        sa.Column(
            "scan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("scan_created", sa.Boolean(), nullable=True),
        sa.Column("change_counts", postgresql.JSONB(), nullable=False, server_default=_JSONB_OBJ),
        sa.Column("notification_counts", postgresql.JSONB(), nullable=False, server_default=_JSONB_OBJ),
        sa.Column("superseded", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("error_code", sa.String(60), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("requested_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.UniqueConstraint("schedule_id", "scheduled_for", name="uq_automation_governance_run_slot"),
    )
    op.create_index(
        "ix_automation_governance_runs_status_created",
        "automation_governance_schedule_runs",
        ["status", "created_at"],
    )
    op.create_index(
        "ix_automation_governance_runs_brand_created",
        "automation_governance_schedule_runs",
        ["brand_id", "created_at"],
    )
    op.create_index(
        "ix_automation_governance_runs_schedule",
        "automation_governance_schedule_runs",
        ["schedule_id", "created_at"],
    )

    op.create_table(
        "automation_governance_changes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "schedule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_schedules.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_schedule_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "scan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "previous_scan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "issue_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_issues.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("fingerprint", sa.String(64), nullable=False, server_default=""),
        sa.Column("risk_type", sa.String(40), nullable=True),
        sa.Column("change_type", sa.String(30), nullable=False),
        sa.Column("previous_level", sa.String(20), nullable=True),
        sa.Column("current_level", sa.String(20), nullable=True),
        sa.Column("previous_rule_versions", postgresql.JSONB(), nullable=False, server_default=_JSONB_OBJ),
        sa.Column("current_rule_versions", postgresql.JSONB(), nullable=False, server_default=_JSONB_OBJ),
        sa.Column("evidence", postgresql.JSONB(), nullable=False, server_default=_JSONB_OBJ),
        sa.Column("data_sufficiency", sa.String(20), nullable=True),
        sa.Column("dedup_key", sa.String(120), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.UniqueConstraint("brand_id", "dedup_key", name="uq_automation_governance_change_dedup"),
    )
    op.create_index(
        "ix_automation_governance_changes_brand_created",
        "automation_governance_changes",
        ["brand_id", "created_at"],
    )
    op.create_index("ix_automation_governance_changes_scan", "automation_governance_changes", ["scan_id"])
    op.create_index(
        "ix_automation_governance_changes_issue",
        "automation_governance_changes",
        ["issue_id", "created_at"],
    )

    op.create_table(
        "automation_governance_notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "recipient_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "schedule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_schedules.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_schedule_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "scan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "issue_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_issues.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "change_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_changes.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("notification_type", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False, server_default="medium"),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=_JSONB_OBJ),
        sa.Column("target_path", sa.String(300), nullable=True),
        sa.Column("dedup_key", sa.String(120), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("delivery_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("action_by", sa.String(120), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.UniqueConstraint(
            "brand_id", "dedup_key", name="uq_automation_governance_notification_dedup"
        ),
    )
    op.create_index(
        "ix_automation_governance_notifications_user",
        "automation_governance_notifications",
        ["recipient_user_id", "status", "created_at"],
    )
    op.create_index(
        "ix_automation_governance_notifications_brand",
        "automation_governance_notifications",
        ["brand_id", "created_at"],
    )
    op.create_index(
        "ix_automation_governance_notifications_issue",
        "automation_governance_notifications",
        ["issue_id", "created_at"],
    )

    op.create_table(
        "automation_governance_subscriptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scope", sa.String(20), nullable=False, server_default="user"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("risk_levels", postgresql.JSONB(), nullable=False, server_default=_JSONB_ARR),
        sa.Column("risk_types", postgresql.JSONB(), nullable=False, server_default=_JSONB_ARR),
        sa.Column("persistent_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("scan_failed_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sla_due_soon_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sla_overdue_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("resolved_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("quiet_window_minutes", sa.Integer(), nullable=False, server_default="360"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("updated_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.UniqueConstraint(
            "user_id", "brand_id", name="uq_automation_governance_subscription_user_brand"
        ),
    )
    op.create_index(
        "ix_automation_governance_subscriptions_brand",
        "automation_governance_subscriptions",
        ["brand_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_automation_governance_subscriptions_brand",
        table_name="automation_governance_subscriptions",
    )
    op.drop_table("automation_governance_subscriptions")

    op.drop_index(
        "ix_automation_governance_notifications_issue",
        table_name="automation_governance_notifications",
    )
    op.drop_index(
        "ix_automation_governance_notifications_brand",
        table_name="automation_governance_notifications",
    )
    op.drop_index(
        "ix_automation_governance_notifications_user",
        table_name="automation_governance_notifications",
    )
    op.drop_table("automation_governance_notifications")

    op.drop_index(
        "ix_automation_governance_changes_issue", table_name="automation_governance_changes"
    )
    op.drop_index(
        "ix_automation_governance_changes_scan", table_name="automation_governance_changes"
    )
    op.drop_index(
        "ix_automation_governance_changes_brand_created",
        table_name="automation_governance_changes",
    )
    op.drop_table("automation_governance_changes")

    op.drop_index(
        "ix_automation_governance_runs_schedule",
        table_name="automation_governance_schedule_runs",
    )
    op.drop_index(
        "ix_automation_governance_runs_brand_created",
        table_name="automation_governance_schedule_runs",
    )
    op.drop_index(
        "ix_automation_governance_runs_status_created",
        table_name="automation_governance_schedule_runs",
    )
    op.drop_table("automation_governance_schedule_runs")

    op.drop_index(
        "ix_automation_governance_schedules_brand",
        table_name="automation_governance_schedules",
    )
    op.drop_index(
        "ix_automation_governance_schedules_due",
        table_name="automation_governance_schedules",
    )
    op.drop_table("automation_governance_schedules")
