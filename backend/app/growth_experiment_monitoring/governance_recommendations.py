"""P4-M32 策略优化建议 Service（证据驱动候选建议 + 人工审核状态流转）。

建议仅作为人工决策材料；生成与审核不会修改 M31 策略配置/版本/审批/发布，
也不会调整 M28/M29 实验流量、变体、预算或宣布实验胜出。
"""
from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.growth_experiment_monitoring.governance_common import (
    APPROVE_PERMISSION,
    CAUSALITY_DISCLAIMER,
    EDIT_PERMISSION,
    LONG_UNRESOLVED_HOURS,
    MIN_TERMINAL_RUNS,
    NON_BINDING_NOTICE,
    SEVERE_SEVERITIES,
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
from app.growth_experiment_monitoring.governance_metrics import GovernanceDataset, load_dataset
from app.growth_experiment_monitoring.policy_rules import DEFAULT_CONFIG
from app.models import (
    GrowthExperimentMonitoringGovernanceRecommendation,
    GrowthExperimentMonitoringGovernanceRecommendationReview,
)

RULE_ANOMALY_TYPES = {
    "data_collection": ("data_collection",),
    "data_integrity": ("data_collection", "conversion_data", "exposure"),
    "srm": ("sample_ratio", "traffic_allocation"),
    "exposure": ("exposure",),
    "freshness": ("data_delay",),
    "metric_deviation": ("metric_deviation",),
    "experiment_state": ("experiment_state",),
}

REVIEW_TRANSITIONS = {
    "pending_review": ("accepted", "rejected"),
    "accepted": ("implemented", "rejected"),
    "rejected": ("pending_review",),
    "implemented": (),
}

HIGH_FP_MIN_FEEDBACK = 2
HIGH_FP_THRESHOLD = 0.5
SEVERITY_REVIEW_MIN_SAMPLES = 3
SEVERITY_REVIEW_THRESHOLD = 0.5
DATA_UNAVAILABLE_THRESHOLD = 0.3
DURATION_REVIEW_HOURS = 24


def serialize_recommendation(row: GrowthExperimentMonitoringGovernanceRecommendation) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "recommendation_type": row.recommendation_type,
        "strategy_id": row.strategy_id,
        "strategy_version": row.strategy_version,
        "policy_version_id": str(row.policy_version_id) if row.policy_version_id else None,
        "anomaly_type": row.anomaly_type,
        "rule_code": row.rule_code,
        "title": row.title,
        "rationale": row.rationale,
        "evidence": row.evidence,
        "data_sufficiency": row.data_sufficiency,
        "risks_and_limits": row.risks_and_limits,
        "status": row.status,
        "evidence_fingerprint": row.evidence_fingerprint,
        "created_by": row.created_by,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
        "non_binding_notice": NON_BINDING_NOTICE,
    }


def serialize_review(row: GrowthExperimentMonitoringGovernanceRecommendationReview) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "recommendation_id": str(row.recommendation_id) if row.recommendation_id else None,
        "action": row.action,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "actor": row.actor,
        "note": row.note,
        "payload": row.payload,
        "idempotency_key": row.idempotency_key,
        "created_at": iso(row.created_at),
    }


def _sufficiency(ds: GovernanceDataset, sample_ok: bool = True) -> str:
    if ds.data_status == "ok" and sample_ok:
        return "sufficient"
    if ds.data_status == "no_inspection":
        return "insufficient_data"
    return "limited"


def _candidate(
    *,
    rec_type: str,
    strategy_id: str | None,
    strategy_version: int | None,
    policy_version_id: str | None,
    anomaly_type: str | None,
    rule_code: str | None,
    title: str,
    rationale: str,
    evidence: dict[str, Any],
    data_sufficiency: str,
    risks_and_limits: str,
) -> dict[str, Any]:
    payload = {
        "recommendation_type": rec_type,
        "strategy_id": strategy_id,
        "strategy_version": strategy_version,
        "policy_version_id": policy_version_id,
        "anomaly_type": anomaly_type,
        "rule_code": rule_code,
        "evidence": evidence,
    }
    return {
        **payload,
        "title": title,
        "rationale": rationale,
        "data_sufficiency": data_sufficiency,
        "risks_and_limits": risks_and_limits,
        "evidence_fingerprint": payload_hash(payload),
    }


