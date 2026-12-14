"""P4-M15 增长表现分析与资源投入决策工作台。

Revision ID: 0021
Revises: 0020

新增：
- `campaign_spend_records`：真实投入事实（与活动计划预算严格区分）；
- `campaign_spend_history`：投入记录追加式审计历史（删除记录后历史仍可追溯）；
- `growth_decisions`：资源投入决策（含固化的 evidence_snapshot）；
- `growth_decision_history`：决策状态流转历史。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "campaign_spend_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "campaign_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_campaigns.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "content_asset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("content_assets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("spend_category", sa.String(30), nullable=False, server_default="other"),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(10), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_kind", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("source_reference", sa.String(300), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence_reference", sa.Text(), nullable=True),
        sa.Column("channel_source", sa.String(200), nullable=True),
        sa.Column("channel_medium", sa.String(200), nullable=True),
        sa.Column("channel_campaign", sa.String(200), nullable=True),
        sa.Column("recorded_by", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount >= 0", name="ck_campaign_spend_amount_non_negative"),
    )
    op.create_index("ix_campaign_spend_brand_time", "campaign_spend_records", ["brand_id", "occurred_at"])
    op.create_index("ix_campaign_spend_campaign_time", "campaign_spend_records", ["campaign_id", "occurred_at"])
    op.create_index("ix_campaign_spend_brand_category", "campaign_spend_records", ["brand_id", "spend_category"])
    op.create_index("ix_campaign_spend_asset", "campaign_spend_records", ["content_asset_id"])
    op.create_index(
        "ix_campaign_spend_channel",
        "campaign_spend_records",
        ["brand_id", "channel_source", "channel_medium"],
    )

    op.create_table(
        "campaign_spend_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "spend_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("campaign_spend_records.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "before_snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "after_snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_campaign_spend_history_brand", "campaign_spend_history", ["brand_id", "created_at"]
    )
    op.create_index(
        "ix_campaign_spend_history_spend", "campaign_spend_history", ["spend_id", "created_at"]
    )

    op.create_table(
        "growth_decisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("decision_type", sa.String(40), nullable=False),
        sa.Column("target_type", sa.String(20), nullable=False, server_default="brand"),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target_label", sa.String(300), nullable=False, server_default=""),
        sa.Column("recommendation", sa.Text(), nullable=False, server_default=""),
        sa.Column("priority", sa.String(10), nullable=False, server_default="medium"),
        sa.Column("confidence", sa.String(20), nullable=False, server_default="partial"),
        sa.Column(
            "evidence_snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("reasoning", sa.Text(), nullable=False, server_default=""),
        sa.Column("proposed_budget_change", sa.Numeric(14, 2), nullable=True),
        sa.Column("proposed_budget_currency", sa.String(10), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("decided_by", sa.String(120), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_growth_decisions_brand_status", "growth_decisions", ["brand_id", "status"])
    op.create_index("ix_growth_decisions_brand_type", "growth_decisions", ["brand_id", "decision_type"])
    op.create_index("ix_growth_decisions_brand_created", "growth_decisions", ["brand_id", "created_at"])
    op.create_index("ix_growth_decisions_target", "growth_decisions", ["target_type", "target_id"])

    op.create_table(
        "growth_decision_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "decision_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_decisions.id", ondelete="CASCADE"),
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
        "ix_growth_decision_history_decision", "growth_decision_history", ["decision_id", "created_at"]
    )
    op.create_index(
        "ix_growth_decision_history_brand", "growth_decision_history", ["brand_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_growth_decision_history_brand", table_name="growth_decision_history")
    op.drop_index("ix_growth_decision_history_decision", table_name="growth_decision_history")
    op.drop_table("growth_decision_history")

    op.drop_index("ix_growth_decisions_target", table_name="growth_decisions")
    op.drop_index("ix_growth_decisions_brand_created", table_name="growth_decisions")
    op.drop_index("ix_growth_decisions_brand_type", table_name="growth_decisions")
    op.drop_index("ix_growth_decisions_brand_status", table_name="growth_decisions")
    op.drop_table("growth_decisions")

    op.drop_index("ix_campaign_spend_history_spend", table_name="campaign_spend_history")
    op.drop_index("ix_campaign_spend_history_brand", table_name="campaign_spend_history")
    op.drop_table("campaign_spend_history")

    op.drop_index("ix_campaign_spend_channel", table_name="campaign_spend_records")
    op.drop_index("ix_campaign_spend_asset", table_name="campaign_spend_records")
    op.drop_index("ix_campaign_spend_brand_category", table_name="campaign_spend_records")
    op.drop_index("ix_campaign_spend_campaign_time", table_name="campaign_spend_records")
    op.drop_index("ix_campaign_spend_brand_time", table_name="campaign_spend_records")
    op.drop_table("campaign_spend_records")
