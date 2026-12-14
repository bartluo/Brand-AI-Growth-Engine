"""P4-M09：多平台内容适配版本（主记录 + 不可变版本快照）。

Revision ID: 0015
Revises: 0014

内容：
1. content_platform_variants：内容 × 平台 唯一主记录，记录当前版本与审核状态；
2. content_platform_variant_versions：平台版本快照（来源原始版本、规则检查、审核状态），
   历史只读；修改只新增版本；
3. 索引：资产 / 品牌 / 平台 / 审核状态。
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "content_platform_variants",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("asset_id", UUID(as_uuid=True),
                  sa.ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brand_id", UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("platform", sa.String(40), nullable=False),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("review_status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("asset_id", "platform", name="uq_platform_variant_asset_platform"),
    )
    op.create_index("ix_cpv_asset_id", "content_platform_variants", ["asset_id"])
    op.create_index("ix_cpv_brand_id", "content_platform_variants", ["brand_id"])
    op.create_index("ix_cpv_platform", "content_platform_variants", ["platform"])
    op.create_index("ix_cpv_review_status", "content_platform_variants", ["review_status"])

    op.create_table(
        "content_platform_variant_versions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("variant_id", UUID(as_uuid=True),
                  sa.ForeignKey("content_platform_variants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("asset_id", UUID(as_uuid=True),
                  sa.ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brand_id", UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("platform", sa.String(40), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source_version", sa.Integer(), nullable=False),
        sa.Column("source_title", sa.String(300), nullable=False, server_default=""),
        sa.Column("adapted_title", sa.String(300), nullable=False, server_default=""),
        sa.Column("adapted_body", sa.Text(), nullable=False, server_default=""),
        sa.Column("adapted_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("platform_meta", JSONB, nullable=False, server_default="{}"),
        sa.Column("rule_check", JSONB, nullable=False, server_default="{}"),
        sa.Column("review_status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.String(120), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("change_note", sa.Text(), nullable=True),
        sa.Column("origin", sa.String(20), nullable=False, server_default="generated"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("variant_id", "version", name="uq_platform_variant_version"),
    )
    op.create_index("ix_cpvv_variant_id", "content_platform_variant_versions", ["variant_id"])
    op.create_index("ix_cpvv_asset_id", "content_platform_variant_versions", ["asset_id"])
    op.create_index("ix_cpvv_brand_id", "content_platform_variant_versions", ["brand_id"])
    op.create_index("ix_cpvv_platform", "content_platform_variant_versions", ["platform"])
    op.create_index("ix_cpvv_review_status", "content_platform_variant_versions", ["review_status"])


def downgrade() -> None:
    for name in ("ix_cpvv_review_status", "ix_cpvv_platform", "ix_cpvv_brand_id",
                 "ix_cpvv_asset_id", "ix_cpvv_variant_id"):
        op.drop_index(name, table_name="content_platform_variant_versions")
    op.drop_table("content_platform_variant_versions")

    for name in ("ix_cpv_review_status", "ix_cpv_platform", "ix_cpv_brand_id", "ix_cpv_asset_id"):
        op.drop_index(name, table_name="content_platform_variants")
    op.drop_table("content_platform_variants")
