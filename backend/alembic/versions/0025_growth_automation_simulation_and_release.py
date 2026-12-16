"""P4-M18 规则只读仿真与安全发布。

新增三张独立表（与真实运行实例、真实动作回执完全隔离）：
- `growth_automation_simulations`：仿真记录（含规则版本快照与输入快照）；
- `growth_automation_simulation_results`：逐条样本推演结果（非真实回执）；
- `growth_automation_rule_releases`：规则安全发布记录（人工授权 + 仿真凭据）。

本迁移只新增表与索引，不修改 M17 既有表结构，旧数据完全兼容。
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "growth_automation_simulations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column("rule_snapshot", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("input_snapshot", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("simulation_status", sa.String(length=20), nullable=False, server_default="running"),
        sa.Column("failure_reason", sa.Text()),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("matched_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unmatched_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expected_action_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expected_task_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("risk_level", sa.String(length=20), nullable=False, server_default="low"),
        sa.Column("risk_reasons", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(length=120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_growth_automation_simulations_brand_created",
        "growth_automation_simulations",
        ["brand_id", "created_at"],
    )
    op.create_index(
        "ix_growth_automation_simulations_rule_created",
        "growth_automation_simulations",
        ["rule_id", "created_at"],
    )
    op.create_index(
        "ix_growth_automation_simulations_brand_status",
        "growth_automation_simulations",
        ["brand_id", "simulation_status"],
    )

    op.create_table(
        "growth_automation_simulation_results",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "simulation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_simulations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("sample_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("event_snapshot", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("matched", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("reason_code", sa.String(length=60)),
        sa.Column("reason", sa.Text()),
        sa.Column("checks", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("planned_action", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("expected_task_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_growth_automation_simulation_results_sim",
        "growth_automation_simulation_results",
        ["simulation_id", "created_at"],
    )
    op.create_index(
        "ix_growth_automation_simulation_results_brand",
        "growth_automation_simulation_results",
        ["brand_id", "created_at"],
    )

    op.create_table(
        "growth_automation_rule_releases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column(
            "simulation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_simulations.id", ondelete="SET NULL"),
        ),
        sa.Column("simulation_rule_version", sa.Integer()),
        sa.Column("risk_level", sa.String(length=20), nullable=False, server_default="low"),
        sa.Column("risk_reasons", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("from_status", sa.String(length=20)),
        sa.Column("to_status", sa.String(length=20)),
        sa.Column("authorized", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("authorization_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("release_status", sa.String(length=30), nullable=False, server_default="released"),
        sa.Column("pause_snapshot", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("released_by", sa.String(length=120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_growth_automation_rule_releases_rule",
        "growth_automation_rule_releases",
        ["rule_id", "created_at"],
    )
    op.create_index(
        "ix_growth_automation_rule_releases_brand",
        "growth_automation_rule_releases",
        ["brand_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_growth_automation_rule_releases_brand", table_name="growth_automation_rule_releases")
    op.drop_index("ix_growth_automation_rule_releases_rule", table_name="growth_automation_rule_releases")
    op.drop_table("growth_automation_rule_releases")

    op.drop_index(
        "ix_growth_automation_simulation_results_brand",
        table_name="growth_automation_simulation_results",
    )
    op.drop_index(
        "ix_growth_automation_simulation_results_sim",
        table_name="growth_automation_simulation_results",
    )
    op.drop_table("growth_automation_simulation_results")

    op.drop_index("ix_growth_automation_simulations_brand_status", table_name="growth_automation_simulations")
    op.drop_index("ix_growth_automation_simulations_rule_created", table_name="growth_automation_simulations")
    op.drop_index("ix_growth_automation_simulations_brand_created", table_name="growth_automation_simulations")
    op.drop_table("growth_automation_simulations")
