"""P4-M13 SEO/GEO 内容优化建议与执行闭环 API。

权限：
- 读取（机会、任务、证据、效果）：`content.view`
- 扫描、创建/编辑任务、生成建议、提交审批、关闭任务：`content.edit`
- 批准 / 驳回：`content.publish`（审批动作与发布同级）

所有接口使用真实 AuthContext、品牌隔离与资源归属校验；
任务状态只能由服务端状态机推进，请求体不接受状态字段。
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.models import SEOOptimizationTask
from app.schemas import seo_optimization as schemas
from app.seo_optimization import engine, service

router = APIRouter(prefix="/api/v1/seo-optimization", tags=["P4-M13 SEO/GEO 内容优化"])

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]
APPROVE = [Depends(require_permission("content.publish"))]


def _commit(db) -> None:
    db.commit()


@router.get("/rules", dependencies=VIEW)
def get_rules() -> dict[str, Any]:
    """评分规则与阈值：前端展示，不在前端硬编码。"""
    return engine.rules_payload()


@router.get("/opportunities", dependencies=VIEW)
def list_opportunities(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    opportunity_types: list[str] | None = Query(default=None),
    db=Depends(get_db),
):
    """只读机会列表（不落任务），用于"发现机会"视图。"""
    auth = get_auth_context(request)
    service.resolve_brand_scope(db, auth, brand_id)
    begin, finish = service.default_range(date_from, date_to)
    scan = engine.detect_opportunities(
        db, brand_id=brand_id, start=begin, end=finish, opportunity_types=opportunity_types
    )
    existing = {
        (task.content_asset_id, task.opportunity_type)
        for task in db.scalars(
            select(SEOOptimizationTask).where(
                SEOOptimizationTask.brand_id == brand_id,
                SEOOptimizationTask.task_status.in_(service.OPEN_STATUSES),
            )
        ).all()
    }
    items = [
        {
            "content_asset_id": str(candidate.content_asset_id),
            "opportunity_type": candidate.opportunity_type,
            "opportunity_label": engine.OPPORTUNITY_LABELS.get(candidate.opportunity_type),
            "priority": candidate.priority,
            "score": candidate.score,
            "score_breakdown": candidate.score_breakdown,
            "evidence_snapshot": candidate.evidence,
            "baseline_metrics": candidate.baseline_metrics,
            "source_page_url": candidate.source_page_url,
            "date_from": candidate.date_from,
            "date_to": candidate.date_to,
            "recommendation": candidate.recommendation,
            "has_open_task": (candidate.content_asset_id, candidate.opportunity_type) in existing,
        }
        for candidate in scan["candidates"]
    ]
    return {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": finish,
        "data_state": scan["data_state"],
        "insufficient_data": scan["insufficient_data"],
        "unmatched_page_count": scan["unmatched_page_count"],
        "counts_by_type": scan["counts_by_type"],
        "notes": scan["notes"],
        "items": items,
    }


@router.post("/opportunities/scan", dependencies=EDIT)
def scan_opportunities(
    request: Request,
    payload: schemas.OpportunityScanIn,
    db=Depends(get_db),
):
    result = service.scan_opportunities(
        db,
        get_auth_context(request),
        brand_id=payload.brand_id,
        start=payload.date_from,
        end=payload.date_to,
        opportunity_types=list(payload.opportunity_types) if payload.opportunity_types else None,
    )
    _commit(db)
    return result


@router.get("/overview", dependencies=VIEW)
def get_overview(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    db=Depends(get_db),
):
    return service.overview(
        db, get_auth_context(request), brand_id=brand_id, start=date_from, end=date_to
    )


@router.get("/tasks", dependencies=VIEW, response_model=schemas.TaskListOut)
def list_tasks(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    opportunity_type: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    task_status: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db=Depends(get_db),
):
    return service.list_tasks(
        db,
        get_auth_context(request),
        brand_id=brand_id,
        opportunity_type=opportunity_type,
        priority=priority,
        task_status=task_status,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )


@router.post("/tasks", dependencies=EDIT, status_code=201)
def create_task(
    request: Request,
    payload: schemas.TaskCreate,
    db=Depends(get_db),
):
    result = service.create_task_from_opportunity(db, get_auth_context(request), payload)
    _commit(db)
    return result


@router.get("/tasks/{task_id}", dependencies=VIEW)
def get_task(
    request: Request,
    task_id: uuid.UUID,
    db=Depends(get_db),
):
    task = service.get_task_or_404(db, get_auth_context(request), task_id)
    return service.serialize_task(db, task, with_history=True)


@router.patch("/tasks/{task_id}", dependencies=EDIT)
def update_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.TaskUpdate,
    db=Depends(get_db),
):
    result = service.update_task(db, get_auth_context(request), task_id, payload)
    _commit(db)
    return result


@router.post("/tasks/{task_id}/generate", dependencies=EDIT)
def generate_task(
    request: Request,
    task_id: uuid.UUID,
    db=Depends(get_db),
):
    try:
        result = service.generate_task_suggestion(db, get_auth_context(request), task_id)
    except service.ApiException:
        db.rollback()
        raise
    _commit(db)
    return result


@router.post("/tasks/{task_id}/submit", dependencies=EDIT)
def submit_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.ActionNote | None = None,
    db=Depends(get_db),
):
    result = service.submit_task(db, get_auth_context(request), task_id)
    _commit(db)
    return result


@router.post("/tasks/{task_id}/approve", dependencies=APPROVE)
def approve_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.ActionNote | None = None,
    db=Depends(get_db),
):
    note = payload.note if payload else None
    result = service.approve_task(db, get_auth_context(request), task_id, note)
    _commit(db)
    return result


@router.post("/tasks/{task_id}/reject", dependencies=APPROVE)
def reject_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.RejectIn,
    db=Depends(get_db),
):
    result = service.reject_task(db, get_auth_context(request), task_id, payload.reason)
    _commit(db)
    return result


@router.post("/tasks/{task_id}/create-version", dependencies=EDIT)
def create_version(
    request: Request,
    task_id: uuid.UUID,
    db=Depends(get_db),
):
    result = service.create_content_version(db, get_auth_context(request), task_id)
    _commit(db)
    return result


@router.post("/tasks/{task_id}/close", dependencies=EDIT)
def close_task(
    request: Request,
    task_id: uuid.UUID,
    payload: schemas.CloseIn | None = None,
    db=Depends(get_db),
):
    reason = payload.reason if payload else None
    result = service.close_task(db, get_auth_context(request), task_id, reason)
    _commit(db)
    return result


@router.post("/tasks/{task_id}/complete", dependencies=EDIT)
def complete_task(
    request: Request,
    task_id: uuid.UUID,
    db=Depends(get_db),
):
    result = service.complete_task(db, get_auth_context(request), task_id)
    _commit(db)
    return result


@router.post("/tasks/{task_id}/sync", dependencies=EDIT)
def sync_task_stage(
    request: Request,
    task_id: uuid.UUID,
    db=Depends(get_db),
):
    result = service.sync_stage(db, get_auth_context(request), task_id)
    _commit(db)
    return result


@router.get("/tasks/{task_id}/history", dependencies=VIEW)
def task_history(
    request: Request,
    task_id: uuid.UUID,
    db=Depends(get_db),
):
    task = service.get_task_or_404(db, get_auth_context(request), task_id)
    return service.history_payload(db, task)


@router.get("/tasks/{task_id}/versions/diff", dependencies=VIEW)
def task_version_diff(
    request: Request,
    task_id: uuid.UUID,
    db=Depends(get_db),
):
    return service.version_diff(db, get_auth_context(request), task_id)


@router.get("/tasks/{task_id}/performance", dependencies=VIEW)
def task_performance(
    request: Request,
    task_id: uuid.UUID,
    baseline_from: date | None = Query(default=None),
    baseline_to: date | None = Query(default=None),
    post_from: date | None = Query(default=None),
    post_to: date | None = Query(default=None),
    db=Depends(get_db),
):
    return service.task_performance(
        db,
        get_auth_context(request),
        task_id,
        baseline_from=baseline_from,
        baseline_to=baseline_to,
        post_from=post_from,
        post_to=post_to,
    )


@router.get("/performance", dependencies=VIEW)
def asset_performance(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    content_asset_id: uuid.UUID = Query(...),
    db=Depends(get_db),
):
    return service.asset_performance(
        db, get_auth_context(request), brand_id=brand_id, content_asset_id=content_asset_id
    )
