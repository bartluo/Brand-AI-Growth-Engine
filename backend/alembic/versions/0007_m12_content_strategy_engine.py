"""M12 GEO 内容策略引擎：策略、集群、缺口、多平台版本、效果追踪。

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-26
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "content_strategies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("direction", sa.String(30), nullable=False, index=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("source", sa.String(30), nullable=False, server_default="brand_profile", index=True),
        sa.Column("target_audiences", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("keywords", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("priority", sa.Integer, nullable=False, server_default="3"),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned", index=True),
        sa.Column("coverage", sa.Integer, nullable=False, server_default="0"),
        sa.Column("related_topic_ids", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("evidence", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "content_clusters",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("product_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("products.id", ondelete="SET NULL"), index=True),
        sa.Column("cluster_type", sa.String(30), nullable=False, index=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("core_keywords", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("topic_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("covered_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("coverage_score", sa.Integer, nullable=False, server_default="0"),
        sa.Column("covered_refs", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("gaps", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "content_gaps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("cluster_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("content_clusters.id", ondelete="SET NULL"), index=True),
        sa.Column("strategy_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("content_strategies.id", ondelete="SET NULL"), index=True),
        sa.Column("gap_type", sa.String(40), nullable=False, index=True),
        sa.Column("problem", sa.Text, nullable=False),
        sa.Column("evidence", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("fix_direction", sa.Text, nullable=False, server_default=""),
        sa.Column("priority", sa.Integer, nullable=False, server_default="3"),
        sa.Column("expected_outcome", sa.Text, nullable=False, server_default=""),
        sa.Column("validation", sa.Text, nullable=False, server_default=""),
        sa.Column("source_modules", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("status", sa.String(20), nullable=False, server_default="open", index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "content_platform_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("asset_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("platform", sa.String(40), nullable=False, index=True),
        sa.Column("adapted_title", sa.String(300), nullable=False, server_default=""),
        sa.Column("adapted_body", sa.Text, nullable=False, server_default=""),
        sa.Column("adapted_summary", sa.Text, nullable=False, server_default=""),
        sa.Column("platform_meta", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("rule_check", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft", index=True),
        sa.Column("requires_manual_approval", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("approved_by", sa.String(120)),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("published_url", sa.Text),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "content_performance",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("asset_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("platform_version_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("content_platform_versions.id", ondelete="SET NULL"), index=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("platform", sa.String(40), nullable=False, index=True),
        sa.Column("url", sa.Text),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("access_data", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("access_data_status", sa.String(20), nullable=False, server_default="NOT_FETCHED", index=True),
        sa.Column("ai_test_summary", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("ai_test_status", sa.String(20), nullable=False, server_default="NOT_FETCHED", index=True),
        sa.Column("page_status", sa.String(20), nullable=False, server_default="unknown", index=True),
        sa.Column("page_checked_at", sa.DateTime(timezone=True)),
        sa.Column("update_records", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("last_checked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # 现有表加字段
    op.add_column("content_assets", sa.Column("canonical_url", sa.Text))
    op.add_column("content_assets", sa.Column("primary_platform", sa.String(40)))
    op.add_column("content_assets", sa.Column("performance_status", sa.String(20), nullable=False, server_default="NOT_FETCHED"))
    op.create_index("ix_content_assets_primary_platform", "content_assets", ["primary_platform"])
    op.create_index("ix_content_assets_performance_status", "content_assets", ["performance_status"])

    op.add_column("content_topics", sa.Column("cluster_type", sa.String(30)))
    op.add_column("content_topics", sa.Column("gap_covered", sa.Integer, nullable=False, server_default="0"))
    op.create_index("ix_content_topics_cluster_type", "content_topics", ["cluster_type"])


def downgrade() -> None:
    op.drop_index("ix_content_topics_cluster_type", table_name="content_topics")
    op.drop_column("content_topics", "gap_covered")
    op.drop_column("content_topics", "cluster_type")

    op.drop_index("ix_content_assets_performance_status", table_name="content_assets")
    op.drop_index("ix_content_assets_primary_platform", table_name="content_assets")
    op.drop_column("content_assets", "performance_status")
    op.drop_column("content_assets", "primary_platform")
    op.drop_column("content_assets", "canonical_url")

    op.drop_table("content_performance")
    op.drop_table("content_platform_versions")
    op.drop_table("content_gaps")
    op.drop_table("content_clusters")
    op.drop_table("content_strategies")
