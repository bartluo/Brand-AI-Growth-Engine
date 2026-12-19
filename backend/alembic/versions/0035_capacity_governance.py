"""P4-M27 自动化执行容量治理与弹性调度。

revision `0035` 新增容量策略/快照/事件/调度决策四张表，并在 M25 的
`worker_heartbeats` 上扩展真实执行能力字段。所有可观测性记录随品牌级联删除，
不参与业务状态，不修改任何历史迁移或历史字段语义。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "automation_capacity_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("scope_key", sa.String(120), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.String(120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="automation_capacity_policies_brand_id_fkey", ondelete="CASCADE"),
        sa.UniqueConstraint("scope", "scope_key", "version", name="uq_capacity_policy_scope_key_version"),
    )
    op.create_index("ix_capacity_policy_brand", "automation_capacity_policies", ["brand_id", "created_at"])
    op.create_index("ix_capacity_policy_enabled", "automation_capacity_policies", ["scope", "enabled"])

    op.create_table(
        "automation_capacity_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("scope_key", sa.String(120), nullable=False),
        sa.Column("pressure_state", sa.String(20), nullable=False, server_default="normal"),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
    )
    op.create_index("ix_capacity_snapshot_scope", "automation_capacity_snapshots", ["scope", "scope_key", "captured_at"])

    op.create_table(
        "automation_capacity_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("scope_key", sa.String(120), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False, server_default=""),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="automation_capacity_events_brand_id_fkey", ondelete="CASCADE"),
    )
    op.create_index("ix_capacity_event_brand", "automation_capacity_events", ["brand_id", "created_at"])
    op.create_index("ix_capacity_event_type", "automation_capacity_events", ["event_type", "created_at"])

    op.create_table(
        "automation_scheduling_decisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False, server_default=""),
        sa.Column("policy_version", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="automation_scheduling_decisions_brand_id_fkey", ondelete="CASCADE"),
    )
    op.create_index("ix_scheduling_decision_brand", "automation_scheduling_decisions", ["brand_id", "created_at"])
    op.create_index("ix_scheduling_decision_kind", "automation_scheduling_decisions", ["decision", "created_at"])

    # Worker 真实执行能力（注册时申报 + 心跳更新）；旧数据以 0 表示未申报，不伪造容量
    op.add_column("worker_heartbeats", sa.Column("max_concurrency", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("worker_heartbeats", sa.Column("current_concurrency", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("worker_heartbeats", sa.Column("window_succeeded", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("worker_heartbeats", sa.Column("window_failed", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("worker_heartbeats", sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("worker_heartbeats", sa.Column("last_job_duration_seconds", sa.Float(), nullable=False, server_default="0"))

    # 容量治理安全延迟：允许延迟的新任务保留原状态，仅在 eligible_at 前不可领取
    op.add_column("growth_automation_runs", sa.Column("eligible_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_growth_automation_runs_eligible", "growth_automation_runs", ["eligible_at"])


def downgrade() -> None:
    op.drop_index("ix_growth_automation_runs_eligible", table_name="growth_automation_runs")
    op.drop_column("growth_automation_runs", "eligible_at")

    op.drop_column("worker_heartbeats", "last_job_duration_seconds")
    op.drop_column("worker_heartbeats", "window_started_at")
    op.drop_column("worker_heartbeats", "window_failed")
    op.drop_column("worker_heartbeats", "window_succeeded")
    op.drop_column("worker_heartbeats", "current_concurrency")
    op.drop_column("worker_heartbeats", "max_concurrency")

    op.drop_index("ix_scheduling_decision_kind", table_name="automation_scheduling_decisions")
    op.drop_index("ix_scheduling_decision_brand", table_name="automation_scheduling_decisions")
    op.drop_table("automation_scheduling_decisions")

    op.drop_index("ix_capacity_event_type", table_name="automation_capacity_events")
    op.drop_index("ix_capacity_event_brand", table_name="automation_capacity_events")
    op.drop_table("automation_capacity_events")

    op.drop_index("ix_capacity_snapshot_scope", table_name="automation_capacity_snapshots")
    op.drop_table("automation_capacity_snapshots")

    op.drop_index("ix_capacity_policy_enabled", table_name="automation_capacity_policies")
    op.drop_index("ix_capacity_policy_brand", table_name="automation_capacity_policies")
    op.drop_table("automation_capacity_policies")
