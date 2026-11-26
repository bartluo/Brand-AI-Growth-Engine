"""M10 主控 Agent：growth_tasks, agent_runs, approvals, task_logs

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-26
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("mode", sa.String(20), nullable=False, index=True),
        sa.Column("goal", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued", index=True),
        sa.Column("steps", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("results", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("error_detail", sa.Text),
        sa.Column("triggered_by", sa.String(40), nullable=False, server_default="manual"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "growth_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("category", sa.String(40), nullable=False, index=True),
        sa.Column("source_module", sa.String(40), nullable=False),
        sa.Column("source_ref", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("impact", sa.Integer, nullable=False, server_default="3"),
        sa.Column("confidence", sa.Integer, nullable=False, server_default="3"),
        sa.Column("urgency", sa.Integer, nullable=False, server_default="3"),
        sa.Column("effort", sa.Integer, nullable=False, server_default="3"),
        sa.Column("priority_score", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("score_reasons", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("suggested_action", sa.String(80), nullable=False),
        sa.Column("action_payload", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("requires_approval", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(20), nullable=False, server_default="open", index=True),
        sa.Column("assignee", sa.String(120)),
        sa.Column("due_date", sa.DateTime(timezone=True)),
        sa.Column("result_summary", sa.Text),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "approval_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("growth_tasks.id", ondelete="SET NULL"), index=True),
        sa.Column("action_type", sa.String(40), nullable=False),
        sa.Column("target_ref", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("payload", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending", index=True),
        sa.Column("reviewer", sa.String(120)),
        sa.Column("review_note", sa.Text),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "task_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("task_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("growth_tasks.id", ondelete="CASCADE"), index=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True),
        sa.Column("level", sa.String(10), nullable=False, server_default="info"),
        sa.Column("event", sa.String(80), nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("detail", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("task_logs")
    op.drop_table("approval_requests")
    op.drop_table("growth_tasks")
    op.drop_table("agent_runs")
