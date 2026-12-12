from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.tool_context import context_for_http
from app.auth.resource_guard import assert_brand_access, require_resource_brand
from app.core.exceptions import AppError, ConflictError, NotFoundError, ValidationError
from app.db.session import get_db
from app.growth.executor import execute_task
from app.growth.orchestrator import list_tools
from app.growth.report import build_growth_report
from app.growth.signals import generate_growth_tasks
from app.models import AgentRun, ApprovalRequest, GrowthTask, TaskLog
from app.schemas.common import Page
from app.schemas.growth import (
    ApprovalCreate,
    ApprovalOut,
    ApprovalReview,
    AgentRunCreate,
    LogOut,
    RunOut,
    TaskOut,
)
from app.worker.queue import enqueue_agent_run

router = APIRouter(prefix="/api/v1/growth", tags=["M10 增长主控"])


@router.get("/tools",
            dependencies=[Depends(require_permission("growth.view"))])
def tools() -> list[dict]:
    return list_tools()


@router.post("/runs", response_model=RunOut, status_code=202,
             dependencies=[Depends(require_permission("growth.run"))])
async def create_run(payload: AgentRunCreate, db: Session = Depends(get_db),
                     ctx: AuthContext = Depends(get_auth_context)) -> RunOut:
    run = AgentRun(
        brand_id=payload.brand_id,
        mode=payload.mode,
        goal=payload.goal,
        triggered_by=payload.triggered_by,
        results={
            "target_url": payload.target_url,
            "platform_code": payload.platform_code,
            "question_limit": payload.question_limit,
        },
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    await enqueue_agent_run(str(run.id), brand_id=payload.brand_id, ctx=ctx)
    return RunOut.model_validate(run)


@router.get("/runs", response_model=Page[RunOut],
            dependencies=[Depends(require_permission("growth.view"))])
def list_runs(brand_id: uuid.UUID, page: int = Query(1, ge=1),
              page_size: int = Query(20, ge=1, le=100),
              db: Session = Depends(get_db)) -> Page[RunOut]:
    stmt = select(AgentRun).where(AgentRun.brand_id == brand_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(AgentRun.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[RunOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/runs/{run_id}", response_model=RunOut,
            dependencies=[Depends(require_permission("growth.view")),
                          Depends(require_resource_brand(AgentRun, "run_id"))])
def get_run(run_id: uuid.UUID, db: Session = Depends(get_db)) -> RunOut:
    run = db.get(AgentRun, run_id)
    if not run:
        raise NotFoundError("Agent 运行", str(run_id))
    return RunOut.model_validate(run)


@router.get("/runs/{run_id}/logs", response_model=list[LogOut],
            dependencies=[Depends(require_permission("growth.view")),
                          Depends(require_resource_brand(AgentRun, "run_id"))])
def run_logs(run_id: uuid.UUID, db: Session = Depends(get_db)) -> list[LogOut]:
    rows = db.execute(
        select(TaskLog).where(TaskLog.run_id == run_id).order_by(TaskLog.created_at)
    ).scalars()
    return [LogOut.model_validate(r) for r in rows]


@router.post("/plan",
             dependencies=[Depends(require_permission("growth.run"))])
def plan(brand_id: uuid.UUID) -> dict:
    return generate_growth_tasks(str(brand_id))


@router.get("/tasks", response_model=Page[TaskOut],
            dependencies=[Depends(require_permission("growth.view"))])
def list_tasks(brand_id: uuid.UUID, status: str | None = None,
               page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100),
               db: Session = Depends(get_db)) -> Page[TaskOut]:
    stmt = select(GrowthTask).where(GrowthTask.brand_id == brand_id)
    if status:
        stmt = stmt.where(GrowthTask.status == status)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(GrowthTask.priority_score.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[TaskOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/tasks/{task_id}/logs", response_model=list[LogOut],
            dependencies=[Depends(require_permission("growth.view")),
                          Depends(require_resource_brand(GrowthTask, "task_id"))])
def task_logs(task_id: uuid.UUID, db: Session = Depends(get_db)) -> list[LogOut]:
    rows = db.execute(
        select(TaskLog).where(TaskLog.task_id == task_id).order_by(TaskLog.created_at)
    ).scalars()
    return [LogOut.model_validate(r) for r in rows]


@router.post("/tasks/{task_id}/cancel", response_model=TaskOut,
             dependencies=[Depends(require_permission("growth.edit")),
                           Depends(require_resource_brand(GrowthTask, "task_id"))])
def cancel_task(task_id: uuid.UUID, db: Session = Depends(get_db)) -> TaskOut:
    task = db.get(GrowthTask, task_id)
    if not task:
        raise NotFoundError("增长任务", str(task_id))
    if task.status in {"done", "cancelled"}:
        raise ConflictError(f"任务已处于 {task.status}，无法取消")
    task.status = "cancelled"
    db.add(TaskLog(task_id=task.id, run_id=task.run_id, level="warning",
                   event="cancel", message="任务被人工取消"))
    db.commit()
    db.refresh(task)
    return TaskOut.model_validate(task)


@router.post("/tasks/{task_id}/retry", response_model=TaskOut,
             dependencies=[Depends(require_permission("growth.run")),
                           Depends(require_resource_brand(GrowthTask, "task_id"))])
def retry_task(task_id: uuid.UUID, db: Session = Depends(get_db)) -> TaskOut:
    task = db.get(GrowthTask, task_id)
    if not task:
        raise NotFoundError("增长任务", str(task_id))
    if task.status not in {"failed", "blocked", "cancelled"}:
        raise ConflictError("仅失败/阻塞/已取消任务可重试")
    task.status = "open"
    db.add(TaskLog(task_id=task.id, run_id=task.run_id, event="retry", message="任务重新排队"))
    db.commit()
    db.refresh(task)
    return TaskOut.model_validate(task)


@router.post("/tasks/{task_id}/execute", response_model=TaskOut,
             dependencies=[Depends(require_permission("growth.run")),
                           Depends(require_resource_brand(GrowthTask, "task_id"))])
def execute(task_id: uuid.UUID, request: Request, approved: bool = False,
            db: Session = Depends(get_db)) -> TaskOut:
    try:
        tool_context = context_for_http(
            getattr(request.state, "auth", None),
            request_id=request.headers.get("x-request-id"),
        )
        result = execute_task(
            str(task_id), approved=approved, execution_context=tool_context,
        )
    except PermissionError as exc:
        raise AppError("FORBIDDEN", str(exc), status_code=403)
    task = db.get(GrowthTask, task_id)
    return TaskOut.model_validate(task)


@router.post("/approvals", response_model=ApprovalOut, status_code=201,
             dependencies=[Depends(require_permission("growth.approve"))])
def create_approval(payload: ApprovalCreate, db: Session = Depends(get_db),
                    ctx: AuthContext = Depends(get_auth_context)) -> ApprovalOut:
    data = payload.model_dump()
    if payload.task_id is not None:
        # 以数据库真实任务为唯一授权依据：品牌归属、动作类型均不得由请求体决定
        task = db.get(GrowthTask, payload.task_id)
        if not task:
            raise NotFoundError("增长任务", str(payload.task_id))
        if payload.brand_id != task.brand_id:
            raise ValidationError("审批品牌与任务归属品牌不一致")
        if payload.action_type != task.suggested_action:
            raise ValidationError("审批动作类型与任务建议动作不一致")
        assert_brand_access(ctx, task.brand_id, "增长任务审批")
        data["brand_id"] = task.brand_id
        data["task_id"] = task.id
        data["action_type"] = task.suggested_action
    else:
        assert_brand_access(ctx, payload.brand_id, "增长审批")
    approval = ApprovalRequest(**data, status="pending")
    db.add(approval)
    db.commit()
    db.refresh(approval)
    return ApprovalOut.model_validate(approval)


@router.get("/approvals", response_model=Page[ApprovalOut],
            dependencies=[Depends(require_permission("growth.view"))])
def list_approvals(brand_id: uuid.UUID, status: str | None = None,
                   db: Session = Depends(get_db)) -> Page[ApprovalOut]:
    stmt = select(ApprovalRequest).where(ApprovalRequest.brand_id == brand_id)
    if status:
        stmt = stmt.where(ApprovalRequest.status == status)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.order_by(ApprovalRequest.created_at.desc()).limit(100)).scalars()
    return Page(items=[ApprovalOut.model_validate(r) for r in rows], total=total, page=1, page_size=100)


@router.post("/approvals/{approval_id}/review", response_model=ApprovalOut,
             dependencies=[Depends(require_permission("growth.approve")),
                           Depends(require_resource_brand(ApprovalRequest, "approval_id"))])
def review_approval(approval_id: uuid.UUID, payload: ApprovalReview,
                    db: Session = Depends(get_db),
                    auth_ctx: AuthContext = Depends(get_auth_context)) -> ApprovalOut:
    if auth_ctx.auth_type == "jwt" and auth_ctx.user_id:
        reviewer = f"user:{auth_ctx.user_id}"
    elif auth_ctx.auth_type == "api_key" and auth_ctx.api_key_id:
        reviewer = f"api_key:{auth_ctx.api_key_id}"
    else:
        raise AppError("FORBIDDEN", "当前主体不能审批任务", status_code=403)
    approval = db.get(ApprovalRequest, approval_id)
    if not approval:
        raise NotFoundError("审批", str(approval_id))
    if approval.task_id is not None:
        # fail-closed：历史遗留的跨品牌/跨动作审批不得在审核阶段被批准
        task = db.get(GrowthTask, approval.task_id)
        if not task:
            raise ConflictError("审批关联的任务不存在，禁止审核")
        if approval.brand_id != task.brand_id:
            raise ValidationError("审批品牌与关联任务归属品牌不一致，禁止审核")
        if approval.action_type != task.suggested_action:
            raise ValidationError("审批动作类型与关联任务建议动作不一致，禁止审核")
    approval.status = payload.status
    approval.reviewer = reviewer
    approval.review_note = payload.review_note
    approval.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(approval)
    return ApprovalOut.model_validate(approval)


@router.get("/report",
            dependencies=[Depends(require_permission("growth.view"))])
def report(brand_id: uuid.UUID) -> dict:
    return build_growth_report(str(brand_id))
