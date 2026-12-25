"""P4-M33 实施追踪与效果复验 REST API。

权限：
- 读取实施记录、证据校验、复验结果：content.view
- 创建实施记录、关联 M31 版本、状态流转、证据更正、执行复验：content.edit
- 复验人工复核：growth.monitoring_policy_approve（复核身份仅来自服务端 AuthContext）

只读关联 M31 策略版本与发布审计，不提供任何直接修改/创建/审批/发布 M31 策略的入口。
所有写接口要求 Idempotency-Key 请求头并写入追加式审计。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.growth_experiment_monitoring import implementation_tracking as tracking_service
from app.growth_experiment_monitoring import implementation_verification as verification_service
from app.growth_experiment_monitoring.governance_common import (
    APPROVE_PERMISSION,
    EDIT_PERMISSION,
    VIEW_PERMISSION,
    GovernanceError,
)
from app.schemas import growth_experiment_monitoring_implementation_verification as schemas

router = APIRouter(
    prefix="/api/v1/growth-experiment-monitoring/implementation-verification",
    tags=["P4-M33 治理建议实施追踪与效果复验"],
)

VIEW = [Depends(require_permission(VIEW_PERMISSION))]
EDIT = [Depends(require_permission(EDIT_PERMISSION))]
APPROVE = [Depends(require_permission(APPROVE_PERMISSION))]


def _idem(request: Request) -> str | None:
    return request.headers.get("Idempotency-Key")


@router.post("/implementations", dependencies=EDIT, response_model=dict)
def create_implementation(
    request: Request,
    payload: schemas.ImplementationCreateRequest,
    db: Session = Depends(get_db),
):
    result = tracking_service.create_implementation(
        db, get_auth_context(request),
        brand_id=payload.brand_id,
        recommendation_id=payload.recommendation_id,
        implementation_code=payload.implementation_code,
        description=payload.description,
        idempotency_key=_idem(request),
    )
    db.commit()
    return result


@router.get("/implementations", dependencies=VIEW, response_model=dict)
def list_implementations(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(default=None, max_length=24),
    recommendation_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return tracking_service.list_implementations(
        db, get_auth_context(request), brand_id=brand_id,
        status=status, recommendation_id=recommendation_id, page=page, page_size=page_size,
    )


@router.get("/implementations/{implementation_id}", dependencies=VIEW, response_model=dict)
def get_implementation(
    request: Request, implementation_id: uuid.UUID, db: Session = Depends(get_db)
):
    return tracking_service.get_implementation_detail(db, get_auth_context(request), implementation_id)


@router.post("/implementations/{implementation_id}/policy-link", dependencies=EDIT, response_model=dict)
def link_policy_version(
    request: Request,
    implementation_id: uuid.UUID,
    payload: schemas.PolicyLinkRequest,
    db: Session = Depends(get_db),
):
    result = tracking_service.link_policy_version(
        db, get_auth_context(request),
        implementation_id=implementation_id,
        policy_id=payload.policy_id,
        before_policy_version_id=payload.before_policy_version_id,
        after_policy_version_id=payload.after_policy_version_id,
        publish_audit_id=payload.publish_audit_id,
        effective_from=payload.effective_from,
        note=payload.note,
        idempotency_key=_idem(request),
    )
    db.commit()
    return result


@router.get("/implementations/{implementation_id}/evidence-check", dependencies=VIEW, response_model=dict)
def check_evidence(
    request: Request, implementation_id: uuid.UUID, db: Session = Depends(get_db)
):
    auth = get_auth_context(request)
    row = tracking_service._implementation_or_404(db, auth, implementation_id)
    return tracking_service.evaluate_evidence(db, row)


@router.post("/implementations/{implementation_id}/status", dependencies=EDIT, response_model=dict)
def transition_status(
    request: Request,
    implementation_id: uuid.UUID,
    payload: schemas.StatusTransitionRequest,
    db: Session = Depends(get_db),
):
    result = tracking_service.transition_status(
        db, get_auth_context(request),
        implementation_id=implementation_id,
        status=payload.status, note=payload.note,
        idempotency_key=_idem(request),
    )
    db.commit()
    return result


@router.post("/implementations/{implementation_id}/corrections", dependencies=EDIT, response_model=dict)
def correct_implementation(
    request: Request,
    implementation_id: uuid.UUID,
    payload: schemas.CorrectionRequest,
    db: Session = Depends(get_db),
):
    result = tracking_service.correct_implementation(
        db, get_auth_context(request),
        implementation_id=implementation_id,
        note=payload.note,
        evidence_status=payload.evidence_status,
        status=payload.status,
        idempotency_key=_idem(request),
    )
    db.commit()
    return result


@router.post("/implementations/{implementation_id}/verifications", dependencies=EDIT, response_model=dict)
def create_verification(
    request: Request,
    implementation_id: uuid.UUID,
    payload: schemas.VerificationCreateRequest,
    db: Session = Depends(get_db),
):
    result = verification_service.create_verification(
        db, get_auth_context(request),
        implementation_id=implementation_id,
        before_window_start=payload.before_window_start,
        before_window_end=payload.before_window_end,
        after_window_start=payload.after_window_start,
        after_window_end=payload.after_window_end,
        anomaly_type=payload.anomaly_type,
        idempotency_key=_idem(request),
    )
    db.commit()
    return result


@router.get("/implementations/{implementation_id}/verifications", dependencies=VIEW, response_model=dict)
def list_verifications(
    request: Request,
    implementation_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return verification_service.list_verifications(
        db, get_auth_context(request),
        implementation_id=implementation_id, page=page, page_size=page_size,
    )


@router.get("/verifications/{verification_id}", dependencies=VIEW, response_model=dict)
def get_verification(
    request: Request, verification_id: uuid.UUID, db: Session = Depends(get_db)
):
    return verification_service.get_verification(db, get_auth_context(request), verification_id)


@router.post("/verifications/{verification_id}/review", dependencies=APPROVE, response_model=dict)
def review_verification(
    request: Request,
    verification_id: uuid.UUID,
    payload: schemas.VerificationReviewRequest,
    db: Session = Depends(get_db),
):
    result = verification_service.review_verification(
        db, get_auth_context(request),
        verification_id=verification_id,
        decision=payload.decision, note=payload.note,
        idempotency_key=_idem(request),
    )
    db.commit()
    return result


@router.get("/implementations/{implementation_id}/history", dependencies=VIEW, response_model=dict)
def get_implementation_history(
    request: Request, implementation_id: uuid.UUID, db: Session = Depends(get_db)
):
    return tracking_service.get_implementation_history(db, get_auth_context(request), implementation_id)
