"""M14 生产化：AI 成本中心 + 审计 + 商业化配额。

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-26
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_call_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("provider", sa.String(50), nullable=False, index=True),
        sa.Column("model", sa.String(100), nullable=False, index=True),
        sa.Column("call_type", sa.String(30), nullable=False, server_default="chat"),
        sa.Column("request_type", sa.String(40), nullable=False, server_default="", index=True),
        sa.Column("input_tokens", sa.Integer),
        sa.Column("output_tokens", sa.Integer),
        sa.Column("total_tokens", sa.Integer),
        sa.Column("latency_ms", sa.Integer, nullable=False, server_default="0"),
        sa.Column("success", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("error_code", sa.String(50)),
        sa.Column("retries", sa.Integer, nullable=False, server_default="0"),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), index=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), index=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), index=True),
        sa.Column("call_source", sa.String(40), nullable=False, server_default="agent", index=True),
        sa.Column("estimated_cost_usd", sa.Numeric(12, 6)),
        sa.Column("actual_cost_usd", sa.Numeric(12, 6)),
        sa.Column("pricing_ref", sa.String(100)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now(), index=True),
    )

    op.create_table(
        "cost_budgets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), index=True),
        sa.Column("scope", sa.String(20), nullable=False, index=True),
        sa.Column("scope_ref", sa.String(100), nullable=False, server_default=""),
        sa.Column("daily_limit_usd", sa.Numeric(12, 4)),
        sa.Column("monthly_limit_usd", sa.Numeric(12, 4)),
        sa.Column("per_call_limit_usd", sa.Numeric(12, 4)),
        sa.Column("daily_used_usd", sa.Numeric(12, 4), nullable=False, server_default="0"),
        sa.Column("monthly_used_usd", sa.Numeric(12, 4), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true(), index=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active", index=True),
        sa.Column("alert_threshold_pct", sa.Integer, nullable=False, server_default="80"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("method", sa.String(10), nullable=False, index=True),
        sa.Column("path", sa.String(500), nullable=False, index=True),
        sa.Column("query", sa.Text, nullable=False, server_default=""),
        sa.Column("status_code", sa.Integer, nullable=False, index=True),
        sa.Column("duration_ms", sa.Integer, nullable=False, server_default="0"),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True), index=True),
        sa.Column("user_id", sa.String(100), index=True),
        sa.Column("ip", sa.String(60)),
        sa.Column("user_agent", sa.String(500)),
        sa.Column("call_source", sa.String(40), nullable=False, server_default="api"),
        sa.Column("is_rate_limited", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("is_billing_limited", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now(), index=True),
    )

    op.create_table(
        "plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("plan_code", sa.String(50), nullable=False, unique=True, index=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("tier", sa.String(20), nullable=False, server_default="starter", index=True),
        sa.Column("max_brands", sa.Integer),
        sa.Column("max_users", sa.Integer),
        sa.Column("ai_calls_per_month", sa.Integer),
        sa.Column("content_generations_per_month", sa.Integer),
        sa.Column("website_audits_per_month", sa.Integer),
        sa.Column("ai_tests_per_month", sa.Integer),
        sa.Column("report_exports_per_month", sa.Integer),
        sa.Column("features", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("price_monthly_usd", sa.Numeric(10, 2)),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true(), index=True),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "brand_plan_quotas",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("plans.id", ondelete="SET NULL")),
        sa.Column("ai_calls_this_month", sa.Integer, nullable=False, server_default="0"),
        sa.Column("content_generations_this_month", sa.Integer, nullable=False, server_default="0"),
        sa.Column("website_audits_this_month", sa.Integer, nullable=False, server_default="0"),
        sa.Column("ai_tests_this_month", sa.Integer, nullable=False, server_default="0"),
        sa.Column("report_exports_this_month", sa.Integer, nullable=False, server_default="0"),
        sa.Column("period_start", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # —— 内置 4 套套餐（占位，配置化，不接真实支付） ——
    op.execute("""
        INSERT INTO plans (plan_code, name, tier, max_brands, max_users,
                          ai_calls_per_month, content_generations_per_month,
                          website_audits_per_month, ai_tests_per_month,
                          report_exports_per_month, features, price_monthly_usd,
                          is_active, description) VALUES
        ('starter', 'Starter', 'starter', 1, 3, 1000, 50, 1, 3, 10,
         '["brand_diagnosis", "content_quality_score", "basic_growth_report"]',
         0.00, true, '基础品牌诊断与内容能力'),
        ('professional', 'Professional', 'professional', 3, 10, 10000, 500, 10, 30, 50,
         '["ai_visibility_monitor", "geo_content", "growth_strategy", "multi_platform_adapt"]',
         199.00, true, 'AI 可见性监测、GEO 内容和增长策略'),
        ('business', 'Business', 'business', 10, 50, 100000, 5000, 100, 300, 500,
         '["multi_brand", "team_collaboration", "automation", "advanced_report", "api_access"]',
         999.00, true, '多品牌、团队协作、自动化和高级报告'),
        ('enterprise', 'Enterprise', 'enterprise', null, null, null, null, null, null, null,
         '["custom_model", "dedicated_support", "on_premise", "sla_99_99", "custom_report"]',
         null, true, '定制模型、权限、数据管理和专属部署（按报价）')
    """)


def downgrade() -> None:
    op.drop_table("brand_plan_quotas")
    op.drop_table("plans")
    op.drop_table("audit_logs")
    op.drop_table("cost_budgets")
    op.drop_table("ai_call_logs")
