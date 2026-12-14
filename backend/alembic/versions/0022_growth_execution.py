"""P4-M16 增长执行编排与任务闭环。

Revision ID: 0022
Revises: 0021

新增：
- `growth_execution_plans`：已批准决策的执行计划（保存决策只读快照，默认草稿）；
- `growth_execution_plan_history`：计划状态流转的追加式历史；
- `growth_execution_tasks`：执行任务（关联内容/版本/优化任务/活动/平台版本）；
- `growth_execution_task_history`：任务状态与分派变化的追加式历史。

约束：
- 计划唯一索引 `uq_growth_exec_plans_decision_name` 防止同一决策重复创建同名计划
  （已取消计划不占用名额）；
- 关联业务对象删除时只把关联置空（SET NULL），执行任务与历史记录保留；
- 本迁移不触碰 0021 及更早的历史迁移。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "growth_execution_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "decision_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_decisions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "campaign_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_campaigns.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("plan_name", sa.String(200), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False, server_default=""),
        sa.Column("execution_scope", sa.String(60), nullable=False, server_default="mixed"),
        sa.Column("priority", sa.String(10), nullable=False, server_default="medium"),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "owner_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "decision_snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("approved_by", sa.String(120), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_growth_exec_plans_brand_status", "growth_execution_plans", ["brand_id", "status"])
    op.create_index("ix_growth_exec_plans_brand_due", "growth_execution_plans", ["brand_id", "due_at"])
    op.create_index(
        "ix_growth_exec_plans_brand_created", "growth_execution_plans", ["brand_id", "created_at"]
    )
    op.create_index("ix_growth_exec_plans_decision", "growth_execution_plans", ["decision_id"])
    op.create_index("ix_growth_exec_plans_campaign", "growth_execution_plans", ["campaign_id"])
    op.create_index(
        "uq_growth_exec_plans_decision_name",
        "growth_execution_plans",
        ["decision_id", "plan_name"],
        unique=True,
        postgresql_where=sa.text("status <> 'cancelled'"),
    )

    op.create_table(
        "growth_execution_plan_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_execution_plans.id", ondelete="CASCADE"),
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
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_growth_exec_plan_history_plan",
        "growth_execution_plan_history",
        ["plan_id", "created_at"],
    )
    op.create_index(
        "ix_growth_exec_plan_history_brand",
        "growth_execution_plan_history",
        ["brand_id", "created_at"],
    )

    op.create_table(
        "growth_execution_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "execution_plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_execution_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("task_type", sa.String(40), nullable=False, server_default="other"),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("priority", sa.String(10), nullable=False, server_default="medium"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column(
            "owner_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "content_asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("content_assets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "content_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("content_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "seo_optimization_task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("seo_optimization_tasks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "campaign_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_campaigns.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "platform_variant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("content_platform_variants.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("platform", sa.String(40), nullable=True),
        sa.Column("external_reference", sa.String(300), nullable=True),
        sa.Column("completion_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("result_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("blocked_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("cancel_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("template_key", sa.String(60), nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by", sa.String(120), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_growth_exec_tasks_brand_status", "growth_execution_tasks", ["brand_id", "status"])
    op.create_index(
        "ix_growth_exec_tasks_plan_status", "growth_execution_tasks", ["execution_plan_id", "status"]
    )
    op.create_index("ix_growth_exec_tasks_brand_due", "growth_execution_tasks", ["brand_id", "due_at"])
    op.create_index(
        "ix_growth_exec_tasks_owner_status", "growth_execution_tasks", ["owner_user_id", "status"]
    )
    op.create_index("ix_growth_exec_tasks_brand_type", "growth_execution_tasks", ["brand_id", "task_type"])
    op.create_index("ix_growth_exec_tasks_asset", "growth_execution_tasks", ["content_asset_id"])
    op.create_index("ix_growth_exec_tasks_version", "growth_execution_tasks", ["content_version_id"])
    op.create_index("ix_growth_exec_tasks_seo", "growth_execution_tasks", ["seo_optimization_task_id"])
    op.create_index("ix_growth_exec_tasks_campaign", "growth_execution_tasks", ["campaign_id"])
    op.create_index("ix_growth_exec_tasks_variant", "growth_execution_tasks", ["platform_variant_id"])

    op.create_table(
        "growth_execution_task_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_execution_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(20), nullable=True),
        sa.Column("to_status", sa.String(20), nullable=True),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_growth_exec_task_history_task",
        "growth_execution_task_history",
        ["task_id", "created_at"],
    )
    op.create_index(
        "ix_growth_exec_task_history_brand",
        "growth_execution_task_history",
        ["brand_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_growth_exec_task_history_brand", table_name="growth_execution_task_history")
    op.drop_index("ix_growth_exec_task_history_task", table_name="growth_execution_task_history")
    op.drop_table("growth_execution_task_history")

    op.drop_index("ix_growth_exec_tasks_variant", table_name="growth_execution_tasks")
    op.drop_index("ix_growth_exec_tasks_campaign", table_name="growth_execution_tasks")
    op.drop_index("ix_growth_exec_tasks_seo", table_name="growth_execution_tasks")
    op.drop_index("ix_growth_exec_tasks_version", table_name="growth_execution_tasks")
    op.drop_index("ix_growth_exec_tasks_asset", table_name="growth_execution_tasks")
    op.drop_index("ix_growth_exec_tasks_brand_type", table_name="growth_execution_tasks")
    op.drop_index("ix_growth_exec_tasks_owner_status", table_name="growth_execution_tasks")
    op.drop_index("ix_growth_exec_tasks_brand_due", table_name="growth_execution_tasks")
    op.drop_index("ix_growth_exec_tasks_plan_status", table_name="growth_execution_tasks")
    op.drop_index("ix_growth_exec_tasks_brand_status", table_name="growth_execution_tasks")
    op.drop_table("growth_execution_tasks")

    op.drop_index("ix_growth_exec_plan_history_brand", table_name="growth_execution_plan_history")
    op.drop_index("ix_growth_exec_plan_history_plan", table_name="growth_execution_plan_history")
    op.drop_table("growth_execution_plan_history")

    op.drop_index("uq_growth_exec_plans_decision_name", table_name="growth_execution_plans")
    op.drop_index("ix_growth_exec_plans_campaign", table_name="growth_execution_plans")
    op.drop_index("ix_growth_exec_plans_decision", table_name="growth_execution_plans")
    op.drop_index("ix_growth_exec_plans_brand_created", table_name="growth_execution_plans")
    op.drop_index("ix_growth_exec_plans_brand_due", table_name="growth_execution_plans")
    op.drop_index("ix_growth_exec_plans_brand_status", table_name="growth_execution_plans")
    op.drop_table("growth_execution_plans")
