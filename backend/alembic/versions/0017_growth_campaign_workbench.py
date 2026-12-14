"""P4-M11 增长活动与内容战役工作台。

Revision ID: 0017
Revises: 0016
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "growth_campaigns",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("campaign_type", sa.String(40), nullable=False, server_default="custom"),
        sa.Column("objective", sa.Text(), nullable=False, server_default=""),
        sa.Column("target_audience", sa.Text(), nullable=False, server_default=""),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Asia/Shanghai"),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("budget_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(10), nullable=True),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("planned_content_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("platforms", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("updated_by", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_growth_campaigns_brand_status", "growth_campaigns", ["brand_id", "status"])
    op.create_index("ix_growth_campaigns_brand_start", "growth_campaigns", ["brand_id", "start_at"])
    op.create_index("ix_growth_campaigns_type", "growth_campaigns", ["campaign_type"])

    op.create_table(
        "campaign_contents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_campaigns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("content_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_assets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("content_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("platform_variant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_platform_variants.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("platform_variant_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_platform_variant_versions.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("content_schedule_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_schedules.id", ondelete="SET NULL"), nullable=True),
        sa.Column("content_role", sa.String(30), nullable=False, server_default="primary"),
        sa.Column("planned_publish_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_campaign_contents_campaign", "campaign_contents", ["campaign_id"])
    op.create_index("ix_campaign_contents_brand_status", "campaign_contents", ["brand_id", "status"])
    op.create_index("ix_campaign_contents_asset", "campaign_contents", ["content_asset_id"])
    op.create_index("ix_campaign_contents_schedule", "campaign_contents", ["content_schedule_id"])

    op.create_table(
        "campaign_metrics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_campaigns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("metric_name", sa.String(120), nullable=False),
        sa.Column("metric_type", sa.String(50), nullable=False),
        sa.Column("target_value", sa.Numeric(18, 4), nullable=True),
        sa.Column("actual_value", sa.Numeric(18, 4), nullable=True),
        sa.Column("statistics_period", sa.String(80), nullable=True),
        sa.Column("source_kind", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("data_source", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("entered_by", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("supersedes_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("campaign_metrics.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_campaign_metrics_campaign_current", "campaign_metrics", ["campaign_id", "is_current"])
    op.create_index("ix_campaign_metrics_brand_type", "campaign_metrics", ["brand_id", "metric_type"])
    op.create_index("ix_campaign_metrics_supersedes", "campaign_metrics", ["supersedes_id"])

    op.create_table(
        "campaign_tracking_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_campaigns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("generated_url", sa.Text(), nullable=False),
        sa.Column("utm_source", sa.String(120), nullable=False),
        sa.Column("utm_medium", sa.String(120), nullable=False),
        sa.Column("utm_campaign", sa.String(200), nullable=False),
        sa.Column("utm_content", sa.String(200), nullable=True),
        sa.Column("utm_term", sa.String(200), nullable=True),
        sa.Column("content_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("platform", sa.String(40), nullable=True),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_campaign_tracking_links_campaign", "campaign_tracking_links", ["campaign_id"])
    op.create_index("ix_campaign_tracking_links_brand", "campaign_tracking_links", ["brand_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_campaign_tracking_links_brand", table_name="campaign_tracking_links")
    op.drop_index("ix_campaign_tracking_links_campaign", table_name="campaign_tracking_links")
    op.drop_table("campaign_tracking_links")
    op.drop_index("ix_campaign_metrics_supersedes", table_name="campaign_metrics")
    op.drop_index("ix_campaign_metrics_brand_type", table_name="campaign_metrics")
    op.drop_index("ix_campaign_metrics_campaign_current", table_name="campaign_metrics")
    op.drop_table("campaign_metrics")
    op.drop_index("ix_campaign_contents_schedule", table_name="campaign_contents")
    op.drop_index("ix_campaign_contents_asset", table_name="campaign_contents")
    op.drop_index("ix_campaign_contents_brand_status", table_name="campaign_contents")
    op.drop_index("ix_campaign_contents_campaign", table_name="campaign_contents")
    op.drop_table("campaign_contents")
    op.drop_index("ix_growth_campaigns_type", table_name="growth_campaigns")
    op.drop_index("ix_growth_campaigns_brand_start", table_name="growth_campaigns")
    op.drop_index("ix_growth_campaigns_brand_status", table_name="growth_campaigns")
    op.drop_table("growth_campaigns")
