"""P4-M33 治理建议实施追踪与效果复验。

revision `0041`：
- 新增 `growth_experiment_monitoring_governance_implementations`（实施证据记录）；
- 新增 `growth_experiment_monitoring_governance_implementation_audits`（追加式实施审计）；
- 新增 `growth_experiment_monitoring_governance_verifications`（不可变复验快照）；
- 新增 `growth_experiment_monitoring_governance_verification_reviews`（追加式人工复核审计）；
- 数据库触发器保护实施证据不可静默覆盖、复验快照与全部审计不可更新/删除；
- 不修改 M30/M31/M32 历史迁移及既有业务语义。
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None

_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.create_table(
        "growth_experiment_monitoring_governance_implementations",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("brand_id", _UUID, nullable=False),
        sa.Column("recommendation_id", _UUID, nullable=False),
        sa.Column("implementation_code", sa.String(64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("owner_actor", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("policy_id", _UUID, nullable=True),
        sa.Column("before_policy_version_id", _UUID, nullable=True),
        sa.Column("before_version", sa.Integer(), nullable=True),
        sa.Column("after_policy_version_id", _UUID, nullable=True),
        sa.Column("after_version", sa.Integer(), nullable=True),
        sa.Column("publish_audit_id", _UUID, nullable=True),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="planned"),
        sa.Column("evidence_status", sa.String(24), nullable=False, server_default="incomplete"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", _JSONB, nullable=False, server_default="{}"),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="gemgi_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["recommendation_id"],
            ["growth_experiment_monitoring_governance_recommendations.id"],
            name="gemgi_recommendation_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"], ["growth_experiment_monitoring_policies.id"], name="gemgi_policy_id_fkey", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["before_policy_version_id"],
            ["growth_experiment_monitoring_policy_versions.id"],
            name="gemgi_before_version_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["after_policy_version_id"],
            ["growth_experiment_monitoring_policy_versions.id"],
            name="gemgi_after_version_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["publish_audit_id"],
            ["growth_experiment_monitoring_policy_audits.id"],
            name="gemgi_publish_audit_fkey",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("brand_id", "implementation_code", name="uq_monitoring_implementation_brand_code"),
        sa.UniqueConstraint("brand_id", "idempotency_key", name="uq_monitoring_implementation_idem"),
    )
    op.create_index("ix_monitoring_implementation_brand_created", "growth_experiment_monitoring_governance_implementations", ["brand_id", "created_at"])
    op.create_index("ix_monitoring_implementation_recommendation", "growth_experiment_monitoring_governance_implementations", ["recommendation_id", "created_at"])
    op.create_index("ix_monitoring_implementation_status", "growth_experiment_monitoring_governance_implementations", ["brand_id", "status", "created_at"])

    op.create_table(
        "growth_experiment_monitoring_governance_implementation_audits",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("brand_id", _UUID, nullable=False),
        sa.Column("implementation_id", _UUID, nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(24), nullable=True),
        sa.Column("to_status", sa.String(24), nullable=True),
        sa.Column("actor", sa.String(120), nullable=False, server_default="system"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", _JSONB, nullable=False, server_default="{}"),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="gemgia_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["implementation_id"],
            ["growth_experiment_monitoring_governance_implementations.id"],
            name="gemgia_implementation_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("brand_id", "action", "idempotency_key", name="uq_monitoring_implementation_audit_idem"),
    )
    op.create_index("ix_monitoring_implementation_audit_record", "growth_experiment_monitoring_governance_implementation_audits", ["implementation_id", "created_at"])
    op.create_index("ix_monitoring_implementation_audit_brand", "growth_experiment_monitoring_governance_implementation_audits", ["brand_id", "created_at"])

    op.create_table(
        "growth_experiment_monitoring_governance_verifications",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("brand_id", _UUID, nullable=False),
        sa.Column("implementation_id", _UUID, nullable=False),
        sa.Column("before_window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("before_window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("after_window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("after_window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("before_policy_version_id", _UUID, nullable=False),
        sa.Column("after_policy_version_id", _UUID, nullable=False),
        sa.Column("before_strategy_id", sa.String(64), nullable=False),
        sa.Column("before_version", sa.Integer(), nullable=False),
        sa.Column("after_strategy_id", sa.String(64), nullable=False),
        sa.Column("after_version", sa.Integer(), nullable=False),
        sa.Column("data_sufficiency", sa.String(24), nullable=False),
        sa.Column("comparison_status", sa.String(24), nullable=False),
        sa.Column("conclusion", sa.String(32), nullable=False),
        sa.Column("metrics", _JSONB, nullable=False, server_default="{}"),
        sa.Column("definitions", _JSONB, nullable=False, server_default="{}"),
        sa.Column("data_scope", _JSONB, nullable=False, server_default="{}"),
        sa.Column("cohort_info", _JSONB, nullable=False, server_default="{}"),
        sa.Column("sample_sizes", _JSONB, nullable=False, server_default="{}"),
        sa.Column("numerator_denominator", _JSONB, nullable=False, server_default="{}"),
        sa.Column("evidence_refs", _JSONB, nullable=False, server_default="{}"),
        sa.Column("missing_evidence", _JSONB, nullable=False, server_default="[]"),
        sa.Column("limitations", _JSONB, nullable=False, server_default="[]"),
        sa.Column("evidence_hash", sa.String(64), nullable=False),
        sa.Column("executed_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="gemgv_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["implementation_id"],
            ["growth_experiment_monitoring_governance_implementations.id"],
            name="gemgv_implementation_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["before_policy_version_id"],
            ["growth_experiment_monitoring_policy_versions.id"],
            name="gemgv_before_version_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["after_policy_version_id"],
            ["growth_experiment_monitoring_policy_versions.id"],
            name="gemgv_after_version_fkey",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("brand_id", "idempotency_key", name="uq_monitoring_verification_idem"),
    )
    op.create_index("ix_monitoring_verification_implementation", "growth_experiment_monitoring_governance_verifications", ["implementation_id", "executed_at"])
    op.create_index("ix_monitoring_verification_brand_created", "growth_experiment_monitoring_governance_verifications", ["brand_id", "executed_at"])

    op.create_table(
        "growth_experiment_monitoring_governance_verification_reviews",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("brand_id", _UUID, nullable=False),
        sa.Column("verification_id", _UUID, nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_human_review_status", sa.String(24), nullable=True),
        sa.Column("to_human_review_status", sa.String(24), nullable=False),
        sa.Column("actor", sa.String(120), nullable=False, server_default="system"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", _JSONB, nullable=False, server_default="{}"),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="gemgvr_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["verification_id"],
            ["growth_experiment_monitoring_governance_verifications.id"],
            name="gemgvr_verification_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("brand_id", "action", "idempotency_key", name="uq_monitoring_verification_review_idem"),
    )
    op.create_index("ix_monitoring_verification_review_verification", "growth_experiment_monitoring_governance_verification_reviews", ["verification_id", "created_at"])
    op.create_index("ix_monitoring_verification_review_brand", "growth_experiment_monitoring_governance_verification_reviews", ["brand_id", "created_at"])

    # 追加式审计与不可变复验快照守护
    op.execute(
        """
        CREATE OR REPLACE FUNCTION guard_monitoring_implementation_verification_append_only()
        RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'monitoring implementation verification records are append-only'
            USING ERRCODE = 'check_violation';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    for table in (
        "growth_experiment_monitoring_governance_implementation_audits",
        "growth_experiment_monitoring_governance_verifications",
        "growth_experiment_monitoring_governance_verification_reviews",
    ):
        op.execute(
            f"""
            CREATE TRIGGER trg_guard_{table}_append_only
              BEFORE UPDATE OR DELETE ON {table}
              FOR EACH ROW EXECUTE FUNCTION guard_monitoring_implementation_verification_append_only();
            """
        )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION guard_monitoring_implementation_evidence()
        RETURNS trigger AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'monitoring implementation records cannot be deleted'
              USING ERRCODE = 'check_violation';
          END IF;
          IF NEW.brand_id IS DISTINCT FROM OLD.brand_id
             OR NEW.recommendation_id IS DISTINCT FROM OLD.recommendation_id
             OR NEW.implementation_code IS DISTINCT FROM OLD.implementation_code
             OR NEW.description IS DISTINCT FROM OLD.description
             OR NEW.owner_actor IS DISTINCT FROM OLD.owner_actor
             OR NEW.created_by IS DISTINCT FROM OLD.created_by
             OR NEW.created_at IS DISTINCT FROM OLD.created_at
             OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
          THEN
            RAISE EXCEPTION 'monitoring implementation core evidence is immutable'
              USING ERRCODE = 'check_violation';
          END IF;
          -- M31 版本绑定只允许在 planned → awaiting_policy_release 时一次性填充，之后不可覆盖
          IF NEW.policy_id IS DISTINCT FROM OLD.policy_id
             OR NEW.before_policy_version_id IS DISTINCT FROM OLD.before_policy_version_id
             OR NEW.before_version IS DISTINCT FROM OLD.before_version
             OR NEW.after_policy_version_id IS DISTINCT FROM OLD.after_policy_version_id
             OR NEW.after_version IS DISTINCT FROM OLD.after_version
             OR NEW.publish_audit_id IS DISTINCT FROM OLD.publish_audit_id
             OR NEW.effective_from IS DISTINCT FROM OLD.effective_from
          THEN
            IF NOT (
              OLD.status = 'planned' AND NEW.status = 'awaiting_policy_release'
              AND OLD.policy_id IS NULL AND NEW.policy_id IS NOT NULL
              AND OLD.before_policy_version_id IS NULL AND NEW.before_policy_version_id IS NOT NULL
              AND OLD.before_version IS NULL AND NEW.before_version IS NOT NULL
              AND OLD.after_policy_version_id IS NULL AND NEW.after_policy_version_id IS NOT NULL
              AND OLD.after_version IS NULL AND NEW.after_version IS NOT NULL
              AND OLD.publish_audit_id IS NULL AND NEW.publish_audit_id IS NOT NULL
              AND OLD.effective_from IS NULL AND NEW.effective_from IS NOT NULL
            ) THEN
              RAISE EXCEPTION 'monitoring implementation policy evidence cannot be overwritten'
                USING ERRCODE = 'check_violation';
            END IF;
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_guard_monitoring_implementation_evidence
          BEFORE UPDATE OR DELETE ON growth_experiment_monitoring_governance_implementations
          FOR EACH ROW EXECUTE FUNCTION guard_monitoring_implementation_evidence();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_guard_monitoring_implementation_evidence ON growth_experiment_monitoring_governance_implementations")
    op.execute("DROP FUNCTION IF EXISTS guard_monitoring_implementation_evidence()")
    for table in (
        "growth_experiment_monitoring_governance_implementation_audits",
        "growth_experiment_monitoring_governance_verifications",
        "growth_experiment_monitoring_governance_verification_reviews",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS trg_guard_{table}_append_only ON {table}")
    op.execute("DROP FUNCTION IF EXISTS guard_monitoring_implementation_verification_append_only()")

    op.drop_index("ix_monitoring_verification_review_brand", table_name="growth_experiment_monitoring_governance_verification_reviews")
    op.drop_index("ix_monitoring_verification_review_verification", table_name="growth_experiment_monitoring_governance_verification_reviews")
    op.drop_table("growth_experiment_monitoring_governance_verification_reviews")

    op.drop_index("ix_monitoring_verification_brand_created", table_name="growth_experiment_monitoring_governance_verifications")
    op.drop_index("ix_monitoring_verification_implementation", table_name="growth_experiment_monitoring_governance_verifications")
    op.drop_table("growth_experiment_monitoring_governance_verifications")

    op.drop_index("ix_monitoring_implementation_audit_brand", table_name="growth_experiment_monitoring_governance_implementation_audits")
    op.drop_index("ix_monitoring_implementation_audit_record", table_name="growth_experiment_monitoring_governance_implementation_audits")
    op.drop_table("growth_experiment_monitoring_governance_implementation_audits")

    op.drop_index("ix_monitoring_implementation_status", table_name="growth_experiment_monitoring_governance_implementations")
    op.drop_index("ix_monitoring_implementation_recommendation", table_name="growth_experiment_monitoring_governance_implementations")
    op.drop_index("ix_monitoring_implementation_brand_created", table_name="growth_experiment_monitoring_governance_implementations")
    op.drop_table("growth_experiment_monitoring_governance_implementations")
