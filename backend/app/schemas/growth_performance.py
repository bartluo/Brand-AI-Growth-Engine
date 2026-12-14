"""P4-M15 增长表现工作台 API 契约。

只接受"意图"字段：金额、币种、时间、类别、目标对象；
所有统计值（CPA/ROI/ROAS/汇总）由服务端计算，客户端不得提交。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SpendCategory = Literal[
    "content_production", "paid_media", "seo_geo", "agency", "tools", "labor", "other"
]
SpendSourceKind = Literal["manual", "imported", "external"]
AttributionModel = Literal["first_touch", "last_non_direct", "last_touch", "direct"]
DecisionType = Literal[
    "increase_investment",
    "maintain_investment",
    "reduce_investment",
    "pause_and_observe",
    "produce_more_content",
    "optimize_existing_content",
    "investigate_data",
]
DecisionTargetType = Literal["brand", "campaign", "content", "channel"]
DecisionPriority = Literal["high", "medium", "low"]
DecisionConfidence = Literal["sufficient", "partial", "insufficient"]

CURRENCY_PATTERN = "^[A-Za-z0-9]{1,10}$"


class SpendCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    campaign_id: uuid.UUID | None = None
    content_asset_id: uuid.UUID | None = None
    spend_category: SpendCategory = "other"
    amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    currency: str = Field(min_length=1, max_length=10, pattern=CURRENCY_PATTERN)
    occurred_at: datetime
    source_kind: SpendSourceKind = "manual"
    source_reference: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=2000)
    evidence_reference: str | None = Field(default=None, max_length=2000)
    channel_source: str | None = Field(default=None, max_length=200)
    channel_medium: str | None = Field(default=None, max_length=200)
    channel_campaign: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=2000)


class SpendUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_id: uuid.UUID | None = None
    content_asset_id: uuid.UUID | None = None
    spend_category: SpendCategory | None = None
    amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, min_length=1, max_length=10, pattern=CURRENCY_PATTERN)
    occurred_at: datetime | None = None
    source_kind: SpendSourceKind | None = None
    source_reference: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=2000)
    evidence_reference: str | None = Field(default=None, max_length=2000)
    channel_source: str | None = Field(default=None, max_length=200)
    channel_medium: str | None = Field(default=None, max_length=200)
    channel_campaign: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=2000)


class DecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    # true 时按真实数据生成建议草稿；false 时为人工创建
    generate: bool = False
    date_from: date | None = None
    date_to: date | None = None
    attribution_model: AttributionModel = "last_touch"
    decision_type: DecisionType | None = None
    target_type: DecisionTargetType = "brand"
    target_id: uuid.UUID | None = None
    target_label: str = Field(default="", max_length=300)
    recommendation: str = Field(default="", max_length=4000)
    priority: DecisionPriority = "medium"
    confidence: DecisionConfidence = "partial"
    reasoning: str = Field(default="", max_length=4000)
    proposed_budget_change: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    proposed_budget_currency: str | None = Field(
        default=None, min_length=1, max_length=10, pattern=CURRENCY_PATTERN
    )
    evidence_snapshot: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _require_type(self) -> "DecisionCreate":
        if not self.generate and self.decision_type is None:
            raise ValueError("人工创建决策时 decision_type 必填")
        if not self.generate and not self.recommendation.strip():
            raise ValueError("人工创建决策时 recommendation 必填")
        return self


class DecisionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_type: DecisionType | None = None
    recommendation: str | None = Field(default=None, max_length=4000)
    reasoning: str | None = Field(default=None, max_length=4000)
    priority: DecisionPriority | None = None
    proposed_budget_change: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    proposed_budget_currency: str | None = Field(
        default=None, min_length=1, max_length=10, pattern=CURRENCY_PATTERN
    )
    decision_note: str | None = Field(default=None, max_length=4000)
    # 仅在客户端尝试修改证据快照时用于返回明确错误，正常编辑不应提交该字段
    evidence_snapshot: dict[str, Any] | None = None


class DecisionAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=2000)
