"""P4-M13 SEO/GEO 内容优化任务与历史。

Revision ID: 0019
Revises: 0018
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

OPEN_STATUS_SQL = (
    "task_status IN ('suggested','pending_review','approved','version_created',"
    "'content_review','scheduled','published','monitoring')"
)


def upgrade() -> None:
    op.create_table(
        "seo_optimization_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("content_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_mapping_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analytics_page_mappings.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_page_url", sa.Text(), nullable=True),
        sa.Column("opportunity_type", sa.String(40), nullable=False),
        sa.Column("priority", sa.String(10), nullable=False, server_default="medium"),
        sa.Column("task_status", sa.String(30), nullable=False, server_default="suggested"),
        sa.Column("score", sa.Numeric(6, 2), nullable=True),
        sa.Column("score_breakdown", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("evidence_snapshot", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("baseline_metrics", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("date_from", sa.Date(), nullable=True),
        sa.Column("date_to", sa.Date(), nullable=True),
        sa.Column("source_connection_ids", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("source_data_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recommendation", sa.Text(), nullable=False, server_default=""),
        sa.Column("suggested_title", sa.String(300), nullable=True),
        sa.Column("suggested_keywords", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("suggested_outline", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("suggested_body", sa.Text(), nullable=True),
        sa.Column("geo_suggestions", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("unverified_flags", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("ai_generation_meta", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("baseline_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("baseline_version", sa.Integer(), nullable=True),
        sa.Column("resulting_content_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("resulting_version", sa.Integer(), nullable=True),
        sa.Column("version_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(120), nullable=True),
        sa.Column("assigned_to", sa.String(120), nullable=True),
        sa.Column("approved_by", sa.String(120), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_by", sa.String(120), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("close_reason", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_seo_tasks_brand_status", "seo_optimization_tasks", ["brand_id", "task_status"])
    op.create_index("ix_seo_tasks_brand_type", "seo_optimization_tasks", ["brand_id", "opportunity_type"])
    op.create_index("ix_seo_tasks_asset", "seo_optimization_tasks", ["content_asset_id"])
    op.create_index("ix_seo_tasks_priority", "seo_optimization_tasks", ["brand_id", "priority"])
    # 同一内容 + 同一机会类型只允许一个未完成任务
    op.create_index(
        "uq_seo_optimization_tasks_open",
        "seo_optimization_tasks",
        ["brand_id", "content_asset_id", "opportunity_type"],
        unique=True,
        postgresql_where=sa.text(OPEN_STATUS_SQL),
    )

    op.create_table(
        "seo_optimization_task_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("seo_optimization_tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(30), nullable=True),
        sa.Column("to_status", sa.String(30), nullable=True),
        sa.Column("actor", sa.String(120), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_seo_task_history_task", "seo_optimization_task_history", ["task_id", "created_at"])
    op.create_index("ix_seo_task_history_brand", "seo_optimization_task_history", ["brand_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_seo_task_history_brand", table_name="seo_optimization_task_history")
    op.drop_index("ix_seo_task_history_task", table_name="seo_optimization_task_history")
    op.drop_table("seo_optimization_task_history")

    op.drop_index("uq_seo_optimization_tasks_open", table_name="seo_optimization_tasks")
    op.drop_index("ix_seo_tasks_priority", table_name="seo_optimization_tasks")
    op.drop_index("ix_seo_tasks_asset", table_name="seo_optimization_tasks")
    op.drop_index("ix_seo_tasks_brand_type", table_name="seo_optimization_tasks")
    op.drop_index("ix_seo_tasks_brand_status", table_name="seo_optimization_tasks")
    op.drop_table("seo_optimization_tasks")
