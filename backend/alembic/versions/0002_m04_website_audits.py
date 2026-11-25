"""M04 官网技术诊断：website_audits, website_audit_pages

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-25
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "website_audits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("target_url", sa.Text, nullable=False),
        sa.Column("root_domain", sa.String(200), nullable=False, index=True),
        sa.Column("max_depth", sa.Integer, nullable=False, server_default="1"),
        sa.Column("max_pages", sa.Integer, nullable=False, server_default="10"),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued", index=True),
        sa.Column("score", sa.Numeric(5, 2)),
        sa.Column("score_breakdown", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("report", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("error_detail", sa.Text),
        sa.Column("adapter_version", sa.String(40), nullable=False, server_default="m04-v1"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "website_audit_pages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("audit_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("website_audits.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("depth", sa.Integer, nullable=False, server_default="0"),
        sa.Column("status_code", sa.Integer),
        sa.Column("title", sa.String(300)),
        sa.Column("meta_description", sa.Text),
        sa.Column("canonical", sa.Text),
        sa.Column("headings", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("json_ld_blocks", sa.Integer, nullable=False, server_default="0"),
        sa.Column("schema_types", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("internal_links", sa.Integer, nullable=False, server_default="0"),
        sa.Column("external_links", sa.Integer, nullable=False, server_default="0"),
        sa.Column("images_total", sa.Integer, nullable=False, server_default="0"),
        sa.Column("images_missing_alt", sa.Integer, nullable=False, server_default="0"),
        sa.Column("mobile_friendly", sa.Boolean),
        sa.Column("indexable", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("noindex_reason", sa.Text),
        sa.Column("content_hash", sa.String(64)),
        sa.Column("word_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("render_mode", sa.String(20), nullable=False, server_default="httpx"),
        sa.Column("findings", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_website_audit_pages_brand", "website_audit_pages", ["brand_id"])


def downgrade() -> None:
    op.drop_table("website_audit_pages")
    op.drop_table("website_audits")
