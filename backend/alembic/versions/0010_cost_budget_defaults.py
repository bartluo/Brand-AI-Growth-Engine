"""M14.1 修复：cost_budgets 默认行 + Prompt Injection 检测器。

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-26
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # —— 给每个现有品牌灌一行默认预算（不限量，scope=brand）——
    op.execute("""
        INSERT INTO cost_budgets (brand_id, scope, scope_ref,
                                  daily_limit_usd, monthly_limit_usd, per_call_limit_usd,
                                  daily_used_usd, monthly_used_usd,
                                  is_active, status, alert_threshold_pct,
                                  created_at, updated_at)
        SELECT b.id, 'brand', b.id::text,
               NULL, NULL, NULL,
               0, 0,
               TRUE, 'active', 80,
               now(), now()
        FROM brands b
        WHERE NOT EXISTS (
            SELECT 1 FROM cost_budgets cb
            WHERE cb.brand_id = b.id AND cb.scope = 'brand'
        )
    """)


def downgrade() -> None:
    # 不删数据（默认行安全）
    pass
