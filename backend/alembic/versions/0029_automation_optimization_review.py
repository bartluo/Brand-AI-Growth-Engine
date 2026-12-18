"""P4-M22 自动化优化建议实施验证与效果复盘。

Revision ID: 0029
Revises: 0028

新增：
- `automation_optimization_implementations`：建议人工实施记录（追加式，幂等，
  创建时不修改任何规则）；
- `automation_optimization_comparisons`：实施前后效果复盘快照（追加式，不覆盖历史）；
- `automation_optimization_review_decisions`：复盘人工决策历史（追加式）。

约束：
- 品牌隔离 + 外键完整性（brands / 规则 / 诊断 / 建议 RESTRICT）；
- 同一建议 + 同一规则只允许一条实施记录（唯一约束，防重复/冲突实施）；
- 复盘快照幂等：唯一约束 `uq_automation_optimization_comparison_window`
  （implementation_id + 实施前/后统计窗口），重复复盘返回既有快照；
- 合理索引：品牌+时间、规则+时间、实施+时间、品牌+复盘状态；
- 本迁移不触碰 0028 及更早的历史迁移。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "automation_optimization_implementations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "recommendation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_diagnostic_recommendations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "diagnostic_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_diagnostics.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_rules.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("diagnosis_type", sa.String(40), nullable=False),
        sa.Column("recommendation_type", sa.String(60), nullable=False),
        sa.Column("original_rule_version", sa.Integer(), nullable=False),
        sa.Column("implemented_rule_version", sa.Integer(), nullable=False),
        sa.Column(
            "version_evidence",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "implementation_status",
            sa.String(30),
            nullable=False,
            server_default="pending_verification",
        ),
        sa.Column("implemented_by", sa.String(120), nullable=False),
        sa.Column("implemented_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("implementation_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("measures", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "implementation_evidence",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "review_plan",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("observation_days", sa.Integer(), nullable=False, server_default="7"),
        sa.Column("baseline_window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("baseline_window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("after_window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("after_window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("offset_minutes", sa.Integer(), nullable=False, server_default="480"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "uq_automation_optimization_impl_reco_rule",
        "automation_optimization_implementations",
        ["recommendation_id", "rule_id"],
        unique=True,
    )
    op.create_index(
        "ix_automation_optimization_impl_brand_created",
        "automation_optimization_implementations",
        ["brand_id", "created_at"],
    )
    op.create_index(
        "ix_automation_optimization_impl_rule_created",
        "automation_optimization_implementations",
        ["rule_id", "created_at"],
    )

    op.create_table(
        "automation_optimization_comparisons",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "implementation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_optimization_implementations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("recommendation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("diagnostic_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rule_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("diagnosis_type", sa.String(40), nullable=False),
        sa.Column("original_rule_version", sa.Integer(), nullable=False),
        sa.Column("implemented_rule_version", sa.Integer(), nullable=False),
        sa.Column("baseline_window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("baseline_window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("after_window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("after_window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("offset_minutes", sa.Integer(), nullable=False, server_default="480"),
        sa.Column(
            "metric_definitions",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "metrics",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "sample_sizes",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("data_sufficiency", sa.String(20), nullable=False, server_default="sufficient"),
        sa.Column("insufficiency_reason", sa.Text(), nullable=True),
        sa.Column(
            "linked_record_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "not_computable_reasons",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "comparison_status",
            sa.String(30),
            nullable=False,
            server_default="pending_review",
        ),
        sa.Column("conclusion", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "thresholds",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "uq_automation_optimization_comparison_window",
        "automation_optimization_comparisons",
        [
            "implementation_id",
            "baseline_window_start",
            "baseline_window_end",
            "after_window_start",
            "after_window_end",
        ],
        unique=True,
    )
    op.create_index(
        "ix_automation_optimization_cmp_brand_created",
        "automation_optimization_comparisons",
        ["brand_id", "created_at"],
    )
    op.create_index(
        "ix_automation_optimization_cmp_impl_created",
        "automation_optimization_comparisons",
        ["implementation_id", "created_at"],
    )
    op.create_index(
        "ix_automation_optimization_cmp_brand_status",
        "automation_optimization_comparisons",
        ["brand_id", "comparison_status"],
    )

    op.create_table(
        "automation_optimization_review_decisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "implementation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_optimization_implementations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "comparison_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_optimization_comparisons.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("from_status", sa.String(30), nullable=True),
        sa.Column("to_status", sa.String(30), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "evidence",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_automation_optimization_review_impl_created",
        "automation_optimization_review_decisions",
        ["implementation_id", "created_at"],
    )
    op.create_index(
        "ix_automation_optimization_review_brand_created",
        "automation_optimization_review_decisions",
        ["brand_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_automation_optimization_review_brand_created",
        table_name="automation_optimization_review_decisions",
    )
    op.drop_index(
        "ix_automation_optimization_review_impl_created",
        table_name="automation_optimization_review_decisions",
    )
    op.drop_table("automation_optimization_review_decisions")

    op.drop_index(
        "ix_automation_optimization_cmp_brand_status",
        table_name="automation_optimization_comparisons",
    )
    op.drop_index(
        "ix_automation_optimization_cmp_impl_created",
        table_name="automation_optimization_comparisons",
    )
    op.drop_index(
        "ix_automation_optimization_cmp_brand_created",
        table_name="automation_optimization_comparisons",
    )
    op.drop_index(
        "uq_automation_optimization_comparison_window",
        table_name="automation_optimization_comparisons",
    )
    op.drop_table("automation_optimization_comparisons")

    op.drop_index(
        "ix_automation_optimization_impl_rule_created",
        table_name="automation_optimization_implementations",
    )
    op.drop_index(
        "ix_automation_optimization_impl_brand_created",
        table_name="automation_optimization_implementations",
    )
    op.drop_index(
        "uq_automation_optimization_impl_reco_rule",
        table_name="automation_optimization_implementations",
    )
    op.drop_table("automation_optimization_implementations")
