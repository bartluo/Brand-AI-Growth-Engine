"""阶段 16.1.1：API Key brand_scope_mode 列 + 历史数据安全收敛。

Revision ID: 0013
Revises: 0012

内容：
1. api_keys 增加 brand_scope_mode 列（default restricted，可空列先加后回填）
2. 历史数据收敛策略：凡 scoped_brand_ids 非空 → restricted（保持显式品牌授权）；
   空列表历史 Key → restricted（由"组织内全部"收敛为"拒绝"，最小权限，不静默扩大）
3. 索引/约束无需新增
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. 加列（先可空，避免已有行约束失败）
    op.add_column("api_keys", sa.Column(
        "brand_scope_mode", sa.String(20), nullable=True,
    ))
    # 2. 历史数据回填：一律 restricted（安全收敛方向）
    conn = op.get_bind()
    conn.execute(sa.text(
        "UPDATE api_keys SET brand_scope_mode = 'restricted' WHERE brand_scope_mode IS NULL"
    ))
    # 3. 收紧非空约束
    op.alter_column("api_keys", "brand_scope_mode",
                    existing_type=sa.String(20), nullable=False,
                    server_default="restricted")


def downgrade() -> None:
    op.drop_column("api_keys", "brand_scope_mode")
