"""P4-M29 实验结果采纳与增长执行闭环。

revision `0037` 新增两张追加式表：
- `growth_execution_evidence`：执行任务 → 原始实验/结果快照/增长决策的固化追溯，
  (task_id, result_snapshot_id) 唯一约束保证重复请求不产生重复关联；
- `growth_execution_effect_reviews`：执行效果复盘，每个任务最多一条
  （task_id 唯一约束），保存执行前基线、执行后观测、观测窗口与口径定义。

设计边界：不修改 0036 及任何历史迁移；不复用重建 GrowthDecision /
GrowthExecutionPlan / GrowthExecutionTask；不提供发布、投放或预算调整能力。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "growth_execution_evidence",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("execution_plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("growth_decision_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("result_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("snapshot_version", sa.Integer(), nullable=False),
        sa.Column("experiment_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("evidence_state", sa.String(30), nullable=False, server_default="insufficient"),
        sa.Column("review_decision", sa.String(20), nullable=False, server_default=""),
        sa.Column("linked_by", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_execution_evidence_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["task_id"], ["growth_execution_tasks.id"], name="growth_execution_evidence_task_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["execution_plan_id"], ["growth_execution_plans.id"], name="growth_execution_evidence_plan_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["growth_decision_id"], ["growth_decisions.id"], name="growth_execution_evidence_decision_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_execution_evidence_experiment_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["result_snapshot_id"], ["growth_experiment_result_snapshots.id"], name="growth_execution_evidence_snapshot_id_fkey", ondelete="RESTRICT"),
        sa.UniqueConstraint("task_id", "result_snapshot_id", name="uq_execution_evidence_task_snapshot"),
    )
    op.create_index("ix_execution_evidence_brand_created", "growth_execution_evidence", ["brand_id", "created_at"])
    op.create_index("ix_execution_evidence_decision", "growth_execution_evidence", ["growth_decision_id"])
    op.create_index("ix_execution_evidence_snapshot", "growth_execution_evidence", ["result_snapshot_id"])

    op.create_table(
        "growth_execution_effect_reviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("execution_plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("growth_decision_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("experiment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("result_snapshot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="unavailable"),
        sa.Column("outcome", sa.String(30), nullable=False, server_default="insufficient_evidence"),
        sa.Column("outcome_label", sa.String(60), nullable=False, server_default=""),
        sa.Column("baseline_metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("observed_metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("metric_definitions", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("observation_window_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("observation_window_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("data_source", sa.String(60), nullable=False, server_default="experiment_events"),
        sa.Column("causality_boundary", sa.Text(), nullable=False, server_default=""),
        sa.Column("limitations", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("conclusion", sa.Text(), nullable=False, server_default=""),
        sa.Column("reviewed_by", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_execution_effect_reviews_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["task_id"], ["growth_execution_tasks.id"], name="growth_execution_effect_reviews_task_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["execution_plan_id"], ["growth_execution_plans.id"], name="growth_execution_effect_reviews_plan_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["growth_decision_id"], ["growth_decisions.id"], name="growth_execution_effect_reviews_decision_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="growth_execution_effect_reviews_experiment_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["result_snapshot_id"], ["growth_experiment_result_snapshots.id"], name="growth_execution_effect_reviews_snapshot_id_fkey", ondelete="RESTRICT"),
        sa.UniqueConstraint("task_id", name="uq_execution_effect_review_task"),
    )
    op.create_index("ix_execution_effect_reviews_brand_created", "growth_execution_effect_reviews", ["brand_id", "created_at"])
    op.create_index("ix_execution_effect_reviews_plan", "growth_execution_effect_reviews", ["execution_plan_id"])
    op.create_index("ix_execution_effect_reviews_decision", "growth_execution_effect_reviews", ["growth_decision_id"])


def downgrade() -> None:
    op.drop_index("ix_execution_effect_reviews_decision", table_name="growth_execution_effect_reviews")
    op.drop_index("ix_execution_effect_reviews_plan", table_name="growth_execution_effect_reviews")
    op.drop_index("ix_execution_effect_reviews_brand_created", table_name="growth_execution_effect_reviews")
    op.drop_table("growth_execution_effect_reviews")

    op.drop_index("ix_execution_evidence_snapshot", table_name="growth_execution_evidence")
    op.drop_index("ix_execution_evidence_decision", table_name="growth_execution_evidence")
    op.drop_index("ix_execution_evidence_brand_created", table_name="growth_execution_evidence")
    op.drop_table("growth_execution_evidence")
