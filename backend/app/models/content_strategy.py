"""M12 GEO 内容策略引擎模型：策略、集群、缺口、多平台版本、效果追踪。"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class ContentStrategy(Base):
    """品牌内容策略：按 10 类方向规划，记录来源和执行状态。"""

    __tablename__ = "content_strategies"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # 10 类方向之一
    direction: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    # 人工可读的策略标题
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 策略来源：brand_profile / product / keyword / competitor / manual
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="brand_profile", index=True)
    # 适用人群标签
    target_audiences: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 关联关键词
    keywords: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 优先级 1-5
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    # 执行状态：planned / active / covered / gap
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planned", index=True)
    # 覆盖度 0-100：已有内容 / 需求总量
    coverage: Mapped[float] = mapped_column(Integer, nullable=False, default=0)
    # 相关 ContentTopic 的引用
    related_topic_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 策略推导时的证据
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ContentCluster(Base):
    """主题集群：核心 / 支撑 / 长尾 / 产品关联 / 场景关联 / 决策。"""

    __tablename__ = "content_clusters"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), index=True
    )
    # 6 类之一：core / supporting / long_tail / product_related / scenario_related / decision
    cluster_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 核心关键词，逗号分隔
    core_keywords: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 该集群下已识别的问题/主题
    topic_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    covered_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 覆盖率 0-100
    coverage_score: Mapped[float] = mapped_column(Integer, nullable=False, default=0)
    # 已覆盖的 ContentTopic / ContentAsset 引用
    covered_refs: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 缺口分析结果
    gaps: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ContentGap(Base):
    """内容缺口：跨模块证据的结构化缺口记录。"""

    __tablename__ = "content_gaps"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    cluster_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_clusters.id", ondelete="SET NULL"), index=True
    )
    strategy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_strategies.id", ondelete="SET NULL"), index=True
    )
    # 缺口类型：missing_topic / missing_platform / outdated / low_quality / missing_evidence
    gap_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    # 问题描述
    problem: Mapped[str] = mapped_column(Text, nullable=False)
    # 证据（来自哪个模块 + 具体数据）
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 修改方向
    fix_direction: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 优先级 1-5
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    # 预期结果
    expected_outcome: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 验证方式
    validation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 来源模块列表（ai_test / website_audit / quality_score / knowledge_gap / competitor ...）
    source_modules: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ContentPlatformVersion(Base):
    """多平台内容适配版本。"""

    __tablename__ = "content_platform_versions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # 平台标识：官网 / 小红书 / 微信 / LinkedIn / 行业社区 / FAQ / 产品知识页
    platform: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    # 适配后的标题
    adapted_title: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    # 适配后的正文（可能是 Markdown / 纯文本 / HTML 片段）
    adapted_body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 适配摘要 / 短描述
    adapted_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 平台特定元数据（话题标签 / 封面图建议 / @人建议）
    platform_meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 适配规则遵循度
    rule_check: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 状态：draft / approved / published
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    # 发布审核必须保留 —— 不能自动发布
    requires_manual_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    approved_by: Mapped[str | None] = mapped_column(String(120))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_url: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ContentPerformance(Base):
    """内容效果追踪：可取得的数据明确记录，不可取得的标记 NOT_FETCHED。"""

    __tablename__ = "content_performance"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_platform_versions.id", ondelete="SET NULL"), index=True
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    url: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # 可获取的访问数据
    access_data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # access_data_status: FETCHED / NOT_FETCHED（明确区分，不伪造）
    access_data_status: Mapped[str] = mapped_column(String(20), nullable=False, default="NOT_FETCHED", index=True)

    # AI 测试中的引用情况（AITestResult 汇总）
    ai_test_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # ai_test_status: FETCHED / NOT_FETCHED
    ai_test_status: Mapped[str] = mapped_column(String(20), nullable=False, default="NOT_FETCHED", index=True)

    # 页面状态：live / 404 / redirected
    page_status: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown", index=True)
    page_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # 后续更新记录
    update_records: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
