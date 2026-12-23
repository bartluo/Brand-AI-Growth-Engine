"""P4-M28 增长实验服务层：实验/变体 CRUD、状态机、校验、结果快照、复核与隐私。

边界：
- 实验状态转换必须走状态机，普通编辑不得绕过；
- 已启动（running/paused）实验的配置变更形成新的不可变版本快照，不静默覆盖历史；
- 结果快照生成后不可变；复核只记录人工结论并可选关联 GrowthDecision，不自动发布/投放；
- 品牌归属一律由服务端从授权上下文与数据库资源推导。
"""
from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.core.exceptions import AppError
from app.growth_experiments import analytics as analytics_engine
from app.growth_experiments import safety as safety_engine
from app.growth_experiments.assignment import assign_visitor as _assign_visitor
from app.growth_experiments.assignment import list_assignments as _list_assignments
from app.growth_experiments.safety import CONVERSION_ZERO_BASIS
from app.growth_performance import service as growth_performance_service
from app.models import (
    GrowthCampaign,
    GrowthExperiment,
    GrowthExperimentAssignment,
    GrowthExperimentEvent,
    GrowthExperimentHistory,
    GrowthExperimentResultSnapshot,
    GrowthExperimentReview,
    GrowthExperimentVariant,
    GrowthExperimentVersion,
)
from app.models.growth_experiment import (
    EXPERIMENT_STATUSES,
    EXPERIMENT_TRANSITIONS,
    REVIEW_DECISIONS,
)
from app.tracking.ingest import property_config, resolve_property

REVIEW_DECISION_TYPES = {
    "adopt": "optimize_existing_content",
    "reject": "maintain_investment",
    "continue": "pause_and_observe",
    "inconclusive": "investigate_data",
}

VERSION_BUMP_ACTIONS = ("updated", "variant_added", "variant_updated")


