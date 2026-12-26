"""P4-M34 增长闭环端到端集成表。

Revision ID: 0042
Revises: 0041
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "growth_loop_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_type", sa.String(40), nullable=False),
        sa.Column("source_ref", sa.String(200), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True)),
        sa.Column("window_end", sa.DateTime(timezone=True)),
        sa.Column("evidence_refs", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("raw_payload", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("data_state", sa.String(20), nullable=False, server_default="available"),
        sa.Column("dedup_key", sa.String(200), nullable=False),
        sa.Column("actor", sa.String(80), nullable=False),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("brand_id", "dedup_key", name="uq_growth_loop_signal_dedup"),
        sa.UniqueConstraint("brand_id", "idempotency_key", name="uq_growth_loop_signal_idem"),
    )
    op.create_index("ix_growth_loop_signal_brand_observed", "growth_loop_signals", ["brand_id", "observed_at"])
    op.create_index("ix_growth_loop_signals_brand_id", "growth_loop_signals", ["brand_id"])
    op.create_index("ix_growth_loop_signals_data_state", "growth_loop_signals", ["data_state"])

    op.create_table(
        "growth_loop_flows",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("flow_code", sa.String(80), nullable=False),
        sa.Column("trace_id", sa.String(120), nullable=False, unique=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="draft"),
        sa.Column("current_step_key", sa.String(60)),
        sa.Column("signal_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_loop_signals.id", ondelete="RESTRICT")),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_decisions.id", ondelete="RESTRICT")),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_execution_plans.id", ondelete="RESTRICT")),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_execution_tasks.id", ondelete="RESTRICT")),
        sa.Column("content_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_assets.id", ondelete="RESTRICT")),
        sa.Column("content_version", sa.Integer()),
        sa.Column("publishing_record_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("publishing_records.id", ondelete="RESTRICT")),
        sa.Column("created_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("approved_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("created_by", sa.String(80), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("pause_reason", sa.Text()),
        sa.Column("error_code", sa.String(60)),
        sa.Column("error_message", sa.Text()),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("brand_id", "flow_code", name="uq_growth_loop_flow_code"),
        sa.UniqueConstraint("brand_id", "idempotency_key", name="uq_growth_loop_flow_idem"),
    )
    op.create_index("ix_growth_loop_flow_brand_status", "growth_loop_flows", ["brand_id", "status", "updated_at"])
    op.create_index("ix_growth_loop_flows_brand_id", "growth_loop_flows", ["brand_id"])
    op.create_index("ix_growth_loop_flows_status", "growth_loop_flows", ["status"])
    op.create_index("ix_growth_loop_flows_trace_id", "growth_loop_flows", ["trace_id"], unique=True)

    op.create_table(
        "growth_loop_flow_steps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("flow_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_loop_flows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_key", sa.String(60), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("step_name", sa.String(120), nullable=False),
        sa.Column("executor_kind", sa.String(20), nullable=False, server_default="service"),
        sa.Column("status", sa.String(30), nullable=False, server_default="pending"),
        sa.Column("correlation_id", sa.String(120), nullable=False),
        sa.Column("causation_id", sa.String(120)),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True)),
        sa.Column("lease_token", sa.String(80)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("fencing_token", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("worker_instance_id", sa.String(120)),
        sa.Column("input_ref", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("output_ref", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("error_code", sa.String(60)),
        sa.Column("error_message", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("flow_id", "step_key", name="uq_growth_loop_flow_step_key"),
    )
    op.create_index("ix_growth_loop_step_claim", "growth_loop_flow_steps", ["status", "next_retry_at", "lease_expires_at"])
    op.create_index("ix_growth_loop_flow_steps_brand_id", "growth_loop_flow_steps", ["brand_id"])
    op.create_index("ix_growth_loop_flow_steps_flow_id", "growth_loop_flow_steps", ["flow_id"])
    op.create_index("ix_growth_loop_flow_steps_status", "growth_loop_flow_steps", ["status"])

    op.create_table(
        "growth_loop_flow_audits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("flow_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_loop_flows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_loop_flow_steps.id", ondelete="SET NULL")),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("actor", sa.String(80), nullable=False),
        sa.Column("from_status", sa.String(30)),
        sa.Column("to_status", sa.String(30)),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("trace_id", sa.String(120), nullable=False),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("brand_id", "action", "idempotency_key", name="uq_growth_loop_audit_idem"),
    )
    op.create_index("ix_growth_loop_audit_flow", "growth_loop_flow_audits", ["flow_id", "created_at"])
    op.create_index("ix_growth_loop_flow_audits_brand_id", "growth_loop_flow_audits", ["brand_id"])

    op.create_table(
        "growth_loop_retests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("flow_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_loop_flows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_loop_flow_steps.id", ondelete="SET NULL")),
        sa.Column("signal_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_loop_signals.id", ondelete="RESTRICT")),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_decisions.id", ondelete="RESTRICT")),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_execution_plans.id", ondelete="RESTRICT")),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_execution_tasks.id", ondelete="RESTRICT")),
        sa.Column("content_asset_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("content_assets.id", ondelete="RESTRICT")),
        sa.Column("content_version", sa.Integer()),
        sa.Column("publishing_record_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("publishing_records.id", ondelete="RESTRICT")),
        sa.Column("before_window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("before_window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("after_window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("after_window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metric_definitions", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("before_metrics", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("after_metrics", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("sample_sizes", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("data_sources", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("missing_data", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("data_sufficiency", sa.String(30), nullable=False),
        sa.Column("outcome", sa.String(40), nullable=False),
        sa.Column("conclusion", sa.Text(), nullable=False, server_default=""),
        sa.Column("limitations", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("causality_boundary", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence_hash", sa.String(64), nullable=False),
        sa.Column("executed_by", sa.String(80), nullable=False),
        sa.Column("human_review_status", sa.String(30), nullable=False, server_default="pending_review"),
        sa.Column("reviewer", sa.String(80)),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_note", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("flow_id", name="uq_growth_loop_retest_flow"),
    )
    op.create_index("ix_growth_loop_retests_brand_id", "growth_loop_retests", ["brand_id"])
    op.create_index("ix_growth_loop_retests_outcome", "growth_loop_retests", ["outcome"])
    op.create_index("ix_growth_loop_retests_review", "growth_loop_retests", ["human_review_status"])

    op.create_table(
        "growth_loop_n8n_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("flow_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_loop_flows.id", ondelete="SET NULL")),
        sa.Column("step_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_loop_flow_steps.id", ondelete="SET NULL")),
        sa.Column("workflow_id", sa.String(120), nullable=False),
        sa.Column("execution_id", sa.String(160), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="received"),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("error_message", sa.Text()),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("brand_id", "workflow_id", "execution_id", name="uq_growth_loop_n8n_exec"),
        sa.UniqueConstraint("brand_id", "idempotency_key", name="uq_growth_loop_n8n_idem"),
    )
    op.create_index("ix_growth_loop_n8n_executions_brand_id", "growth_loop_n8n_executions", ["brand_id"])

    op.execute(
        """
        CREATE OR REPLACE FUNCTION guard_growth_loop_append_only() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'growth loop audit is append-only'
            USING ERRCODE = 'check_violation';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION guard_growth_loop_retest_immutable() RETURNS trigger AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'growth loop retest snapshot is immutable'
              USING ERRCODE = 'check_violation';
          END IF;
          IF NEW.brand_id IS DISTINCT FROM OLD.brand_id
             OR NEW.flow_id IS DISTINCT FROM OLD.flow_id
             OR NEW.before_window_start IS DISTINCT FROM OLD.before_window_start
             OR NEW.before_window_end IS DISTINCT FROM OLD.before_window_end
             OR NEW.after_window_start IS DISTINCT FROM OLD.after_window_start
             OR NEW.after_window_end IS DISTINCT FROM OLD.after_window_end
             OR NEW.metric_definitions IS DISTINCT FROM OLD.metric_definitions
             OR NEW.before_metrics IS DISTINCT FROM OLD.before_metrics
             OR NEW.after_metrics IS DISTINCT FROM OLD.after_metrics
             OR NEW.sample_sizes IS DISTINCT FROM OLD.sample_sizes
             OR NEW.data_sources IS DISTINCT FROM OLD.data_sources
             OR NEW.missing_data IS DISTINCT FROM OLD.missing_data
             OR NEW.data_sufficiency IS DISTINCT FROM OLD.data_sufficiency
             OR NEW.outcome IS DISTINCT FROM OLD.outcome
             OR NEW.conclusion IS DISTINCT FROM OLD.conclusion
             OR NEW.evidence_hash IS DISTINCT FROM OLD.evidence_hash
             OR NEW.executed_by IS DISTINCT FROM OLD.executed_by
          THEN
            RAISE EXCEPTION 'growth loop retest snapshot is immutable'
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_growth_loop_audit_append_only
        BEFORE UPDATE OR DELETE ON growth_loop_flow_audits
        FOR EACH ROW EXECUTE FUNCTION guard_growth_loop_append_only();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_growth_loop_retest_immutable
        BEFORE UPDATE OR DELETE ON growth_loop_retests
        FOR EACH ROW EXECUTE FUNCTION guard_growth_loop_retest_immutable();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_growth_loop_retest_immutable ON growth_loop_retests")
    op.execute("DROP TRIGGER IF EXISTS trg_growth_loop_audit_append_only ON growth_loop_flow_audits")
    op.execute("DROP FUNCTION IF EXISTS guard_growth_loop_retest_immutable()")
    op.execute("DROP FUNCTION IF EXISTS guard_growth_loop_append_only()")
    op.drop_table("growth_loop_n8n_executions")
    op.drop_table("growth_loop_retests")
    op.drop_table("growth_loop_flow_audits")
    op.drop_table("growth_loop_flow_steps")
    op.drop_table("growth_loop_flows")
    op.drop_table("growth_loop_signals")
