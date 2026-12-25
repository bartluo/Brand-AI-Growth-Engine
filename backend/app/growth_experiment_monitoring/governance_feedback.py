"""P4-M32 异常人工复盘反馈 Service（追加式审计、品牌隔离、幂等与更正）。

- 反馈仅记录人工复盘结论，不修改 M30 异常状态/严重度，不修改 M31 策略配置；
- 更正反馈必须创建新的审计事件（correction_of_id 指向原事件），历史永不覆盖或删除；
- 未反馈异常不自动算作有效或误报，也不进入误报率分母。
"""
from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.growth_experiment_monitoring.governance_common import (
    EDIT_PERMISSION,
    NON_BINDING_NOTICE,
    TERMINAL_RUN_STATUSES,
    VIEW_PERMISSION,
    GovernanceError,
    as_utc,
    iso,
    parse_window,
    payload_hash,
    require_brand,
    require_idempotency_key,
    require_permission,
)
from app.growth_experiment_monitoring.governance_metrics import FEEDBACK_TYPES
from app.models import (
    GrowthExperimentAnomaly,
    GrowthExperimentInspectionRun,
    GrowthExperimentMonitoringGovernanceFeedback,
)


def serialize_feedback(row: GrowthExperimentMonitoringGovernanceFeedback) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "anomaly_id": str(row.anomaly_id),
        "experiment_id": str(row.experiment_id),
        "feedback_type": row.feedback_type,
        "note": row.note,
        "actor": row.actor,
        "correction_of_id": str(row.correction_of_id) if row.correction_of_id else None,
        "payload": row.payload,
        "idempotency_key": row.idempotency_key,
        "created_at": iso(row.created_at),
    }


def create_feedback(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    anomaly_id: uuid.UUID,
    feedback_type: str,
    note: str,
    correction_of_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    require_permission(auth, EDIT_PERMISSION, "GOVERNANCE_FEEDBACK_FORBIDDEN")
    require_brand(db, auth, brand_id)
    key = require_idempotency_key(idempotency_key)
    if feedback_type not in FEEDBACK_TYPES:
        raise GovernanceError("INVALID_FEEDBACK_TYPE", "反馈类型无效", 400)
    clean_note = (note or "").strip()
    if not clean_note:
        raise GovernanceError("FEEDBACK_NOTE_REQUIRED", "反馈说明不能为空", 400)
    if len(clean_note) > 2000:
        raise GovernanceError("FEEDBACK_NOTE_TOO_LONG", "反馈说明过长", 400)

    anomaly = db.get(GrowthExperimentAnomaly, anomaly_id)
    if anomaly is None:
        raise GovernanceError("ANOMALY_NOT_FOUND", "异常记录不存在", 404)
    if anomaly.brand_id != brand_id:
        raise GovernanceError("BRAND_FORBIDDEN", "无权访问该品牌异常", 403)

    request_payload = {
        "brand_id": str(brand_id),
        "anomaly_id": str(anomaly_id),
        "feedback_type": feedback_type,
        "note": clean_note,
        "correction_of_id": str(correction_of_id) if correction_of_id else None,
    }
    digest = payload_hash(request_payload)

    existing = db.scalar(
        select(GrowthExperimentMonitoringGovernanceFeedback).where(
            GrowthExperimentMonitoringGovernanceFeedback.brand_id == brand_id,
            GrowthExperimentMonitoringGovernanceFeedback.idempotency_key == key,
        )
    )
    if existing is not None:
        if (existing.payload or {}).get("request_hash") != digest:
            raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409)
        return {"feedback": serialize_feedback(existing), "idempotent_replay": True}

    if correction_of_id is not None:
        previous = db.get(GrowthExperimentMonitoringGovernanceFeedback, correction_of_id)
        if previous is None:
            raise GovernanceError("FEEDBACK_NOT_FOUND", "被更正的反馈不存在", 404)
        if previous.brand_id != brand_id:
            raise GovernanceError("BRAND_FORBIDDEN", "无权访问该品牌反馈", 403)
        if previous.anomaly_id != anomaly_id:
            raise GovernanceError("CORRECTION_ANOMALY_MISMATCH", "更正反馈必须关联同一异常", 400)
        if previous.feedback_type == feedback_type and previous.note == clean_note:
            raise GovernanceError("CORRECTION_UNCHANGED", "更正内容与原反馈一致", 400)

    actor = str(auth.user_id or auth.api_key_id or "system")
    row = GrowthExperimentMonitoringGovernanceFeedback(
        brand_id=brand_id,
        anomaly_id=anomaly.id,
        experiment_id=anomaly.experiment_id,
        feedback_type=feedback_type,
        note=clean_note,
        actor=actor,
        correction_of_id=correction_of_id,
        payload={"request_hash": digest},
        idempotency_key=key,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError as exc:
        raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409) from exc
    return {"feedback": serialize_feedback(row), "idempotent_replay": False}


