"""P4-M21 自动化规则效果诊断与优化建议。

Revision ID: 0028
Revises: 0027

新增：
- `automation_diagnostics`：规则效果诊断结果（追加式，幂等，不覆盖历史）；
- `automation_diagnostic_recommendations`：优化建议（可解释，人工审核生命周期）；
- `automation_diagnostic_recommendation_reviews`：建议审核历史（追加式）。

约束：
- 品牌隔离 + 外键完整性（brands / growth_automation_rules RESTRICT）；
- 诊断幂等 + 不覆盖历史：唯一约束
  `uq_automation_diagnostics_rule_window`（rule_id, rule_version, diagnosis_type,
  window_start, window_end），重复诊断返回既有记录；
- 建议幂等：唯一约束 `uq_automation_diagnostic_recommendation_type`
  （diagnostic_id, recommendation_type）；
- 建议删除时审核历史级联清除（CASCADE）；
- 合理索引：品牌+时间、规则+时间、品牌+类型+结论、建议品牌+状态、审核历史等；
- 本迁移不触碰 0027 及更早的历史迁移。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "automation_diagnostics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_rules.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column("diagnosis_type", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False, server_default="info"),
        sa.Column("conclusion_status", sa.String(30), nullable=False),
        sa.Column("conclusion", sa.Text(), nullable=False),
        sa.Column(
            "evidence_summary",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "linked_record_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("data_sufficiency", sa.String(20), nullable=False, server_default="sufficient"),
        sa.Column("insufficiency_reason", sa.Text(), nullable=True),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("offset_minutes", sa.Integer(), nullable=False, server_default="480"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "uq_automation_diagnostics_rule_window",
        "automation_diagnostics",
        ["rule_id", "rule_version", "diagnosis_type", "window_start", "window_end"],
        unique=True,
    )
    op.create_index(
        "ix_automation_diagnostics_brand_created",
        "automation_diagnostics",
        ["brand_id", "created_at"],
    )
    op.create_index(
        "ix_automation_diagnostics_rule_created",
        "automation_diagnostics",
        ["rule_id", "created_at"],
    )
    op.create_index(
        "ix_automation_diagnostics_brand_status",
        "automation_diagnostics",
        ["brand_id", "diagnosis_type", "conclusion_status"],
    )

    op.create_table(
        "automation_diagnostic_recommendations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "diagnostic_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_diagnostics.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_rules.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column("recommendation_type", sa.String(60), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False, server_default="info"),
        sa.Column("problem", sa.Text(), nullable=False),
        sa.Column(
            "evidence",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("impact", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("risk_note", sa.Text(), nullable=False),
        sa.Column("data_sufficiency", sa.String(20), nullable=False, server_default="sufficient"),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending_review"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "uq_automation_diagnostic_recommendation_type",
        "automation_diagnostic_recommendations",
        ["diagnostic_id", "recommendation_type"],
        unique=True,
    )
    op.create_index(
        "ix_automation_diag_reco_brand_status_created",
        "automation_diagnostic_recommendations",
        ["brand_id", "status", "created_at"],
    )
    op.create_index(
        "ix_automation_diag_reco_rule_created",
        "automation_diagnostic_recommendations",
        ["rule_id", "created_at"],
    )

    op.create_table(
        "automation_diagnostic_recommendation_reviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "recommendation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_diagnostic_recommendations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("from_status", sa.String(20), nullable=True),
        sa.Column("to_status", sa.String(20), nullable=False),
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
        "ix_automation_diag_review_reco_created",
        "automation_diagnostic_recommendation_reviews",
        ["recommendation_id", "created_at"],
    )
    op.create_index(
        "ix_automation_diag_review_brand_created",
        "automation_diagnostic_recommendation_reviews",
        ["brand_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_automation_diag_review_brand_created",
        table_name="automation_diagnostic_recommendation_reviews",
    )
    op.drop_index(
        "ix_automation_diag_review_reco_created",
        table_name="automation_diagnostic_recommendation_reviews",
    )
    op.drop_table("automation_diagnostic_recommendation_reviews")

    op.drop_index(
        "ix_automation_diag_reco_rule_created",
        table_name="automation_diagnostic_recommendations",
    )
    op.drop_index(
        "ix_automation_diag_reco_brand_status_created",
        table_name="automation_diagnostic_recommendations",
    )
    op.drop_index(
        "uq_automation_diagnostic_recommendation_type",
        table_name="automation_diagnostic_recommendations",
    )
    op.drop_table("automation_diagnostic_recommendations")

    op.drop_index(
        "ix_automation_diagnostics_brand_status",
        table_name="automation_diagnostics",
    )
    op.drop_index(
        "ix_automation_diagnostics_rule_created",
        table_name="automation_diagnostics",
    )
    op.drop_index(
        "ix_automation_diagnostics_brand_created",
        table_name="automation_diagnostics",
    )
    op.drop_index(
        "uq_automation_diagnostics_rule_window",
        table_name="automation_diagnostics",
    )
    op.drop_table("automation_diagnostics")
