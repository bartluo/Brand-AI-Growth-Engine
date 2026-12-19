"""P4-M26 定点修复：追踪表品牌外键改为随品牌级联删除。

Revision ID: 0034
Revises: 0033

原因：`automation_trace_contexts` / `automation_job_records` 属于**观测数据**，
不应阻止业务侧删除品牌（M17–M25 既有品牌删除流程在 RESTRICT 下被阻塞）。
追踪记录不承载业务结果，品牌删除后其追踪数据一并失效即可。

约束：
- 不修改 0033 历史迁移，仅在其后新增修订；
- 保持 Alembic 单一 head。
"""
from __future__ import annotations

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

_TABLES = ("automation_trace_contexts", "automation_job_records")


def upgrade() -> None:
    for table in _TABLES:
        op.drop_constraint(f"{table}_brand_id_fkey", table, type_="foreignkey")
        op.create_foreign_key(
            f"{table}_brand_id_fkey",
            table,
            "brands",
            ["brand_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    for table in _TABLES:
        op.drop_constraint(f"{table}_brand_id_fkey", table, type_="foreignkey")
        op.create_foreign_key(
            f"{table}_brand_id_fkey",
            table,
            "brands",
            ["brand_id"],
            ["id"],
            ondelete="RESTRICT",
        )
