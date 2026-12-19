"""P4-M26 自动化执行端到端追踪与分布式故障恢复。

Revision ID: 0033
Revises: 0032

新增：
- `automation_trace_contexts`：业务触发建立的追踪上下文根（trace_id 唯一）；
- `automation_job_records`：每次 ARQ 入队尝试的持久化记录（ARQ Job ID 唯一）。

扩展现有执行模型（仅加列 + 索引，不复制业务表）：
- `growth_automation_events`：trace_id / correlation_id / causation_id（历史行 NULL）；
- `growth_automation_runs`：fencing_token（领取单调递增）/ trace_id / worker_instance_id。

历史兼容：
- 既有事件与运行实例的新列均为 NULL，默认 fencing_token=0；
- 缺失 trace_id 的历史记录在链路 API 中明确标记“历史链路不完整”，不伪造补齐。

约束：
- 不修改 0032 及更早历史迁移；
- `automation_job_records.arq_job_id` 唯一（仅非空生效），`enqueue_token` 唯一；
- 品牌隔离：两张新表 brand_id 外键 brands RESTRICT。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "automation_trace_contexts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("trace_id", sa.String(120), nullable=False),
        sa.Column("correlation_id", sa.String(120), nullable=True),
        sa.Column("causation_id", sa.String(120), nullable=True),
        sa.Column("outbox_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("business_entity_type", sa.String(60), nullable=True),
        sa.Column("business_entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(200), nullable=True),
        sa.Column("root_kind", sa.String(40), nullable=False, server_default="business_event"),
        sa.Column("root_reason", sa.String(200), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "uq_automation_trace_contexts_trace", "automation_trace_contexts", ["trace_id"], unique=True
    )
    op.create_index(
        "ix_automation_trace_contexts_brand",
        "automation_trace_contexts",
        ["brand_id", "created_at"],
    )
    op.create_index(
        "ix_automation_trace_contexts_event", "automation_trace_contexts", ["outbox_event_id"]
    )
    op.create_index(
        "ix_automation_trace_contexts_entity",
        "automation_trace_contexts",
        ["business_entity_type", "business_entity_id"],
    )

    op.create_table(
        "automation_job_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("trace_id", sa.String(120), nullable=False),
        sa.Column("correlation_id", sa.String(120), nullable=True),
        sa.Column("causation_id", sa.String(120), nullable=True),
        sa.Column("outbox_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("business_entity_type", sa.String(60), nullable=False),
        sa.Column("business_entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(200), nullable=True),
        sa.Column("job_name", sa.String(80), nullable=False),
        sa.Column("enqueue_token", sa.String(120), nullable=False),
        sa.Column("arq_job_id", sa.String(120), nullable=True),
        sa.Column("state", sa.String(30), nullable=False, server_default="pending"),
        sa.Column("attempt_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("job_try", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "replaces_job_record_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_job_records.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("worker_instance_id", sa.String(200), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("enqueued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "uq_automation_job_records_arq_job",
        "automation_job_records",
        ["arq_job_id"],
        unique=True,
        postgresql_where=sa.text("arq_job_id IS NOT NULL"),
    )
    op.create_index(
        "uq_automation_job_records_token",
        "automation_job_records",
        ["enqueue_token"],
        unique=True,
    )
    op.create_index(
        "ix_automation_job_records_trace", "automation_job_records", ["trace_id"]
    )
    op.create_index(
        "ix_automation_job_records_brand_state",
        "automation_job_records",
        ["brand_id", "state", "created_at"],
    )
    op.create_index(
        "ix_automation_job_records_entity",
        "automation_job_records",
        ["business_entity_type", "business_entity_id"],
    )
    op.create_index(
        "ix_automation_job_records_worker", "automation_job_records", ["worker_instance_id"]
    )

    # Outbox 事件：追踪字段（历史行保持 NULL）
    op.add_column(
        "growth_automation_events", sa.Column("trace_id", sa.String(120), nullable=True)
    )
    op.add_column(
        "growth_automation_events", sa.Column("correlation_id", sa.String(120), nullable=True)
    )
    op.add_column(
        "growth_automation_events", sa.Column("causation_id", sa.String(120), nullable=True)
    )
    op.create_index(
        "ix_growth_automation_events_trace", "growth_automation_events", ["trace_id"]
    )

    # 运行实例：fencing token + 追踪字段（历史行默认 0 / NULL）
    op.add_column(
        "growth_automation_runs",
        sa.Column("fencing_token", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "growth_automation_runs", sa.Column("trace_id", sa.String(120), nullable=True)
    )
    op.add_column(
        "growth_automation_runs", sa.Column("worker_instance_id", sa.String(200), nullable=True)
    )
    op.create_index(
        "ix_growth_automation_runs_trace", "growth_automation_runs", ["trace_id"]
    )

    # M24 巡检运行：追踪字段（历史行 NULL → 链路 API 标记未关联）
    op.add_column(
        "automation_governance_schedule_runs", sa.Column("trace_id", sa.String(120), nullable=True)
    )
    op.create_index(
        "ix_automation_governance_runs_trace",
        "automation_governance_schedule_runs",
        ["trace_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_automation_governance_runs_trace", table_name="automation_governance_schedule_runs"
    )
    op.drop_column("automation_governance_schedule_runs", "trace_id")

    op.drop_index("ix_growth_automation_runs_trace", table_name="growth_automation_runs")
    op.drop_column("growth_automation_runs", "worker_instance_id")
    op.drop_column("growth_automation_runs", "trace_id")
    op.drop_column("growth_automation_runs", "fencing_token")

    op.drop_index("ix_growth_automation_events_trace", table_name="growth_automation_events")
    op.drop_column("growth_automation_events", "causation_id")
    op.drop_column("growth_automation_events", "correlation_id")
    op.drop_column("growth_automation_events", "trace_id")

    op.drop_index("ix_automation_job_records_worker", table_name="automation_job_records")
    op.drop_index("ix_automation_job_records_entity", table_name="automation_job_records")
    op.drop_index("ix_automation_job_records_brand_state", table_name="automation_job_records")
    op.drop_index("ix_automation_job_records_trace", table_name="automation_job_records")
    op.drop_index("uq_automation_job_records_token", table_name="automation_job_records")
    op.drop_index("uq_automation_job_records_arq_job", table_name="automation_job_records")
    op.drop_table("automation_job_records")

    op.drop_index("ix_automation_trace_contexts_entity", table_name="automation_trace_contexts")
    op.drop_index("ix_automation_trace_contexts_event", table_name="automation_trace_contexts")
    op.drop_index("ix_automation_trace_contexts_brand", table_name="automation_trace_contexts")
    op.drop_index("uq_automation_trace_contexts_trace", table_name="automation_trace_contexts")
    op.drop_table("automation_trace_contexts")
