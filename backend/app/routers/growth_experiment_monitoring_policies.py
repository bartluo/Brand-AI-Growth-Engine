"""P4-M31 实验监控策略治理 REST API。

权限：
- 读取策略/校验/预览/差异/历史：content.view
- 创建策略/新版本/编辑草稿/提交审批/回滚发起：content.edit
- 审批通过/拒绝/发布：growth.monitoring_policy_approve（品牌级管理权限，服务端从 AuthContext 解析）

所有写操作支持 `Idempotency-Key` 请求头幂等保护，并记录品牌范围审计；
不提供自动调流、宣布胜出、创建 GrowthDecision 或 GrowthExecutionPlan 的入口。
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.growth_experiment_monitoring import policy as policy_service
from app.growth_experiment_monitoring import policy_preview as preview_service
from app.growth_experiment_monitoring.policy import PolicyError
from app.growth_experiment_monitoring.policy_rules import validate_policy_config
from app.schemas import growth_experiment_monitoring_policy as schemas

router = APIRouter(prefix="/api/v1/growth-experiment-monitoring/policies", tags=["P4-M31 实验监控策略治理"])

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]
APPROVE = [Depends(require_permission(policy_service.APPROVE_PERMISSION))]


def _idem(request: Request) -> str | None:
    return request.headers.get("Idempotency-Key")


def _commit(db: Session) -> None:
    db.commit()


@router.get("", dependencies=VIEW, response_model=dict)
def list_policies(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
):
    return policy_service.list_policies(db, get_auth_context(request), brand_id)


@router.get("/{policy_id}", dependencies=VIEW, response_model=dict)
def get_policy_detail(
    request: Request,
    policy_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    return policy_service.get_policy_detail(db, get_auth_context(request), policy_id)


@router.post("", dependencies=EDIT, response_model=schemas.PolicyActionOut)
def create_policy(
    request: Request,
    payload: schemas.PolicyCreateRequest,
    db: Session = Depends(get_db),
):
    result = policy_service.create_policy(
        db,
        get_auth_context(request),
        brand_id=payload.brand_id,
        name=payload.name,
        description=payload.description,
        config=payload.config.model_dump() if payload.config else {},
        change_reason=payload.change_reason,
        idempotency_key=_idem(request),
    )
    _commit(db)
    return result


@router.post("/{policy_id}/versions", dependencies=EDIT, response_model=schemas.PolicyActionOut)
def create_version(
    request: Request,
    policy_id: uuid.UUID,
    payload: schemas.PolicyVersionCreateRequest,
    db: Session = Depends(get_db),
):
    result = policy_service.create_version(
        db,
        get_auth_context(request),
        policy_id=policy_id,
        config=payload.config.model_dump(),
        change_reason=payload.change_reason,
        base_version_id=payload.base_version_id,
        idempotency_key=_idem(request),
    )
    _commit(db)
    return result


@router.patch("/{policy_id}/versions/{version_id}", dependencies=EDIT, response_model=schemas.PolicyActionOut)
def update_draft(
    request: Request,
    policy_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: schemas.PolicyDraftUpdateRequest,
    db: Session = Depends(get_db),
):
    policy = policy_service._policy_or_404(db, get_auth_context(request), policy_id)
    version = policy_service._version_or_404(db, get_auth_context(request), version_id)
    if version.policy_id != policy.id:
        raise PolicyError("CROSS_POLICY_VERSION", "版本不属于该策略", 404)
    result = policy_service.update_draft(
        db,
        get_auth_context(request),
        version_id=version_id,
        config=payload.config.model_dump() if payload.config else None,
        change_reason=payload.change_reason,
        idempotency_key=_idem(request),
    )
    _commit(db)
    return result


@router.post("/validate", dependencies=VIEW, response_model=dict)
def validate_config(payload: schemas.PolicyValidateRequest):
    return validate_policy_config(payload.config).to_dict()


@router.post("/{policy_id}/versions/{version_id}/preview", dependencies=VIEW, response_model=dict)
def preview_version(
    request: Request,
    policy_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: schemas.PolicyPreviewRequest,
    db: Session = Depends(get_db),
):
    auth = get_auth_context(request)
    policy = policy_service._policy_or_404(db, auth, policy_id)
    version = policy_service._version_or_404(db, auth, version_id)
    if version.policy_id != policy.id:
        raise PolicyError("CROSS_POLICY_VERSION", "版本不属于该策略", 404)
    result = preview_service.preview_version(
        db, auth, version_id=version_id, window_minutes=payload.window_minutes, limit=payload.limit
    )
    _commit(db)
    return result


@router.get("/{policy_id}/versions/{version_id}/diff", dependencies=VIEW, response_model=dict)
def diff_versions(
    request: Request,
    policy_id: uuid.UUID,
    version_id: uuid.UUID,
    compare_to_version_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
):
    auth = get_auth_context(request)
    policy = policy_service._policy_or_404(db, auth, policy_id)
    version = policy_service._version_or_404(db, auth, version_id)
    if version.policy_id != policy.id:
        raise PolicyError("CROSS_POLICY_VERSION", "版本不属于该策略", 404)
    return policy_service.diff_versions(
        db, auth, version_id=version_id, compare_to_version_id=compare_to_version_id
    )


@router.post("/{policy_id}/versions/{version_id}/submit", dependencies=EDIT, response_model=schemas.PolicyActionOut)
def submit_review(
    request: Request,
    policy_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: schemas.PolicySubmitRequest,
    db: Session = Depends(get_db),
):
    auth = get_auth_context(request)
    policy = policy_service._policy_or_404(db, auth, policy_id)
    version = policy_service._version_or_404(db, auth, version_id)
    if version.policy_id != policy.id:
        raise PolicyError("CROSS_POLICY_VERSION", "版本不属于该策略", 404)
    result = policy_service.submit_review(
        db, auth, version_id=version_id, note=payload.note, idempotency_key=_idem(request)
    )
    _commit(db)
    return result


@router.post("/{policy_id}/versions/{version_id}/approve", dependencies=APPROVE, response_model=schemas.PolicyActionOut)
def approve_version(
    request: Request,
    policy_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: schemas.PolicyApproveRequest,
    db: Session = Depends(get_db),
):
    auth = get_auth_context(request)
    policy = policy_service._policy_or_404(db, auth, policy_id)
    version = policy_service._version_or_404(db, auth, version_id)
    if version.policy_id != policy.id:
        raise PolicyError("CROSS_POLICY_VERSION", "版本不属于该策略", 404)
    result = policy_service.approve_version(
        db, auth, version_id=version_id, note=payload.note, idempotency_key=_idem(request)
    )
    _commit(db)
    return result


@router.post("/{policy_id}/versions/{version_id}/reject", dependencies=APPROVE, response_model=schemas.PolicyActionOut)
def reject_version(
    request: Request,
    policy_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: schemas.PolicyRejectRequest,
    db: Session = Depends(get_db),
):
    auth = get_auth_context(request)
    policy = policy_service._policy_or_404(db, auth, policy_id)
    version = policy_service._version_or_404(db, auth, version_id)
    if version.policy_id != policy.id:
        raise PolicyError("CROSS_POLICY_VERSION", "版本不属于该策略", 404)
    result = policy_service.reject_version(
        db, auth, version_id=version_id, note=payload.note, idempotency_key=_idem(request)
    )
    _commit(db)
    return result


@router.post("/{policy_id}/versions/{version_id}/publish", dependencies=APPROVE, response_model=schemas.PolicyActionOut)
def publish_version(
    request: Request,
    policy_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: schemas.PolicyPublishRequest,
    db: Session = Depends(get_db),
):
    auth = get_auth_context(request)
    policy = policy_service._policy_or_404(db, auth, policy_id)
    version = policy_service._version_or_404(db, auth, version_id)
    if version.policy_id != policy.id:
        raise PolicyError("CROSS_POLICY_VERSION", "版本不属于该策略", 404)
    result = policy_service.publish_version(
        db, auth, version_id=version_id, effective_from=payload.effective_from,
        note=payload.note, idempotency_key=_idem(request),
    )
    _commit(db)
    return result


@router.post("/{policy_id}/rollback", dependencies=EDIT, response_model=schemas.PolicyActionOut)
def rollback_policy(
    request: Request,
    policy_id: uuid.UUID,
    payload: schemas.PolicyRollbackRequest,
    db: Session = Depends(get_db),
):
    result = policy_service.rollback_policy(
        db,
        get_auth_context(request),
        policy_id=policy_id,
        target_version_id=payload.target_version_id,
        reason=payload.reason,
        idempotency_key=_idem(request),
    )
    _commit(db)
    return result


@router.get("/{policy_id}/history", dependencies=VIEW, response_model=dict)
def list_history(
    request: Request,
    policy_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return policy_service.list_history(
        db, get_auth_context(request), policy_id=policy_id, page=page, page_size=page_size
    )
