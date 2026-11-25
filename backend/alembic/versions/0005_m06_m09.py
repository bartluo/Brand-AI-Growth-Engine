"""M06 权威信源 + M09 竞品情报

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-25
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "authority_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("product_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("products.id", ondelete="SET NULL"), index=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("domain", sa.String(200), nullable=False, index=True),
        sa.Column("source_type", sa.String(30), nullable=False, index=True),
        sa.Column("trust_level", sa.Numeric(4, 3), nullable=False, server_default="0.5"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active", index=True),
        sa.Column("notes", sa.Text),
        sa.Column("last_mentioned", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("last_product_mentioned", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("last_has_brand_link", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("last_fact_consistent", sa.Boolean),
        sa.Column("last_status_code", sa.Integer),
        sa.Column("last_checked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "source_checks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("source_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("authority_sources.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("status_code", sa.Integer),
        sa.Column("page_alive", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("mentioned", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("product_mentioned", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("has_brand_link", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("fact_consistent", sa.Boolean),
        sa.Column("evidence", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("error_detail", sa.Text),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "competitors",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("website_url", sa.Text),
        sa.Column("positioning", sa.Text),
        sa.Column("target_users", sa.Text),
        sa.Column("products", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("pricing", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("features", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("content_themes", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("public_sources", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("notes", sa.Text),
        sa.Column("status", sa.String(20), nullable=False, server_default="active", index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "competitor_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("competitor_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("competitors.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("data", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("change_summary", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("competitor_snapshots")
    op.drop_table("competitors")
    op.drop_table("source_checks")
    op.drop_table("authority_sources")
