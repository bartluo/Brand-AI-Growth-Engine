"""P4-M32 监控治理成效分析请求 Schema（全部 extra=forbid，不接受身份/权限字段）。"""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.growth_experiment_monitoring.governance_metrics import FEEDBACK_TYPES
from app.models.growth_experiment_monitoring_governance import RECOMMENDATION_STATUSES


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WindowRequest(StrictModel):
    brand_id: uuid.UUID
    window_start: datetime | None = None
    window_end: datetime | None = None


class FeedbackCreateRequest(StrictModel):
    brand_id: uuid.UUID
    anomaly_id: uuid.UUID
    feedback_type: str = Field(...)
    note: str = Field(min_length=1, max_length=2000)
    correction_of_id: uuid.UUID | None = None

    @field_validator("feedback_type")
    @classmethod
    def check_feedback_type(cls, value: str) -> str:
        if value not in FEEDBACK_TYPES:
            raise ValueError(f"feedback_type 必须为 {FEEDBACK_TYPES} 之一")
        return value


class RecommendationReviewRequest(StrictModel):
    status: str = Field(...)
    note: str = Field(min_length=1, max_length=2000)

    @field_validator("status")
    @classmethod
    def check_status(cls, value: str) -> str:
        if value not in RECOMMENDATION_STATUSES:
            raise ValueError(f"status 必须为 {RECOMMENDATION_STATUSES} 之一")
        return value
