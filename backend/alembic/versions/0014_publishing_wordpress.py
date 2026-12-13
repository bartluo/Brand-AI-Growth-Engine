"""P4-M07-WP1：WordPress 发布站点连接与发布记录。

Revision ID: 0014
Revises: 0013

内容：
1. publishing_connections：品牌维度站点连接，凭证只存密文 + 指纹；
2. publishing_records：发布记录（幂等键唯一），站点/内容删除时 SET NULL 保留历史；
3. 索引：品牌 + 状态、品牌 + 时间、幂等键唯一。
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "publishing_connections",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("platform", sa.String(30), nullable=False, server_default="wordpress"),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("site_url", sa.Text(), nullable=False),
        sa.Column("username", sa.String(200), nullable=False),
        sa.Column("credential_ciphertext", sa.Text(), nullable=True),
        sa.Column("credential_fingerprint", sa.String(64), nullable=True),
        sa.Column("credential_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("last_test_status", sa.String(20), nullable=False, server_default="unknown"),
        sa.Column("last_test_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_error", sa.Text(), nullable=True),
        sa.Column("default_publish_mode", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("brand_id", "site_url",
                            name="uq_publishing_connections_brand_site"),
    )
    op.create_index("ix_publishing_connections_brand_id", "publishing_connections", ["brand_id"])
    op.create_index("ix_publishing_connections_status", "publishing_connections", ["status"])
    op.create_index("ix_publishing_connections_brand_status", "publishing_connections",
                    ["brand_id", "status"])

    op.create_table(
        "publishing_records",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("content_asset_id", UUID(as_uuid=True),
                  sa.ForeignKey("content_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("content_version_id", UUID(as_uuid=True),
                  sa.ForeignKey("content_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("publishing_connection_id", UUID(as_uuid=True),
                  sa.ForeignKey("publishing_connections.id", ondelete="SET NULL"), nullable=True),
        sa.Column("platform", sa.String(30), nullable=False, server_default="wordpress"),
        sa.Column("publish_mode", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("external_post_id", sa.String(64), nullable=True),
        sa.Column("external_url", sa.Text(), nullable=True),
        sa.Column("external_slug", sa.String(300), nullable=True),
        sa.Column("publish_status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("job_id", sa.String(64), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(50), nullable=True),
        sa.Column("last_error_message", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_publishing_records_idempotency_key"),
    )
    op.create_index("ix_publishing_records_brand_id", "publishing_records", ["brand_id"])
    op.create_index("ix_publishing_records_content_asset_id", "publishing_records",
                    ["content_asset_id"])
    op.create_index("ix_publishing_records_publishing_connection_id", "publishing_records",
                    ["publishing_connection_id"])
    op.create_index("ix_publishing_records_publish_status", "publishing_records",
                    ["publish_status"])
    op.create_index("ix_publishing_records_brand_created", "publishing_records",
                    ["brand_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_publishing_records_brand_created", table_name="publishing_records")
    op.drop_index("ix_publishing_records_publish_status", table_name="publishing_records")
    op.drop_index("ix_publishing_records_publishing_connection_id", table_name="publishing_records")
    op.drop_index("ix_publishing_records_content_asset_id", table_name="publishing_records")
    op.drop_index("ix_publishing_records_brand_id", table_name="publishing_records")
    op.drop_table("publishing_records")

    op.drop_index("ix_publishing_connections_brand_status", table_name="publishing_connections")
    op.drop_index("ix_publishing_connections_status", table_name="publishing_connections")
    op.drop_index("ix_publishing_connections_brand_id", table_name="publishing_connections")
    op.drop_table("publishing_connections")
