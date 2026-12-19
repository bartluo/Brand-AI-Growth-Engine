"""P4-M25 自动化执行基础设施可观测与故障恢复。

Revision ID: 0032
Revises: 0031

新增：
- `worker_heartbeats`：Worker 运行实例与心跳（实例唯一 + 状态/心跳索引）；
- `automation_recovery_actions`：人工恢复操作审计（追加式，每次操作一条记录）。

约束：
- 实例唯一：`uq_worker_heartbeats_instance`（instance_id），避免同一实例重复上报；
- 品牌隔离：`automation_recovery_actions.brand_id` 外键 brands RESTRICT；
- 时间字段统一带时区；不修改 0031 及更早历史迁移，不触碰业务实体表。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

_JSONB_OBJ = sa.text("'{}'::jsonb")


def upgrade() -> None:
    op.create_table(
        "worker_heartbeats",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("instance_id", sa.String(200), nullable=False),
        sa.Column("hostname", sa.String(200), nullable=False, server_default=""),
        sa.Column("pid", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("queue_name", sa.String(120), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "last_heartbeat_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("jobs_started", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("jobs_succeeded", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("jobs_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "uq_worker_heartbeats_instance", "worker_heartbeats", ["instance_id"], unique=True
    )
    op.create_index(
        "ix_worker_heartbeats_status_beat", "worker_heartbeats", ["status", "last_heartbeat_at"]
    )

    op.create_table(
        "automation_recovery_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("status_before", sa.String(40), nullable=True),
        sa.Column("status_after", sa.String(40), nullable=False),
        sa.Column("result", sa.String(20), nullable=False, server_default="succeeded"),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("operator_user_id", sa.String(120), nullable=True),
        sa.Column("trace_id", sa.String(120), nullable=True),
        sa.Column("detail", postgresql.JSONB(), nullable=False, server_default=_JSONB_OBJ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "ix_automation_recovery_actions_brand",
        "automation_recovery_actions",
        ["brand_id", "created_at"],
    )
    op.create_index(
        "ix_automation_recovery_actions_entity",
        "automation_recovery_actions",
        ["entity_type", "entity_id"],
    )
    op.create_index(
        "ix_automation_recovery_actions_trace", "automation_recovery_actions", ["trace_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_automation_recovery_actions_trace", table_name="automation_recovery_actions")
    op.drop_index("ix_automation_recovery_actions_entity", table_name="automation_recovery_actions")
    op.drop_index("ix_automation_recovery_actions_brand", table_name="automation_recovery_actions")
    op.drop_table("automation_recovery_actions")

    op.drop_index("ix_worker_heartbeats_status_beat", table_name="worker_heartbeats")
    op.drop_index("uq_worker_heartbeats_instance", table_name="worker_heartbeats")
    op.drop_table("worker_heartbeats")