def build_candidates(ds: GovernanceDataset) -> list[dict[str, Any]]:
    """根据窗口内历史证据生成候选建议（只读，不做任何配置改动）。"""
    candidates: list[dict[str, Any]] = []
    descriptor = ds.descriptor
    created = ds.created_anomalies
    terminal = ds.terminal_runs
    active = next(
        (v for v in ds.policy_versions.values() if v.status == "active"),
        max(ds.policy_versions.values(), key=lambda v: v.version, default=None),
    )
    active_sid = active.strategy_id if active else None
    active_ver = active.version if active else None
    active_pid = str(active.id) if active else None
    config = active.config if active else DEFAULT_CONFIG

    evidence_refs = {
        "inspection_run_ids": [str(r.id) for r in ds.runs[:100]],
        "anomaly_ids": [str(a.id) for a in created[:100]],
        "feedback_ids": [str(f.id) for f in ds.feedback[:100]],
        "policy_version_ids": [str(v.id) for v in ds.policy_versions.values()],
    }
    base_evidence = {"window": descriptor, "evidence_refs": evidence_refs}

    # 1) 长期没有触发的规则
    if ds.has_sufficient_data:
        enabled_rules = config.get("enabled_rules", DEFAULT_CONFIG["enabled_rules"])
        triggered_types = {a.anomaly_type for a in created}
        triggered_codes = {a.anomaly_code for a in created}
        for rule_key, enabled in sorted(enabled_rules.items()):
            if not enabled:
                continue
            related = RULE_ANOMALY_TYPES.get(rule_key, ())
            if related and any(t in triggered_types for t in related):
                continue
            if not related and any(c.startswith(rule_key.upper()) for c in triggered_codes):
                continue
            candidates.append(
                _candidate(
                    rec_type="unused_rule",
                    strategy_id=active_sid,
                    strategy_version=active_ver,
                    policy_version_id=active_pid,
                    anomaly_type=None,
                    rule_code=rule_key,
                    title=f"规则 {rule_key} 在所选窗口内未触发",
                    rationale=(
                        f"窗口 {descriptor['window_start']} ~ {descriptor['window_end']} 内终态巡检 "
                        f"{len(terminal)} 次、零异常命中该规则关联类型；建议人工确认该规则是否仍具备监控价值。"
                    ),
                    evidence={**base_evidence, "terminal_runs": len(terminal), "triggered_anomaly_count": 0},
                    data_sufficiency=_sufficiency(ds),
                    risks_and_limits=(
                        "未触发不等于规则无价值：可能由于窗口过短、实验无风险或数据链路异常。"
                        "禁用规则可能削弱数据完整性保护，data_collection / data_integrity 为受保护规则。"
                    ),
                )
            )

    # 按异常类型聚合反馈/持续时间/严重度
    effective = ds.effective_feedback
    by_type_anomalies: dict[str, list] = defaultdict(list)
    for a in created:
        by_type_anomalies[a.anomaly_type].append(a)
    effective_by_type: dict[str, Counter] = defaultdict(Counter)
    for aid, fb in effective.items():
        anomaly = next((a for a in ds.anomalies if a.id == aid), None)
        if anomaly is not None:
            effective_by_type[anomaly.anomaly_type][fb.feedback_type] += 1

    resolved_by_type: dict[str, list[float]] = defaultdict(list)
    for a in ds.anomalies:
        if a.resolved_at is not None and ds.start <= as_utc(a.resolved_at) < ds.end and a.first_detected_at:
            seconds = max(0.0, (as_utc(a.resolved_at) - as_utc(a.first_detected_at)).total_seconds())
            resolved_by_type[a.anomaly_type].append(seconds)
    long_by_type: dict[str, int] = Counter(
        a.anomaly_type for a in ds.anomalies
        if a.status != "resolved"
        and a.first_detected_at
        and (ds.end - as_utc(a.first_detected_at)).total_seconds() / 3600 >= LONG_UNRESOLVED_HOURS
    )

    for atype, items in sorted(by_type_anomalies.items()):
        fb_counter = effective_by_type[atype]
        fb_total = sum(fb_counter.values())
        fp = fb_counter["false_positive"]
        # 2) 较多 false_positive 反馈
        if fb_total >= HIGH_FP_MIN_FEEDBACK and fp / fb_total >= HIGH_FP_THRESHOLD:
            candidates.append(
                _candidate(
                    rec_type="high_false_positive",
                    strategy_id=active_sid,
                    strategy_version=active_ver,
                    policy_version_id=active_pid,
                    anomaly_type=atype,
                    rule_code=None,
                    title=f"{atype} 类异常人工反馈中误报占比较高",
                    rationale=(
                        f"已反馈样本 {fb_total} 个，其中 false_positive {fp} 个（{round(fp / fb_total, 4)}）；"
                        "建议人工复核对应规则阈值并先通过 M31 只读预览模拟。"
                    ),
                    evidence={
                        **base_evidence,
                        "feedback_denominator": fb_total,
                        "false_positive_count": fp,
                        "false_positive_ratio": round(fp / fb_total, 4),
                        "unfed_excluded": True,
                    },
                    data_sufficiency=_sufficiency(ds, fb_total >= HIGH_FP_MIN_FEEDBACK),
                    risks_and_limits="误报比例仅代表已反馈样本，未反馈异常未计入分母；放宽阈值可能漏报真实严重异常。",
                )
            )

        # 3) 异常持续时间偏长 / 长期未处理
        durations = resolved_by_type.get(atype, [])
        avg_hours = (sum(durations) / len(durations) / 3600) if durations else None
        long_count = long_by_type.get(atype, 0)
        if long_count > 0 or (avg_hours is not None and avg_hours >= DURATION_REVIEW_HOURS):
            candidates.append(
                _candidate(
                    rec_type="long_lasting_anomaly",
                    strategy_id=active_sid,
                    strategy_version=active_ver,
                    policy_version_id=active_pid,
                    anomaly_type=atype,
                    rule_code=None,
                    title=f"{atype} 类异常恢复耗时或长期未处理风险偏高",
                    rationale=(
                        f"窗口内该类异常长期未处理（>={LONG_UNRESOLVED_HOURS}h）{long_count} 条，"
                        f"已恢复样本平均耗时 {round(avg_hours, 2) if avg_hours is not None else '无'} 小时；"
                        "建议人工核查异常处置流程与恢复验证条件。"
                    ),
                    evidence={
                        **base_evidence,
                        "long_unresolved_count": long_count,
                        "resolved_sample_count": len(durations),
                        "avg_recovery_hours": round(avg_hours, 2) if avg_hours is not None else None,
                    },
                    data_sufficiency=_sufficiency(ds, bool(durations) or long_count > 0),
                    risks_and_limits="持续时间长可能源于人工处置延迟或真实数据故障，不能仅凭时长调整检测阈值。",
                )
            )

        # 5) 严重程度可能需要人工复核
        severe = sum(1 for a in items if a.severity in SEVERE_SEVERITIES)
        needs_investigation = fb_counter["needs_investigation"]
        if (
            (len(items) >= SEVERITY_REVIEW_MIN_SAMPLES and severe / len(items) >= SEVERITY_REVIEW_THRESHOLD)
            or needs_investigation >= 1
        ):
            candidates.append(
                _candidate(
                    rec_type="severity_review",
                    strategy_id=active_sid,
                    strategy_version=active_ver,
                    policy_version_id=active_pid,
                    anomaly_type=atype,
                    rule_code=None,
                    title=f"{atype} 类异常严重程度建议人工复核",
                    rationale=(
                        f"窗口内该类异常 {len(items)} 条，其中严重（critical/high）{severe} 条，"
                        f"needs_investigation 反馈 {needs_investigation} 条；建议人工复核严重度映射。"
                    ),
                    evidence={
                        **base_evidence,
                        "anomaly_count": len(items),
                        "severe_count": severe,
                        "needs_investigation_feedback": needs_investigation,
                    },
                    data_sufficiency=_sufficiency(ds, len(items) >= SEVERITY_REVIEW_MIN_SAMPLES),
                    risks_and_limits="严重度降级可能掩盖 data_collection / data_integrity 受保护规则风险；须人工判断。",
                )
            )

        # 6) 阈值值得只读模拟验证
        occurrences = sum(a.occurrence_count for a in items)
        reopened = sum(a.reopen_count for a in items)
        if occurrences >= 10 or reopened >= 2:
            candidates.append(
                _candidate(
                    rec_type="threshold_simulation",
                    strategy_id=active_sid,
                    strategy_version=active_ver,
                    policy_version_id=active_pid,
                    anomaly_type=atype,
                    rule_code=None,
                    title=f"{atype} 类异常建议进行只读阈值模拟验证",
                    rationale=(
                        f"窗口内累计出现 {occurrences} 次、重新打开 {reopened} 次；"
                        "建议管理员使用 M31 只读预览比较候选配置，不直接发布。"
                    ),
                    evidence={
                        **base_evidence,
                        "occurrence_count": occurrences,
                        "reopen_count": reopened,
                        "simulation_read_only": True,
                    },
                    data_sufficiency=_sufficiency(ds),
                    risks_and_limits="模拟结果只反映历史回放，不能预测未来效果；任何配置变化须经 M31 新版本与人工审批。",
                )
            )

    # 4) 某些策略版本下巡检数据不足比例较高
    version_runs: dict[tuple[str | None, int | None], list] = defaultdict(list)
    for r in ds.runs:
        version_runs[(r.strategy_id, r.strategy_version)].append(r)
    for (sid, sver), runs in sorted(version_runs.items(), key=lambda kv: (str(kv[0][0]), kv[0][1] or -1)):
        term = [r for r in runs if r.status in TERMINAL_RUN_STATUSES]
        if len(term) < MIN_TERMINAL_RUNS:
            continue
        unavailable = sum(1 for r in term if r.status in ("insufficient_data", "failed"))
        ratio = unavailable / len(term)
        if ratio < DATA_UNAVAILABLE_THRESHOLD:
            continue
        pv = next(
            (v for v in ds.policy_versions.values() if sid and sver and v.strategy_id == sid and v.version == sver),
            None,
        )
        candidates.append(
            _candidate(
                rec_type="data_unavailable_by_version",
                strategy_id=sid,
                strategy_version=sver,
                policy_version_id=str(pv.id) if pv else None,
                anomaly_type=None,
                rule_code=None,
                title=f"策略版本 {sid or 'fallback_default'}@v{sver or '-'} 巡检数据不可用比例较高",
                rationale=(
                    f"终态巡检 {len(term)} 次中数据不足/失败 {unavailable} 次（{round(ratio, 4)}）；"
                    "建议人工核查采集链路与窗口设置，而非直接放宽阈值。"
                ),
                evidence={
                    **base_evidence,
                    "terminal_runs": len(term),
                    "unavailable_runs": unavailable,
                    "data_unavailable_ratio": round(ratio, 4),
                },
                data_sufficiency=_sufficiency(ds, len(term) >= MIN_TERMINAL_RUNS),
                risks_and_limits="数据不可用可能由外部采集故障造成，不能据此判断策略版本优劣。",
            )
        )
    return candidates


