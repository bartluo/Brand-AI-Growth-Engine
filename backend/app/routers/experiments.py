"""P4-M28 增长实验与 A/B 测试管理 API。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.growth_experiments import service
from app.schemas import growth_experiment as schemas

router = APIRouter(prefix="/api/v1/experiments", tags=["P4-M28 增长实验"])

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]
EXECUTE = [Depends(require_permission("content.publish"))]


@router.get("", dependencies=VIEW)
def list_experiments(
    request: Request,
    brand_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db=Depends(get_db),
):
    auth: AuthContext = get_auth_context(request)
    return service.list_experiments(
        db, auth, brand_id=brand_id, status=status, page=page, page_size=page_size
    )


@router.post("", dependencies=EDIT, status_code=201)
def create_experiment(request: Request, payload: schemas.ExperimentCreate, db=Depends(get_db)):
    auth: AuthContext = get_auth_context(request)
    result = service.create_experiment(db, auth, payload.model_dump())
    db.commit()
    return result


@router.get("/{experiment_id}", dependencies=VIEW)
def get_experiment(request: Request, experiment_id: uuid.UUID, db=Depends(get_db)):
    return service.get_experiment_detail(db, get_auth_context(request), experiment_id)


@router.put("/{experiment_id}", dependencies=EDIT)
def update_experiment(
    request: Request, experiment_id: uuid.UUID, payload: schemas.ExperimentUpdate, db=Depends(get_db)
):
    result = service.update_experiment(
        db, get_auth_context(request), experiment_id, payload.model_dump(exclude_unset=True)
    )
    db.commit()
    return result


@router.post("/{experiment_id}/variants", dependencies=EDIT, status_code=201)
def add_variant(
    request: Request, experiment_id: uuid.UUID, payload: schemas.VariantCreate, db=Depends(get_db)
):
    result = service.add_variant(db, get_auth_context(request), experiment_id, payload.model_dump())
    db.commit()
    return result


@router.put("/{experiment_id}/variants/{variant_id}", dependencies=EDIT)
def update_variant(
    request: Request,
    experiment_id: uuid.UUID,
    variant_id: uuid.UUID,
    payload: schemas.VariantUpdate,
    db=Depends(get_db),
):
    result = service.update_variant(
        db, get_auth_context(request), experiment_id, variant_id, payload.model_dump(exclude_unset=True)
    )
    db.commit()
    return result


@router.post("/{experiment_id}/validate", dependencies=EDIT)
def validate_experiment(request: Request, experiment_id: uuid.UUID, db=Depends(get_db)):
    result = service.validate_experiment(db, get_auth_context(request), experiment_id)
    db.commit()
    return result


@router.post("/{experiment_id}/start", dependencies=EXECUTE)
def start_experiment(request: Request, experiment_id: uuid.UUID, db=Depends(get_db)):
    result = service.change_status(db, get_auth_context(request), experiment_id, "start")
    db.commit()
    return result


@router.post("/{experiment_id}/pause", dependencies=EXECUTE)
def pause_experiment(request: Request, experiment_id: uuid.UUID, db=Depends(get_db)):
    result = service.change_status(db, get_auth_context(request), experiment_id, "pause")
    db.commit()
    return result


@router.post("/{experiment_id}/resume", dependencies=EXECUTE)
def resume_experiment(request: Request, experiment_id: uuid.UUID, db=Depends(get_db)):
    result = service.change_status(db, get_auth_context(request), experiment_id, "resume")
    db.commit()
    return result


@router.post("/{experiment_id}/complete", dependencies=EXECUTE)
def complete_experiment(request: Request, experiment_id: uuid.UUID, db=Depends(get_db)):
    result = service.change_status(db, get_auth_context(request), experiment_id, "complete")
    db.commit()
    return result


@router.post("/{experiment_id}/cancel", dependencies=EXECUTE)
def cancel_experiment(request: Request, experiment_id: uuid.UUID, db=Depends(get_db)):
    result = service.change_status(db, get_auth_context(request), experiment_id, "cancel")
    db.commit()
    return result


@router.post("/{experiment_id}/assign", dependencies=EXECUTE)
def assign_visitor(
    request: Request, experiment_id: uuid.UUID, payload: schemas.AssignmentRequest, db=Depends(get_db)
):
    result = service.assign_visitor(db, get_auth_context(request), experiment_id, payload.model_dump())
    db.commit()
    return result


@router.get("/{experiment_id}/assignments", dependencies=VIEW)
def list_assignments(
    request: Request,
    experiment_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    db=Depends(get_db),
):
    return service.list_assignments(
        db, get_auth_context(request), experiment_id=experiment_id, page=page, page_size=page_size
    )


@router.get("/{experiment_id}/analytics", dependencies=VIEW)
def get_analytics(request: Request, experiment_id: uuid.UUID, db=Depends(get_db)):
    return service.get_analytics(db, get_auth_context(request), experiment_id)


@router.get("/{experiment_id}/results", dependencies=VIEW)
def list_results(request: Request, experiment_id: uuid.UUID, db=Depends(get_db)):
    return service.list_results(db, get_auth_context(request), experiment_id)


@router.post("/{experiment_id}/review", dependencies=EDIT)
def review_experiment(
    request: Request, experiment_id: uuid.UUID, payload: schemas.ReviewRequest, db=Depends(get_db)
):
    result = service.review_experiment(db, get_auth_context(request), experiment_id, payload.model_dump())
    db.commit()
    return result


# ---------- 公开第一方事件采集（SDK 入口，不需要管理权限） ----------

@router.post("/events")
def ingest_events(payload: schemas.ExperimentEventBatch, db=Depends(get_db)):
    result = service.ingest_events(
        db, tracking_key=payload.tracking_key,
        items=[item.model_dump() for item in payload.events],
    )
    db.commit()
    return result


@router.delete("/privacy/visitors/{visitor_id}", dependencies=EDIT)
def delete_visitor(request: Request, visitor_id: str, brand_id: uuid.UUID = Query(...), db=Depends(get_db)):
    result = service.delete_visitor_data(
        db, get_auth_context(request), brand_id=brand_id, visitor_id=visitor_id
    )
    db.commit()
    return result
