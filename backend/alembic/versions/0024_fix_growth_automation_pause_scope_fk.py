"""P4-M17-R1 修复暂停表 scope_id 外键。

背景：0023 中 `growth_automation_pauses.scope_id` 外键指向 brands.id，
但规则级暂停需要写入 rule_id，导致规则级暂停无法通过 API 创建。
本迁移仅删除该外键（上游按 scope 区分 scope_id 的语义），不改其他表。
"""
from __future__ import annotations

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "growth_automation_pauses_scope_id_fkey",
        "growth_automation_pauses",
        type_="foreignkey",
    )


def downgrade() -> None:
    op.create_foreign_key(
        "growth_automation_pauses_scope_id_fkey",
        "growth_automation_pauses",
        "brands",
        ["scope_id"],
        ["id"],
        ondelete="CASCADE",
    )
