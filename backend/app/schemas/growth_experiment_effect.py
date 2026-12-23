"""P4-M29 实验结果采纳与增长执行闭环的请求模型。

边界：只描述请求参数；品牌归属、证据状态与可创建性一律由服务端推导，
调用方不得通过请求体指定品牌、证据状态或审批结果。
"""
from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field


class PlanFromDecisionRequest(BaseModel):
    """从已批准 + 已采纳的实验决策创建待审批执行计划。"""

    model_config = ConfigDict(extra="forbid")

    plan_name: str = Field(min_length=1, max_length=200)
    objective: str = Field(min_length=1, max_length=4000)
    execution_scope: str = Field(min_length=1, max_length=60)
    priority: str = Field(default="medium", pattern="^(high|medium|low)$")
    expected_result: str = Field(default="", max_length=4000)
    verification_metrics: list[str] = Field(default_factory=list, max_length=20)
    notes: str = Field(default="", max_length=4000)
    apply_template: bool = True


class TaskEvidenceLinkRequest(BaseModel):
    """把执行任务与结果快照固化关联（快照归属由服务端校验）。"""

    model_config = ConfigDict(extra="forbid")

    result_snapshot_id: uuid.UUID


class EffectReviewRequest(BaseModel):
    """执行效果复盘参数；观测窗口从任务实际完成时间起算。"""

    model_config = ConfigDict(extra="forbid")

    window_days: int = Field(default=7, ge=1, le=90)
