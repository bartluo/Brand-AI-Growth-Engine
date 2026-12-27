"""P4-M35：系统身份、令牌吊销、回调防重放、运行告警与备份记录。

Revision ID: 0044
Revises: 0043
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 用户令牌版本：>0 合法；吊销=+1，所有已签发未含新版本的 JWT 立即失效
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="1"))

    op.create_table(
        "system_identities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("subject", sa.String(120), nullable=False, unique=True),
        sa.Column("display_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("audience", sa.String(120), nullable=False, server_default="bage-workers"),
        sa.Column("allowed_operations", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("brand_scope_mode", sa.String(20), nullable=False, server_default="restricted"),
        sa.Column("scoped_brand_ids", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("identity_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("authorization_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("authorization_ref", sa.String(255), nullable=False),
        sa.Column("created_by", sa.String(120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_system_identities_status", "system_identities", ["status"])

    op.create_table(
        "system_identity_keys",
        sa.Column("kid", sa.String(80), primary_key=True),
        sa.Column("identity_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("system_identities.id", ondelete="CASCADE"), nullable=False),
        sa.Column("algorithm", sa.String(20), nullable=False, server_default="Ed25519"),
        sa.Column("public_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_system_identity_keys_identity", "system_identity_keys", ["identity_id"])

    op.create_table(
        "system_task_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("jti", sa.String(64), nullable=False, unique=True),
        sa.Column("nonce_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("identity_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("system_identities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("subject", sa.String(120), nullable=False),
        sa.Column("kid", sa.String(80), nullable=False),
        sa.Column("task_type", sa.String(120), nullable=False),
        sa.Column("entity_type", sa.String(80), nullable=False, server_default=""),
        sa.Column("entity_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("operation_scope", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("brand_scope", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("audience", sa.String(120), nullable=False),
        sa.Column("identity_version", sa.Integer(), nullable=False),
        sa.Column("authorization_version", sa.Integer(), nullable=False),
        sa.Column("arq_job_id", sa.String(120), nullable=True),
        sa.Column("correlation_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("request_id", sa.String(80), nullable=False, server_default=""),
        sa.Column("state", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("fencing_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("not_before", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_system_task_exec_identity_created", "system_task_executions", ["identity_id", "created_at"])
    op.create_index("ix_system_task_exec_state_lease", "system_task_executions", ["state", "lease_expires_at"])

    op.create_table(
        "revoked_tokens",
        sa.Column("jti", sa.String(64), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("token_type", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(80), nullable=False, server_default="logout"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_revoked_tokens_user", "revoked_tokens", ["user_id"])
    op.create_index("ix_revoked_tokens_expires", "revoked_tokens", ["expires_at"])

    op.create_table(
        "webhook_nonces",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("channel", sa.String(40), nullable=False),
        sa.Column("nonce", sa.String(120), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("channel", "nonce", name="uq_webhook_nonce_channel"),
    )
    op.create_index("ix_webhook_nonces_expires", "webhook_nonces", ["expires_at"])

    op.create_table(
        "ops_alert_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("rule_code", sa.String(80), nullable=False),
        sa.Column("fingerprint", sa.String(200), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("detail", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("status", sa.String(20), nullable=False, server_default="firing"),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("audit_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("notification_channel", sa.String(40), nullable=False, server_default="database_event"),
        sa.Column("notification_status", sa.String(30), nullable=False, server_default="recorded"),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by", sa.String(120), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_ops_alert_fingerprint_status", "ops_alert_events", ["fingerprint", "status"])
    op.create_index("ix_ops_alert_rule_created", "ops_alert_events", ["rule_code", "created_at"])

    op.create_table(
        "ops_backup_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("backup_id", sa.String(80), nullable=False, unique=True),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("file_path", sa.String(500), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("encrypted", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("alembic_version", sa.String(40), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="verified"),
        sa.Column("rpo_seconds", sa.Float(), nullable=True),
        sa.Column("rto_seconds", sa.Float(), nullable=True),
        sa.Column("extra_metadata", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("created_by", sa.String(120), nullable=False, server_default=""),
        sa.Column("error_summary", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retention_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_ops_backup_records_kind", "ops_backup_records", ["kind", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_ops_backup_records_kind", table_name="ops_backup_records")
    op.drop_table("ops_backup_records")
    op.drop_index("ix_ops_alert_rule_created", table_name="ops_alert_events")
    op.drop_index("ix_ops_alert_fingerprint_status", table_name="ops_alert_events")
    op.drop_table("ops_alert_events")
    op.drop_index("ix_webhook_nonces_expires", table_name="webhook_nonces")
    op.drop_table("webhook_nonces")
    op.drop_index("ix_revoked_tokens_expires", table_name="revoked_tokens")
    op.drop_index("ix_revoked_tokens_user", table_name="revoked_tokens")
    op.drop_table("revoked_tokens")
    op.drop_index("ix_system_task_exec_state_lease", table_name="system_task_executions")
    op.drop_index("ix_system_task_exec_identity_created", table_name="system_task_executions")
    op.drop_table("system_task_executions")
    op.drop_index("ix_system_identity_keys_identity", table_name="system_identity_keys")
    op.drop_table("system_identity_keys")
    op.drop_index("ix_system_identities_status", table_name="system_identities")
    op.drop_table("system_identities")
    op.drop_column("users", "token_version")
