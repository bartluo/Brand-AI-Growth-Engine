"""P4-M30 增长实验运行监控与异常治理 REST API。

权限（沿用现有 RBAC 权限码，不新增权限体系）：
- 读取健康度、指标、流量分配、异常、历史与巡检记录：content.view
- 异常确认/调查/解决及手动触发巡检：content.edit

硬性约束：
- 不信任前端提交的 brand_id / experiment_id / severity / status；
- 品牌与实验归属统一由服务端 AuthContext + 数据库校验，跨品牌 403；
- 不提供自动调流、切换变体、宣布胜出、修改预算或执行投放的入口；
- 不修改 M28 不可变实验结果快照与 M29 决策执行闭环。
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select

from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.growth_experiment_monitoring import anomalies as anomaly_service
from app.growth_experiment_monitoring import health as health_service
from app.growth_experiment_monitoring import inspection as inspection_service
from app.growth_experiment_monitoring import metrics as metrics_service
from app.growth_experiment_monitoring.anomalies import MonitoringError
from app.growth_experiment_monitoring.policy import resolve_active_policy
from app.growth_experiment_monitoring.rules import (
    DEFAULT_WINDOW_MINUTES,
    MONITORING_RULE_VERSION,
)
from app.models import (
    GrowthExperiment,
    GrowthExperimentAnomaly,
    GrowthExperimentAnomalyHistory,
    GrowthExperimentInspectionRun,
)
from app.schemas import growth_experiment_monitoring as schemas

router = APIRouter(prefix="/api/v1/growth-experiment-monitoring", tags=["P4-M30 实验运行监控与异常治理"])

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]


def _experiment_or_404(db, auth, experiment_id: uuid.UUID) -> GrowthExperiment:
    experiment = db.get(GrowthExperiment, experiment_id)
    if experiment is None:
        raise MonitoringError("EXPERIMENT_NOT_FOUND", "实验不存在", 404)
    if not auth.can_access_brand(experiment.brand_id):
        raise MonitoringError("BRAND_FORBIDDEN", "无权访问该品牌实验", 403)
    return experiment


def _brand_ok(auth, brand_id: uuid.UUID) -> None:
    if not auth.can_access_brand(brand_id):
        raise MonitoringError("BRAND_FORBIDDEN", "无权访问该品牌", 403)


@router.get("/experiments/{experiment_id}/health", dependencies=VIEW)
def get_experiment_health(
    request: Request,
    experiment_id: uuid.UUID,
    window_minutes: int | None = Query(default=None, ge=1, le=1440),
    db=Depends(get_db),
):
    """实验健康度查询（实时计算，不写回 M28 快照）。"""
    auth = get_auth_context(request)
    experiment = _experiment_or_404(db, auth, experiment_id)
    resolved = resolve_active_policy(db, experiment.brand_id)
    result = health_service.evaluate_health(
        db, experiment, window_minutes=window_minutes, actor=str(auth.user_id or auth.api_key_id or "system"),
        policy_config=resolved.config, strategy_id=resolved.strategy_id, strategy_version=resolved.strategy_version,
    )
    result["active_strategy"] = {
        "strategy_id": resolved.strategy_id,
        "strategy_version": resolved.strategy_version,
        "source": resolved.source,
    }
    last_inspection = inspection_service.last_inspection_at(db, experiment.brand_id, experiment.id)
    result["last_inspection_at"] = last_inspection.isoformat() if last_inspection else None
    result["unresolved_anomaly_count"] = db.scalar(
        select(func.count(GrowthExperimentAnomaly.id)).where(
            GrowthExperimentAnomaly.brand_id == experiment.brand_id,
            GrowthExperimentAnomaly.experiment_id == experiment.id,
            GrowthExperimentAnomaly.status.in_(("open", "acknowledged", "investigating", "reopened")),
        )
    )
    return result


@router.get("/experiments/{experiment_id}/metrics", dependencies=VIEW)
def get_experiment_metrics(
    request: Request,
    experiment_id: uuid.UUID,
    window_minutes: int = Query(default=DEFAULT_WINDOW_MINUTES, ge=1, le=1440),
    db=Depends(get_db),
):
    """实验监控指标查询（含完整统计口径与追溯字段）。"""
    auth = get_auth_context(request)
    experiment = _experiment_or_404(db, auth, experiment_id)
    return metrics_service.compute_monitoring_metrics(db, experiment, window_minutes=window_minutes)


@router.get("/experiments/{experiment_id}/traffic", dependencies=VIEW)
def get_experiment_traffic(
    request: Request,
    experiment_id: uuid.UUID,
    db=Depends(get_db),
):
    """实验流量分配与样本比例异常查询结果（不修改实验配置）。"""
    auth = get_auth_context(request)
    experiment = _experiment_or_404(db, auth, experiment_id)
    resolved = resolve_active_policy(db, experiment.brand_id)
    evaluation = health_service.evaluate_health(
        db, experiment, actor=str(auth.user_id or auth.api_key_id or "system"),
        policy_config=resolved.config, strategy_id=resolved.strategy_id, strategy_version=resolved.strategy_version,
    )
    return {
        "brand_id": evaluation["brand_id"],
        "experiment_id": evaluation["experiment_id"],
        "rule_version": MONITORING_RULE_VERSION,
        "active_strategy": {
            "strategy_id": resolved.strategy_id,
            "strategy_version": resolved.strategy_version,
            "source": resolved.source,
        },
        "srm": evaluation["srm"],
        "variants": evaluation["metrics"]["variants"],
        "assignment": evaluation["metrics"]["assignment"],
        "traffic_anomalies": [
            c for c in evaluation["candidates"]
            if c["anomaly_type"] in ("traffic_allocation", "sample_ratio")
        ],
        "limitations": evaluation["limitations"],
    }


@router.get("/anomalies", dependencies=VIEW)
def list_anomalies(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    experiment_id: uuid.UUID | None = Query(default=None),
    anomaly_type: str | None = Query(default=None, max_length=40),
    severity: str | None = Query(default=None, max_length=20),
    status: str | None = Query(default=None, max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db=Depends(get_db),
):
    """异常列表（品牌隔离 + 筛选 + 分页）。"""
    auth = get_auth_context(request)
    _brand_ok(auth, brand_id)
    stmt = select(GrowthExperimentAnomaly).where(GrowthExperimentAnomaly.brand_id == brand_id)
    if experiment_id is not None:
        stmt = stmt.where(GrowthExperimentAnomaly.experiment_id == experiment_id)
    if anomaly_type:
        stmt = stmt.where(GrowthExperimentAnomaly.anomaly_type == anomaly_type)
    if severity:
        stmt = stmt.where(GrowthExperimentAnomaly.severity == severity)
    if status:
        stmt = stmt.where(GrowthExperimentAnomaly.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(GrowthExperimentAnomaly.last_detected_at.desc(), GrowthExperimentAnomaly.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [anomaly_service.serialize_anomaly(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/anomalies/{anomaly_id}", dependencies=VIEW)
def get_anomaly(request: Request, anomaly_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    row = db.get(GrowthExperimentAnomaly, anomaly_id)
    if row is None:
        raise MonitoringError("ANOMALY_NOT_FOUND", "异常记录不存在", 404)
    _brand_ok(auth, row.brand_id)
    return anomaly_service.serialize_anomaly(row)


@router.get("/anomalies/{anomaly_id}/history", dependencies=VIEW)
def get_anomaly_history(
    request: Request,
    anomaly_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    row = db.get(GrowthExperimentAnomaly, anomaly_id)
    if row is None:
        raise MonitoringError("ANOMALY_NOT_FOUND", "异常记录不存在", 404)
    _brand_ok(auth, row.brand_id)
    stmt = select(GrowthExperimentAnomalyHistory).where(
        GrowthExperimentAnomalyHistory.anomaly_id == anomaly_id
    )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(GrowthExperimentAnomalyHistory.created_at, GrowthExperimentAnomalyHistory.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [anomaly_service.serialize_history(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/anomalies/{anomaly_id}/acknowledge", dependencies=EDIT)
def acknowledge_anomaly(
    request: Request,
    anomaly_id: uuid.UUID,
    payload: schemas.AnomalyActionRequest,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    result = anomaly_service.apply_manual_action(
        db, auth, anomaly_id, "acknowledge", note=payload.note, assignee_id=payload.assignee_id
    )
    db.commit()
    return result


@router.post("/anomalies/{anomaly_id}/investigate", dependencies=EDIT)
def investigate_anomaly(
    request: Request,
    anomaly_id: uuid.UUID,
    payload: schemas.AnomalyActionRequest,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    result = anomaly_service.apply_manual_action(
        db, auth, anomaly_id, "investigate", note=payload.note, assignee_id=payload.assignee_id
    )
    db.commit()
    return result


@router.post("/anomalies/{anomaly_id}/resolve", dependencies=EDIT)
def resolve_anomaly(
    request: Request,
    anomaly_id: uuid.UUID,
    payload: schemas.AnomalyActionRequest,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    result = anomaly_service.apply_manual_action(
        db, auth, anomaly_id, "resolve", note=payload.note, assignee_id=payload.assignee_id
    )
    db.commit()
    return result


@router.get("/inspection-runs", dependencies=VIEW)
def list_inspection_runs(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    experiment_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, max_length=30),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    _brand_ok(auth, brand_id)
    stmt = select(GrowthExperimentInspectionRun).where(
        GrowthExperimentInspectionRun.brand_id == brand_id
    )
    if experiment_id is not None:
        stmt = stmt.where(GrowthExperimentInspectionRun.experiment_id == experiment_id)
    if status:
        stmt = stmt.where(GrowthExperimentInspectionRun.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(GrowthExperimentInspectionRun.slot_at.desc(), GrowthExperimentInspectionRun.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [inspection_service.serialize_run(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/inspections", dependencies=EDIT)
def trigger_manual_inspection(
    request: Request,
    payload: schemas.ManualInspectionRequest,
    db=Depends(get_db),
):
    """授权范围内手动触发一次巡检（只做监控，不改变实验生命周期）。

    幂等键按 Header `Idempotency-Key` 优先、请求体 `idempotency_key` 次之；
    两者均缺省时由服务端按调用者/品牌/实验/60 秒窗口生成。
    """
    auth = get_auth_context(request)
    idempotency_key = request.headers.get("Idempotency-Key") or payload.idempotency_key
    result = inspection_service.manual_inspection(
        db,
        auth,
        brand_id=payload.brand_id,
        experiment_id=payload.experiment_id,
        idempotency_key=idempotency_key,
    )
    return result
