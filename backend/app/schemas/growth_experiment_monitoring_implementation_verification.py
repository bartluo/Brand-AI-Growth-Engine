"""P4-M33 实施追踪与效果复验请求 Schema（extra=forbid，不接受任何身份/权限字段）。"""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.growth_experiment_monitoring.implementation_tracking import EVIDENCE_STATUSES, IMPLEMENTATION_TRANSITIONS
from app.models.growth_experiment_monitoring_implementation_verification import HUMAN_REVIEW_STATUSES


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


ALL_IMPLEMENTATION_STATUSES = tuple(sorted({s for targets in IMPLEMENTATION_TRANSITIONS.values() for s in targets} | set(IMPLEMENTATION_TRANSITIONS)))


class ImplementationCreateRequest(StrictModel):
    brand_id: uuid.UUID
    recommendation_id: uuid.UUID
    implementation_code: str = Field(min_length=3, max_length=64)
    description: str = Field(min_length=2, max_length=2000)


class PolicyLinkRequest(StrictModel):
    policy_id: uuid.UUID
    before_policy_version_id: uuid.UUID
    after_policy_version_id: uuid.UUID
    publish_audit_id: uuid.UUID | None = None
    effective_from: datetime | None = None
    note: str = Field(default="", max_length=2000)


class StatusTransitionRequest(StrictModel):
    status: str = Field(...)
    note: str = Field(min_length=2, max_length=2000)

    @field_validator("status")
    @classmethod
    def check_status(cls, value: str) -> str:
        if value not in ALL_IMPLEMENTATION_STATUSES:
            raise ValueError(f"status 必须为 {ALL_IMPLEMENTATION_STATUSES} 之一")
        return value


class CorrectionRequest(StrictModel):
    note: str = Field(min_length=2, max_length=2000)
    evidence_status: str | None = None
    status: str | None = None

    @field_validator("evidence_status")
    @classmethod
    def check_evidence_status(cls, value: str | None) -> str | None:
        if value is not None and value not in EVIDENCE_STATUSES:
            raise ValueError(f"evidence_status 必须为 {EVIDENCE_STATUSES} 之一")
        return value

    @field_validator("status")
    @classmethod
    def check_status(cls, value: str | None) -> str | None:
        if value is not None and value not in ALL_IMPLEMENTATION_STATUSES:
            raise ValueError(f"status 必须为 {ALL_IMPLEMENTATION_STATUSES} 之一")
        return value


class VerificationCreateRequest(StrictModel):
    before_window_start: datetime
    before_window_end: datetime
    after_window_start: datetime
    after_window_end: datetime
    anomaly_type: str | None = Field(default=None, max_length=40)


class VerificationReviewRequest(StrictModel):
    decision: str = Field(...)
    note: str = Field(min_length=2, max_length=2000)

    @field_validator("decision")
    @classmethod
    def check_decision(cls, value: str) -> str:
        if value not in ("confirm", "reject", "correct"):
            raise ValueError("decision 必须为 confirm / reject / correct 之一")
        return value


__all__ = [
    "HUMAN_REVIEW_STATUSES",
    "ImplementationCreateRequest",
    "PolicyLinkRequest",
    "StatusTransitionRequest",
    "CorrectionRequest",
    "VerificationCreateRequest",
    "VerificationReviewRequest",
]
