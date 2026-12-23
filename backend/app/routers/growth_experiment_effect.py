"""P4-M29 实验结果采纳与增长执行闭环 API。

权限（沿用现有 RBAC 权限码，不新增权限体系）：
- 读取决策候选、可创建性评估、任务证据、效果复盘：`content.view`
- 从决策创建待审批计划、关联任务证据、生成效果复盘：`content.edit`

硬性约束：
- 品牌归属由服务端授权上下文 + 数据库资源共同校验，跨品牌一律 403；
- 只复用 M15 决策、M16 计划/任务/历史与 M28 实验快照，不新建第二套执行系统；
- 不绕过审批：本模块创建的计划固定为 draft，仍需 M16 submit 走审批；
- 不提供自动发布、自动投放、自动调整预算入口。
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request

from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.growth_experiment_effect import service
from app.schemas import growth_experiment_effect as schemas

router = APIRouter(prefix="/api/v1/growth-experiment-effect", tags=["P4-M29 实验决策执行闭环"])

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]


@router.get("/candidates", dependencies=VIEW)
def list_candidates(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(default=None, max_length=20),
    db=Depends(get_db),
):
    return service.list_decision_candidates(db, get_auth_context(request), brand_id, status=status)


@router.get("/decisions/{decision_id}/eligibility", dependencies=VIEW)
def get_eligibility(request: Request, decision_id: uuid.UUID, db=Depends(get_db)):
    return service.evaluate_plan_eligibility(db, get_auth_context(request), decision_id)


@router.post("/decisions/{decision_id}/plan", dependencies=EDIT)
def create_plan(
    request: Request,
    decision_id: uuid.UUID,
    payload: schemas.PlanFromDecisionRequest,
    db=Depends(get_db),
):
    return service.create_plan_from_decision(
        db, get_auth_context(request), decision_id, payload.model_dump()
    )


@router.post("/tasks/{task_id}/evidence", dependencies=EDIT)
def link_evidence(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.TaskEvidenceLinkRequest,
    db=Depends(get_db),
):
    return service.link_task_evidence(
        db, get_auth_context(request), task_id, payload.model_dump()
    )


@router.get("/tasks/{task_id}/evidence", dependencies=VIEW)
def get_task_evidence(request: Request, task_id: uuid.UUID, db=Depends(get_db)):
    return service.list_task_evidence(db, get_auth_context(request), task_id)


@router.post("/tasks/{task_id}/effect-review", dependencies=EDIT)
def create_effect_review(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.EffectReviewRequest,
    db=Depends(get_db),
):
    """生成执行效果复盘（幂等）。

    基线为执行前冻结的实验结果快照；观测为任务实际完成时间之后的实验事件；
    观测窗口为任务完成时间至指定窗口结束时间，快照创建到任务完成之间的事件不计入
    执行后观测；复盘只描述相关变化，不构成因果证明。
    """
    return service.create_effect_review(
        db, get_auth_context(request), task_id, payload.model_dump()
    )


@router.get("/effect-reviews", dependencies=VIEW)
def list_effect_reviews(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    task_id: uuid.UUID | None = Query(default=None),
    db=Depends(get_db),
):
    return service.list_effect_reviews(
        db, get_auth_context(request), brand_id=brand_id, task_id=task_id
    )
