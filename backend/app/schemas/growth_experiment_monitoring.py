"""P4-M30 增长实验运行监控与异常治理请求模型（全部 extra=forbid）。"""
from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field


class AnomalyActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(default="", max_length=2000)
    assignee_id: uuid.UUID | None = None


class ManualInspectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    experiment_id: uuid.UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=120)