def generate_recommendations(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    require_permission(auth, EDIT_PERMISSION, "GOVERNANCE_RECOMMENDATION_FORBIDDEN")
    require_brand(db, auth, brand_id)
    key = require_idempotency_key(idempotency_key)
    start, end = parse_window(window_start, window_end)
    actor = str(auth.user_id or auth.api_key_id or "system")
    digest = payload_hash(
        {"brand_id": str(brand_id), "window_start": iso(start), "window_end": iso(end)}
    )

    existing_audit = db.scalar(
        select(GrowthExperimentMonitoringGovernanceRecommendationReview).where(
            GrowthExperimentMonitoringGovernanceRecommendationReview.brand_id == brand_id,
            GrowthExperimentMonitoringGovernanceRecommendationReview.action == "generate",
            GrowthExperimentMonitoringGovernanceRecommendationReview.idempotency_key == key,
        )
    )
    if existing_audit is not None:
        if (existing_audit.payload or {}).get("request_hash") != digest:
            raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409)
        ids = (existing_audit.payload or {}).get("recommendation_ids", [])
        items = [
            serialize_recommendation(r)
            for r in db.scalars(
                select(GrowthExperimentMonitoringGovernanceRecommendation).where(
                    GrowthExperimentMonitoringGovernanceRecommendation.id.in_(ids)
                )
            ).all()
        ]
        return {"items": items, "total": len(items), "idempotent_replay": True}

    ds = load_dataset(db, auth, brand_id=brand_id, window_start=start, window_end=end)
    candidates = build_candidates(ds)
    persisted: list[GrowthExperimentMonitoringGovernanceRecommendation] = []
    for c in candidates:
        row = db.scalar(
            select(GrowthExperimentMonitoringGovernanceRecommendation).where(
                GrowthExperimentMonitoringGovernanceRecommendation.brand_id == brand_id,
                GrowthExperimentMonitoringGovernanceRecommendation.evidence_fingerprint == c["evidence_fingerprint"],
            )
        )
        if row is None:
            row = GrowthExperimentMonitoringGovernanceRecommendation(
                brand_id=brand_id,
                recommendation_type=c["recommendation_type"],
                strategy_id=c["strategy_id"],
                strategy_version=c["strategy_version"],
                policy_version_id=uuid.UUID(c["policy_version_id"]) if c["policy_version_id"] else None,
                anomaly_type=c["anomaly_type"],
                rule_code=c["rule_code"],
                title=c["title"],
                rationale=c["rationale"],
                evidence=c["evidence"],
                data_sufficiency=c["data_sufficiency"],
                risks_and_limits=c["risks_and_limits"],
                status="pending_review",
                evidence_fingerprint=c["evidence_fingerprint"],
                created_by=actor,
            )
            try:
                with db.begin_nested():
                    db.add(row)
                    db.flush()
            except IntegrityError:
                # SAVEPOINT 已回滚，重查已有同指纹建议
                row = db.scalar(
                    select(GrowthExperimentMonitoringGovernanceRecommendation).where(
                        GrowthExperimentMonitoringGovernanceRecommendation.brand_id == brand_id,
                        GrowthExperimentMonitoringGovernanceRecommendation.evidence_fingerprint == c["evidence_fingerprint"],
                    )
                )
        if row is not None:
            persisted.append(row)

    audit = GrowthExperimentMonitoringGovernanceRecommendationReview(
        brand_id=brand_id,
        recommendation_id=persisted[0].id if persisted else None,
        action="generate",
        from_status=None,
        to_status="pending_review",
        actor=actor,
        note="基于窗口历史证据生成候选优化建议",
        payload={
            "request_hash": digest,
            "window": ds.descriptor,
            "recommendation_ids": [str(r.id) for r in persisted],
            "candidate_count": len(persisted),
        },
        idempotency_key=key,
    )
    try:
        with db.begin_nested():
            db.add(audit)
            db.flush()
    except IntegrityError as exc:
        raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409) from exc

    return {
        "items": [serialize_recommendation(r) for r in persisted],
        "total": len(persisted),
        "idempotent_replay": False,
        "data_status": ds.data_status,
        "causality_disclaimer": CAUSALITY_DISCLAIMER,
        "non_binding_notice": NON_BINDING_NOTICE,
    }


