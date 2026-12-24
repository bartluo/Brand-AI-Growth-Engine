"""P4-M31 实验监控规则配置与策略版本治理。

revision `0039`：
- 新增 `growth_experiment_monitoring_policies`（品牌级策略容器）；
- 新增 `growth_experiment_monitoring_policy_versions`（不可变版本，品牌级 partial unique 保证单 active）；
- 新增 `growth_experiment_monitoring_policy_audits`（追加式操作审计）；
- 为 M30 巡检/健康检查/异常表补充策略版本追溯字段（历史数据保持 NULL，不改写历史证据）；
- 数据库触发器保护关键版本字段不可变、禁止删除历史版本；
- 新增明确审批权限 `growth.monitoring_policy_approve`（仅 org_admin / brand_manager）。

不修改 0001-0038 历史迁移，不改 M28/M29 业务表与语义。
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

_NEW_PERMISSION = "growth.monitoring_policy_approve"
_APPROVER_ROLES = ("org_admin", "brand_manager")


def upgrade() -> None:
    op.create_table(
        "growth_experiment_monitoring_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("strategy_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_monitoring_policies_brand_id_fkey", ondelete="RESTRICT"),
        sa.UniqueConstraint("brand_id", "strategy_id", name="uq_monitoring_policy_brand_strategy"),
    )
    op.create_index("ix_monitoring_policy_brand_created", "growth_experiment_monitoring_policies", ["brand_id", "created_at"])

    op.create_table(
        "growth_experiment_monitoring_policy_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("strategy_id", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("config_hash", sa.String(64), nullable=False),
        sa.Column("change_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("review_decision", sa.String(20), nullable=True),
        sa.Column("reviewer_id", sa.String(120), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("submitted_by", sa.String(120), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", sa.String(120), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rollback_from_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rollback_to_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(160), nullable=True),
        sa.Column("created_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_monitoring_policy_versions_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["policy_id"], ["growth_experiment_monitoring_policies.id"], name="growth_experiment_monitoring_policy_versions_policy_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rollback_from_version_id"], ["growth_experiment_monitoring_policy_versions.id"], name="gempv_rollback_from_fkey", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["rollback_to_version_id"], ["growth_experiment_monitoring_policy_versions.id"], name="gempv_rollback_to_fkey", ondelete="SET NULL"),
        sa.UniqueConstraint("policy_id", "version", name="uq_monitoring_policy_version"),
    )
    op.create_index(
        "uq_monitoring_policy_active_per_brand",
        "growth_experiment_monitoring_policy_versions",
        ["brand_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index("ix_monitoring_policy_version_brand_status", "growth_experiment_monitoring_policy_versions", ["brand_id", "status", "created_at"])
    op.create_index("ix_monitoring_policy_version_policy", "growth_experiment_monitoring_policy_versions", ["policy_id", "version"])

    op.create_table(
        "growth_experiment_monitoring_policy_audits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(20), nullable=True),
        sa.Column("to_status", sa.String(20), nullable=True),
        sa.Column("actor", sa.String(120), nullable=False, server_default="system"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("idempotency_key", sa.String(160), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], name="growth_experiment_monitoring_policy_audits_brand_id_fkey", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["policy_id"], ["growth_experiment_monitoring_policies.id"], name="growth_experiment_monitoring_policy_audits_policy_id_fkey", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["version_id"], ["growth_experiment_monitoring_policy_versions.id"], name="growth_experiment_monitoring_policy_audits_version_id_fkey", ondelete="SET NULL"),
        sa.UniqueConstraint("brand_id", "action", "idempotency_key", name="uq_monitoring_policy_audit_idempotency"),
    )
    op.create_index("ix_monitoring_policy_audit_brand_created", "growth_experiment_monitoring_policy_audits", ["brand_id", "created_at"])
    op.create_index("ix_monitoring_policy_audit_version", "growth_experiment_monitoring_policy_audits", ["version_id", "created_at"])

    # M30 巡检与证据表补充策略版本追溯字段（仅追加列，不改写任何历史行）
    op.add_column("growth_experiment_inspection_runs", sa.Column("strategy_id", sa.String(64), nullable=True))
    op.add_column("growth_experiment_inspection_runs", sa.Column("strategy_version", sa.Integer(), nullable=True))
    op.add_column("growth_experiment_inspection_runs", sa.Column("policy_version_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("growth_experiment_inspection_runs", sa.Column("policy_source", sa.String(20), nullable=True))
    op.create_foreign_key(
        "growth_experiment_inspection_runs_policy_version_id_fkey",
        "growth_experiment_inspection_runs",
        "growth_experiment_monitoring_policy_versions",
        ["policy_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("growth_experiment_health_checks", sa.Column("strategy_id", sa.String(64), nullable=True))
    op.add_column("growth_experiment_health_checks", sa.Column("strategy_version", sa.Integer(), nullable=True))
    op.add_column("growth_experiment_anomalies", sa.Column("strategy_id", sa.String(64), nullable=True))
    op.add_column("growth_experiment_anomalies", sa.Column("strategy_version", sa.Integer(), nullable=True))

    # 数据库级不可变守护：关键版本字段与已发布版本内容不可原地修改，历史版本不可删除
    op.execute(
        """
        CREATE OR REPLACE FUNCTION guard_monitoring_policy_version_immutable() RETURNS trigger AS $$
        BEGIN
          IF NEW.brand_id IS DISTINCT FROM OLD.brand_id
             OR NEW.policy_id IS DISTINCT FROM OLD.policy_id
             OR NEW.strategy_id IS DISTINCT FROM OLD.strategy_id
             OR NEW.version IS DISTINCT FROM OLD.version
             OR NEW.created_by IS DISTINCT FROM OLD.created_by
             OR NEW.created_at IS DISTINCT FROM OLD.created_at
             OR NEW.rollback_from_version_id IS DISTINCT FROM OLD.rollback_from_version_id
             OR NEW.rollback_to_version_id IS DISTINCT FROM OLD.rollback_to_version_id
          THEN
            RAISE EXCEPTION 'monitoring policy version immutable fields cannot be modified'
              USING ERRCODE = 'check_violation';
          END IF;
          IF OLD.status <> 'draft' AND (
               NEW.config IS DISTINCT FROM OLD.config
               OR NEW.config_hash IS DISTINCT FROM OLD.config_hash
               OR NEW.change_reason IS DISTINCT FROM OLD.change_reason
               OR NEW.submitted_by IS DISTINCT FROM OLD.submitted_by
               OR NEW.submitted_at IS DISTINCT FROM OLD.submitted_at
          ) THEN
            RAISE EXCEPTION 'published monitoring policy version cannot be modified'
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_guard_monitoring_policy_version_immutable
          BEFORE UPDATE ON growth_experiment_monitoring_policy_versions
          FOR EACH ROW EXECUTE FUNCTION guard_monitoring_policy_version_immutable();
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION guard_monitoring_policy_version_no_delete() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION 'historical monitoring policy versions cannot be deleted'
            USING ERRCODE = 'check_violation';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_guard_monitoring_policy_version_no_delete
          BEFORE DELETE ON growth_experiment_monitoring_policy_versions
          FOR EACH ROW EXECUTE FUNCTION guard_monitoring_policy_version_no_delete();
        """
    )

    # 显式品牌策略审批权限
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "INSERT INTO permissions (code, name, category, description) "
            "VALUES (:code, '审批实验监控策略', 'growth', '审批、发布与回滚品牌级实验监控策略') "
            "ON CONFLICT (code) DO NOTHING"
        ),
        {"code": _NEW_PERMISSION},
    )
    for role in _APPROVER_ROLES:
        conn.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission_code) "
                "SELECT r.id, :code FROM roles r WHERE r.code = :role "
                "ON CONFLICT DO NOTHING"
            ),
            {"code": _NEW_PERMISSION, "role": role},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for role in _APPROVER_ROLES:
        conn.execute(
            sa.text("DELETE FROM role_permissions WHERE permission_code = :code AND role_id IN (SELECT id FROM roles WHERE code = :role)"),
            {"code": _NEW_PERMISSION, "role": role},
        )
    conn.execute(sa.text("DELETE FROM permissions WHERE code = :code"), {"code": _NEW_PERMISSION})

    op.execute("DROP TRIGGER IF EXISTS trg_guard_monitoring_policy_version_no_delete ON growth_experiment_monitoring_policy_versions")
    op.execute("DROP FUNCTION IF EXISTS guard_monitoring_policy_version_no_delete()")
    op.execute("DROP TRIGGER IF EXISTS trg_guard_monitoring_policy_version_immutable ON growth_experiment_monitoring_policy_versions")
    op.execute("DROP FUNCTION IF EXISTS guard_monitoring_policy_version_immutable()")

    op.drop_constraint("growth_experiment_inspection_runs_policy_version_id_fkey", "growth_experiment_inspection_runs", type_="foreignkey")
    op.drop_column("growth_experiment_inspection_runs", "policy_source")
    op.drop_column("growth_experiment_inspection_runs", "policy_version_id")
    op.drop_column("growth_experiment_inspection_runs", "strategy_version")
    op.drop_column("growth_experiment_inspection_runs", "strategy_id")
    op.drop_column("growth_experiment_health_checks", "strategy_version")
    op.drop_column("growth_experiment_health_checks", "strategy_id")
    op.drop_column("growth_experiment_anomalies", "strategy_version")
    op.drop_column("growth_experiment_anomalies", "strategy_id")

    op.drop_index("ix_monitoring_policy_audit_version", table_name="growth_experiment_monitoring_policy_audits")
    op.drop_index("ix_monitoring_policy_audit_brand_created", table_name="growth_experiment_monitoring_policy_audits")
    op.drop_table("growth_experiment_monitoring_policy_audits")

    op.drop_index("ix_monitoring_policy_version_policy", table_name="growth_experiment_monitoring_policy_versions")
    op.drop_index("ix_monitoring_policy_version_brand_status", table_name="growth_experiment_monitoring_policy_versions")
    op.drop_index("uq_monitoring_policy_active_per_brand", table_name="growth_experiment_monitoring_policy_versions")
    op.drop_table("growth_experiment_monitoring_policy_versions")

    op.drop_index("ix_monitoring_policy_brand_created", table_name="growth_experiment_monitoring_policies")
    op.drop_table("growth_experiment_monitoring_policies")
