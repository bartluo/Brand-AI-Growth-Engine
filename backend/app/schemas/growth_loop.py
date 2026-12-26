"""P4-M34 request / response schemas（严格 extra=forbid，不接受客户端伪造身份）。"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SignalIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    source_type: Literal[
        "seo_geo", "content_performance", "growth_campaign",
        "experiment_monitoring", "governance_analysis", "implementation_verification",
    ]
    source_ref: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=300)
    summary: str = Field(default="", max_length=4000)
    observed_at: datetime
    window_start: datetime | None = None
    window_end: datetime | None = None
    evidence_refs: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    data_state: Literal["available", "insufficient", "stale", "unavailable"] = "available"
    dedup_key: str | None = Field(default=None, max_length=200)
    start_flow: bool = True
    decision_type: str = Field(default="content_optimization", max_length=60)
    target_type: str = Field(default="brand", max_length=40)
    target_id: str | None = Field(default=None, max_length=120)
    target_label: str | None = Field(default=None, max_length=200)
    content_title: str | None = Field(default=None, max_length=300)
    content_type: str = Field(default="article", max_length=40)
    platform: str = Field(default="website", max_length=40)
    plan_name: str | None = Field(default=None, max_length=200)
    task_title: str | None = Field(default=None, max_length=300)
    owner_user_id: uuid.UUID | None = None
    before_window_start: datetime | None = None
    before_window_end: datetime | None = None
    after_window_start: datetime | None = None
    after_window_end: datetime | None = None
    metric_definitions: dict[str, Any] = Field(default_factory=dict)


class FlowCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    signal_id: uuid.UUID
    decision_type: str = Field(default="content_optimization", max_length=60)
    target_type: str = Field(default="brand", max_length=40)
    target_id: str | None = Field(default=None, max_length=120)
    target_label: str | None = Field(default=None, max_length=200)
    content_title: str | None = Field(default=None, max_length=300)
    content_type: str = Field(default="article", max_length=40)
    platform: str = Field(default="website", max_length=40)
    plan_name: str | None = Field(default=None, max_length=200)
    task_title: str | None = Field(default=None, max_length=300)
    owner_user_id: uuid.UUID | None = None
    before_window_start: datetime | None = None
    before_window_end: datetime | None = None
    after_window_start: datetime | None = None
    after_window_end: datetime | None = None
    metric_definitions: dict[str, Any] = Field(default_factory=dict)


class HumanDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=2000)
    owner_user_id: uuid.UUID | None = None
    plan_name: str | None = Field(default=None, max_length=200)
    task_title: str | None = Field(default=None, max_length=300)


class HumanContentApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=2000)
    scheduled_at: datetime | None = None
    publish_mode: Literal["draft", "publish", "manual"] = "publish"
    publishing_connection_id: uuid.UUID | None = None


class HumanRetestReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["confirm", "reject"]
    note: str = Field(default="", max_length=2000)


class FlowControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["pause", "resume", "cancel", "retry", "recover"]
    note: str = Field(default="", max_length=2000)
    step_key: str | None = Field(default=None, max_length=60)


class N8nCallbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_id: str = Field(min_length=1, max_length=120)
    execution_id: str = Field(min_length=1, max_length=160)
    brand_id: uuid.UUID
    flow_id: uuid.UUID | None = None
    step_id: uuid.UUID | None = None
    status: Literal["success", "failed"]
    error_message: str | None = Field(default=None, max_length=2000)
    payload: dict[str, Any] = Field(default_factory=dict)
