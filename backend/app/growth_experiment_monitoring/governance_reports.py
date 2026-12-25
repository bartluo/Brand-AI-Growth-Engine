"""P4-M32 品牌级治理复盘报告快照 Service。

报告快照生成后完整持久化于数据库且禁止更新/删除，后续历史数据变化不会静默改写快照；
报告携带数据范围、生成时间、计算口径与证据引用，推测内容明确标注为非事实材料。
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.growth_experiment_monitoring import governance_effectiveness as effectiveness_service
from app.growth_experiment_monitoring import governance_metrics as metrics_service
from app.growth_experiment_monitoring.governance_common import (
    CAUSALITY_DISCLAIMER,
    EDIT_PERMISSION,
    NON_BINDING_NOTICE,
    GovernanceError,
    iso,
    parse_window,
    payload_hash,
    require_brand,
    require_idempotency_key,
    require_permission,
    VIEW_PERMISSION,
)
from app.models import GrowthExperimentMonitoringGovernanceReport


def serialize_report(row: GrowthExperimentMonitoringGovernanceReport) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "window_start": iso(row.window_start),
        "window_end": iso(row.window_end),
        "generated_by": row.generated_by,
        "generated_at": iso(row.generated_at),
        "data_scope": row.data_scope,
        "definitions": row.definitions,
        "snapshot": row.snapshot,
        "idempotency_key": row.idempotency_key,
        "immutable_snapshot": True,
    }


def _attention_directions(overview: dict[str, Any], effectiveness: dict[str, Any]) -> list[dict[str, Any]]:
    """从已有证据派生需要人工关注的策略优化方向（非结论、非自动操作）。"""
    directions: list[dict[str, Any]] = []
    ins = overview["inspection"]
    fb = overview["feedback_distribution"]
    if ins["failure_rate"] is not None and ins["failure_rate"] >= 0.2:
        directions.append(
            {
                "direction": "巡检执行失败占比较高，需人工排查 Worker、租约与数据源可用性",
                "evidence": {"failure_rate": ins["failure_rate"], "failed": ins["failed"], "terminal": ins["terminal"]},
                "status": "requires_human_review",
            }
        )
    if ins["data_unavailable_rate"] is not None and ins["data_unavailable_rate"] >= 0.3:
        directions.append(
            {
                "direction": "巡检数据不足/不可用比例偏高，需人工核对样本与采集链路后再评估阈值",
                "evidence": {"data_unavailable_rate": ins["data_unavailable_rate"], "insufficient_data": ins["insufficient_data"]},
                "status": "requires_human_review",
            }
        )
    if fb["false_positive_ratio"] is not None and fb["false_positive_ratio"] >= 0.5:
        directions.append(
            {
                "direction": "已反馈样本中误报占比较高，建议人工按异常类型复核规则阈值并进行只读模拟",
                "evidence": {"false_positive_ratio": fb["false_positive_ratio"], "denominator": fb["false_positive_denominator"]},
                "status": "requires_human_review",
            }
        )
    if overview["long_unresolved"]["count"] > 0:
        directions.append(
            {
                "direction": "存在长期未恢复异常，需人工确认处置责任与恢复验证口径",
                "evidence": {"count": overview["long_unresolved"]["count"], "threshold_hours": overview["long_unresolved"]["threshold_hours"]},
                "status": "requires_human_review",
            }
        )
    if effectiveness["validation"]["comparison_status"] == "insufficient_data":
        directions.append(
            {
                "direction": "策略版本效果对比样本或 cohort 不足，需累计更多可观测窗口后再人工判断",
                "evidence": {"validation": effectiveness["validation"]},
                "status": "requires_human_review",
            }
        )
    if not directions:
        directions.append(
            {
                "direction": "当前证据未触发明确优化方向；建议按既有巡检与人工复盘节奏持续观察",
                "evidence": {"data_status": overview["data_status"]},
                "status": "no_action_indicated",
            }
        )
    return directions


def generate_report(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    require_permission(auth, EDIT_PERMISSION, "GOVERNANCE_REPORT_FORBIDDEN")
    require_brand(db, auth, brand_id)
    key = require_idempotency_key(idempotency_key)
    start, end = parse_window(window_start, window_end)
    actor = str(auth.user_id or auth.api_key_id or "system")
    digest = payload_hash(
        {"brand_id": str(brand_id), "window_start": iso(start), "window_end": iso(end)}
    )

    existing = db.scalar(
        select(GrowthExperimentMonitoringGovernanceReport).where(
            GrowthExperimentMonitoringGovernanceReport.brand_id == brand_id,
            GrowthExperimentMonitoringGovernanceReport.idempotency_key == key,
        )
    )
    if existing is not None:
        if (existing.data_scope or {}).get("request_hash") != digest:
            raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同窗口参数使用", 409)
        return {**serialize_report(existing), "idempotent_replay": True}

    ds = metrics_service.load_dataset(db, auth, brand_id=brand_id, window_start=start, window_end=end)
    overview = metrics_service.compute_overview(ds)
    trends = metrics_service.compute_trends(ds)
    effectiveness = effectiveness_service.compare_versions(db, auth, brand_id=brand_id, window_start=start, window_end=end)
    feedback = metrics_service.feedback_distribution(ds)
    generated_at = datetime.now(UTC)

    snapshot = {
        "brand_id": str(brand_id),
        "window": overview["window"],
        "generated_at": iso(generated_at),
        "generated_by": actor,
        "data_status": overview["data_status"],
        "inspection_operation": overview["inspection"],
        "anomaly_discovery_and_recovery": {
            "lifecycle": overview["anomaly_lifecycle"],
            "severity_distribution": overview["severity_distribution"],
            "anomaly_type_distribution": overview["anomaly_type_distribution"],
            "duration": overview["duration"],
            "long_unresolved": overview["long_unresolved"],
        },
        "strategy_version_effectiveness": {
            "versions": effectiveness["versions"],
            "current": effectiveness["current"],
            "baseline": effectiveness["baseline"],
            "validation": effectiveness["validation"],
            "observed_changes": effectiveness["observed_changes"],
            "publish_before_after_trend": effectiveness["publish_before_after_trend"],
            "causality_disclaimer": CAUSALITY_DISCLAIMER,
        },
        "feedback_distribution": feedback,
        "experiment_variant_risk": {
            "experiments": overview["experiment_risk"],
            "variants": overview["variant_risk"],
        },
        "inspection_anomaly_trends": trends["buckets"],
        "data_quality_and_statistical_limits": {
            "warnings": overview["data_quality"]["warnings"],
            "limitations": [
                *overview["data_quality"]["limitations"],
                "人工反馈仅覆盖已反馈样本，未反馈异常不自动判定有效或误报。",
                "策略版本效果对比受窗口、cohort、样本量和数据完整性约束，仅描述观察关联。",
            ],
            "definitions": overview["definitions"],
        },
        "long_unresolved_risks": overview["long_unresolved"],
        "attention_directions": _attention_directions(overview, effectiveness),
        "evidence_refs": overview["evidence_refs"],
        "causality_disclaimer": CAUSALITY_DISCLAIMER,
        "non_binding_notice": NON_BINDING_NOTICE,
    }
    data_scope = {
        "request_hash": digest,
        "brand_id": str(brand_id),
        "window": overview["window"],
        "filters_applied": overview["filters_applied"],
        "inspection_runs": overview["inspection"]["total"],
        "anomalies_created": overview["anomaly_lifecycle"]["created"],
        "feedback_events": feedback["total_feedback_events"],
        "data_status": overview["data_status"],
        "evidence_refs": overview["evidence_refs"],
    }

    row = GrowthExperimentMonitoringGovernanceReport(
        brand_id=brand_id,
        window_start=start,
        window_end=end,
        generated_by=actor,
        generated_at=generated_at,
        data_scope=data_scope,
        definitions=overview["definitions"],
        snapshot=snapshot,
        idempotency_key=key,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError as exc:
        raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409) from exc
    return {**serialize_report(row), "idempotent_replay": False}


def list_reports(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    require_permission(auth, VIEW_PERMISSION, "GOVERNANCE_VIEW_FORBIDDEN")
    require_brand(db, auth, brand_id)
    if page < 1 or page_size < 1 or page_size > 100:
        raise GovernanceError("INVALID_PAGINATION", "分页参数无效", 400)
    stmt = select(GrowthExperimentMonitoringGovernanceReport).where(
        GrowthExperimentMonitoringGovernanceReport.brand_id == brand_id
    )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(
                GrowthExperimentMonitoringGovernanceReport.generated_at.desc(),
                GrowthExperimentMonitoringGovernanceReport.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [serialize_report(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "immutable_snapshot": True,
    }


def get_report(db: Session, auth: AuthContext, report_id: uuid.UUID) -> dict[str, Any]:
    require_permission(auth, VIEW_PERMISSION, "GOVERNANCE_VIEW_FORBIDDEN")
    row = db.get(GrowthExperimentMonitoringGovernanceReport, report_id)
    if row is None:
        raise GovernanceError("REPORT_NOT_FOUND", "报告快照不存在", 404)
    require_brand(db, auth, row.brand_id)
    return serialize_report(row)