def list_feedback(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    anomaly_id: uuid.UUID | None = None,
    feedback_type: str | None = None,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    require_permission(auth, VIEW_PERMISSION, "GOVERNANCE_VIEW_FORBIDDEN")
    require_brand(db, auth, brand_id)
    if feedback_type and feedback_type not in FEEDBACK_TYPES:
        raise GovernanceError("INVALID_FEEDBACK_TYPE", "反馈类型无效", 400)
    if page < 1 or page_size < 1 or page_size > 100:
        raise GovernanceError("INVALID_PAGINATION", "分页参数无效", 400)

    stmt = select(GrowthExperimentMonitoringGovernanceFeedback).where(
        GrowthExperimentMonitoringGovernanceFeedback.brand_id == brand_id
    )
    if anomaly_id is not None:
        stmt = stmt.where(GrowthExperimentMonitoringGovernanceFeedback.anomaly_id == anomaly_id)
    if feedback_type:
        stmt = stmt.where(GrowthExperimentMonitoringGovernanceFeedback.feedback_type == feedback_type)
    if window_start or window_end:
        start, end = parse_window(window_start, window_end)
        stmt = stmt.where(
            GrowthExperimentMonitoringGovernanceFeedback.created_at >= start,
            GrowthExperimentMonitoringGovernanceFeedback.created_at < end,
        )
    else:
        start, end = None, None

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(
                GrowthExperimentMonitoringGovernanceFeedback.created_at.desc(),
                GrowthExperimentMonitoringGovernanceFeedback.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )

    # 汇总口径：每个异常以最新一条反馈为有效结论，未反馈异常明确排除在分母外
    all_rows = list(db.scalars(stmt).all())
    latest: dict[uuid.UUID, GrowthExperimentMonitoringGovernanceFeedback] = {}
    order = {r.id: idx for idx, r in enumerate(all_rows)}
    for r in all_rows:
        prev = latest.get(r.anomaly_id)
        if prev is None or (
            (as_utc(r.created_at), order[r.id]) >= (as_utc(prev.created_at), order[prev.id])
        ):
            latest[r.anomaly_id] = r
    effective_counts = Counter(r.feedback_type for r in latest.values())
    denom = len(latest)
    fp_count = effective_counts["false_positive"]

    # 统计范围内首次发现的异常数，用于呈现被排除的未反馈样本量
    anomaly_stmt = select(GrowthExperimentAnomaly.id).where(GrowthExperimentAnomaly.brand_id == brand_id)
    if anomaly_id is not None:
        anomaly_stmt = anomaly_stmt.where(GrowthExperimentAnomaly.id == anomaly_id)
    if start and end:
        anomaly_stmt = anomaly_stmt.where(
            GrowthExperimentAnomaly.first_detected_at >= start,
            GrowthExperimentAnomaly.first_detected_at < end,
        )
    scope_anomaly_ids = set(db.scalars(anomaly_stmt).all())

    terminal_stmt = select(func.count(GrowthExperimentInspectionRun.id)).where(
        GrowthExperimentInspectionRun.brand_id == brand_id,
        GrowthExperimentInspectionRun.status.in_(TERMINAL_RUN_STATUSES),
    )
    if start and end:
        terminal_stmt = terminal_stmt.where(
            GrowthExperimentInspectionRun.created_at >= start,
            GrowthExperimentInspectionRun.created_at < end,
        )
    terminal_runs = db.scalar(terminal_stmt) or 0

    return {
        "items": [serialize_feedback(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": {
            "total_events": len(all_rows),
            "effective_feedback_anomalies": denom,
            "effective_by_type": {t: effective_counts.get(t, 0) for t in FEEDBACK_TYPES},
            "false_positive_count": fp_count,
            "false_positive_ratio": round(fp_count / denom, 4) if denom else None,
            "false_positive_denominator": denom,
            "false_positive_denominator_definition": "已反馈异常去重数（以最新一条反馈为准）；未反馈异常不进入分母",
            "excluded_unfed_anomaly_count": len(scope_anomaly_ids - set(latest.keys())),
            "data_status": "ok" if denom else "insufficient_data",
        },
        "window": {
            "window_start": iso(start) if start else None,
            "window_end": iso(end) if end else None,
        },
        "definitions": {
            "audit": "反馈追加写入、不可覆盖或删除；更正必须形成新的审计事件（correction_of_id）",
            "identity": "actor 只来自服务端 AuthContext，不接受客户端传入",
            "boundary": NON_BINDING_NOTICE,
            "unfed_handling": "未反馈异常既不计入误报率分母，也不自动算作有效异常或误报",
            "inspection_context": {"terminal_runs": terminal_runs},
        },
    }
