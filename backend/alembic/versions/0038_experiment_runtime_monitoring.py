"""P4-M30 增长实验运行监控与异常治理。

revision `0038` 新增四张追加式/去重表：
- `growth_experiment_inspection_runs`：巡检任务槽位、租约与失败恢复；
- `growth_experiment_health_checks`：实验健康度评估留痕；
- `growth_experiment_anomalies`：异常记录，(brand_id, dedup_key) 唯一约束防重复；
- `growth_experiment_anomaly_histories`：异常动作不可覆盖历史。

设计边界：不修改 0036/0037 及任何历史迁移，不写回 M28 不可变结果快照，
不重复实现 M24 通知或 M25-M27 执行基础设施。
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "growth_experiment_inspection_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("slot_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False, server_default="scheduled"),
        sa.Column("status", sa.String(30), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("lease_token", sa.String(64), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("worker_id", sa.String(120), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(60), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("result_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("requested_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("rule_version", sa.String(30), nullable=False, server_default="M30-R1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_inspection_runs_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_experiment_inspection_runs_experiment_id_fkey", ondelete="CASCADE"),
        sa.UniqueConstraint("brand_id", "idempotency_key", name="uq_experiment_inspection_idempotency"),
    )
    op.create_index("ix_experiment_inspection_brand_slot", "growth_experiment_inspection_runs", ["brand_id", "slot_at"])
    op.create_index("ix_experiment_inspection_status_lease", "growth_experiment_inspection_runs", ["status", "lease_expires_at"])
    op.create_index("ix_experiment_inspection_experiment", "growth_experiment_inspection_runs", ["experiment_id", "created_at"])

    op.create_table(
        "growth_experiment_health_checks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("inspection_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("definitions", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("limitations", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("detected_codes", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("rule_version", sa.String(30), nullable=False, server_default="M30-R1"),
        sa.Column("data_source", sa.String(60), nullable=False, server_default="growth_experiment_assignments_and_events"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_health_checks_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_experiment_health_checks_experiment_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["inspection_run_id"], ["growth_experiment_inspection_runs.id"], name="growth_experiment_health_checks_inspection_run_id_fkey", ondelete="SET NULL"),
    )
    op.create_index("ix_experiment_health_brand_created", "growth_experiment_health_checks", ["brand_id", "created_at"])
    op.create_index("ix_experiment_health_experiment_created", "growth_experiment_health_checks", ["experiment_id", "created_at"])

    op.create_table(
        "growth_experiment_anomalies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("variant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("anomaly_type", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False, server_default="medium"),
        sa.Column("anomaly_code", sa.String(60), nullable=False),
        sa.Column("dedup_key", sa.String(160), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("first_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_check_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rule_version", sa.String(30), nullable=False, server_default="M30-R1"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("reopen_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("acknowledged_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assignee_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_anomalies_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_experiment_anomalies_experiment_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["variant_id"], ["growth_experiment_variants.id"], name="growth_experiment_anomalies_variant_id_fkey", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["last_check_id"], ["growth_experiment_health_checks.id"], name="growth_experiment_anomalies_last_check_id_fkey", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["acknowledged_by"], ["users.id"], name="growth_experiment_anomalies_acknowledged_by_fkey", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"], name="growth_experiment_anomalies_assignee_id_fkey", ondelete="SET NULL"),
        sa.UniqueConstraint("brand_id", "dedup_key", name="uq_experiment_anomaly_dedup"),
    )
    op.create_index("ix_experiment_anomaly_brand_status", "growth_experiment_anomalies", ["brand_id", "status", "last_detected_at"])
    op.create_index("ix_experiment_anomaly_experiment", "growth_experiment_anomalies", ["experiment_id", "status"])
    op.create_index("ix_experiment_anomaly_type_severity", "growth_experiment_anomalies", ["anomaly_type", "severity"])

    op.create_table(
        "growth_experiment_anomaly_histories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("anomaly_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(20), nullable=True),
        sa.Column("to_status", sa.String(20), nullable=True),
        sa.Column("actor", sa.String(120), nullable=False, server_default="system"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_anomaly_histories_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["anomaly_id"], ["growth_experiment_anomalies.id"], name="growth_experiment_anomaly_histories_anomaly_id_fkey", ondelete="CASCADE"),
    )
    op.create_index("ix_experiment_anomaly_history_anomaly", "growth_experiment_anomaly_histories", ["anomaly_id", "created_at"])
    op.create_index("ix_experiment_anomaly_history_brand", "growth_experiment_anomaly_histories", ["brand_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_experiment_anomaly_history_brand", table_name="growth_experiment_anomaly_histories")
    op.drop_index("ix_experiment_anomaly_history_anomaly", table_name="growth_experiment_anomaly_histories")
    op.drop_table("growth_experiment_anomaly_histories")

    op.drop_index("ix_experiment_anomaly_type_severity", table_name="growth_experiment_anomalies")
    op.drop_index("ix_experiment_anomaly_experiment", table_name="growth_experiment_anomalies")
    op.drop_index("ix_experiment_anomaly_brand_status", table_name="growth_experiment_anomalies")
    op.drop_table("growth_experiment_anomalies")

    op.drop_index("ix_experiment_health_experiment_created", table_name="growth_experiment_health_checks")
    op.drop_index("ix_experiment_health_brand_created", table_name="growth_experiment_health_checks")
    op.drop_table("growth_experiment_health_checks")

    op.drop_index("ix_experiment_inspection_experiment", table_name="growth_experiment_inspection_runs")
    op.drop_index("ix_experiment_inspection_status_lease", table_name="growth_experiment_inspection_runs")
    op.drop_index("ix_experiment_inspection_brand_slot", table_name="growth_experiment_inspection_runs")
    op.drop_table("growth_experiment_inspection_runs")
