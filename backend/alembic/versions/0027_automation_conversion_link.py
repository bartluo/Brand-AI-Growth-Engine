"""P4-M20 自动化运行与业务转化显式关联。

Revision ID: 0027
Revises: 0026

新增：
- `automation_conversion_links`：自动化运行 ↔ 转化归因的显式关联表。

约束：
- 同品牌隔离 + 外键完整性；
- 唯一约束 `uq_automation_conversion_run_attribution`（同一运行对同一转化只关联一次，幂等）；
- 转化归因/转化事件外键 `ondelete=CASCADE`（访客删除、转化删除时关联自动清除）；
- 转化定义外键 `ondelete=SET NULL`（定义删除不遗留失效关联）；
- 本迁移不触碰 0026 及更早的历史迁移。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "automation_conversion_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "automation_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("growth_automation_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "conversion_attribution_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversion_attributions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "conversion_event_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tracking_events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "conversion_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversion_definitions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("link_type", sa.String(40), nullable=False),
        sa.Column(
            "evidence",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("evidence_source", sa.String(300), nullable=False, server_default=""),
        sa.Column("is_valid", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "uq_automation_conversion_run_attribution",
        "automation_conversion_links",
        ["automation_run_id", "conversion_attribution_id"],
        unique=True,
    )
    op.create_index(
        "ix_automation_conversion_brand_created",
        "automation_conversion_links",
        ["brand_id", "created_at"],
    )
    op.create_index(
        "ix_automation_conversion_run",
        "automation_conversion_links",
        ["automation_run_id"],
    )
    op.create_index(
        "ix_automation_conversion_attribution",
        "automation_conversion_links",
        ["conversion_attribution_id"],
    )
    op.create_index(
        "ix_automation_conversion_event",
        "automation_conversion_links",
        ["conversion_event_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_automation_conversion_event", table_name="automation_conversion_links")
    op.drop_index("ix_automation_conversion_attribution", table_name="automation_conversion_links")
    op.drop_index("ix_automation_conversion_run", table_name="automation_conversion_links")
    op.drop_index("ix_automation_conversion_brand_created", table_name="automation_conversion_links")
    op.drop_index("uq_automation_conversion_run_attribution", table_name="automation_conversion_links")
    op.drop_table("automation_conversion_links")
