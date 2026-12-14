"""P4-M12 SEO/GEO 数据分析与搜索表现工作台。

Revision ID: 0018
Revises: 0017
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "analytics_connections",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("property_id", sa.String(300), nullable=False),
        sa.Column("property_name", sa.String(300), nullable=False, server_default=""),
        sa.Column("encrypted_credentials", sa.Text(), nullable=True),
        sa.Column("credential_fingerprint", sa.String(64), nullable=True),
        sa.Column("credential_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("connection_status", sa.String(30), nullable=False, server_default="pending_authorization"),
        sa.Column("oauth_state_hash", sa.String(64), nullable=True),
        sa.Column("oauth_state_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "brand_id", "provider", "property_id",
            name="uq_analytics_connections_brand_provider_property",
        ),
    )
    op.create_index("ix_analytics_connections_brand_id", "analytics_connections", ["brand_id"])
    op.create_index("ix_analytics_connections_brand_provider", "analytics_connections", ["brand_id", "provider"])
    op.create_index("ix_analytics_connections_status", "analytics_connections", ["connection_status"])
    op.create_index("ix_analytics_connections_oauth_state", "analytics_connections", ["oauth_state_hash"])

    op.create_table(
        "search_performance_daily",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analytics_connections.id", ondelete="SET NULL"), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("query", sa.String(500), nullable=False, server_default=""),
        sa.Column("page", sa.Text(), nullable=False, server_default=""),
        sa.Column("device", sa.String(30), nullable=False, server_default=""),
        sa.Column("country", sa.String(10), nullable=False, server_default=""),
        sa.Column("search_type", sa.String(20), nullable=False, server_default=""),
        sa.Column("clicks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("impressions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ctr", sa.Numeric(12, 8), nullable=False, server_default="0"),
        sa.Column("average_position", sa.Numeric(12, 4), nullable=False, server_default="0"),
        sa.Column("source", sa.String(40), nullable=False, server_default="google_search_console"),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "brand_id", "connection_id", "date", "query", "page",
            "device", "country", "search_type",
            name="uq_search_performance_daily_dim",
        ),
    )
    op.create_index("ix_search_perf_brand_date", "search_performance_daily", ["brand_id", "date"])
    op.create_index("ix_search_perf_brand_page", "search_performance_daily", ["brand_id", "page"])
    op.create_index("ix_search_perf_brand_query", "search_performance_daily", ["brand_id", "query"])
    op.create_index("ix_search_perf_connection_date", "search_performance_daily", ["connection_id", "date"])

    op.create_table(
        "web_analytics_daily",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analytics_connections.id", ondelete="SET NULL"), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("page_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("source", sa.String(200), nullable=False, server_default=""),
        sa.Column("medium", sa.String(200), nullable=False, server_default=""),
        sa.Column("device_category", sa.String(30), nullable=False, server_default=""),
        sa.Column("country", sa.String(10), nullable=False, server_default=""),
        sa.Column("sessions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_users", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("new_users", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("engaged_sessions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("engagement_rate", sa.Numeric(12, 8), nullable=False, server_default="0"),
        sa.Column("conversions", sa.Numeric(16, 4), nullable=False, server_default="0"),
        sa.Column("event_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("page_views", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider", sa.String(40), nullable=False, server_default="google_analytics_4"),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "brand_id", "connection_id", "date", "page_path", "source",
            "medium", "device_category", "country",
            name="uq_web_analytics_daily_dim",
        ),
    )
    op.create_index("ix_web_analytics_brand_date", "web_analytics_daily", ["brand_id", "date"])
    op.create_index("ix_web_analytics_brand_page", "web_analytics_daily", ["brand_id", "page_path"])
    op.create_index("ix_web_analytics_connection_date", "web_analytics_daily", ["connection_id", "date"])

    op.create_table(
        "analytics_sync_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("analytics_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("date_from", sa.Date(), nullable=False),
        sa.Column("date_to", sa.Date(), nullable=False),
        sa.Column("sync_status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rows_received", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rows_written", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(60), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("triggered_by", sa.String(120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_analytics_sync_jobs_brand_created", "analytics_sync_jobs", ["brand_id", "created_at"])
    op.create_index("ix_analytics_sync_jobs_connection_created", "analytics_sync_jobs", ["connection_id", "created_at"])
    op.create_index("ix_analytics_sync_jobs_status", "analytics_sync_jobs", ["sync_status"])

    op.create_table(
        "analytics_page_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("content_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content_version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("publishing_record_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("publishing_records.id", ondelete="SET NULL"), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("normalized_url", sa.String(1000), nullable=False),
        sa.Column("match_source", sa.String(30), nullable=False, server_default="manual"),
        sa.Column("match_status", sa.String(20), nullable=False, server_default="confirmed"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(120), nullable=True),
        sa.Column("confirmed_by", sa.String(120), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("brand_id", "normalized_url", name="uq_analytics_page_mappings_brand_url"),
    )
    op.create_index("ix_analytics_page_mappings_brand_id", "analytics_page_mappings", ["brand_id"])
    op.create_index("ix_analytics_page_mappings_asset", "analytics_page_mappings", ["content_asset_id"])
    op.create_index("ix_analytics_page_mappings_status", "analytics_page_mappings", ["brand_id", "match_status"])


def downgrade() -> None:
    op.drop_index("ix_analytics_page_mappings_status", table_name="analytics_page_mappings")
    op.drop_index("ix_analytics_page_mappings_asset", table_name="analytics_page_mappings")
    op.drop_index("ix_analytics_page_mappings_brand_id", table_name="analytics_page_mappings")
    op.drop_table("analytics_page_mappings")

    op.drop_index("ix_analytics_sync_jobs_status", table_name="analytics_sync_jobs")
    op.drop_index("ix_analytics_sync_jobs_connection_created", table_name="analytics_sync_jobs")
    op.drop_index("ix_analytics_sync_jobs_brand_created", table_name="analytics_sync_jobs")
    op.drop_table("analytics_sync_jobs")

    op.drop_index("ix_web_analytics_connection_date", table_name="web_analytics_daily")
    op.drop_index("ix_web_analytics_brand_page", table_name="web_analytics_daily")
    op.drop_index("ix_web_analytics_brand_date", table_name="web_analytics_daily")
    op.drop_table("web_analytics_daily")

    op.drop_index("ix_search_perf_connection_date", table_name="search_performance_daily")
    op.drop_index("ix_search_perf_brand_query", table_name="search_performance_daily")
    op.drop_index("ix_search_perf_brand_page", table_name="search_performance_daily")
    op.drop_index("ix_search_perf_brand_date", table_name="search_performance_daily")
    op.drop_table("search_performance_daily")

    op.drop_index("ix_analytics_connections_oauth_state", table_name="analytics_connections")
    op.drop_index("ix_analytics_connections_status", table_name="analytics_connections")
    op.drop_index("ix_analytics_connections_brand_provider", table_name="analytics_connections")
    op.drop_index("ix_analytics_connections_brand_id", table_name="analytics_connections")
    op.drop_table("analytics_connections")