class ExperimentError(AppError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _actor(auth: AuthContext) -> str:
    return str(auth.user_id or auth.api_key_id or "system")


def _resolve_brand(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        raise ExperimentError(code="BRAND_FORBIDDEN", message="无权访问该品牌的实验", status_code=403)
    return brand_id


def _experiment_or_404(db: Session, auth: AuthContext, experiment_id: uuid.UUID) -> GrowthExperiment:
    experiment = db.scalar(select(GrowthExperiment).where(GrowthExperiment.id == experiment_id))
    if experiment is None:
        raise ExperimentError(code="EXPERIMENT_NOT_FOUND", message="实验不存在", status_code=404)
    if not auth.can_access_brand(experiment.brand_id):
        raise ExperimentError(code="BRAND_FORBIDDEN", message="无权访问该品牌的实验", status_code=403)
    return experiment


def _variant_or_404(
    db: Session, experiment: GrowthExperiment, variant_id: uuid.UUID
) -> GrowthExperimentVariant:
    variant = db.scalar(
        select(GrowthExperimentVariant).where(
            GrowthExperimentVariant.id == variant_id,
            GrowthExperimentVariant.experiment_id == experiment.id,
            GrowthExperimentVariant.brand_id == experiment.brand_id,
        )
    )
    if variant is None:
        raise ExperimentError(code="VARIANT_NOT_FOUND", message="变体不存在或不属于该实验", status_code=404)
    return variant


def _history(
    db: Session,
    experiment: GrowthExperiment,
    *,
    action: str,
    actor: str,
    from_status: str | None = None,
    to_status: str | None = None,
    note: str = "",
    payload: dict[str, Any] | None = None,
) -> None:
    db.add(
        GrowthExperimentHistory(
            experiment_id=experiment.id,
            brand_id=experiment.brand_id,
            action=action,
            actor=actor,
            from_status=from_status,
            to_status=to_status,
            note=note,
            payload=payload or {},
        )
    )


def _variants(db: Session, experiment: GrowthExperiment) -> list[GrowthExperimentVariant]:
    return list(
        db.scalars(
            select(GrowthExperimentVariant)
            .where(GrowthExperimentVariant.experiment_id == experiment.id)
            .order_by(GrowthExperimentVariant.created_at)
        ).all()
    )


def _versions(db: Session, experiment: GrowthExperiment) -> list[GrowthExperimentVersion]:
    return list(
        db.scalars(
            select(GrowthExperimentVersion)
            .where(GrowthExperimentVersion.experiment_id == experiment.id)
            .order_by(GrowthExperimentVersion.version)
        ).all()
    )


def _serialize_variant(variant: GrowthExperimentVariant) -> dict[str, Any]:
    return {
        "id": str(variant.id),
        "experiment_id": str(variant.experiment_id),
        "name": variant.name,
        "description": variant.description,
        "config_snapshot": variant.config_snapshot,
        "traffic_weight": variant.traffic_weight,
        "is_control": variant.is_control,
        "created_at": variant.created_at.isoformat() if variant.created_at else None,
        "updated_at": variant.updated_at.isoformat() if variant.updated_at else None,
    }


def _serialize_experiment(
    experiment: GrowthExperiment,
    *,
    variants: list[GrowthExperimentVariant] | None = None,
    versions: list[GrowthExperimentVersion] | None = None,
) -> dict[str, Any]:
    return {
        "id": str(experiment.id),
        "brand_id": str(experiment.brand_id),
        "campaign_id": str(experiment.campaign_id) if experiment.campaign_id else None,
        "name": experiment.name,
        "description": experiment.description,
        "objective": experiment.objective,
        "hypothesis": experiment.hypothesis,
        "experiment_type": experiment.experiment_type,
        "status": experiment.status,
        "owner_id": str(experiment.owner_id) if experiment.owner_id else None,
        "start_at": experiment.start_at.isoformat() if experiment.start_at else None,
        "end_at": experiment.end_at.isoformat() if experiment.end_at else None,
        "target_metrics": experiment.target_metrics or [],
        "guardrail_metrics": experiment.guardrail_metrics or [],
        "target_sample_size": experiment.target_sample_size,
        "traffic_fraction": experiment.traffic_fraction,
        "observation_window_minutes": experiment.observation_window_minutes,
        "current_version": experiment.current_version,
        "created_at": experiment.created_at.isoformat() if experiment.created_at else None,
        "updated_at": experiment.updated_at.isoformat() if experiment.updated_at else None,
        "started_at": experiment.started_at.isoformat() if experiment.started_at else None,
        "paused_at": experiment.paused_at.isoformat() if experiment.paused_at else None,
        "completed_at": experiment.completed_at.isoformat() if experiment.completed_at else None,
        "cancelled_at": experiment.cancelled_at.isoformat() if experiment.cancelled_at else None,
        "variants": [_serialize_variant(variant) for variant in (variants or [])],
        "versions": [
            {
                "version": version.version,
                "config_snapshot": version.config_snapshot,
                "created_by": version.created_by,
                "note": version.note,
                "created_at": version.created_at.isoformat() if version.created_at else None,
            }
            for version in (versions or [])
        ],
    }


def _config_snapshot(
    db: Session, experiment: GrowthExperiment, variants: list[GrowthExperimentVariant] | None = None
) -> dict[str, Any]:
    return {
        "experiment": _serialize_experiment(experiment, variants=variants or _variants(db, experiment)),
        "current_version": experiment.current_version,
    }


def _bump_version(
    db: Session,
    experiment: GrowthExperiment,
    *,
    actor: str,
    note: str = "",
    payload: dict[str, Any] | None = None,
) -> None:
    """已启动实验的配置变更：写入新版本不可变快照并推进 current_version。"""
    experiment.current_version += 1
    db.add(
        GrowthExperimentVersion(
            experiment_id=experiment.id,
            brand_id=experiment.brand_id,
            version=experiment.current_version,
            config_snapshot=_config_snapshot(db, experiment),
            created_by=actor,
            note=note,
        )
    )
    _history(
        db, experiment, action="version_bumped", actor=actor,
        from_status=experiment.status, to_status=experiment.status,
        note=note, payload={"new_version": experiment.current_version, **(payload or {})},
    )


def list_experiments(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    clauses = []
    if brand_id is not None:
        clauses.append(GrowthExperiment.brand_id == brand_id)
    if status:
        if status not in EXPERIMENT_STATUSES:
            raise ExperimentError(code="INVALID_STATUS", message=f"未知的实验状态：{status}", status_code=422)
        clauses.append(GrowthExperiment.status == status)
    total = db.scalar(select(func.count()).select_from(GrowthExperiment).where(*clauses)) or 0
    rows = list(
        db.scalars(
            select(GrowthExperiment)
            .where(*clauses)
            .order_by(GrowthExperiment.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    items = []
    for experiment in rows:
        items.append(_serialize_experiment(experiment, variants=_variants(db, experiment)))
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def get_experiment_detail(db: Session, auth: AuthContext, experiment_id: uuid.UUID) -> dict[str, Any]:
    experiment = _experiment_or_404(db, auth, experiment_id)
    return _serialize_experiment(
        experiment,
        variants=_variants(db, experiment),
        versions=_versions(db, experiment),
    )


def create_experiment(db: Session, auth: AuthContext, payload: dict[str, Any]) -> dict[str, Any]:
    brand_id = payload.get("brand_id")
    if brand_id is None:
        raise ExperimentError(code="BRAND_REQUIRED", message="创建实验必须指定品牌", status_code=422)
    _resolve_brand(db, auth, brand_id)
    campaign_id = payload.get("campaign_id")
    if campaign_id is not None:
        campaign = db.scalar(select(GrowthCampaign).where(GrowthCampaign.id == campaign_id))
        if campaign is None or campaign.brand_id != brand_id:
            raise ExperimentError(code="CAMPAIGN_BRAND_MISMATCH", message="关联活动不存在或不属于该品牌", status_code=422)

    actor = _actor(auth)
    experiment = GrowthExperiment(
        brand_id=brand_id,
        campaign_id=campaign_id,
        name=(payload.get("name") or "").strip(),
        description=(payload.get("description") or "").strip(),
        objective=(payload.get("objective") or "").strip(),
        hypothesis=(payload.get("hypothesis") or "").strip(),
        experiment_type=payload.get("experiment_type") or "ab_test",
        owner_id=payload.get("owner_id"),
        start_at=payload.get("start_at"),
        end_at=payload.get("end_at"),
        target_metrics=payload.get("target_metrics") or [],
        guardrail_metrics=payload.get("guardrail_metrics") or [],
        target_sample_size=payload.get("target_sample_size"),
        traffic_fraction=payload.get("traffic_fraction"),
        observation_window_minutes=payload.get("observation_window_minutes"),
        salt=secrets.token_hex(16),
        current_version=1,
        created_by=actor,
        updated_by=actor,
    )
    db.add(experiment)
    db.flush()
    db.add(
        GrowthExperimentVersion(
            experiment_id=experiment.id,
            brand_id=brand_id,
            version=1,
            config_snapshot=_config_snapshot(db, experiment),
            created_by=actor,
            note="创建实验（v1）",
        )
    )
    _history(db, experiment, action="created", actor=actor, to_status="draft", note="创建实验")
    db.flush()
    return _serialize_experiment(experiment, variants=[])


def update_experiment(db: Session, auth: AuthContext, experiment_id: uuid.UUID, payload: dict[str, Any]) -> dict[str, Any]:
    experiment = _experiment_or_404(db, auth, experiment_id)
    if experiment.status in ("completed", "cancelled"):
        raise ExperimentError(code="EXPERIMENT_FROZEN", message="已完成或已取消的实验不允许编辑", status_code=409)
    actor = _actor(auth)
    now = _now()

    if "campaign_id" in payload and payload.get("campaign_id") is not None:
        campaign = db.scalar(select(GrowthCampaign).where(GrowthCampaign.id == payload["campaign_id"]))
        if campaign is None or campaign.brand_id != experiment.brand_id:
            raise ExperimentError(code="CAMPAIGN_BRAND_MISMATCH", message="关联活动不存在或不属于该品牌", status_code=422)

    changed = False
    version_relevant = ("name", "description", "objective", "hypothesis", "experiment_type",
                        "start_at", "end_at", "target_metrics", "guardrail_metrics",
                        "target_sample_size", "traffic_fraction", "observation_window_minutes",
                        "campaign_id")
    mutable_map = {
        "name": lambda value: (value or "").strip(),
        "description": lambda value: (value or "").strip(),
        "objective": lambda value: (value or "").strip(),
        "hypothesis": lambda value: (value or "").strip(),
        "experiment_type": lambda value: value,
        "campaign_id": lambda value: value,
        "owner_id": lambda value: value,
        "start_at": lambda value: value,
        "end_at": lambda value: value,
        "target_metrics": lambda value: value,
        "guardrail_metrics": lambda value: value,
        "target_sample_size": lambda value: value,
        "traffic_fraction": lambda value: value,
        "observation_window_minutes": lambda value: value,
    }
    for key, transformer in mutable_map.items():
        if key not in payload:
            continue
        value = transformer(payload[key])
        if getattr(experiment, key) != value:
            setattr(experiment, key, value)
            changed = True

    if changed:
        version_relevant_changed = any(
            key in payload for key in version_relevant
        )
        experiment.updated_by = actor
        experiment.updated_at = now
        if version_relevant_changed and experiment.status in ("running", "paused"):
            _bump_version(db, experiment, actor=actor, note="运行中实验配置变更，形成新版本快照")
        _history(
            db, experiment, action="updated", actor=actor,
            from_status=experiment.status, to_status=experiment.status, note="更新实验配置",
        )
    return _serialize_experiment(
        experiment,
        variants=_variants(db, experiment),
        versions=_versions(db, experiment),
    )


def add_variant(db: Session, auth: AuthContext, experiment_id: uuid.UUID, payload: dict[str, Any]) -> dict[str, Any]:
    experiment = _experiment_or_404(db, auth, experiment_id)
    if experiment.status in ("completed", "cancelled"):
        raise ExperimentError(code="EXPERIMENT_FROZEN", message="已完成或已取消的实验不允许修改变体", status_code=409)
    actor = _actor(auth)
    is_control = bool(payload.get("is_control"))
    if is_control:
        existing_control = db.scalar(
            select(GrowthExperimentVariant).where(
                GrowthExperimentVariant.experiment_id == experiment.id,
                GrowthExperimentVariant.is_control.is_(True),
            )
        )
        if existing_control is not None:
            raise ExperimentError(code="MULTIPLE_CONTROL", message="实验只能有一个对照组", status_code=409)
    existing = _variants(db, experiment)
    new_weight = int(payload.get("traffic_weight") or 0)
    if sum(variant.traffic_weight for variant in existing) + new_weight <= 0:
        raise ExperimentError(code="INVALID_TRAFFIC_WEIGHTS", message="变体流量权重总和必须大于 0", status_code=422)

    variant = GrowthExperimentVariant(
        experiment_id=experiment.id,
        brand_id=experiment.brand_id,
        name=(payload.get("name") or "").strip(),
        description=(payload.get("description") or "").strip(),
        config_snapshot=payload.get("config_snapshot") or {},
        traffic_weight=new_weight,
        is_control=is_control,
    )
    db.add(variant)
    try:
        db.flush()
    except IntegrityError:
        raise ExperimentError(code="VARIANT_NAME_EXISTS", message="同一实验下变体名称不能重复", status_code=409)

    if experiment.status in ("running", "paused"):
        _bump_version(db, experiment, actor=actor, note="运行中实验新增变体，形成新版本快照")
    _history(db, experiment, action="variant_added", actor=actor, note=f"新增变体：{variant.name}")
    return _serialize_variant(variant)


def update_variant(
    db: Session, auth: AuthContext, experiment_id: uuid.UUID, variant_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    experiment = _experiment_or_404(db, auth, experiment_id)
    if experiment.status in ("completed", "cancelled"):
        raise ExperimentError(code="EXPERIMENT_FROZEN", message="已完成或已取消的实验不允许修改变体", status_code=409)
    actor = _actor(auth)
    variant = _variant_or_404(db, experiment, variant_id)
    now = _now()

    if "is_control" in payload and bool(payload["is_control"]) and not variant.is_control:
        existing_control = db.scalar(
            select(GrowthExperimentVariant).where(
                GrowthExperimentVariant.experiment_id == experiment.id,
                GrowthExperimentVariant.is_control.is_(True),
            )
        )
        if existing_control is not None and existing_control.id != variant.id:
            raise ExperimentError(code="MULTIPLE_CONTROL", message="实验只能有一个对照组", status_code=409)

    before_weight = variant.traffic_weight
    if "name" in payload:
        variant.name = (payload["name"] or "").strip()
    if "description" in payload:
        variant.description = (payload["description"] or "").strip()
    if "config_snapshot" in payload:
        variant.config_snapshot = payload["config_snapshot"]
    if "traffic_weight" in payload:
        variant.traffic_weight = int(payload["traffic_weight"] or 0)
    if "is_control" in payload:
        variant.is_control = bool(payload["is_control"])
    others = [item for item in _variants(db, experiment) if item.id != variant.id]
    if sum(item.traffic_weight for item in others) + variant.traffic_weight <= 0:
        raise ExperimentError(code="INVALID_TRAFFIC_WEIGHTS", message="变体流量权重总和必须大于 0", status_code=422)
    try:
        db.flush()
    except IntegrityError:
        raise ExperimentError(code="VARIANT_NAME_EXISTS", message="同一实验下变体名称不能重复", status_code=409)

    weight_changed = before_weight != variant.traffic_weight
    if experiment.status in ("running", "paused") and weight_changed:
        _bump_version(db, experiment, actor=actor, note="运行中实验变更变体权重，形成新版本快照")
    _history(db, experiment, action="variant_updated", actor=actor, note=f"更新变体：{variant.name}")
    variant.updated_at = now
    return _serialize_variant(variant)


def validate_experiment(db: Session, auth: AuthContext, experiment_id: uuid.UUID) -> dict[str, Any]:
    """启动前检查；校验通过且处于 draft 时进入 scheduled，校验失败不改变状态。"""
    experiment = _experiment_or_404(db, auth, experiment_id)
    result = safety_engine.validate_experiment(db, experiment)
    if result["valid"] and experiment.status == "draft":
        actor = _actor(auth)
        experiment.status = "scheduled"
        experiment.updated_by = actor
        _history(
            db, experiment, action="validated", actor=actor,
            from_status="draft", to_status="scheduled", note="启动前检查通过，进入已排期状态",
        )
        result["status"] = "scheduled"
    return result


def change_status(db: Session, auth: AuthContext, experiment_id: uuid.UUID, action: str) -> dict[str, Any]:
    """状态机入口：start / pause / resume / complete / cancel。"""
    experiment = _experiment_or_404(db, auth, experiment_id)
    action_map = {
        "start": "running",
        "pause": "paused",
        "resume": "running",
        "complete": "completed",
        "cancel": "cancelled",
    }
    if action not in action_map:
        raise ExperimentError(code="INVALID_ACTION", message=f"未知的操作：{action}", status_code=422)
    to_status = action_map[action]
    allowed = EXPERIMENT_TRANSITIONS.get(experiment.status, ())
    if to_status not in allowed:
        raise ExperimentError(
            code="INVALID_TRANSITION",
            message=f"不允许从 {experiment.status} 转换到 {to_status}",
            status_code=409,
        )
    actor = _actor(auth)
    now = _now()
    from_status = experiment.status

    if action == "start":
        checks = safety_engine.validate_experiment(db, experiment)
        if checks["blocking"]:
            raise ExperimentError(
                code="EXPERIMENT_VALIDATION_FAILED",
                message=f"启动前检查未通过：{'；'.join(item['message'] for item in checks['issues'] if item['severity'] == 'blocking')}",
                status_code=409,
            )
        if experiment.started_at is None:
            experiment.started_at = now
    elif action == "pause":
        experiment.paused_at = now
    elif action == "resume":
        experiment.paused_at = None
    elif action == "complete":
        experiment.completed_at = now
        experiment.paused_at = None
    elif action == "cancel":
        experiment.cancelled_at = now

    experiment.status = to_status
    experiment.updated_by = actor
    experiment.updated_at = now
    _history(
        db, experiment, action=action, actor=actor,
        from_status=from_status, to_status=to_status,
        note=f"实验状态转换：{from_status} -> {to_status}",
    )

    if action == "complete":
        # 实验结束后生成不可变结果快照（幂等：已存在则复用最新版本）
        latest = db.scalar(
            select(GrowthExperimentResultSnapshot)
            .where(GrowthExperimentResultSnapshot.experiment_id == experiment.id)
            .order_by(GrowthExperimentResultSnapshot.version.desc())
        )
        if latest is None:
            _generate_result_snapshot(db, experiment, actor=actor)

    return _serialize_experiment(
        experiment,
        variants=_variants(db, experiment),
        versions=_versions(db, experiment),
    )


def assign_visitor(
    db: Session, auth: AuthContext, experiment_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    """正式访客分配：变体只由服务端稳定分组决定，不传递客户端指定的 variant_id。"""
    return _assign_visitor(
        db,
        auth,
        experiment_id=experiment_id,
        visitor_id=payload["visitor_id"],
        session_id=payload.get("session_id"),
        source="sdk",
    )


def list_assignments(
    db: Session, auth: AuthContext, experiment_id: uuid.UUID, page: int = 1, page_size: int = 100
) -> dict[str, Any]:
    return _list_assignments(db, auth, experiment_id=experiment_id, page=page, page_size=page_size)


def get_analytics(db: Session, auth: AuthContext, experiment_id: uuid.UUID) -> dict[str, Any]:
    experiment = _experiment_or_404(db, auth, experiment_id)
    return analytics_engine.analyze_experiment(db, experiment)


def list_results(db: Session, auth: AuthContext, experiment_id: uuid.UUID) -> dict[str, Any]:
    experiment = _experiment_or_404(db, auth, experiment_id)
    rows = list(
        db.scalars(
            select(GrowthExperimentResultSnapshot)
            .where(GrowthExperimentResultSnapshot.experiment_id == experiment.id)
            .order_by(GrowthExperimentResultSnapshot.version.desc())
        ).all()
    )
    items = []
    for row in rows:
        items.append(
            {
                "id": str(row.id),
                "experiment_id": str(row.experiment_id),
                "version": row.version,
                "status": row.status,
                "analytics": row.metric_results,
                "data_quality": row.data_completeness,
                "limitations": row.limitations,
                "conclusion": row.conclusion,
                "recommendation": row.recommendation,
                "review_decision": row.review_decision,
                "decided_by": row.decided_by,
                "decided_at": row.decided_at.isoformat() if row.decided_at else None,
                "growth_decision_id": str(row.growth_decision_id) if row.growth_decision_id else None,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
        )
    return {"items": items, "total": len(items)}


def _generate_result_snapshot(
    db: Session, experiment: GrowthExperiment, *, actor: str
) -> GrowthExperimentResultSnapshot:
    variants = _variants(db, experiment)
    analysis = analytics_engine.analyze_experiment(db, experiment, variants=variants)
    version = (db.scalar(
        select(func.max(GrowthExperimentResultSnapshot.version)).where(
            GrowthExperimentResultSnapshot.experiment_id == experiment.id
        )
    ) or 0) + 1

    assignment_summary = {
        variant["variant_id"]: {
            "assigned": variant["assigned_visitors"],
            "exposed": variant["exposed_visitors"],
            "converted": variant["converted_visitors"],
        }
        for variant in analysis["variants"]
    }
    limitations = list(analysis["data_quality"].get("reasons") or [])
    # P4-M28-R2-3：转化数据状态无法区分真实零转化与数据源缺失时，必须在快照里明确声明限制。
    conversion_health = analysis.get("conversion_health") or {}
    if conversion_health.get("state") == "unverified":
        limitations.append(conversion_health.get("limitation") or CONVERSION_ZERO_BASIS)
    limitations.append("结论基于观察窗口内的相关差异，不构成因果证明")

    winner_name = analysis["evidence"].get("winner_name")
    if analysis["evidence"]["sufficient"] and winner_name:
        recommendation = f"建议通过现有内容审核与发布流程（M08/M09/M10/M07）评估采纳变体「{winner_name}」，系统不会自动发布或投放"
    elif analysis["evidence"]["sufficient"]:
        recommendation = "未发现显著差异，建议保持现状或评估继续观察"
    else:
        recommendation = "证据不足，建议延长观察窗口或检查数据完整性后重新评估"

    snapshot = GrowthExperimentResultSnapshot(
        experiment_id=experiment.id,
        brand_id=experiment.brand_id,
        version=version,
        status=experiment.status,
        config_snapshot=_config_snapshot(db, experiment, variants=variants),
        assignment_summary=assignment_summary,
        metric_results=analysis,
        data_completeness={
            "status": analysis["data_quality"]["status"],
            "reasons": analysis["data_quality"].get("reasons") or [],
            "conversion_state": conversion_health.get("state"),
            "conversion_basis": conversion_health.get("basis"),
            # P4-M28-R3：快照与分析接口共用同一 evidence，避免出现分析未验证而快照仍保存胜出结论
            "evidence_sufficient": analysis["evidence"]["sufficient"],
            "winner": analysis["evidence"]["winner"],
        },
        limitations=limitations,
        conclusion=analysis["evidence"]["conclusion"],
        recommendation=recommendation,
    )
    db.add(snapshot)
    db.flush()
    _history(
        db, experiment, action="snapshot_created", actor=actor,
        to_status=experiment.status,
        note=f"生成不可变结果快照 v{version}",
        payload={"version": version},
    )
    return snapshot


def _review_evidence_binding(
    experiment: GrowthExperiment,
    snapshot: GrowthExperimentResultSnapshot,
    *,
    decision: str,
    actor: str,
    decided_at: datetime,
    note: str,
    idempotency_key: str | None,
) -> dict[str, Any]:
    """P4-M29-1：复核决策与不可变快照之间的证据绑定。

    只从快照（不可变）读取证据状态，不允许调用方传入或被后续实验数据改写。
    """
    analysis = snapshot.metric_results or {}
    evidence = analysis.get("evidence") or {}
    conversion = analysis.get("conversion_health") or {}
    completeness = snapshot.data_completeness or {}
    sufficient = bool(
        evidence.get("sufficient") and completeness.get("evidence_sufficient", evidence.get("sufficient"))
    )
    return {
        "experiment_id": str(experiment.id),
        "experiment_version": experiment.current_version,
        "result_snapshot_id": str(snapshot.id),
        "result_version": snapshot.version,
        "snapshot_status": snapshot.status,
        "snapshot_created_at": snapshot.created_at.isoformat() if snapshot.created_at else None,
        "conversion_state": conversion.get("state") or completeness.get("conversion_state"),
        "evidence_sufficient": sufficient,
        "evidence_winner": evidence.get("winner"),
        "data_quality_status": (analysis.get("data_quality") or {}).get("status"),
        "review_decision": decision,
        "reviewed_by": actor,
        "reviewed_at": decided_at.isoformat(),
        "review_note": note,
        "idempotency_key": idempotency_key,
        "conclusion": snapshot.conclusion,
        "recommendation": snapshot.recommendation,
        "limitations": list(snapshot.limitations or []),
        "metric_results": analysis,
    }


def review_experiment(
    db: Session, auth: AuthContext, experiment_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    """人工复核结论；可选关联 GrowthDecision，绝不自动发布/投放/扣款。

    P4-M29-1 约束：
    - 复核必须绑定一个真实存在、属于本实验与本品牌的结果快照；
    - 决策证据全部来自不可变快照，后续实验数据变化不得改写历史依据；
    - 同一快照 + 相同复核请求 + 相同幂等键重复提交时返回既有结果（幂等）；
    - 不同幂等键或不同复核结论的重复提交被拒绝，避免同一快照产生多个互斥结论。
    """
    experiment = _experiment_or_404(db, auth, experiment_id)
    if experiment.status != "completed":
        raise ExperimentError(code="EXPERIMENT_NOT_COMPLETED", message="只有已完成的实验才能进行结论复核", status_code=409)
    decision = payload.get("decision")
    if decision not in REVIEW_DECISIONS:
        raise ExperimentError(code="INVALID_REVIEW_DECISION", message="复核决策必须为 adopt / reject / continue / inconclusive", status_code=422)

    # 复核时重新校验快照归属：快照必须同时属于本实验与本品牌
    if payload.get("result_id") is not None:
        snapshot = db.scalar(
            select(GrowthExperimentResultSnapshot).where(
                GrowthExperimentResultSnapshot.id == payload["result_id"],
            )
        )
        if snapshot is None:
            raise ExperimentError(code="RESULT_NOT_FOUND", message="结果快照不存在或不属于该实验", status_code=404)
        if snapshot.experiment_id != experiment.id:
            raise ExperimentError(code="RESULT_NOT_FOUND", message="结果快照不存在或不属于该实验", status_code=404)
        if snapshot.brand_id != experiment.brand_id:
            raise ExperimentError(
                code="CROSS_BRAND_SNAPSHOT", message="结果快照不属于当前品牌，禁止跨品牌复核", status_code=403
            )
    else:
        snapshot = db.scalar(
            select(GrowthExperimentResultSnapshot)
            .where(
                GrowthExperimentResultSnapshot.experiment_id == experiment.id,
                GrowthExperimentResultSnapshot.brand_id == experiment.brand_id,
            )
            .order_by(GrowthExperimentResultSnapshot.version.desc())
        )
        if snapshot is None:
            raise ExperimentError(code="NO_RESULT_SNAPSHOT", message="实验尚未生成结果快照，无法复核", status_code=409)

    actor = _actor(auth)
    note = (payload.get("note") or "").strip()
    create_decision_flag = bool(payload.get("create_growth_decision", True))
    idempotency_key = (payload.get("idempotency_key") or "").strip() or None

    # 幂等：同一快照的既有复核请求按“结论 + 是否建决策 + 幂等键”判定重复
    existing = list(
        db.scalars(
            select(GrowthExperimentReview)
            .where(
                GrowthExperimentReview.experiment_id == experiment.id,
                GrowthExperimentReview.result_id == snapshot.id,
            )
            .order_by(GrowthExperimentReview.created_at.asc())
        ).all()
    )
    if existing:
        first = existing[0]
        if first.decision == decision and first.create_growth_decision == create_decision_flag:
            first_key = (first.payload or {}).get("idempotency_key")
            if idempotency_key is None or first_key in (None, idempotency_key):
                url = (
                    f"/growth-performance?decision_id={first.growth_decision_id}"
                    if first.growth_decision_id
                    else None
                )
                return {
                    "id": str(first.id),
                    "experiment_id": str(experiment.id),
                    "result_id": str(snapshot.id),
                    "decision": first.decision,
                    "status": experiment.status,
                    "growth_decision_id": str(first.growth_decision_id) if first.growth_decision_id else None,
                    "growth_decision_url": url,
                    "created_at": first.created_at.isoformat() if first.created_at else None,
                    "idempotent": True,
                }
        raise ExperimentError(
            code="REVIEW_ALREADY_DECIDED",
            message=f"该结果快照已复核为「{first.decision}」，同一快照不允许重复提交不同复核结论",
            status_code=409,
        )

    decided_at = _now()
    binding = _review_evidence_binding(
        experiment, snapshot, decision=decision, actor=actor,
        decided_at=decided_at, note=note, idempotency_key=idempotency_key,
    )
    growth_decision_id = None
    decision_type = REVIEW_DECISION_TYPES.get(decision, "investigate_data")

    if create_decision_flag:
        evidence_payload = dict(binding)
        evidence_payload.pop("metric_results", None)
        evidence_payload["metric_results"] = binding["metric_results"]
        decision_row = growth_performance_service.create_decision(
            db,
            auth,
            {
                "brand_id": experiment.brand_id,
                "decision_type": decision_type,
                "target_type": "experiment",
                "target_id": experiment.id,
                "target_label": experiment.name,
                "recommendation": f"实验「{experiment.name}」结论：{snapshot.conclusion}；建议：{snapshot.recommendation}",
                "priority": "medium",
                "confidence": "sufficient" if binding["evidence_sufficient"] else "insufficient",
                "evidence_snapshot": evidence_payload,
                "reasoning": note or f"人工复核决策：{decision}",
                "proposed_budget_change": None,
                "proposed_budget_currency": None,
            },
            commit=False,
        )
        growth_decision_id = decision_row.get("id")

    review = GrowthExperimentReview(
        experiment_id=experiment.id,
        brand_id=experiment.brand_id,
        result_id=snapshot.id,
        decision=decision,
        note=note,
        actor=actor,
        create_growth_decision=create_decision_flag,
        growth_decision_id=growth_decision_id,
        payload={
            "result_version": snapshot.version,
            "growth_decision_id": str(growth_decision_id) if growth_decision_id else None,
            "idempotency_key": idempotency_key,
            "evidence_binding": {k: v for k, v in binding.items() if k != "metric_results"},
        },
    )
    db.add(review)

    snapshot.review_decision = decision
    snapshot.decided_by = actor
    snapshot.decision_note = note
    snapshot.decided_at = decided_at
    if growth_decision_id is not None:
        snapshot.growth_decision_id = growth_decision_id

    _history(
        db, experiment, action="reviewed", actor=actor,
        to_status=experiment.status,
        note=f"人工复核：{decision}",
        payload={
            "result_version": snapshot.version,
            "result_snapshot_id": str(snapshot.id),
            "growth_decision_id": str(growth_decision_id) if growth_decision_id else None,
            "evidence_sufficient": binding["evidence_sufficient"],
            "idempotency_key": idempotency_key,
        },
    )
    db.flush()
    url = f"/growth-performance?decision_id={growth_decision_id}" if growth_decision_id else None
    return {
        "id": str(review.id),
        "experiment_id": str(experiment.id),
        "result_id": str(snapshot.id),
        "decision": decision,
        "status": experiment.status,
        "growth_decision_id": str(growth_decision_id) if growth_decision_id else None,
        "growth_decision_url": url,
        "created_at": review.created_at.isoformat() if review.created_at else None,
        "idempotent": False,
        "evidence_sufficient": binding["evidence_sufficient"],
        "conversion_state": binding["conversion_state"],
    }


def ingest_events(db: Session, *, tracking_key: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """实验第一方事件采集（曝光/转化/排除）。

    复用 M14 consent 规则：denied 忽略；属性要求同意但未 granted 也忽略，
    不允许通过实验追踪绕过 consent。事件按 (experiment, event_type, event_id) 幂等。
    """
    prop = resolve_property(db, tracking_key)
    cfg = property_config(prop)
    brand_id = prop.brand_id
    now = _now()
    results: list[dict[str, Any]] = []
    accepted = duplicates = ignored = rejected = 0

    for item in items:
        consent = (item.get("consent") or "unknown").strip()[:20]
        if consent == "denied":
            ignored += 1
            results.append({"status": "ignored", "reason": "consent_denied", "event_id": item.get("event_id")})
            continue
        if cfg["require_consent"] and consent != "granted":
            ignored += 1
            results.append({"status": "ignored", "reason": "consent_required", "event_id": item.get("event_id")})
            continue

        experiment = db.scalar(
            select(GrowthExperiment).where(
                GrowthExperiment.id == item.get("experiment_id"),
                GrowthExperiment.brand_id == brand_id,
            )
        )
        if experiment is None:
            rejected += 1
            results.append({"status": "rejected", "reason": "experiment_not_found", "event_id": item.get("event_id")})
            continue

        event_type = item["event_type"]
        visitor_id = (item.get("visitor_id") or "").strip()[:200]

        # 状态校验（曝光仅运行中；转化在运行/暂停/已完成均可；排除不限定）
        if event_type == "experiment_exposure" and experiment.status != "running":
            rejected += 1
            results.append({"status": "rejected", "reason": "experiment_not_running", "event_id": item.get("event_id")})
            continue
        if event_type == "experiment_conversion" and experiment.status not in ("running", "paused", "completed"):
            rejected += 1
            results.append({"status": "rejected", "reason": "experiment_not_running", "event_id": item.get("event_id")})
            continue

        variant = None
        submitted_variant_id = item.get("variant_id")
        if event_type == "experiment_exclusion":
            if submitted_variant_id is not None:
                variant = db.scalar(
                    select(GrowthExperimentVariant).where(
                        GrowthExperimentVariant.id == submitted_variant_id,
                        GrowthExperimentVariant.experiment_id == experiment.id,
                    )
                )
                if variant is None:
                    rejected += 1
                    results.append({"status": "rejected", "reason": "variant_not_found", "event_id": item.get("event_id")})
                    continue
        else:
            if submitted_variant_id is None:
                rejected += 1
                results.append({"status": "rejected", "reason": "variant_required", "event_id": item.get("event_id")})
                continue
            variant = db.scalar(
                select(GrowthExperimentVariant).where(
                    GrowthExperimentVariant.id == submitted_variant_id,
                    GrowthExperimentVariant.experiment_id == experiment.id,
                    GrowthExperimentVariant.brand_id == brand_id,
                )
            )
            if variant is None:
                rejected += 1
                results.append({"status": "rejected", "reason": "variant_not_found", "event_id": item.get("event_id")})
                continue

        # --- 分配绑定：曝光/转化/排除必须来自该实验中真实分配过的访客 ---
        # 禁止无分配访客提交事件；禁止通过客户端 variant_id 改写访客实验组身份。
        if event_type in ("experiment_exposure", "experiment_conversion", "experiment_exclusion"):
            if not visitor_id:
                rejected += 1
                results.append({"status": "rejected", "reason": "visitor_required", "event_id": item.get("event_id")})
                continue
            assignment = db.scalar(
                select(GrowthExperimentAssignment).where(
                    GrowthExperimentAssignment.experiment_id == experiment.id,
                    GrowthExperimentAssignment.visitor_id == visitor_id,
                    GrowthExperimentAssignment.brand_id == brand_id,
                )
            )
            if assignment is None:
                rejected += 1
                results.append({"status": "rejected", "reason": "assignment_not_found", "event_id": item.get("event_id")})
                continue
            # 提交的变体必须与访客真实分配一致（排除事件若携带变体也须一致）
            if variant is not None and variant.id != assignment.variant_id:
                rejected += 1
                results.append({"status": "rejected", "reason": "variant_mismatch", "event_id": item.get("event_id")})
                continue

        event_time = item.get("event_time") or now
        if event_time.tzinfo is None:
            event_time = event_time.replace(tzinfo=timezone.utc)
        event_time = event_time.astimezone(timezone.utc)

        row = GrowthExperimentEvent(
            experiment_id=experiment.id,
            variant_id=variant.id if variant else None,
            brand_id=brand_id,
            event_type=event_type,
            visitor_id=visitor_id,
            session_id=(item.get("session_id") or "").strip()[:200] or None,
            event_id=(item.get("event_id") or "").strip()[:200],
            config_version=experiment.current_version,
            source=(item.get("source") or "sdk").strip()[:20] or "sdk",
            context=item.get("context") or {},
            consent_state=consent,
            event_time=event_time,
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
        except IntegrityError:
            duplicates += 1
            results.append({"status": "duplicate", "event_id": item.get("event_id")})
            continue
        accepted += 1
        results.append({"status": "accepted", "event_id": item.get("event_id")})

    return {
        "received": len(items),
        "accepted": accepted,
        "duplicates": duplicates,
        "ignored": ignored,
        "rejected": rejected,
        "results": results,
    }


def delete_visitor_data(
    db: Session, auth: AuthContext, *, brand_id: uuid.UUID, visitor_id: str
) -> dict[str, Any]:
    """按 M14 隐私语义删除实验侧访客数据：物理删除，与 tracking_* 保持一致。"""
    if not auth.can_access_brand(brand_id):
        raise ExperimentError(code="BRAND_FORBIDDEN", message="无权访问该品牌的实验", status_code=403)
    assignment_count = db.query(GrowthExperimentAssignment).filter(
        GrowthExperimentAssignment.brand_id == brand_id,
        GrowthExperimentAssignment.visitor_id == visitor_id,
    ).delete(synchronize_session=False)
    event_count = db.query(GrowthExperimentEvent).filter(
        GrowthExperimentEvent.brand_id == brand_id,
        GrowthExperimentEvent.visitor_id == visitor_id,
    ).delete(synchronize_session=False)
    total = assignment_count + event_count
    if total == 0:
        raise ExperimentError(
            code="VISITOR_NOT_FOUND", message="该访客没有可删除的实验数据", status_code=404
        )
    db.flush()
    return {"deleted": total, "assignments": assignment_count, "events": event_count}
