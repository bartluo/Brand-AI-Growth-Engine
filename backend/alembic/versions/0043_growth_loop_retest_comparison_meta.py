"""P4-M34-R1：复测快照窗口归属与粒度限制元数据列。

Revision ID: 0043
Revises: 0042
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def _replace_guard(include_comparison_meta: bool) -> None:
    extra = "\n             OR NEW.comparison_meta IS DISTINCT FROM OLD.comparison_meta" if include_comparison_meta else ""
    op.execute(
        f"""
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
             OR NEW.metric_definitions IS DISTINCT FROM OLD.metric_definitions{extra}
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


def upgrade() -> None:
    op.add_column(
        "growth_loop_retests",
        sa.Column("comparison_meta", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    _replace_guard(True)


def downgrade() -> None:
    op.drop_column("growth_loop_retests", "comparison_meta")
    _replace_guard(False)
