"""P4-M23 自动化规则全局治理与冲突预警。

Revision ID: 0030
Revises: 0029

新增：
- `automation_governance_scans`：全局治理扫描快照（追加式，幂等，不覆盖历史）；
- `automation_governance_issues`：治理问题（跨扫描延续，生命周期完整）；
- `automation_governance_issue_history`：治理问题处理历史（状态变更 + 人工治理决策，追加式）。

约束：
- 品牌隔离 + 外键完整性（brands / 治理扫描 RESTRICT）；
- 扫描幂等：唯一约束 `uq_automation_governance_scan_ruleset`
  （brand_id + scan_scope + ruleset_fingerprint），同品牌同范围同规则版本快照只允许一行；
- 治理问题去重：唯一约束 `uq_automation_governance_issue_fingerprint`
  （brand_id + fingerprint），重新出现走 reopened，不重复建单；
- 合理索引：品牌+时间、品牌+状态、品牌+风险等级、问题+时间；
- 本迁移不触碰 0029 及更早的历史迁移，不修改任何自动化规则表。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "automation_governance_scans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("scan_scope", sa.String(20), nullable=False, server_default="brand"),
        sa.Column(
            "scope_rule_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("ruleset_fingerprint", sa.String(64), nullable=False),
        sa.Column(
            "ruleset_snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "detection_config",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("offset_minutes", sa.Integer(), nullable=False, server_default="480"),
        sa.Column("rule_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "rule_status_counts",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "rule_version_distribution",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("risk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "risk_level_counts",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "risk_snapshot",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("data_sufficiency", sa.String(20), nullable=False, server_default="sufficient"),
        sa.Column("insufficiency_reason", sa.Text(), nullable=True),
        sa.Column("executed_by", sa.String(120), nullable=False, server_default="system"),
        sa.Column("scan_status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "brand_id",
            "scan_scope",
            "ruleset_fingerprint",
            name="uq_automation_governance_scan_ruleset",
        ),
    )
    op.create_index(
        "ix_automation_governance_scans_brand_created",
        "automation_governance_scans",
        ["brand_id", "created_at"],
    )
    op.create_index(
        "ix_automation_governance_scans_brand_status",
        "automation_governance_scans",
        ["brand_id", "scan_status"],
    )

    op.create_table(
        "automation_governance_issues",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("risk_type", sa.String(40), nullable=False),
        sa.Column("risk_category", sa.String(20), nullable=False, server_default="potential"),
        sa.Column("risk_level", sa.String(20), nullable=False, server_default="low"),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("impact_scope", sa.Text(), nullable=False, server_default=""),
        sa.Column("judgment_basis", sa.Text(), nullable=False, server_default=""),
        sa.Column("suggested_action", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "rule_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "rule_versions",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "evidence_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("data_sufficiency", sa.String(20), nullable=False, server_default="sufficient"),
        sa.Column("confidence", sa.String(20), nullable=False, server_default="medium"),
        sa.Column(
            "statistics",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column(
            "first_scan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "last_scan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("first_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("remediation_task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "linked_recommendation_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "linked_implementation_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "brand_id",
            "fingerprint",
            name="uq_automation_governance_issue_fingerprint",
        ),
    )
    op.create_index(
        "ix_automation_governance_issues_brand_status",
        "automation_governance_issues",
        ["brand_id", "status"],
    )
    op.create_index(
        "ix_automation_governance_issues_brand_level",
        "automation_governance_issues",
        ["brand_id", "risk_level"],
    )
    op.create_index(
        "ix_automation_governance_issues_first_scan",
        "automation_governance_issues",
        ["first_scan_id"],
    )

    op.create_table(
        "automation_governance_issue_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "issue_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_issues.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("brands.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(20), nullable=True),
        sa.Column("to_status", sa.String(20), nullable=True),
        sa.Column("decision", sa.String(40), nullable=True),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "evidence",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "scan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_automation_governance_issue_history_issue",
        "automation_governance_issue_history",
        ["issue_id", "created_at"],
    )
    op.create_index(
        "ix_automation_governance_issue_history_brand",
        "automation_governance_issue_history",
        ["brand_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_automation_governance_issue_history_brand",
        table_name="automation_governance_issue_history",
    )
    op.drop_index(
        "ix_automation_governance_issue_history_issue",
        table_name="automation_governance_issue_history",
    )
    op.drop_table("automation_governance_issue_history")
    op.drop_index(
        "ix_automation_governance_issues_first_scan",
        table_name="automation_governance_issues",
    )
    op.drop_index(
        "ix_automation_governance_issues_brand_level",
        table_name="automation_governance_issues",
    )
    op.drop_index(
        "ix_automation_governance_issues_brand_status",
        table_name="automation_governance_issues",
    )
    op.drop_table("automation_governance_issues")
    op.drop_index(
        "ix_automation_governance_scans_brand_status",
        table_name="automation_governance_scans",
    )
    op.drop_index(
        "ix_automation_governance_scans_brand_created",
        table_name="automation_governance_scans",
    )
    op.drop_table("automation_governance_scans")
