"""P4-M17 增长执行自动化与触发编排。

Revision ID: 0023
Revises: 0022

新增：
- `growth_automation_rules`：自动化规则；
- `growth_automation_rule_versions`：规则版本快照（追加式，不可覆盖）；
- `growth_automation_events`：Transactional Outbox 事件行（同事务写入，不丢失）；
- `growth_automation_runs`：自动化运行实例；
- `growth_automation_run_history`：运行实例追加式历史；
- `growth_automation_dependencies`：任务依赖关系；
- `growth_automation_action_receipts`：动作执行回执；
- `growth_automation_pauses`：暂停控制（全局/品牌/规则级）。

约束：
- 所有表品牌隔离 + 外键 + 索引；
- 事件去重唯一键 `uq_growth_automation_events_dedup`；
- 幂等键唯一索引 `uq_growth_automation_runs_idempotent`；
- 本迁移不触碰 0022 及更早的历史迁移。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ============================================================
    # growth_automation_rules
    # ============================================================
    op.create_table(
        "growth_automation_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("trigger_event_type", sa.String(80), nullable=False),
        sa.Column(
            "trigger_conditions",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "precondition",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("action_type", sa.String(60), nullable=False, server_default="create_task"),
        sa.Column(
            "action_params",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("retry_interval_seconds", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("updated_by", sa.String(120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_growth_automation_rules_brand_status", "growth_automation_rules", ["brand_id", "status"]
    )
    op.create_index(
        "ix_growth_automation_rules_brand_created", "growth_automation_rules", ["brand_id", "created_at"]
    )

    # ============================================================
    # growth_automation_rule_versions
    # ============================================================
    op.create_table(
        "growth_automation_rule_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "uq_growth_automation_rule_version",
        "growth_automation_rule_versions",
        ["rule_id", "version"],
        unique=True,
    )
    op.create_index(
        "ix_growth_automation_rule_versions_brand", "growth_automation_rule_versions", ["brand_id", "created_at"]
    )

    # ============================================================
    # growth_automation_events
    # ============================================================
    op.create_table(
        "growth_automation_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("object_type", sa.String(60), nullable=False),
        sa.Column("object_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("dedup_key", sa.String(200), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("claimed_by", sa.String(120), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_growth_automation_events_brand_status", "growth_automation_events", ["brand_id", "status"]
    )
    op.create_index(
        "ix_growth_automation_events_brand_created", "growth_automation_events", ["brand_id", "created_at"]
    )
    op.create_index(
        "uq_growth_automation_events_dedup",
        "growth_automation_events",
        ["event_type", "brand_id", "object_type", "object_id", "dedup_key"],
        unique=True,
        postgresql_where=sa.text("dedup_key IS NOT NULL"),
    )
    op.create_index("ix_growth_automation_events_status", "growth_automation_events", ["status"])

    # ============================================================
    # growth_automation_runs
    # ============================================================
    op.create_table(
        "growth_automation_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_rules.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column(
            "rule_snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "event_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_events.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "execution_plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_execution_plans.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "execution_task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_execution_tasks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("precondition_result", postgresql.JSONB(), nullable=True),
        sa.Column(
            "planned_action",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("actual_action", postgresql.JSONB(), nullable=True),
        sa.Column("idempotent_key", sa.String(200), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_token", sa.String(120), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("failure_class", sa.String(40), nullable=True),
        sa.Column("manual_review_reason", sa.Text(), nullable=True),
        sa.Column("manual_review_by", sa.String(120), nullable=True),
        sa.Column("manual_review_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_growth_automation_runs_brand_status", "growth_automation_runs", ["brand_id", "status"]
    )
    op.create_index(
        "ix_growth_automation_runs_brand_created", "growth_automation_runs", ["brand_id", "created_at"]
    )
    op.create_index(
        "uq_growth_automation_runs_idempotent",
        "growth_automation_runs",
        ["idempotent_key"],
        unique=True,
    )
    op.create_index("ix_growth_automation_runs_event", "growth_automation_runs", ["event_id"])

    # ============================================================
    # growth_automation_run_history
    # ============================================================
    op.create_table(
        "growth_automation_run_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(20), nullable=True),
        sa.Column("to_status", sa.String(20), nullable=True),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_growth_automation_run_history_run", "growth_automation_run_history", ["run_id", "created_at"]
    )
    op.create_index(
        "ix_growth_automation_run_history_brand", "growth_automation_run_history", ["brand_id", "created_at"]
    )

    # ============================================================
    # growth_automation_dependencies
    # ============================================================
    op.create_table(
        "growth_automation_dependencies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "depends_on_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("dependency_type", sa.String(40), nullable=False, server_default="all_completed"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "uq_growth_automation_dependencies",
        "growth_automation_dependencies",
        ["run_id", "depends_on_run_id"],
        unique=True,
    )
    op.create_index(
        "ix_growth_automation_dependencies_brand", "growth_automation_dependencies", ["brand_id", "created_at"]
    )

    # ============================================================
    # growth_automation_action_receipts
    # ============================================================
    op.create_table(
        "growth_automation_action_receipts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("action_type", sa.String(60), nullable=False),
        sa.Column(
            "action_params",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "result",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("success", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("idempotent_key", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_growth_automation_receipts_run", "growth_automation_action_receipts", ["run_id", "created_at"]
    )
    op.create_index(
        "ix_growth_automation_receipts_brand", "growth_automation_action_receipts", ["brand_id", "created_at"]
    )

    # ============================================================
    # growth_automation_pauses
    # ============================================================
    op.create_table(
        "growth_automation_pauses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column(
            "scope_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("paused_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("paused_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("resumed_by", sa.String(120), nullable=True),
        sa.Column("resumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "uq_growth_automation_pauses", "growth_automation_pauses", ["scope", "scope_id"], unique=True
    )
    op.create_index(
        "ix_growth_automation_pauses_brand", "growth_automation_pauses", ["brand_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("uq_growth_automation_pauses", table_name="growth_automation_pauses")
    op.drop_index("ix_growth_automation_pauses_brand", table_name="growth_automation_pauses")
    op.drop_table("growth_automation_pauses")

    op.drop_index("ix_growth_automation_receipts_run", table_name="growth_automation_action_receipts")
    op.drop_index("ix_growth_automation_receipts_brand", table_name="growth_automation_action_receipts")
    op.drop_table("growth_automation_action_receipts")

    op.drop_index("uq_growth_automation_dependencies", table_name="growth_automation_dependencies")
    op.drop_index("ix_growth_automation_dependencies_brand", table_name="growth_automation_dependencies")
    op.drop_table("growth_automation_dependencies")

    op.drop_index("ix_growth_automation_run_history_run", table_name="growth_automation_run_history")
    op.drop_index("ix_growth_automation_run_history_brand", table_name="growth_automation_run_history")
    op.drop_table("growth_automation_run_history")

    op.drop_index("uq_growth_automation_runs_idempotent", table_name="growth_automation_runs")
    op.drop_index("ix_growth_automation_runs_event", table_name="growth_automation_runs")
    op.drop_index("ix_growth_automation_runs_brand_created", table_name="growth_automation_runs")
    op.drop_index("ix_growth_automation_runs_brand_status", table_name="growth_automation_runs")
    op.drop_table("growth_automation_runs")

    op.drop_index("ix_growth_automation_events_status", table_name="growth_automation_events")
    op.drop_index("uq_growth_automation_events_dedup", table_name="growth_automation_events")
    op.drop_index("ix_growth_automation_events_brand_created", table_name="growth_automation_events")
    op.drop_index("ix_growth_automation_events_brand_status", table_name="growth_automation_events")
    op.drop_table("growth_automation_events")

    op.drop_index("ix_growth_automation_rule_versions_brand", table_name="growth_automation_rule_versions")
    op.drop_index("uq_growth_automation_rule_version", table_name="growth_automation_rule_versions")
    op.drop_table("growth_automation_rule_versions")

    op.drop_index("ix_growth_automation_rules_brand_created", table_name="growth_automation_rules")
    op.drop_index("ix_growth_automation_rules_brand_status", table_name="growth_automation_rules")
    op.drop_table("growth_automation_rules")
