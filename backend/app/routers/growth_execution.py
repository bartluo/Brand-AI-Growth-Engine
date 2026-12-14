"""P4-M16 增长执行编排与任务闭环 API。

权限（沿用现有 RBAC 权限码）：
- 读取总览/计划/任务/联动/历史：`content.view`
- 创建/编辑计划与任务、提交计划、分派/领取/状态流转：`content.edit`
- 启动/完成/取消计划（高影响状态转换）：`content.publish`

所有接口使用真实 AuthContext + 品牌隔离；服务端逐项校验决策、活动、内容、
优化任务、平台版本与品牌归属，跨品牌关联一律拒绝。
"""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, Request

from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.growth_execution import service
from app.schemas import growth_execution as schemas

router = APIRouter(prefix="/api/v1/growth-execution", tags=["P4-M16 增长执行编排"])

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]
ADMIN = [Depends(require_permission("content.publish"))]

PLAN_SORT_PATTERN = "^(created_at|due_at|updated_at)$"
TASK_SORT_PATTERN = "^(created_at|due_at|updated_at|priority)$"
DIRECTION_PATTERN = "^(asc|desc)$"


@router.get("/overview", dependencies=VIEW)
def get_overview(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.overview(db, auth, brand_id=brand_id, date_from=date_from, date_to=date_to)


# ============================================================
# 执行计划
# ============================================================

@router.get("/plans", dependencies=VIEW)
def list_plans(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(default=None, max_length=20),
    decision_id: uuid.UUID | None = Query(default=None),
    campaign_id: uuid.UUID | None = Query(default=None),
    owner: str | None = Query(default=None, max_length=40),
    overdue: bool | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    sort: str = Query(default="created_at", pattern=PLAN_SORT_PATTERN),
    direction: str = Query(default="desc", pattern=DIRECTION_PATTERN),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.list_plans(
        db,
        auth,
        brand_id=brand_id,
        status=status,
        decision_id=decision_id,
        campaign_id=campaign_id,
        owner=owner,
        overdue=overdue,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
        direction=direction,
        page=page,
        page_size=page_size,
    )


@router.post("/plans", dependencies=EDIT)
def create_plan(request: Request, payload: schemas.PlanCreate, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.create_plan(db, auth, payload.model_dump())


@router.get("/plans/{plan_id}", dependencies=VIEW)
def get_plan(request: Request, plan_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.plan_detail(db, auth, plan_id)


@router.patch("/plans/{plan_id}", dependencies=EDIT)
def update_plan(
    request: Request, plan_id: uuid.UUID, payload: schemas.PlanUpdate, db=Depends(get_db)
):
    auth = get_auth_context(request)
    return service.update_plan(db, auth, plan_id, payload.model_dump(exclude_unset=True))


@router.post("/plans/{plan_id}/submit", dependencies=EDIT)
def submit_plan(
    request: Request,
    plan_id: uuid.UUID,
    payload: schemas.PlanAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.submit_plan(db, auth, plan_id, payload.note if payload else None)


@router.post("/plans/{plan_id}/start", dependencies=ADMIN)
def start_plan(
    request: Request,
    plan_id: uuid.UUID,
    payload: schemas.PlanAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.start_plan(db, auth, plan_id, payload.note if payload else None)


@router.post("/plans/{plan_id}/complete", dependencies=ADMIN)
def complete_plan(
    request: Request,
    plan_id: uuid.UUID,
    payload: schemas.PlanAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.complete_plan(db, auth, plan_id, payload.note if payload else None)


@router.post("/plans/{plan_id}/cancel", dependencies=ADMIN)
def cancel_plan(
    request: Request,
    plan_id: uuid.UUID,
    payload: schemas.PlanAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.cancel_plan(db, auth, plan_id, payload.note if payload else None)


@router.get("/plans/{plan_id}/tasks", dependencies=VIEW)
def list_plan_tasks(
    request: Request,
    plan_id: uuid.UUID,
    status: str | None = Query(default=None, max_length=20),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.list_plan_tasks(db, auth, plan_id, status=status)


# ============================================================
# 执行任务
# ============================================================

@router.get("/tasks", dependencies=VIEW)
def list_tasks(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    plan_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, max_length=20),
    task_type: str | None = Query(default=None, max_length=40),
    owner: str | None = Query(default=None, max_length=40),
    overdue: bool | None = Query(default=None),
    campaign_id: uuid.UUID | None = Query(default=None),
    content_asset_id: uuid.UUID | None = Query(default=None),
    due_from: date | None = Query(default=None),
    due_to: date | None = Query(default=None),
    sort: str = Query(default="due_at", pattern=TASK_SORT_PATTERN),
    direction: str = Query(default="asc", pattern=DIRECTION_PATTERN),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.list_tasks(
        db,
        auth,
        brand_id=brand_id,
        plan_id=plan_id,
        status=status,
        task_type=task_type,
        owner=owner,
        overdue=overdue,
        campaign_id=campaign_id,
        content_asset_id=content_asset_id,
        due_from=due_from,
        due_to=due_to,
        sort=sort,
        direction=direction,
        page=page,
        page_size=page_size,
    )


@router.post("/tasks", dependencies=EDIT)
def create_task(request: Request, payload: schemas.TaskCreate, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.create_task(db, auth, payload.model_dump())


@router.get("/tasks/{task_id}", dependencies=VIEW)
def get_task(request: Request, task_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.task_detail(db, auth, task_id)


@router.patch("/tasks/{task_id}", dependencies=EDIT)
def update_task(
    request: Request, task_id: uuid.UUID, payload: schemas.TaskUpdate, db=Depends(get_db)
):
    auth = get_auth_context(request)
    return service.update_task(db, auth, task_id, payload.model_dump(exclude_unset=True))


@router.delete("/tasks/{task_id}", dependencies=EDIT)
def delete_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.TaskCancel | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.delete_task(db, auth, task_id, payload.note if payload else None)


@router.post("/tasks/{task_id}/assign", dependencies=EDIT)
def assign_task(
    request: Request, task_id: uuid.UUID, payload: schemas.TaskAssign, db=Depends(get_db)
):
    auth = get_auth_context(request)
    return service.task_action(db, auth, task_id, "assign", payload.model_dump())


@router.post("/tasks/{task_id}/claim", dependencies=EDIT)
def claim_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.TaskAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.task_action(db, auth, task_id, "claim", payload.model_dump() if payload else {})


@router.post("/tasks/{task_id}/start", dependencies=EDIT)
def start_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.TaskAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.task_action(db, auth, task_id, "start", payload.model_dump() if payload else {})


@router.post("/tasks/{task_id}/block", dependencies=EDIT)
def block_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.TaskAction,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.task_action(db, auth, task_id, "block", payload.model_dump())


@router.post("/tasks/{task_id}/resume", dependencies=EDIT)
def resume_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.TaskAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.task_action(db, auth, task_id, "resume", payload.model_dump() if payload else {})


@router.post("/tasks/{task_id}/complete", dependencies=EDIT)
def complete_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.TaskAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.task_action(db, auth, task_id, "complete", payload.model_dump() if payload else {})


@router.post("/tasks/{task_id}/cancel", dependencies=EDIT)
def cancel_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.TaskAction,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.task_action(db, auth, task_id, "cancel", payload.model_dump())


@router.get("/tasks/{task_id}/history", dependencies=VIEW)
def get_task_history(request: Request, task_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.task_history(db, auth, task_id)


@router.get("/tasks/{task_id}/links", dependencies=VIEW)
def get_task_links(request: Request, task_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.task_links(db, auth, task_id)


# ============================================================
# 决策联动
# ============================================================

@router.get("/decisions/{decision_id}/plans", dependencies=VIEW)
def get_decision_plans(request: Request, decision_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.decision_plans(db, auth, decision_id)


@router.get("/decisions/{decision_id}/suggested-tasks", dependencies=VIEW)
def get_decision_suggested_tasks(request: Request, decision_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.suggested_tasks(db, auth, decision_id)
