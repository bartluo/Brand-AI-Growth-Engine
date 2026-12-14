"""P4-M15 增长表现分析与资源投入决策 API。

权限：
- 读取分析/投入/决策：`content.view`
- 新增/修改/删除投入记录、编辑或生成决策建议：`content.edit`
- 决策审批（批准/驳回/完成/取消）：`content.publish`（与发布同级的高影响操作）

所有写接口都会通过 AuthContext + 品牌隔离校验真实归属；
客户端提交的 brand_id 只是"请求意图"，服务端会再次核对可访问品牌。
"""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, Request

from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.growth_performance import service
from app.schemas import growth_performance as schemas

router = APIRouter(prefix="/api/v1/growth-performance", tags=["P4-M15 增长表现与投入决策"])

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]
ADMIN = [Depends(require_permission("content.publish"))]

MODEL_PATTERN = "^(first_touch|last_non_direct|last_touch|direct)$"


@router.get("/overview", dependencies=VIEW)
def get_overview(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    attribution_model: str = Query(default="last_touch", pattern=MODEL_PATTERN),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.overview(
        db,
        auth,
        brand_id=brand_id,
        date_from=date_from,
        date_to=date_to,
        attribution_model=attribution_model,
    )


@router.get("/channels", dependencies=VIEW)
def get_channels(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    attribution_model: str = Query(default="last_touch", pattern=MODEL_PATTERN),
    sort: str = Query(default="conversions", pattern="^(conversions|visits|conversion_value|actual_spend|cpa)$"),
    direction: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.channels(
        db,
        auth,
        brand_id=brand_id,
        date_from=date_from,
        date_to=date_to,
        attribution_model=attribution_model,
        sort=sort,
        direction=direction,
        page=page,
        page_size=page_size,
    )


@router.get("/campaigns", dependencies=VIEW)
def get_campaigns(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    attribution_model: str = Query(default="last_touch", pattern=MODEL_PATTERN),
    status: str | None = Query(default=None, max_length=20),
    sort: str = Query(default="actual_spend", pattern="^(actual_spend|conversions|conversion_value|cpa|roi|status)$"),
    direction: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.list_campaigns(
        db,
        auth,
        brand_id=brand_id,
        date_from=date_from,
        date_to=date_to,
        attribution_model=attribution_model,
        status=status,
        sort=sort,
        direction=direction,
        page=page,
        page_size=page_size,
    )


@router.get("/campaigns/{campaign_id}", dependencies=VIEW)
def get_campaign_detail(
    request: Request,
    campaign_id: uuid.UUID,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    attribution_model: str = Query(default="last_touch", pattern=MODEL_PATTERN),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.campaign_detail(
        db,
        auth,
        campaign_id,
        date_from=date_from,
        date_to=date_to,
        attribution_model=attribution_model,
    )


@router.get("/contents", dependencies=VIEW)
def get_contents(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    attribution_model: str = Query(default="last_touch", pattern=MODEL_PATTERN),
    performance: str | None = Query(
        default=None, pattern="^(strong|moderate|weak|no_conversion|insufficient_data)$"
    ),
    campaign_id: uuid.UUID | None = Query(default=None),
    sort: str = Query(
        default="sessions",
        pattern="^(sessions|conversions|conversion_value|page_views|gsc_clicks|gsc_impressions)$",
    ),
    direction: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.list_contents(
        db,
        auth,
        brand_id=brand_id,
        date_from=date_from,
        date_to=date_to,
        attribution_model=attribution_model,
        performance=performance,
        campaign_id=campaign_id,
        sort=sort,
        direction=direction,
        page=page,
        page_size=page_size,
    )


@router.get("/contents/{content_asset_id}", dependencies=VIEW)
def get_content_detail(
    request: Request,
    content_asset_id: uuid.UUID,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    attribution_model: str = Query(default="last_touch", pattern=MODEL_PATTERN),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.content_detail(
        db,
        auth,
        content_asset_id,
        date_from=date_from,
        date_to=date_to,
        attribution_model=attribution_model,
    )


# ============================================================
# 投入记录
# ============================================================

@router.get("/spend", dependencies=VIEW)
def list_spend(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    campaign_id: uuid.UUID | None = Query(default=None),
    spend_category: str | None = Query(default=None, max_length=30),
    currency: str | None = Query(default=None, max_length=10),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.list_spend(
        db,
        auth,
        brand_id=brand_id,
        date_from=date_from,
        date_to=date_to,
        campaign_id=campaign_id,
        spend_category=spend_category,
        currency=currency,
        page=page,
        page_size=page_size,
    )


@router.post("/spend", dependencies=EDIT)
def create_spend(request: Request, payload: schemas.SpendCreate, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.create_spend(db, auth, payload.model_dump())


@router.patch("/spend/{spend_id}", dependencies=EDIT)
def update_spend(
    request: Request, spend_id: uuid.UUID, payload: schemas.SpendUpdate, db=Depends(get_db)
):
    auth = get_auth_context(request)
    return service.update_spend(db, auth, spend_id, payload.model_dump(exclude_unset=True))


@router.delete("/spend/{spend_id}", dependencies=EDIT)
def delete_spend(request: Request, spend_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.delete_spend(db, auth, spend_id)


@router.get("/spend/{spend_id}/history", dependencies=VIEW)
def spend_history(request: Request, spend_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.spend_history(db, auth, spend_id)


# ============================================================
# 决策
# ============================================================

@router.get("/decisions", dependencies=VIEW)
def list_decisions(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(default=None, max_length=20),
    decision_type: str | None = Query(default=None, max_length=40),
    target_type: str | None = Query(default=None, max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.list_decisions(
        db,
        auth,
        brand_id=brand_id,
        status=status,
        decision_type=decision_type,
        target_type=target_type,
        page=page,
        page_size=page_size,
    )


@router.post("/decisions", dependencies=EDIT)
def create_decision(request: Request, payload: schemas.DecisionCreate, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.create_decision(db, auth, payload.model_dump())


@router.get("/decisions/{decision_id}", dependencies=VIEW)
def decision_detail(request: Request, decision_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.decision_detail(db, auth, decision_id)


@router.patch("/decisions/{decision_id}", dependencies=EDIT)
def update_decision(
    request: Request, decision_id: uuid.UUID, payload: schemas.DecisionUpdate, db=Depends(get_db)
):
    auth = get_auth_context(request)
    return service.update_decision(db, auth, decision_id, payload.model_dump(exclude_unset=True))


@router.post("/decisions/{decision_id}/submit", dependencies=EDIT)
def submit_decision(
    request: Request, decision_id: uuid.UUID, payload: schemas.DecisionAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    note = payload.note if payload else None
    return service.submit_decision(db, auth, decision_id, note)


@router.post("/decisions/{decision_id}/approve", dependencies=ADMIN)
def approve_decision(
    request: Request, decision_id: uuid.UUID, payload: schemas.DecisionAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    note = payload.note if payload else None
    return service.approve_decision(db, auth, decision_id, note)


@router.post("/decisions/{decision_id}/reject", dependencies=ADMIN)
def reject_decision(
    request: Request, decision_id: uuid.UUID, payload: schemas.DecisionAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    note = payload.note if payload else None
    return service.reject_decision(db, auth, decision_id, note)


@router.post("/decisions/{decision_id}/complete", dependencies=ADMIN)
def complete_decision(
    request: Request, decision_id: uuid.UUID, payload: schemas.DecisionAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    note = payload.note if payload else None
    return service.complete_decision(db, auth, decision_id, note)


@router.post("/decisions/{decision_id}/cancel", dependencies=EDIT)
def cancel_decision(
    request: Request, decision_id: uuid.UUID, payload: schemas.DecisionAction | None = None,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    note = payload.note if payload else None
    return service.cancel_decision(db, auth, decision_id, note)
