"""P4-M32 实验监控治理成效分析与人工优化建议。

revision `0040`：
- 新增 `growth_experiment_monitoring_governance_feedback`（异常人工复盘反馈，追加式审计）；
- 新增 `growth_experiment_monitoring_governance_reports`（不可变复盘报告快照）；
- 新增 `growth_experiment_monitoring_governance_recommendations`（人工决策建议）；
- 新增 `growth_experiment_monitoring_governance_recommendation_reviews`（建议生成/审核追加式审计）；
- 数据库触发器保护反馈、审核与报告快照不可覆盖/删除，建议证据不可改写；
- 不重复保存 M30/M31 既有记录，不修改 M28/M29 业务语义，不改 0001-0039 历史迁移。
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "growth_experiment_monitoring_governance_feedback",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("brand_id", _UUID, nullable=False),
        sa.Column("anomaly_id", _UUID, nullable=False),
        sa.Column("experiment_id", _UUID, nullable=False),
        sa.Column("feedback_type", sa.String(32), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("actor", sa.String(120), nullable=False, server_default="system"),
        sa.Column("correction_of_id", _UUID, nullable=True),
        sa.Column("payload", _JSONB, nullable=False, server_default="{}"),
        sa.Column("idempotency_key", sa.String(160), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="gemgf_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["anomaly_id"], ["growth_experiment_anomalies.id"], name="gemgf_anomaly_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["experiment_id"], ["growth_experiments.id"], name="gemgf_experiment_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["correction_of_id"], ["growth_experiment_monitoring_governance_feedback.id"], name="gemgf_correction_of_fkey", ondelete="RESTRICT"),
        sa.UniqueConstraint("brand_id", "idempotency_key", name="uq_monitoring_governance_feedback_idem"),
    )
    op.create_index("ix_monitoring_governance_feedback_brand_created", "growth_experiment_monitoring_governance_feedback", ["brand_id", "created_at"])
    op.create_index("ix_monitoring_governance_feedback_anomaly", "growth_experiment_monitoring_governance_feedback", ["anomaly_id", "created_at"])

    op.create_table(
        "growth_experiment_monitoring_governance_reports",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("brand_id", _UUID, nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("generated_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("data_scope", _JSONB, nullable=False, server_default="{}"),
        sa.Column("definitions", _JSONB, nullable=False, server_default="{}"),
        sa.Column("snapshot", _JSONB, nullable=False, server_default="{}"),
        sa.Column("idempotency_key", sa.String(160), nullable=True),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="gemgr_brand_id_fkey", ondelete="RESTRICT"),
        sa.UniqueConstraint("brand_id", "idempotency_key", name="uq_monitoring_governance_report_idem"),
    )
    op.create_index("ix_monitoring_governance_report_brand_created", "growth_experiment_monitoring_governance_reports", ["brand_id", "generated_at"])
    op.create_index("ix_monitoring_governance_report_window", "growth_experiment_monitoring_governance_reports", ["brand_id", "window_start", "window_end"])

    op.create_table(
        "growth_experiment_monitoring_governance_recommendations",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("brand_id", _UUID, nullable=False),
        sa.Column("recommendation_type", sa.String(64), nullable=False),
        sa.Column("strategy_id", sa.String(64), nullable=True),
        sa.Column("strategy_version", sa.Integer(), nullable=True),
        sa.Column("policy_version_id", _UUID, nullable=True),
        sa.Column("anomaly_type", sa.String(40), nullable=True),
        sa.Column("rule_code", sa.String(60), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence", _JSONB, nullable=False, server_default="{}"),
        sa.Column("data_sufficiency", sa.String(24), nullable=False, server_default="insufficient_data"),
        sa.Column("risks_and_limits", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending_review"),
        sa.Column("evidence_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="gemgre_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["policy_version_id"], ["growth_experiment_monitoring_policy_versions.id"], name="gemgre_policy_version_fkey", ondelete="SET NULL"),
        sa.UniqueConstraint("brand_id", "evidence_fingerprint", name="uq_monitoring_governance_recommendation_fp"),
    )
    op.create_index("ix_monitoring_governance_recommendation_brand_status", "growth_experiment_monitoring_governance_recommendations", ["brand_id", "status", "created_at"])
    op.create_index("ix_monitoring_governance_recommendation_version", "growth_experiment_monitoring_governance_recommendations", ["brand_id", "strategy_id", "strategy_version"])

    op.create_table(
        "growth_experiment_monitoring_governance_recommendation_reviews",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("brand_id", _UUID, nullable=False),
        sa.Column("recommendation_id", _UUID, nullable=True),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(24), nullable=True),
        sa.Column("to_status", sa.String(24), nullable=True),
        sa.Column("actor", sa.String(120), nullable=False, server_default="system"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", _JSONB, nullable=False, server_default="{}"),
        sa.Column("idempotency_key", sa.String(160), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="gemgrr_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["recommendation_id"], ["growth_experiment_monitoring_governance_recommendations.id"], name="gemgrr_recommendation_id_fkey", ondelete="CASCADE"),
        sa.UniqueConstraint("brand_id", "action", "idempotency_key", name="uq_monitoring_governance_review_idem"),
    )
    op.create_index("ix_monitoring_governance_review_recommendation", "growth_experiment_monitoring_governance_recommendation_reviews", ["recommendation_id", "created_at"])
    op.create_index("ix_monitoring_governance_review_brand_created", "growth_experiment_monitoring_governance_recommendation_reviews", ["brand_id", "created_at"])

    # 追加式审计与不可变报告快照的数据库级守护
    op.execute(
        """
        CREATE OR REPLACE FUNCTION guard_monitoring_governance_append_only() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'monitoring governance audit records are append-only'
            USING ERRCODE = 'check_violation';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    for table in (
        "growth_experiment_monitoring_governance_feedback",
        "growth_experiment_monitoring_governance_reports",
        "growth_experiment_monitoring_governance_recommendation_reviews",
    ):
        op.execute(
            f"""
            CREATE TRIGGER trg_guard_{table}_append_only
              BEFORE UPDATE OR DELETE ON {table}
              FOR EACH ROW EXECUTE FUNCTION guard_monitoring_governance_append_only();
            """
        )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION guard_monitoring_governance_recommendation() RETURNS trigger AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'monitoring governance recommendations cannot be deleted'
              USING ERRCODE = 'check_violation';
          END IF;
          IF NEW.brand_id IS DISTINCT FROM OLD.brand_id
             OR NEW.recommendation_type IS DISTINCT FROM OLD.recommendation_type
             OR NEW.strategy_id IS DISTINCT FROM OLD.strategy_id
             OR NEW.strategy_version IS DISTINCT FROM OLD.strategy_version
             OR NEW.policy_version_id IS DISTINCT FROM OLD.policy_version_id
             OR NEW.anomaly_type IS DISTINCT FROM OLD.anomaly_type
             OR NEW.rule_code IS DISTINCT FROM OLD.rule_code
             OR NEW.title IS DISTINCT FROM OLD.title
             OR NEW.rationale IS DISTINCT FROM OLD.rationale
             OR NEW.evidence IS DISTINCT FROM OLD.evidence
             OR NEW.data_sufficiency IS DISTINCT FROM OLD.data_sufficiency
             OR NEW.risks_and_limits IS DISTINCT FROM OLD.risks_and_limits
             OR NEW.evidence_fingerprint IS DISTINCT FROM OLD.evidence_fingerprint
             OR NEW.created_by IS DISTINCT FROM OLD.created_by
             OR NEW.created_at IS DISTINCT FROM OLD.created_at
          THEN
            RAISE EXCEPTION 'monitoring governance recommendation evidence is immutable'
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_guard_monitoring_governance_recommendation
          BEFORE UPDATE OR DELETE ON growth_experiment_monitoring_governance_recommendations
          FOR EACH ROW EXECUTE FUNCTION guard_monitoring_governance_recommendation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_guard_monitoring_governance_recommendation ON growth_experiment_monitoring_governance_recommendations")
    op.execute("DROP FUNCTION IF EXISTS guard_monitoring_governance_recommendation()")
    for table in (
        "growth_experiment_monitoring_governance_feedback",
        "growth_experiment_monitoring_governance_reports",
        "growth_experiment_monitoring_governance_recommendation_reviews",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS trg_guard_{table}_append_only ON {table}")
    op.execute("DROP FUNCTION IF EXISTS guard_monitoring_governance_append_only()")

    op.drop_index("ix_monitoring_governance_review_brand_created", table_name="growth_experiment_monitoring_governance_recommendation_reviews")
    op.drop_index("ix_monitoring_governance_review_recommendation", table_name="growth_experiment_monitoring_governance_recommendation_reviews")
    op.drop_table("growth_experiment_monitoring_governance_recommendation_reviews")

    op.drop_index("ix_monitoring_governance_recommendation_version", table_name="growth_experiment_monitoring_governance_recommendations")
    op.drop_index("ix_monitoring_governance_recommendation_brand_status", table_name="growth_experiment_monitoring_governance_recommendations")
    op.drop_table("growth_experiment_monitoring_governance_recommendations")

    op.drop_index("ix_monitoring_governance_report_window", table_name="growth_experiment_monitoring_governance_reports")
    op.drop_index("ix_monitoring_governance_report_brand_created", table_name="growth_experiment_monitoring_governance_reports")
    op.drop_table("growth_experiment_monitoring_governance_reports")

    op.drop_index("ix_monitoring_governance_feedback_anomaly", table_name="growth_experiment_monitoring_governance_feedback")
    op.drop_index("ix_monitoring_governance_feedback_brand_created", table_name="growth_experiment_monitoring_governance_feedback")
    op.drop_table("growth_experiment_monitoring_governance_feedback")
