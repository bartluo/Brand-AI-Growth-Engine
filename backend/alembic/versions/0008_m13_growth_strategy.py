"""M13 增长策略引擎：诊断、策略、计划、复测、健康度。

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-26
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "growth_diagnoses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("trigger", sa.String(20), nullable=False, server_default="manual", index=True),
        sa.Column("snapshot", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("problems", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("opportunities", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("health_score", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("module_scores", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "growth_strategies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("diagnosis_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("growth_diagnoses.id", ondelete="SET NULL"), index=True),
        sa.Column("category", sa.String(30), nullable=False, index=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("current_problem", sa.Text, nullable=False, server_default=""),
        sa.Column("evidence", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("optimization_goal", sa.Text, nullable=False, server_default=""),
        sa.Column("execution_method", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("involved_modules", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("workload", sa.String(40), nullable=False, server_default="medium"),
        sa.Column("priority", sa.Integer, nullable=False, server_default="3"),
        sa.Column("estimated_completion_days", sa.Integer, nullable=False, server_default="14"),
        sa.Column("verification_metrics", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("risks_and_limits", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned", index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "growth_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("diagnosis_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("growth_diagnoses.id", ondelete="SET NULL"), index=True),
        sa.Column("strategy_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("growth_strategies.id", ondelete="SET NULL"), index=True),
        sa.Column("horizon", sa.String(10), nullable=False, index=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("goals", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned", index=True),
        sa.Column("start_date", sa.DateTime(timezone=True)),
        sa.Column("end_date", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "growth_plan_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("growth_plans.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("growth_tasks.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("strategy_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("growth_strategies.id", ondelete="SET NULL"), index=True),
        sa.Column("dependency_task_ids", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("assignee", sa.String(120)),
        sa.Column("target_date", sa.DateTime(timezone=True)),
        sa.Column("work_days", sa.Integer, nullable=False, server_default="1"),
        sa.Column("completion_criteria", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("order_index", sa.Integer, nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned", index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "growth_retests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("growth_tasks.id", ondelete="SET NULL"), index=True),
        sa.Column("plan_item_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("growth_plan_items.id", ondelete="SET NULL"), index=True),
        sa.Column("retest_type", sa.String(30), nullable=False, index=True),
        sa.Column("trigger", sa.String(20), nullable=False, server_default="auto", index=True),
        sa.Column("before_data", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("after_data", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("delta", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("test_conditions", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("sample_size", sa.Integer),
        sa.Column("attribution_warning", sa.Boolean, server_default=sa.false()),
        sa.Column("attribution_note", sa.Text),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending", index=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "growth_health_scores",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("overall_score", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("brand_knowledge_score", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("website_score", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("ai_visibility_score", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("geo_content_score", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("authority_score", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("execution_score", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("score_date", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now(), index=True),
        sa.Column("problem_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("opportunity_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # growth_tasks 加字段
    op.add_column("growth_tasks", sa.Column("acceptance_criteria", postgresql.JSONB, nullable=False, server_default="[]"))
    op.add_column("growth_tasks", sa.Column("retest_task_id", postgresql.UUID(as_uuid=True)))
    op.add_column("growth_tasks", sa.Column("blocked_reason", sa.Text))
    op.create_index("ix_growth_tasks_retest_task_id", "growth_tasks", ["retest_task_id"])


def downgrade() -> None:
    op.drop_index("ix_growth_tasks_retest_task_id", table_name="growth_tasks")
    op.drop_column("growth_tasks", "blocked_reason")
    op.drop_column("growth_tasks", "retest_task_id")
    op.drop_column("growth_tasks", "acceptance_criteria")

    op.drop_table("growth_health_scores")
    op.drop_table("growth_retests")
    op.drop_table("growth_plan_items")
    op.drop_table("growth_plans")
    op.drop_table("growth_strategies")
    op.drop_table("growth_diagnoses")
