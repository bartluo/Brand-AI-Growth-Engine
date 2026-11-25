"""M05 GEO 内容工厂：content_topics, content_assets, content_versions

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-25
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "content_topics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("product_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("products.id", ondelete="SET NULL"), index=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("content_type", sa.String(40), nullable=False, index=True),
        sa.Column("target_audience", sa.Text, nullable=False),
        sa.Column("target_question", sa.Text, nullable=False),
        sa.Column("search_intent", sa.String(30), nullable=False, index=True),
        sa.Column("keywords", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("cluster", sa.String(120), index=True),
        sa.Column("outline", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("platform_suggestions", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("priority", sa.Integer, nullable=False, server_default="3"),
        sa.Column("priority_score", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("priority_reasons", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("expected_effect", sa.Text, nullable=False),
        sa.Column("planned_date", sa.Date),
        sa.Column("status", sa.String(20), nullable=False, server_default="planned", index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "content_assets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("topic_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("content_topics.id", ondelete="SET NULL"), index=True),
        sa.Column("product_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("products.id", ondelete="SET NULL"), index=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("content_type", sa.String(40), nullable=False, index=True),
        sa.Column("target_audience", sa.Text, nullable=False, server_default=""),
        sa.Column("target_question", sa.Text, nullable=False, server_default=""),
        sa.Column("keywords", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("outline", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("body", sa.Text, nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft", index=True),
        sa.Column("current_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("generation_meta", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("fact_check_report", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("quality_scores", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("reviewer_note", sa.Text),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "content_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("asset_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("outline", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("fact_check_report", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("quality_scores", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("change_note", sa.Text),
        sa.Column("created_by", sa.String(80), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("content_versions")
    op.drop_table("content_assets")
    op.drop_table("content_topics")
