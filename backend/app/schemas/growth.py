from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AgentRunCreate(BaseModel):
    brand_id: uuid.UUID
    mode: str = Field(pattern="^(INIT|AUDIT|GROWTH|MONITOR)$")
    goal: str = Field(min_length=4, max_length=500)
    target_url: str | None = None
    platform_code: str | None = "ark-doubao"
    question_limit: int | None = 5
    triggered_by: str = "manual"


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    mode: str
    goal: str
    status: str
    steps: list
    results: dict
    error_detail: str | None
    triggered_by: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    category: str
    source_module: str
    impact: int
    confidence: int
    urgency: int
    effort: int
    priority_score: float
    score_reasons: dict
    suggested_action: str
    requires_approval: bool
    status: str
    result_summary: str | None
    run_id: uuid.UUID | None
    created_at: datetime


class ApprovalCreate(BaseModel):
    brand_id: uuid.UUID
    task_id: uuid.UUID | None = None
    action_type: str = Field(max_length=40)
    target_ref: dict = Field(default_factory=dict)
    payload: dict = Field(default_factory=dict)
    reason: str = Field(min_length=4, max_length=1000)


class ApprovalReview(BaseModel):
    status: str = Field(pattern="^(approved|rejected)$")
    reviewer: str = "manual"
    review_note: str | None = None


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    brand_id: uuid.UUID
    task_id: uuid.UUID | None
    action_type: str
    target_ref: dict
    payload: dict
    reason: str
    status: str
    reviewer: str | None
    review_note: str | None
    reviewed_at: datetime | None
    created_at: datetime


class LogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    task_id: uuid.UUID | None
    run_id: uuid.UUID | None
    level: str
    event: str
    message: str
    detail: dict
    created_at: datetime
