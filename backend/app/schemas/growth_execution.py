"""P4-M16 增长执行编排 API 契约。

只接受“意图”字段：计划信息、任务信息、负责人、时间与真实业务对象 ID；
状态只能通过专门的动作接口变更，客户端不得直接提交 status。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PlanStatus = Literal["draft", "pending_review", "in_progress", "completed", "cancelled"]
TaskType = Literal[
    "content_research",
    "content_create",
    "content_revise",
    "seo_optimize",
    "geo_optimize",
    "content_review",
    "platform_adapt",
    "publish_prepare",
    "publish_execute",
    "analytics_review",
    "other",
]
Priority = Literal["high", "medium", "low"]


class PlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    decision_id: uuid.UUID
    campaign_id: uuid.UUID | None = None
    plan_name: str = Field(min_length=1, max_length=200)
    objective: str = Field(default="", max_length=4000)
    execution_scope: str = Field(default="mixed", max_length=60)
    priority: Priority = "medium"
    start_at: datetime | None = None
    due_at: datetime | None = None
    owner_user_id: uuid.UUID | None = None
    notes: str = Field(default="", max_length=4000)
    # 是否按决策类型生成建议任务（默认生成，可自由编辑/删除）
    apply_template: bool = True


class PlanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_name: str | None = Field(default=None, min_length=1, max_length=200)
    objective: str | None = Field(default=None, max_length=4000)
    execution_scope: str | None = Field(default=None, max_length=60)
    priority: Priority | None = None
    start_at: datetime | None = None
    due_at: datetime | None = None
    owner_user_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=4000)


class PlanAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=2000)


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID
    execution_plan_id: uuid.UUID
    task_type: TaskType
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=4000)
    priority: Priority = "medium"
    owner_user_id: uuid.UUID | None = None
    due_at: datetime | None = None
    content_asset_id: uuid.UUID | None = None
    content_version_id: uuid.UUID | None = None
    seo_optimization_task_id: uuid.UUID | None = None
    campaign_id: uuid.UUID | None = None
    platform_variant_id: uuid.UUID | None = None
    platform: str | None = Field(default=None, max_length=40)
    external_reference: str | None = Field(default=None, max_length=300)


class TaskUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    priority: Priority | None = None
    owner_user_id: uuid.UUID | None = None
    due_at: datetime | None = None
    content_asset_id: uuid.UUID | None = None
    content_version_id: uuid.UUID | None = None
    seo_optimization_task_id: uuid.UUID | None = None
    campaign_id: uuid.UUID | None = None
    platform_variant_id: uuid.UUID | None = None
    platform: str | None = Field(default=None, max_length=40)
    external_reference: str | None = Field(default=None, max_length=300)
    note: str | None = Field(default=None, max_length=2000)


class TaskAssign(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner_user_id: uuid.UUID
    note: str | None = Field(default=None, max_length=2000)


class TaskAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=2000)
    # 阻塞时可选择进入“阻塞”或“待审核”其中一种挂起状态
    hold_status: Literal["blocked", "review_required"] | None = None
    completion_note: str | None = Field(default=None, max_length=4000)
    result_summary: str | None = Field(default=None, max_length=4000)


class TaskCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=2000)
