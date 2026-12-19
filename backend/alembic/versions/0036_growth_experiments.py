"""P4-M28 增长实验与 A/B 测试管理。

revision `0036` 新增实验、版本快照、变体、分配、事件、结果快照、复核与历史八张表。
设计边界：分配以稳定哈希 + 实验盐值落库并幂等；事件按 (experiment, type, event_id)
幂等；结果快照不可变；已启动实验配置变更写入新版本快照。所有实验相关记录随品牌级联
删除，不修改任何历史迁移或历史字段语义。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "growth_experiments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("objective", sa.Text(), nullable=False, server_default=""),
        sa.Column("hypothesis", sa.Text(), nullable=False, server_default=""),
        sa.Column("experiment_type", sa.String(30), nullable=False, server_default="ab_test"),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("target_metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("guardrail_metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("target_sample_size", sa.Integer(), nullable=True),
        sa.Column("traffic_fraction", sa.Float(), nullable=True),
        sa.Column("observation_window_minutes", sa.Integer(), nullable=True),
        sa.Column("salt", sa.String(64), nullable=False),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("updated_by", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiments_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["campaign_id"], ["growth_campaigns.id"], name="growth_experiments_campaign_id_fkey", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name="growth_experiments_owner_id_fkey", ondelete="SET NULL"),
    )
    op.create_index("ix_growth_experiments_brand_status", "growth_experiments", ["brand_id", "status"])
    op.create_index("ix_growth_experiments_brand_created", "growth_experiments", ["brand_id", "created_at"])
    op.create_index("ix_growth_experiments_campaign", "growth_experiments", ["campaign_id"])

    op.create_table(
        "growth_experiment_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("config_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_experiment_versions_experiment_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_versions_brand_id_fkey", ondelete="RESTRICT"),
        sa.UniqueConstraint("experiment_id", "version", name="uq_experiment_version_number"),
    )
    op.create_index("ix_experiment_versions_brand", "growth_experiment_versions", ["brand_id", "created_at"])

    op.create_table(
        "growth_experiment_variants",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("config_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("traffic_weight", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_control", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_experiment_variants_experiment_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_variants_brand_id_fkey", ondelete="RESTRICT"),
        sa.UniqueConstraint("experiment_id", "name", name="uq_experiment_variant_name"),
    )
    op.create_index("ix_experiment_variants_brand", "growth_experiment_variants", ["brand_id"])

    op.create_table(
        "growth_experiment_assignments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("variant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("visitor_id", sa.String(200), nullable=False),
        sa.Column("session_id", sa.String(200), nullable=True),
        sa.Column("assignment_key", sa.String(64), nullable=False),
        sa.Column("source", sa.String(20), nullable=False, server_default="sdk"),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_experiment_assignments_experiment_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["variant_id"], ["growth_experiment_variants.id"], name="growth_experiment_assignments_variant_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_assignments_brand_id_fkey", ondelete="RESTRICT"),
        sa.UniqueConstraint("experiment_id", "visitor_id", name="uq_experiment_assignment_visitor"),
    )
    op.create_index("ix_experiment_assignments_brand_created", "growth_experiment_assignments", ["brand_id", "created_at"])
    op.create_index("ix_experiment_assignments_experiment_variant", "growth_experiment_assignments", ["experiment_id", "variant_id"])

    op.create_table(
        "growth_experiment_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("variant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(30), nullable=False),
        sa.Column("visitor_id", sa.String(200), nullable=False),
        sa.Column("session_id", sa.String(200), nullable=True),
        sa.Column("event_id", sa.String(200), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("source", sa.String(20), nullable=False, server_default="sdk"),
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("consent_state", sa.String(20), nullable=False, server_default="unknown"),
        sa.Column("event_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_experiment_events_experiment_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["variant_id"], ["growth_experiment_variants.id"], name="growth_experiment_events_variant_id_fkey", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_events_brand_id_fkey", ondelete="RESTRICT"),
        sa.UniqueConstraint("experiment_id", "event_type", "event_id", name="uq_experiment_event_idempotent"),
    )
    op.create_index("ix_experiment_events_brand_time", "growth_experiment_events", ["brand_id", "event_time"])
    op.create_index("ix_experiment_events_experiment_time", "growth_experiment_events", ["experiment_id", "event_type", "event_time"])
    op.create_index("ix_experiment_events_experiment_visitor", "growth_experiment_events", ["experiment_id", "visitor_id"])

    op.create_table(
        "growth_experiment_result_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("config_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("assignment_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("metric_results", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("data_completeness", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("limitations", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("conclusion", sa.String(500), nullable=False, server_default=""),
        sa.Column("recommendation", sa.String(500), nullable=False, server_default=""),
        sa.Column("review_decision", sa.String(20), nullable=True),
        sa.Column("decided_by", sa.String(120), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("growth_decision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_experiment_result_snapshots_experiment_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_result_snapshots_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["growth_decision_id"], ["growth_decisions.id"], name="growth_experiment_result_snapshots_decision_id_fkey", ondelete="SET NULL"),
        sa.UniqueConstraint("experiment_id", "version", name="uq_experiment_result_version"),
    )
    op.create_index("ix_experiment_results_brand_created", "growth_experiment_result_snapshots", ["brand_id", "created_at"])

    op.create_table(
        "growth_experiment_reviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("result_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("create_growth_decision", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("growth_decision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_experiment_reviews_experiment_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_reviews_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["result_id"], ["growth_experiment_result_snapshots.id"], name="growth_experiment_reviews_result_id_fkey", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["growth_decision_id"], ["growth_decisions.id"], name="growth_experiment_reviews_decision_id_fkey", ondelete="SET NULL"),
    )
    op.create_index("ix_experiment_reviews_brand_created", "growth_experiment_reviews", ["brand_id", "created_at"])
    op.create_index("ix_experiment_reviews_experiment", "growth_experiment_reviews", ["experiment_id", "created_at"])

    op.create_table(
        "growth_experiment_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("from_status", sa.String(20), nullable=True),
        sa.Column("to_status", sa.String(20), nullable=True),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_experiment_history_experiment_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_history_brand_id_fkey", ondelete="RESTRICT"),
    )
    op.create_index("ix_experiment_history_brand_created", "growth_experiment_history", ["brand_id", "created_at"])
    op.create_index("ix_experiment_history_experiment", "growth_experiment_history", ["experiment_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_experiment_history_experiment", table_name="growth_experiment_history")
    op.drop_index("ix_experiment_history_brand_created", table_name="growth_experiment_history")
    op.drop_table("growth_experiment_history")

    op.drop_index("ix_experiment_reviews_experiment", table_name="growth_experiment_reviews")
    op.drop_index("ix_experiment_reviews_brand_created", table_name="growth_experiment_reviews")
    op.drop_table("growth_experiment_reviews")

    op.drop_index("ix_experiment_results_brand_created", table_name="growth_experiment_result_snapshots")
    op.drop_table("growth_experiment_result_snapshots")

    op.drop_index("ix_experiment_events_experiment_visitor", table_name="growth_experiment_events")
    op.drop_index("ix_experiment_events_experiment_time", table_name="growth_experiment_events")
    op.drop_index("ix_experiment_events_brand_time", table_name="growth_experiment_events")
    op.drop_table("growth_experiment_events")

    op.drop_index("ix_experiment_assignments_experiment_variant", table_name="growth_experiment_assignments")
    op.drop_index("ix_experiment_assignments_brand_created", table_name="growth_experiment_assignments")
    op.drop_table("growth_experiment_assignments")

    op.drop_index("ix_experiment_variants_brand", table_name="growth_experiment_variants")
    op.drop_table("growth_experiment_variants")

    op.drop_index("ix_experiment_versions_brand", table_name="growth_experiment_versions")
    op.drop_table("growth_experiment_versions")

    op.drop_index("ix_growth_experiments_campaign", table_name="growth_experiments")
    op.drop_index("ix_growth_experiments_brand_created", table_name="growth_experiments")
    op.drop_index("ix_growth_experiments_brand_status", table_name="growth_experiments")
    op.drop_table("growth_experiments")
