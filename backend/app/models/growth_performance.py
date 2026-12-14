"""P4-M15 增长表现分析与资源投入决策模型。

数据边界（必须遵守）：
- `CampaignSpend` 只保存真实发生的投入事实，与 `GrowthCampaign.budget_amount`（计划预算）
  严格区分；系统任何位置都不会把预算、计划值或估算值当作实际投入；
- 金额一律 Numeric(14, 2) 且币种必填；不同币种的金额不得直接相加，服务层返回分币种明细；
- 渠道/内容关联只有在投入记录显式填写时成立，不做任何平均分摊或推断；
- `GrowthDecision.evidence_snapshot` 在建议生成时固化，后续数据变化不会覆盖历史判断依据；
- 决策只记录人工判断与审批结果，系统不会自动修改预算、创建广告或调用广告账户。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

SPEND_CATEGORIES = (
    "content_production",
    "paid_media",
    "seo_geo",
    "agency",
    "tools",
    "labor",
    "other",
)

SPEND_SOURCE_KINDS = ("manual", "imported", "external")

DECISION_TYPES = (
    "increase_investment",
    "maintain_investment",
    "reduce_investment",
    "pause_and_observe",
    "produce_more_content",
    "optimize_existing_content",
    "investigate_data",
)

DECISION_TARGET_TYPES = ("brand", "campaign", "content", "channel")

DECISION_STATUSES = (
    "draft",
    "pending_review",
    "approved",
    "rejected",
    "completed",
    "cancelled",
)

DECISION_PRIORITIES = ("high", "medium", "low")

DECISION_CONFIDENCE = ("sufficient", "partial", "insufficient")


class CampaignSpend(Base):
    """一条真实发生的投入记录。

    `campaign_id` 为空表示品牌级投入（未归属到具体活动）；`content_asset_id` 与
    `channel_*` 同理只有显式填写才视为关联，服务端会校验品牌一致性。
    """

    __tablename__ = "campaign_spend_records"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_campaign_spend_amount_non_negative"),
        Index("ix_campaign_spend_brand_time", "brand_id", "occurred_at"),
        Index("ix_campaign_spend_campaign_time", "campaign_id", "occurred_at"),
        Index("ix_campaign_spend_brand_category", "brand_id", "spend_category"),
        Index("ix_campaign_spend_asset", "content_asset_id"),
        Index("ix_campaign_spend_channel", "brand_id", "channel_source", "channel_medium"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_campaigns.id", ondelete="SET NULL"), nullable=True
    )
    content_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="SET NULL"), nullable=True
    )
    spend_category: Mapped[str] = mapped_column(String(30), nullable=False, default="other")
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # manual / imported / external
    source_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    source_reference: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_reference: Mapped[str | None] = mapped_column(Text)
    # 渠道归因只有在录入人明确填写时才存在，不做自动分摊
    channel_source: Mapped[str | None] = mapped_column(String(200))
    channel_medium: Mapped[str | None] = mapped_column(String(200))
    channel_campaign: Mapped[str | None] = mapped_column(String(200))
    recorded_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CampaignSpendHistory(Base):
    """投入记录的追加式审计历史；即使原记录被删除，历史快照仍保留。

    `spend_id` 使用 SET NULL：删除投入记录会同步影响汇总（不再计入实际投入），
    但审计流水与删除前快照不会被一起删掉。
    """

    __tablename__ = "campaign_spend_history"
    __table_args__ = (
        Index("ix_campaign_spend_history_brand", "brand_id", "created_at"),
        Index("ix_campaign_spend_history_spend", "spend_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    spend_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaign_spend_records.id", ondelete="SET NULL")
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    before_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    after_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrowthDecision(Base):
    """资源投入决策：系统生成建议 + 人工审批，不自动执行预算变更。"""

    __tablename__ = "growth_decisions"
    __table_args__ = (
        Index("ix_growth_decisions_brand_status", "brand_id", "status"),
        Index("ix_growth_decisions_brand_type", "brand_id", "decision_type"),
        Index("ix_growth_decisions_brand_created", "brand_id", "created_at"),
        Index("ix_growth_decisions_target", "target_type", "target_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    decision_type: Mapped[str] = mapped_column(String(40), nullable=False)
    # brand / campaign / content / channel
    target_type: Mapped[str] = mapped_column(String(20), nullable=False, default="brand")
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # 面向用户的稳定标识（活动名 / 内容标题 / 渠道 source|medium），便于历史决策回看
    target_label: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    recommendation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    # sufficient / partial / insufficient
    confidence: Mapped[str] = mapped_column(String(20), nullable=False, default="partial")
    # 生成时固化的证据快照，后续数据变化不得覆盖
    evidence_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False, default="")
    proposed_budget_change: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    proposed_budget_currency: Mapped[str | None] = mapped_column(String(10))
    # draft / pending_review / approved / rejected / completed / cancelled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    decided_by: Mapped[str | None] = mapped_column(String(120))
    decision_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GrowthDecisionHistory(Base):
    """决策状态流转历史（追加式，不覆盖）。"""

    __tablename__ = "growth_decision_history"
    __table_args__ = (
        Index("ix_growth_decision_history_decision", "decision_id", "created_at"),
        Index("ix_growth_decision_history_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    decision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("growth_decisions.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
