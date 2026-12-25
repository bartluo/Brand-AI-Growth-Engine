"""P4-M32 实验监控治理成效分析 REST API。

权限：
- 读取总览/趋势/效果对比/报告/反馈/建议：content.view
- 创建反馈、生成报告、生成建议：content.edit
- 审核建议状态：growth.monitoring_policy_approve（服务端 AuthContext 解析）

所有写操作要求 `Idempotency-Key` 请求头并记录追加式审计；
不提供修改 M31 策略配置、审批发布、调整实验流量或宣布胜出的入口。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.growth_experiment_monitoring import (
    governance_effectiveness as effectiveness_service,
)
from app.growth_experiment_monitoring import (
    governance_feedback as feedback_service,
)
from app.growth_experiment_monitoring import (
    governance_metrics as metrics_service,
)
from app.growth_experiment_monitoring import (
    governance_recommendations as recommendations_service,
)
from app.growth_experiment_monitoring import (
    governance_reports as reports_service,
)
from app.growth_experiment_monitoring.governance_common import (
    APPROVE_PERMISSION,
    EDIT_PERMISSION,
    VIEW_PERMISSION,
)
from app.schemas import growth_experiment_monitoring_governance as schemas

router = APIRouter(
    prefix="/api/v1/growth-experiment-monitoring/governance",
    tags=["P4-M32 实验监控治理成效分析与策略优化建议"],
)

VIEW = [Depends(require_permission(VIEW_PERMISSION))]
EDIT = [Depends(require_permission(EDIT_PERMISSION))]
APPROVE = [Depends(require_permission(APPROVE_PERMISSION))]


def _idem(request: Request) -> str | None:
    return request.headers.get("Idempotency-Key")


@router.get("/overview", dependencies=VIEW, response_model=dict)
def get_overview(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    window_start: datetime | None = Query(default=None),
    window_end: datetime | None = Query(default=None),
    strategy_id: str | None = Query(default=None, max_length=64),
    strategy_version: int | None = Query(default=None),
    anomaly_type: str | None = Query(default=None, max_length=40),
    db: Session = Depends(get_db),
):
    return metrics_service.get_overview(
        db, get_auth_context(request), brand_id=brand_id,
        window_start=window_start, window_end=window_end,
        strategy_id=strategy_id, strategy_version=strategy_version, anomaly_type=anomaly_type,
    )


@router.get("/strategy-effectiveness", dependencies=VIEW, response_model=dict)
def get_strategy_effectiveness(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    window_start: datetime | None = Query(default=None),
    window_end: datetime | None = Query(default=None),
    strategy_id: str | None = Query(default=None, max_length=64),
    compare_version: int | None = Query(default=None),
    db: Session = Depends(get_db),
):
    return effectiveness_service.compare_versions(
        db, get_auth_context(request), brand_id=brand_id,
        window_start=window_start, window_end=window_end,
        strategy_id=strategy_id, compare_version=compare_version,
    )


@router.get("/trends", dependencies=VIEW, response_model=dict)
def get_trends(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    window_start: datetime | None = Query(default=None),
    window_end: datetime | None = Query(default=None),
    strategy_id: str | None = Query(default=None, max_length=64),
    strategy_version: int | None = Query(default=None),
    anomaly_type: str | None = Query(default=None, max_length=40),
    db: Session = Depends(get_db),
):
    return metrics_service.get_trends(
        db, get_auth_context(request), brand_id=brand_id,
        window_start=window_start, window_end=window_end,
        strategy_id=strategy_id, strategy_version=strategy_version, anomaly_type=anomaly_type,
    )


@router.get("/reports", dependencies=VIEW, response_model=dict)
def list_reports(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return reports_service.list_reports(
        db, get_auth_context(request), brand_id=brand_id, page=page, page_size=page_size
    )


@router.post("/reports", dependencies=EDIT, response_model=dict)
def generate_report(
    request: Request,
    payload: schemas.WindowRequest,
    db: Session = Depends(get_db),
):
    result = reports_service.generate_report(
        db, get_auth_context(request), brand_id=payload.brand_id,
        window_start=payload.window_start, window_end=payload.window_end,
        idempotency_key=_idem(request),
    )
    db.commit()
    return result


@router.get("/reports/{report_id}", dependencies=VIEW, response_model=dict)
def get_report(request: Request, report_id: uuid.UUID, db: Session = Depends(get_db)):
    return reports_service.get_report(db, get_auth_context(request), report_id)


@router.get("/feedback", dependencies=VIEW, response_model=dict)
def list_feedback(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    anomaly_id: uuid.UUID | None = Query(default=None),
    feedback_type: str | None = Query(default=None, max_length=32),
    window_start: datetime | None = Query(default=None),
    window_end: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return feedback_service.list_feedback(
        db, get_auth_context(request), brand_id=brand_id,
        anomaly_id=anomaly_id, feedback_type=feedback_type,
        window_start=window_start, window_end=window_end,
        page=page, page_size=page_size,
    )


@router.post("/feedback", dependencies=EDIT, response_model=dict)
def create_feedback(
    request: Request,
    payload: schemas.FeedbackCreateRequest,
    db: Session = Depends(get_db),
):
    result = feedback_service.create_feedback(
        db, get_auth_context(request), brand_id=payload.brand_id,
        anomaly_id=payload.anomaly_id, feedback_type=payload.feedback_type,
        note=payload.note, correction_of_id=payload.correction_of_id,
        idempotency_key=_idem(request),
    )
    db.commit()
    return result


@router.get("/recommendations", dependencies=VIEW, response_model=dict)
def list_recommendations(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(default=None, max_length=24),
    recommendation_type: str | None = Query(default=None, max_length=64),
    strategy_version: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return recommendations_service.list_recommendations(
        db, get_auth_context(request), brand_id=brand_id,
        status=status, recommendation_type=recommendation_type,
        strategy_version=strategy_version, page=page, page_size=page_size,
    )


@router.post("/recommendations", dependencies=EDIT, response_model=dict)
def generate_recommendations(
    request: Request,
    payload: schemas.WindowRequest,
    db: Session = Depends(get_db),
):
    result = recommendations_service.generate_recommendations(
        db, get_auth_context(request), brand_id=payload.brand_id,
        window_start=payload.window_start, window_end=payload.window_end,
        idempotency_key=_idem(request),
    )
    db.commit()
    return result


@router.get("/recommendations/{recommendation_id}", dependencies=VIEW, response_model=dict)
def get_recommendation(
    request: Request, recommendation_id: uuid.UUID, db: Session = Depends(get_db)
):
    return recommendations_service.get_recommendation(
        db, get_auth_context(request), recommendation_id
    )


@router.post("/recommendations/{recommendation_id}/review", dependencies=APPROVE, response_model=dict)
def review_recommendation(
    request: Request,
    recommendation_id: uuid.UUID,
    payload: schemas.RecommendationReviewRequest,
    db: Session = Depends(get_db),
):
    result = recommendations_service.review_recommendation(
        db, get_auth_context(request), recommendation_id=recommendation_id,
        status=payload.status, note=payload.note, idempotency_key=_idem(request),
    )
    db.commit()
    return result
