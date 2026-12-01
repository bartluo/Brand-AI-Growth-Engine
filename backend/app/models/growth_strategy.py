"""M13 增长策略引擎模型：诊断、策略、计划、复测、健康度。"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class GrowthDiagnosis(Base):
    """品牌增长诊断快照：每次运行 diagnose 生成一份。"""

    __tablename__ = "growth_diagnoses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # 触发方式：manual / agent / scheduled
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, default="manual", index=True)
    # 诊断数据快照（各模块当时的关键指标）
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 识别出的 12 类问题
    problems: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 识别出的增长机会
    opportunities: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 健康度综合分 0-100
    health_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    # 各模块子分
    module_scores: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class GrowthStrategy(Base):
    """8 类优化策略（A-H）。"""

    __tablename__ = "growth_strategies"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    diagnosis_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_diagnoses.id", ondelete="SET NULL"), index=True
    )
    # A-H 之一
    category: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 结构化 8 要素
    current_problem: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    optimization_goal: Mapped[str] = mapped_column(Text, nullable=False, default="")
    execution_method: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    involved_modules: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    workload: Mapped[str] = mapped_column(String(40), nullable=False, default="medium")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    estimated_completion_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    verification_metrics: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    risks_and_limits: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class GrowthPlan(Base):
    """7/30/90 天增长计划。"""

    __tablename__ = "growth_plans"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    diagnosis_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_diagnoses.id", ondelete="SET NULL"), index=True
    )
    strategy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_strategies.id", ondelete="SET NULL"), index=True
    )
    # 7d / 30d / 90d
    horizon: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    goals: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned", index=True)
    start_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class GrowthPlanItem(Base):
    """计划项：一个任务在某计划中的具体安排。"""

    __tablename__ = "growth_plan_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    strategy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_strategies.id", ondelete="SET NULL"), index=True
    )
    dependency_task_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    assignee: Mapped[str | None] = mapped_column(String(120))
    target_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    work_days: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    completion_criteria: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class GrowthRetest(Base):
    """复测：before/after 对比，归因警示。"""

    __tablename__ = "growth_retests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_tasks.id", ondelete="SET NULL"), index=True
    )
    plan_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_plan_items.id", ondelete="SET NULL"), index=True
    )
    # 复测类型：website / ai_visibility / knowledge / content / authority / custom
    retest_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, default="auto", index=True)  # auto/manual
    # Before / After 数据
    before_data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    after_data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 对比结果
    delta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 样本量、测试条件（用于归因警示）
    test_conditions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    sample_size: Mapped[int | None] = mapped_column(Integer)
    # 归因警示（不能把短期变化直接归因于单一操作）
    attribution_warning: Mapped[bool] = mapped_column(default=False)
    attribution_note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class GrowthHealthScore(Base):
    """增长驾驶舱健康度快照（定期生成）。"""

    __tablename__ = "growth_health_scores"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    overall_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    # 各模块健康度
    brand_knowledge_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    website_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    ai_visibility_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    geo_content_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    authority_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    execution_score: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    # 时间序列用的采样日期
    score_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    # 生成时的问题/机会计数
    problem_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    opportunity_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
