"""P4-M14 第一方行为追踪与转化归因。

Revision ID: 0020
Revises: 0019
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tracking_properties",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("property_name", sa.String(200), nullable=False),
        sa.Column("public_tracking_key", sa.String(64), nullable=False),
        sa.Column("tracking_status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("allowed_domains", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("configuration", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_by", sa.String(120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_unique_constraint(
        "uq_tracking_properties_public_key", "tracking_properties", ["public_tracking_key"]
    )
    op.create_index(
        "ix_tracking_properties_brand_status", "tracking_properties", ["brand_id", "tracking_status"]
    )

    op.create_table(
        "tracking_visitors",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False),
        sa.Column("property_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tracking_properties.id", ondelete="CASCADE"), nullable=False),
        sa.Column("visitor_id", sa.String(64), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_touch", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("consent_state", sa.String(20), nullable=False, server_default="unknown"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_unique_constraint(
        "uq_tracking_visitors_property_visitor", "tracking_visitors", ["property_id", "visitor_id"]
    )
    op.create_index("ix_tracking_visitors_brand_seen", "tracking_visitors", ["brand_id", "last_seen_at"])

    op.create_table(
        "tracking_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False),
        sa.Column("property_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tracking_properties.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("visitor_id", sa.String(64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("landing_page", sa.Text(), nullable=False, server_default=""),
        sa.Column("landing_referrer", sa.Text(), nullable=False, server_default=""),
        sa.Column("landing_referrer_host", sa.String(300), nullable=False, server_default=""),
        sa.Column("utm_source", sa.String(200), nullable=False, server_default=""),
        sa.Column("utm_medium", sa.String(200), nullable=False, server_default=""),
        sa.Column("utm_campaign", sa.String(200), nullable=False, server_default=""),
        sa.Column("utm_content", sa.String(200), nullable=False, server_default=""),
        sa.Column("utm_term", sa.String(200), nullable=False, server_default=""),
        sa.Column("first_touch", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_non_direct_touch", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_touch", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("page_views", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("events_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("conversion_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_unique_constraint(
        "uq_tracking_sessions_property_session", "tracking_sessions", ["property_id", "session_id"]
    )
    op.create_index("ix_tracking_sessions_brand_started", "tracking_sessions", ["brand_id", "started_at"])
    op.create_index("ix_tracking_sessions_brand_visitor", "tracking_sessions", ["brand_id", "visitor_id"])

    op.create_table(
        "tracking_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False),
        sa.Column("property_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tracking_properties.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_id", sa.String(64), nullable=False),
        sa.Column("event_name", sa.String(120), nullable=False),
        sa.Column("event_type", sa.String(20), nullable=False, server_default="custom"),
        sa.Column("visitor_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("session_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("event_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("page_url", sa.Text(), nullable=False, server_default=""),
        sa.Column("page_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("referrer", sa.Text(), nullable=False, server_default=""),
        sa.Column("referrer_host", sa.String(300), nullable=False, server_default=""),
        sa.Column("utm_source", sa.String(200), nullable=False, server_default=""),
        sa.Column("utm_medium", sa.String(200), nullable=False, server_default=""),
        sa.Column("utm_campaign", sa.String(200), nullable=False, server_default=""),
        sa.Column("utm_content", sa.String(200), nullable=False, server_default=""),
        sa.Column("utm_term", sa.String(200), nullable=False, server_default=""),
        sa.Column("content_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_campaigns.id", ondelete="SET NULL"), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("consent_state", sa.String(20), nullable=False, server_default="unknown"),
        sa.Column("is_conversion", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("conversion_value", sa.Numeric(18, 4), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_unique_constraint(
        "uq_tracking_events_property_event", "tracking_events", ["property_id", "event_id"]
    )
    op.create_index("ix_tracking_events_brand_time", "tracking_events", ["brand_id", "event_time"])
    op.create_index("ix_tracking_events_brand_name", "tracking_events", ["brand_id", "event_name"])
    op.create_index("ix_tracking_events_brand_session", "tracking_events", ["brand_id", "session_id"])
    op.create_index("ix_tracking_events_brand_visitor", "tracking_events", ["brand_id", "visitor_id"])
    op.create_index("ix_tracking_events_asset", "tracking_events", ["content_asset_id"])
    op.create_index("ix_tracking_events_campaign", "tracking_events", ["campaign_id"])

    op.create_table(
        "conversion_definitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_name", sa.String(120), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("conversion_type", sa.String(20), nullable=False, server_default="custom"),
        sa.Column("value_configuration", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.String(120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_unique_constraint(
        "uq_conversion_definitions_brand_event", "conversion_definitions", ["brand_id", "event_name"]
    )
    op.create_index(
        "ix_conversion_definitions_brand_active", "conversion_definitions", ["brand_id", "is_active"]
    )

    op.create_table(
        "conversion_attributions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversion_event_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("tracking_events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("visitor_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("session_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("content_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_campaigns.id", ondelete="SET NULL"), nullable=True),
        sa.Column("attribution_model", sa.String(30), nullable=False),
        sa.Column("attributed_source", sa.String(200), nullable=False, server_default=""),
        sa.Column("attributed_medium", sa.String(200), nullable=False, server_default=""),
        sa.Column("attributed_campaign", sa.String(200), nullable=False, server_default=""),
        sa.Column("attributed_content", sa.String(200), nullable=False, server_default=""),
        sa.Column("attributed_term", sa.String(200), nullable=False, server_default=""),
        sa.Column("attributed_value", sa.Numeric(18, 4), nullable=True),
        sa.Column("attribution_snapshot", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_unique_constraint(
        "uq_conversion_attributions_event_model",
        "conversion_attributions",
        ["conversion_event_id", "attribution_model"],
    )
    op.create_index(
        "ix_conversion_attributions_brand_model", "conversion_attributions", ["brand_id", "attribution_model"]
    )
    op.create_index(
        "ix_conversion_attributions_brand_source", "conversion_attributions", ["brand_id", "attributed_source"]
    )
    op.create_index("ix_conversion_attributions_asset", "conversion_attributions", ["content_asset_id"])
    op.create_index("ix_conversion_attributions_campaign", "conversion_attributions", ["campaign_id"])


def downgrade() -> None:
    op.drop_index("ix_conversion_attributions_campaign", table_name="conversion_attributions")
    op.drop_index("ix_conversion_attributions_asset", table_name="conversion_attributions")
    op.drop_index("ix_conversion_attributions_brand_source", table_name="conversion_attributions")
    op.drop_index("ix_conversion_attributions_brand_model", table_name="conversion_attributions")
    op.drop_constraint(
        "uq_conversion_attributions_event_model", "conversion_attributions", type_="unique"
    )
    op.drop_table("conversion_attributions")

    op.drop_index("ix_conversion_definitions_brand_active", table_name="conversion_definitions")
    op.drop_constraint("uq_conversion_definitions_brand_event", "conversion_definitions", type_="unique")
    op.drop_table("conversion_definitions")

    op.drop_index("ix_tracking_events_campaign", table_name="tracking_events")
    op.drop_index("ix_tracking_events_asset", table_name="tracking_events")
    op.drop_index("ix_tracking_events_brand_visitor", table_name="tracking_events")
    op.drop_index("ix_tracking_events_brand_session", table_name="tracking_events")
    op.drop_index("ix_tracking_events_brand_name", table_name="tracking_events")
    op.drop_index("ix_tracking_events_brand_time", table_name="tracking_events")
    op.drop_constraint("uq_tracking_events_property_event", "tracking_events", type_="unique")
    op.drop_table("tracking_events")

    op.drop_index("ix_tracking_sessions_brand_visitor", table_name="tracking_sessions")
    op.drop_index("ix_tracking_sessions_brand_started", table_name="tracking_sessions")
    op.drop_constraint("uq_tracking_sessions_property_session", "tracking_sessions", type_="unique")
    op.drop_table("tracking_sessions")

    op.drop_index("ix_tracking_visitors_brand_seen", table_name="tracking_visitors")
    op.drop_constraint("uq_tracking_visitors_property_visitor", "tracking_visitors", type_="unique")
    op.drop_table("tracking_visitors")

    op.drop_index("ix_tracking_properties_brand_status", table_name="tracking_properties")
    op.drop_constraint("uq_tracking_properties_public_key", "tracking_properties", type_="unique")
    op.drop_table("tracking_properties")
