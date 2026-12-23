"""P4-M28 增长实验与 A/B 测试管理请求/响应模型。

写请求禁止夹带 brand_id、状态、审核结论等服务端事实（创建时 brand_id 仅作为授权范围内
的显式品牌选择，服务端仍要查库核验）；实验归属与变体归属一律由服务端从数据库推导。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ExperimentStatus = Literal["draft", "scheduled", "running", "paused", "completed", "cancelled"]
ExperimentType = Literal["ab_test", "multivariate", "feature_rollout"]
ReviewDecision = Literal["adopt", "reject", "continue", "inconclusive"]
ExperimentEventType = Literal["experiment_exposure", "experiment_conversion", "experiment_exclusion"]


class ExperimentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID | None = None
    campaign_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    objective: str = Field(default="", max_length=5000)
    hypothesis: str = Field(default="", max_length=5000)
    experiment_type: ExperimentType = "ab_test"
    owner_id: uuid.UUID | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    target_metrics: list[str] = Field(default_factory=list, max_length=50)
    guardrail_metrics: list[str] = Field(default_factory=list, max_length=50)
    target_sample_size: int | None = Field(default=None, ge=1)
    traffic_fraction: float | None = Field(default=None, ge=0.0, le=1.0)
    observation_window_minutes: int | None = Field(default=None, ge=1)


class ExperimentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    objective: str | None = Field(default=None, max_length=5000)
    hypothesis: str | None = Field(default=None, max_length=5000)
    experiment_type: ExperimentType | None = None
    campaign_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    target_metrics: list[str] | None = Field(default=None, max_length=50)
    guardrail_metrics: list[str] | None = Field(default=None, max_length=50)
    target_sample_size: int | None = Field(default=None, ge=1)
    traffic_fraction: float | None = Field(default=None, ge=0.0, le=1.0)
    observation_window_minutes: int | None = Field(default=None, ge=1)


class VariantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    config_snapshot: dict[str, Any] = Field(default_factory=dict)
    traffic_weight: int = Field(default=0, ge=0, le=1000000)
    is_control: bool = False


class VariantUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    config_snapshot: dict[str, Any] | None = None
    traffic_weight: int | None = Field(default=None, ge=0, le=1000000)
    is_control: bool | None = None


class AssignmentRequest(BaseModel):
    """正式访客分配请求。

    P4-M28-R2-2：不再接受 variant_id。变体只能由服务端稳定分组决定；
    extra="forbid" 保证客户端一旦传入 variant_id 即被明确拒绝（422），不会静默忽略。
    """

    model_config = ConfigDict(extra="forbid")

    visitor_id: str = Field(min_length=1, max_length=200)
    session_id: str | None = Field(default=None, max_length=200)


class ExperimentEventItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_type: ExperimentEventType
    experiment_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    visitor_id: str = Field(min_length=1, max_length=200)
    session_id: str | None = Field(default=None, max_length=200)
    event_id: str = Field(min_length=1, max_length=200)
    event_time: datetime | None = None
    consent: str = Field(default="unknown", max_length=20)
    context: dict[str, Any] = Field(default_factory=dict)


class ExperimentEventBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tracking_key: str = Field(min_length=1, max_length=64)
    events: list[ExperimentEventItem] = Field(min_length=1, max_length=200)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: ReviewDecision
    note: str = Field(default="", max_length=5000)
    result_id: uuid.UUID | None = None
    create_growth_decision: bool = True
    # P4-M29-1：同一快照的重复复核请求幂等键（可选；缺省时按结论判定重复）
    idempotency_key: str | None = Field(default=None, max_length=120)


class PrivacyDeleteVisitor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    visitor_id: str = Field(min_length=1, max_length=200)