def review_recommendation(
    db: Session,
    auth: AuthContext,
    *,
    recommendation_id: uuid.UUID,
    status: str,
    note: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    require_permission(auth, APPROVE_PERMISSION, "GOVERNANCE_REVIEW_FORBIDDEN")
    key = require_idempotency_key(idempotency_key)
    clean_note = (note or "").strip()
    if not clean_note or len(clean_note) > 2000:
        raise GovernanceError("REVIEW_NOTE_REQUIRED", "审核说明不能为空且不得超过 2000 字", 400)
    row = db.scalar(
        select(GrowthExperimentMonitoringGovernanceRecommendation)
        .where(GrowthExperimentMonitoringGovernanceRecommendation.id == recommendation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise GovernanceError("RECOMMENDATION_NOT_FOUND", "建议不存在", 404)
    require_brand(db, auth, row.brand_id)
    actor = str(auth.user_id or auth.api_key_id or "system")
    digest = payload_hash(
        {"recommendation_id": str(recommendation_id), "status": status, "note": clean_note}
    )
    # 在行锁保护下检查幂等审计与当前状态，避免并发审核基于旧状态通过转换校验
    existing_audit = db.scalar(
        select(GrowthExperimentMonitoringGovernanceRecommendationReview).where(
            GrowthExperimentMonitoringGovernanceRecommendationReview.brand_id == row.brand_id,
            GrowthExperimentMonitoringGovernanceRecommendationReview.action == "review",
            GrowthExperimentMonitoringGovernanceRecommendationReview.idempotency_key == key,
        )
    )
    if existing_audit is not None:
        if (existing_audit.payload or {}).get("request_hash") != digest:
            raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409)
        return {
            "recommendation": serialize_recommendation(row),
            "review": serialize_review(existing_audit),
            "idempotent_replay": True,
        }
    current_status = row.status
    if status not in REVIEW_TRANSITIONS.get(current_status, ()):
        raise GovernanceError(
            "INVALID_RECOMMENDATION_TRANSITION",
            f"不允许从 {current_status} 流转到 {status}",
            400,
        )

    audit = GrowthExperimentMonitoringGovernanceRecommendationReview(
        brand_id=row.brand_id,
        recommendation_id=row.id,
        action="review",
        from_status=current_status,
        to_status=status,
        actor=actor,
        note=clean_note,
        payload={"request_hash": digest},
        idempotency_key=key,
    )
    try:
        with db.begin_nested():
            row.status = status
            db.add(audit)
            db.flush()
    except IntegrityError as exc:
        db.expire(row)
        raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409) from exc
    return {
        "recommendation": serialize_recommendation(row),
        "review": serialize_review(audit),
        "idempotent_replay": False,
    }


def list_recommendations(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    status: str | None = None,
    recommendation_type: str | None = None,
    strategy_version: int | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    require_permission(auth, VIEW_PERMISSION, "GOVERNANCE_VIEW_FORBIDDEN")
    require_brand(db, auth, brand_id)
    if page < 1 or page_size < 1 or page_size > 100:
        raise GovernanceError("INVALID_PAGINATION", "分页参数无效", 400)
    stmt = select(GrowthExperimentMonitoringGovernanceRecommendation).where(
        GrowthExperimentMonitoringGovernanceRecommendation.brand_id == brand_id
    )
    if status:
        stmt = stmt.where(GrowthExperimentMonitoringGovernanceRecommendation.status == status)
    if recommendation_type:
        stmt = stmt.where(GrowthExperimentMonitoringGovernanceRecommendation.recommendation_type == recommendation_type)
    if strategy_version is not None:
        stmt = stmt.where(GrowthExperimentMonitoringGovernanceRecommendation.strategy_version == strategy_version)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(
                GrowthExperimentMonitoringGovernanceRecommendation.created_at.desc(),
                GrowthExperimentMonitoringGovernanceRecommendation.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [serialize_recommendation(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "non_binding_notice": NON_BINDING_NOTICE,
    }


def get_recommendation(
    db: Session, auth: AuthContext, recommendation_id: uuid.UUID
) -> dict[str, Any]:
    require_permission(auth, VIEW_PERMISSION, "GOVERNANCE_VIEW_FORBIDDEN")
    row = db.get(GrowthExperimentMonitoringGovernanceRecommendation, recommendation_id)
    if row is None:
        raise GovernanceError("RECOMMENDATION_NOT_FOUND", "建议不存在", 404)
    require_brand(db, auth, row.brand_id)
    reviews = list(
        db.scalars(
            select(GrowthExperimentMonitoringGovernanceRecommendationReview)
            .where(
                GrowthExperimentMonitoringGovernanceRecommendationReview.recommendation_id == row.id,
                GrowthExperimentMonitoringGovernanceRecommendationReview.action == "review",
            )
            .order_by(GrowthExperimentMonitoringGovernanceRecommendationReview.created_at, GrowthExperimentMonitoringGovernanceRecommendationReview.id)
        ).all()
    )
    return {
        **serialize_recommendation(row),
        "review_history": [serialize_review(r) for r in reviews],
        "available_transitions": list(REVIEW_TRANSITIONS.get(row.status, ())),
    }
