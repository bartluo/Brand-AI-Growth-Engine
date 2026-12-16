"""P4-M18-R1 仿真生命周期状态字段。

修复规则生命周期状态与历史版本快照混用：仿真判定必须使用数据库当前 `rule.status`，
历史版本快照中的 `status` 只作为历史配置记录，不再参与判定。

本迁移只给 `growth_automation_simulations` 增加生命周期相关列并回填历史记录，
不修改 M17 任何既有表结构，不改变既有规则状态机，旧数据完全兼容。
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "growth_automation_simulations",
        sa.Column("lifecycle_mode", sa.String(length=20), nullable=False, server_default="active"),
    )
    op.add_column(
        "growth_automation_simulations",
        sa.Column("lifecycle_status", sa.String(length=20), nullable=False, server_default="active"),
    )
    op.add_column(
        "growth_automation_simulations",
        sa.Column(
            "candidate_matched_count", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "growth_automation_simulations",
        sa.Column("projected_task_count", sa.Integer(), nullable=False, server_default="0"),
    )

    # 回填历史记录：已完成的历史仿真沿用其原有 expected_task_count 作为预计任务数，
    # 生命周期状态按规则当前状态回填（历史快照不参与判定）。
    op.execute(
        """
        UPDATE growth_automation_simulations AS s
        SET lifecycle_status = COALESCE(r.status, 'active'),
            lifecycle_mode = CASE
                WHEN r.status = 'active' THEN 'active'
                WHEN r.status = 'draft' THEN 'candidate'
                ELSE 'blocked'
            END,
            projected_task_count = s.expected_task_count
        FROM growth_automation_rules AS r
        WHERE r.id = s.rule_id
        """
    )


def downgrade() -> None:
    op.drop_column("growth_automation_simulations", "projected_task_count")
    op.drop_column("growth_automation_simulations", "candidate_matched_count")
    op.drop_column("growth_automation_simulations", "lifecycle_status")
    op.drop_column("growth_automation_simulations", "lifecycle_mode")
