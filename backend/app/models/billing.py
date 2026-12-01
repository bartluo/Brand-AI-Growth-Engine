"""M14 生产化：AI 成本中心 + 审计 + 商业化。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class AICallLog(Base):
    """AI 调用日志 — 成本中心。"""

    __tablename__ = "ai_call_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    provider: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    call_type: Mapped[str] = mapped_column(String(30), nullable=False, default="chat")
    request_type: Mapped[str] = mapped_column(String(40), nullable=False, default="", index=True)

    # Token 用量（可获取时填入，不可获取则为 null）
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    total_tokens: Mapped[int | None] = mapped_column(Integer)

    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error_code: Mapped[str | None] = mapped_column(String(50))
    retries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # 关联（尽量可空，避免强绑定业务对象）
    brand_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    task_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    call_source: Mapped[str] = mapped_column(String(40), nullable=False, default="agent", index=True)

    # 成本（估算 vs 实际）
    estimated_cost_usd: Mapped[float | None] = mapped_column(Numeric(12, 6))
    actual_cost_usd: Mapped[float | None] = mapped_column(Numeric(12, 6))
    # 定价信息（方便后续追溯）
    pricing_ref: Mapped[str | None] = mapped_column(String(100))  # 配置里的 key，如 doubao-seed-2-1-lite:2025

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


class CostBudget(Base):
    """预算（品牌级 + 用户级 + 日/月上限）。"""

    __tablename__ = "cost_budgets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("brands.id"), index=True)
    # scope: brand / user / task
    scope: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    # scope_ref: 当 scope=task 时为 task_id，brand 时为 brand_id
    scope_ref: Mapped[str] = mapped_column(String(100), nullable=False, default="")

    daily_limit_usd: Mapped[float | None] = mapped_column(Numeric(12, 4))
    monthly_limit_usd: Mapped[float | None] = mapped_column(Numeric(12, 4))
    per_call_limit_usd: Mapped[float | None] = mapped_column(Numeric(12, 4))

    daily_used_usd: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=0)
    monthly_used_usd: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=0)

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)  # active / warned / exhausted
    alert_threshold_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=80)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AuditLog(Base):
    """API 审计日志 — 每请求一条。"""

    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    method: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    path: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    query: Mapped[str] = mapped_column(Text, nullable=False, default="")

    status_code: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    brand_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    user_id: Mapped[str | None] = mapped_column(String(100), index=True)  # JWT 用户 UUID 字符串；纯 API Key 为 NULL
    ip: Mapped[str | None] = mapped_column(String(60))

    user_agent: Mapped[str | None] = mapped_column(String(500))
    call_source: Mapped[str] = mapped_column(String(40), nullable=False, default="api")

    # 阶段 16.1：统一认证上下文字段（均可空，向后兼容历史数据）
    auth_type: Mapped[str | None] = mapped_column(String(20), index=True)  # jwt | api_key | anonymous
    org_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    role_code: Mapped[str | None] = mapped_column(String(60))
    request_id: Mapped[str | None] = mapped_column(String(64), index=True)

    # 安全相关
    is_rate_limited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_billing_limited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


class Plan(Base):
    """商业化套餐定义（全配置化，不接真实支付）。"""

    __tablename__ = "plans"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    plan_code: Mapped[str] = mapped_column(String(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    tier: Mapped[str] = mapped_column(String(20), nullable=False, default="starter", index=True)

    # 配额（每个都是可空，null 表示不限制）
    max_brands: Mapped[int | None] = mapped_column(Integer)
    max_users: Mapped[int | None] = mapped_column(Integer)
    ai_calls_per_month: Mapped[int | None] = mapped_column(Integer)
    content_generations_per_month: Mapped[int | None] = mapped_column(Integer)
    website_audits_per_month: Mapped[int | None] = mapped_column(Integer)
    ai_tests_per_month: Mapped[int | None] = mapped_column(Integer)
    report_exports_per_month: Mapped[int | None] = mapped_column(Integer)

    features: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    price_monthly_usd: Mapped[float | None] = mapped_column(Numeric(10, 2))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BrandPlanQuota(Base):
    """品牌当前使用量（用于套餐校验）。"""

    __tablename__ = "brand_plan_quotas"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("brands.id"), nullable=False, unique=True)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("plans.id"))

    ai_calls_this_month: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_generations_this_month: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    website_audits_this_month: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_tests_this_month: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    report_exports_this_month: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
