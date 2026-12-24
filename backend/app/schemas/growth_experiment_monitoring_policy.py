"""P4-M31 实验监控策略治理请求/响应模型（全部 extra=forbid）。"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PolicyConfigModel(StrictModel):
    """可配置监控规则（默认值与 M30-R1 规则常量一致）。"""

    window_minutes: int = Field(default=60, ge=1, le=1440)
    srm_alpha: float = Field(default=0.001, ge=1e-9, le=0.1)
    srm_critical_alpha: float = Field(default=1e-6, ge=1e-12, le=0.01)
    srm_min_assignments: int = Field(default=200, ge=50, le=100000)
    srm_min_expected_per_variant: int = Field(default=5, ge=1, le=1000)
    ratio_deviation_warning: float = Field(default=0.05, ge=0.001, le=0.5)
    ratio_deviation_critical: float = Field(default=0.15, ge=0.001, le=0.9)
    exposure_rate_warning: float = Field(default=0.5, ge=0.01, le=1.0)
    duplicate_event_ratio_warning: float = Field(default=0.30, ge=0.01, le=1.0)
    freshness_warning_minutes: int = Field(default=60, ge=1, le=10080)
    freshness_critical_minutes: int = Field(default=240, ge=1, le=43200)
    ingestion_delay_warning_minutes: int = Field(default=30, ge=1, le=10080)
    ingestion_delay_critical_minutes: int = Field(default=120, ge=1, le=43200)
    min_sample_for_metric: int = Field(default=30, ge=1, le=100000)
    event_spike_factor: float = Field(default=5.0, ge=1.1, le=100.0)
    event_spike_min_count: int = Field(default=100, ge=10, le=100000)
    severity_mapping: dict[str, str] = Field(default_factory=dict)
    enabled_rules: dict[str, bool] = Field(default_factory=dict)


class PolicyCreateRequest(StrictModel):
    brand_id: uuid.UUID
    name: str = Field(default="实验运行监控默认策略", max_length=120)
    description: str = Field(default="", max_length=2000)
    config: PolicyConfigModel | None = None
    change_reason: str = Field(default="创建品牌默认策略", max_length=2000)


class PolicyVersionCreateRequest(StrictModel):
    config: PolicyConfigModel
    change_reason: str = Field(min_length=1, max_length=2000)
    base_version_id: uuid.UUID | None = None


class PolicyDraftUpdateRequest(StrictModel):
    config: PolicyConfigModel | None = None
    change_reason: str | None = Field(default=None, max_length=2000)


class PolicyValidateRequest(StrictModel):
    config: dict[str, Any] = Field(default_factory=dict)


class PolicySubmitRequest(StrictModel):
    note: str = Field(default="", max_length=2000)


class PolicyApproveRequest(StrictModel):
    note: str = Field(default="审批通过", max_length=2000)


class PolicyRejectRequest(StrictModel):
    note: str = Field(min_length=1, max_length=2000)


class PolicyPublishRequest(StrictModel):
    effective_from: datetime | None = None
    note: str = Field(default="", max_length=2000)


class PolicyRollbackRequest(StrictModel):
    target_version_id: uuid.UUID
    reason: str = Field(min_length=1, max_length=2000)


class PolicyPreviewRequest(StrictModel):
    window_minutes: int | None = Field(default=None, ge=1, le=1440)
    limit: int = Field(default=100, ge=1, le=200)


class PolicyOut(StrictModel):
    id: uuid.UUID
    brand_id: uuid.UUID
    strategy_id: str
    name: str
    description: str
    created_by: str
    created_at: str
    updated_at: str
    active_version: dict[str, Any] | None = None
    version_count: int | None = None
    latest_version: dict[str, Any] | None = None


class PolicyVersionOut(StrictModel):
    id: uuid.UUID
    brand_id: uuid.UUID
    policy_id: uuid.UUID
    strategy_id: str
    version: int
    status: str
    config: dict[str, Any]
    config_hash: str
    change_reason: str
    review_decision: str | None = None
    reviewer_id: str | None = None
    reviewed_at: str | None = None
    review_note: str
    submitted_by: str | None = None
    submitted_at: str | None = None
    published_by: str | None = None
    published_at: str | None = None
    effective_from: str | None = None
    archived_at: str | None = None
    rollback_from_version_id: str | None = None
    rollback_to_version_id: str | None = None
    idempotency_key: str | None = None
    created_by: str
    created_at: str
    updated_at: str


class PolicyActionOut(StrictModel):
    policy: PolicyOut | None = None
    version: PolicyVersionOut | None = None
    idempotent_replay: bool = False
