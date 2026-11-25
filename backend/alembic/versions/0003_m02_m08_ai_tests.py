"""M02/M08 AI 可见性与推荐测试：ai_platforms, query_questions, ai_test_runs, ai_test_results, citations

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-25
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_platforms",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("code", sa.String(40), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("vendor", sa.String(120)),
        sa.Column("adapter_key", sa.String(80), nullable=False),
        sa.Column("capabilities", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("configured", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "query_questions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("question_text", sa.Text, nullable=False),
        sa.Column("language", sa.String(10), nullable=False, server_default="zh-CN"),
        sa.Column("category", sa.String(30), nullable=False, index=True),
        sa.Column("context", sa.String(120)),
        sa.Column("frequency", sa.String(20), nullable=False, server_default="weekly"),
        sa.Column("priority", sa.SmallInteger, nullable=False, server_default="3"),
        sa.Column("is_template", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(20), nullable=False, server_default="active", index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "ai_test_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("platform_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("ai_platforms.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("test_type", sa.String(30), nullable=False, server_default="visibility"),
        sa.Column("trigger_type", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued", index=True),
        sa.Column("model_name", sa.String(150)),
        sa.Column("language", sa.String(10)),
        sa.Column("web_search", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("total_queries", sa.Integer, nullable=False, server_default="0"),
        sa.Column("succeeded_queries", sa.Integer, nullable=False, server_default="0"),
        sa.Column("failed_queries", sa.Integer, nullable=False, server_default="0"),
        sa.Column("config", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("metrics", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("error_summary", sa.Text),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "ai_test_results",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("run_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("ai_test_runs.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("question_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("query_questions.id", ondelete="SET NULL"), index=True),
        sa.Column("query_text", sa.Text, nullable=False),
        sa.Column("category", sa.String(30), index=True),
        sa.Column("language", sa.String(10)),
        sa.Column("mentioned", sa.Boolean, nullable=False, server_default=sa.false(), index=True),
        sa.Column("product_introduced", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("has_brand_link", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("cites_official_site", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("cites_third_party", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("describes_advantages", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("recommends_brand", sa.Boolean, nullable=False, server_default=sa.false(), index=True),
        sa.Column("has_error_info", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("competitor_recommended", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("recommendation_level", sa.SmallInteger, nullable=False, server_default="0", index=True),
        sa.Column("analysis", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("answer_excerpt", sa.Text),
        sa.Column("answer_hash", sa.String(64)),
        sa.Column("raw_response_ref", sa.Text),
        sa.Column("latency_ms", sa.Integer),
        sa.Column("token_usage", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("review_status", sa.String(20), nullable=False, server_default="auto", index=True),
        sa.Column("reviewer_note", sa.Text),
        sa.Column("reviewed_level", sa.SmallInteger),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "citations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("result_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("ai_test_results.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("source_url", sa.Text, nullable=False),
        sa.Column("source_domain", sa.String(200), nullable=False, index=True),
        sa.Column("title", sa.String(300)),
        sa.Column("citation_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("url_type", sa.String(30), nullable=False, server_default="other"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("citations")
    op.drop_table("ai_test_results")
    op.drop_table("ai_test_runs")
    op.drop_table("query_questions")
    op.drop_table("ai_platforms")
