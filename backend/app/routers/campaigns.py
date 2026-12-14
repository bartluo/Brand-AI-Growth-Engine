"""P4-M11 增长活动与内容战役工作台 API。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.campaigns import service
from app.db.session import get_db
from app.schemas import campaign as schemas

router = APIRouter(prefix="/api/v1/campaigns", tags=["P4-M11 增长活动"])

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]
EXECUTE = [Depends(require_permission("content.publish"))]


@router.get("", dependencies=VIEW, response_model=schemas.CampaignListOut)
def list_campaigns(
    request: Request,
    brand_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    campaign_type: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db=Depends(get_db),
):
    auth: AuthContext = get_auth_context(request)
    return service.list_campaigns(
        db, auth, brand_id=brand_id, status=status, campaign_type=campaign_type, page=page, page_size=page_size
    )


@router.post("", dependencies=EDIT, response_model=schemas.CampaignOut, status_code=201)
def create_campaign(request: Request, payload: schemas.CampaignCreate, db=Depends(get_db)):
    auth: AuthContext = get_auth_context(request)
    result = service.create_campaign(db, auth, payload)
    db.commit()
    return result


@router.get("/{campaign_id}", dependencies=VIEW, response_model=schemas.CampaignDetailOut)
def get_campaign(request: Request, campaign_id: uuid.UUID, db=Depends(get_db)):
    return service.get_campaign_detail(db, get_auth_context(request), campaign_id)


@router.patch("/{campaign_id}", dependencies=EDIT, response_model=schemas.CampaignOut)
def update_campaign(request: Request, campaign_id: uuid.UUID, payload: schemas.CampaignPatch, db=Depends(get_db)):
    result = service.update_campaign(db, get_auth_context(request), campaign_id, payload)
    db.commit()
    return result


@router.delete("/{campaign_id}", dependencies=EDIT, status_code=204)
def delete_campaign(request: Request, campaign_id: uuid.UUID, db=Depends(get_db)):
    service.delete_campaign(db, get_auth_context(request), campaign_id)
    db.commit()


@router.post("/{campaign_id}/activate", dependencies=EXECUTE, response_model=schemas.CampaignOut)
def activate_campaign(request: Request, campaign_id: uuid.UUID, db=Depends(get_db)):
    result = service.change_status(db, get_auth_context(request), campaign_id, "active")
    db.commit()
    return result


@router.post("/{campaign_id}/pause", dependencies=EXECUTE, response_model=schemas.CampaignOut)
def pause_campaign(request: Request, campaign_id: uuid.UUID, db=Depends(get_db)):
    result = service.change_status(db, get_auth_context(request), campaign_id, "paused")
    db.commit()
    return result


@router.post("/{campaign_id}/complete", dependencies=EXECUTE, response_model=schemas.CampaignOut)
def complete_campaign(request: Request, campaign_id: uuid.UUID, db=Depends(get_db)):
    result = service.change_status(db, get_auth_context(request), campaign_id, "completed")
    db.commit()
    return result


@router.post("/{campaign_id}/cancel", dependencies=EXECUTE, response_model=schemas.CampaignOut)
def cancel_campaign(request: Request, campaign_id: uuid.UUID, db=Depends(get_db)):
    result = service.change_status(db, get_auth_context(request), campaign_id, "cancelled")
    db.commit()
    return result


@router.get("/{campaign_id}/overview", dependencies=VIEW, response_model=schemas.CampaignOverviewOut)
def get_overview(request: Request, campaign_id: uuid.UUID, db=Depends(get_db)):
    return service.get_overview(db, get_auth_context(request), campaign_id)


@router.get("/{campaign_id}/contents", dependencies=VIEW, response_model=list[schemas.CampaignContentOut])
def list_contents(request: Request, campaign_id: uuid.UUID, db=Depends(get_db)):
    return service.list_contents(db, get_auth_context(request), campaign_id)


@router.post("/{campaign_id}/contents", dependencies=EDIT, response_model=schemas.CampaignContentOut, status_code=201)
def add_content(request: Request, campaign_id: uuid.UUID, payload: schemas.CampaignContentCreate, db=Depends(get_db)):
    result = service.add_content(db, get_auth_context(request), campaign_id, payload)
    db.commit()
    return result


@router.patch("/{campaign_id}/contents/{content_id}", dependencies=EDIT, response_model=schemas.CampaignContentOut)
def update_content(
    request: Request,
    campaign_id: uuid.UUID,
    content_id: uuid.UUID,
    payload: schemas.CampaignContentPatch,
    db=Depends(get_db),
):
    result = service.update_content(db, get_auth_context(request), campaign_id, content_id, payload)
    db.commit()
    return result


@router.delete("/{campaign_id}/contents/{content_id}", dependencies=EDIT, status_code=204)
def remove_content(request: Request, campaign_id: uuid.UUID, content_id: uuid.UUID, db=Depends(get_db)):
    service.remove_content(db, get_auth_context(request), campaign_id, content_id)
    db.commit()


@router.get("/{campaign_id}/metrics", dependencies=VIEW, response_model=list[schemas.CampaignMetricOut])
def list_metrics(
    request: Request,
    campaign_id: uuid.UUID,
    include_history: bool = Query(default=False),
    db=Depends(get_db),
):
    return service.list_metrics(db, get_auth_context(request), campaign_id, include_history=include_history)


@router.post("/{campaign_id}/metrics", dependencies=EDIT, response_model=schemas.CampaignMetricOut, status_code=201)
def create_metric(request: Request, campaign_id: uuid.UUID, payload: schemas.CampaignMetricCreate, db=Depends(get_db)):
    result = service.create_metric(db, get_auth_context(request), campaign_id, payload)
    db.commit()
    return result


@router.patch("/{campaign_id}/metrics/{metric_id}", dependencies=EDIT, response_model=schemas.CampaignMetricOut)
def update_metric(
    request: Request,
    campaign_id: uuid.UUID,
    metric_id: uuid.UUID,
    payload: schemas.CampaignMetricPatch,
    db=Depends(get_db),
):
    result = service.update_metric(db, get_auth_context(request), campaign_id, metric_id, payload)
    db.commit()
    return result


@router.get("/{campaign_id}/tracking-links", dependencies=VIEW, response_model=list[schemas.CampaignTrackingLinkOut])
def list_tracking_links(request: Request, campaign_id: uuid.UUID, db=Depends(get_db)):
    return service.list_tracking_links(db, get_auth_context(request), campaign_id)


@router.post("/{campaign_id}/tracking-links", dependencies=EDIT, response_model=schemas.CampaignTrackingLinkOut, status_code=201)
def create_tracking_link(
    request: Request,
    campaign_id: uuid.UUID,
    payload: schemas.CampaignTrackingLinkCreate,
    db=Depends(get_db),
):
    result = service.create_tracking_link(db, get_auth_context(request), campaign_id, payload)
    db.commit()
    return result
