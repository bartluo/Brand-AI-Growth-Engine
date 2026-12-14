"""P4-M10：内容排期实体与 WordPress 平台版本溯源。

Revision ID: 0016
Revises: 0015

1. content_schedules：内容日历事实来源，保存时区、UTC 时间、状态机与执行结果；
2. publishing_records 增加 platform_variant_id / platform_variant_version，
   使平台版本定时发布可追溯到原始版本和平台版本快照；
3. 索引覆盖 brand_id + scheduled_at 与 brand_id + status。
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "content_schedules",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("content_asset_id", UUID(as_uuid=True),
                  sa.ForeignKey("content_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("content_version_id", UUID(as_uuid=True),
                  sa.ForeignKey("content_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("platform_variant_id", UUID(as_uuid=True),
                  sa.ForeignKey("content_platform_variants.id", ondelete="SET NULL"), nullable=True),
        sa.Column("platform_variant_version", sa.Integer(), nullable=True),
        sa.Column("platform_variant_version_id", UUID(as_uuid=True),
                  sa.ForeignKey("content_platform_variant_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("platform", sa.String(40), nullable=False),
        sa.Column("publishing_connection_id", UUID(as_uuid=True),
                  sa.ForeignKey("publishing_connections.id", ondelete="SET NULL"), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("schedule_status", sa.String(20), nullable=False, server_default="scheduled"),
        sa.Column("publish_mode", sa.String(20), nullable=False, server_default="publish"),
        sa.Column("publishing_record_id", UUID(as_uuid=True),
                  sa.ForeignKey("publishing_records.id", ondelete="SET NULL"), nullable=True),
        sa.Column("last_error_code", sa.String(50), nullable=True),
        sa.Column("last_error_message", sa.Text(), nullable=True),
        sa.Column("execution_attempt", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("claim_token", sa.String(80), nullable=True),
        sa.Column("worker_job_id", sa.String(80), nullable=True),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("updated_by", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_cs_brand_scheduled", "content_schedules", ["brand_id", "scheduled_at"])
    op.create_index("ix_cs_brand_status", "content_schedules", ["brand_id", "schedule_status"])
    op.create_index("ix_cs_platform_scheduled", "content_schedules", ["platform", "scheduled_at"])
    op.create_index("ix_cs_claim_token", "content_schedules", ["claim_token"])
    op.create_index("ix_content_schedules_schedule_status", "content_schedules", ["schedule_status"])

    op.add_column(
        "publishing_records",
        sa.Column("platform_variant_id", UUID(as_uuid=True),
                  sa.ForeignKey("content_platform_variants.id", ondelete="SET NULL"), nullable=True),
    )
    op.add_column("publishing_records", sa.Column("platform_variant_version", sa.Integer(), nullable=True))
    op.create_index("ix_publishing_records_variant", "publishing_records", ["platform_variant_id"])


def downgrade() -> None:
    op.drop_index("ix_publishing_records_variant", table_name="publishing_records")
    op.drop_column("publishing_records", "platform_variant_version")
    op.drop_column("publishing_records", "platform_variant_id")

    for name in (
        "ix_content_schedules_schedule_status",
        "ix_cs_claim_token",
        "ix_cs_platform_scheduled",
        "ix_cs_brand_status",
        "ix_cs_brand_scheduled",
    ):
        op.drop_index(name, table_name="content_schedules")
    op.drop_table("content_schedules")
