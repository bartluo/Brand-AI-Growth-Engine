"""P4-M33 实施前后效果复验与人工复核 Service。

口径约束：
- 实施前窗口必须在 M31 策略生效时间之前结束，实施后窗口必须在生效时间之后开始；
- 前后窗口使用一致品牌、异常类型与对应策略版本过滤，复用 M32 数据集与版本统计；
- 校验 cohort 重叠、终态巡检样本量和数据完整性，不满足条件明确返回 insufficient_data /
  limited_observational，不产生有效性结论；
- 复验结果仅描述观察性关联，未反馈异常不进入误报率分母，数据缺失不解释为风险下降；
- 复验快照写入后不可修改，重复复验生成新记录；人工复核独立追加审计并执行职责分离。
"""
from __future__ import annotations

import statistics
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.growth_experiment_monitoring.governance_common import (
    APPROVE_PERMISSION,
    CAUSALITY_DISCLAIMER,
    MIN_TERMINAL_RUNS,
    VIEW_PERMISSION,
    GovernanceError,
    as_utc,
    iso,
    parse_window,
    payload_hash,
    require_brand,
    require_idempotency_key,
    require_permission,
    window_descriptor,
)
from app.growth_experiment_monitoring.governance_effectiveness import _version_stats
from app.growth_experiment_monitoring.governance_metrics import GovernanceDataset, load_dataset
from app.growth_experiment_monitoring.implementation_tracking import (
    NON_BINDING_NOTICE,
    _implementation_or_404,
    actor_of,
    evaluate_evidence,
)
from app.models import (
    GrowthExperimentMonitoringGovernanceVerification,
    GrowthExperimentMonitoringGovernanceVerificationReview,
    GrowthExperimentMonitoringPolicyVersion,
)

MIN_COHORT_OVERLAP = 0.5
REVIEW_DECISIONS = {"confirm": "confirmed", "reject": "rejected", "correct": "correction"}

VERIFICATION_DEFINITIONS = {
    "window_boundary": "before_window_end <= M31 effective_from <= after_window_start，左闭右开；生效前数据严禁计入实施后窗口",
    "filters": "前后窗口使用同一 brand_id、同一 anomaly_type 过滤及各自固定的 (strategy_id, strategy_version) 策略版本过滤",
    "inspection_failure_rate": "分子：status=failed 的终态巡检数；分母：终态巡检数（排除 pending/running）；分母 < 2 返回 insufficient_data",
    "data_unavailable_rate": "分子：status=failed 或 insufficient_data 的终态巡检数；分母：终态巡检数；数据不可用不解释为风险下降",
    "severe_anomaly_ratio": "分子：窗口内首次发现且 severity ∈ (critical, high) 的异常数；分母：窗口内首次发现异常总数",
    "observed_anomaly_count": "窗口内首次发现（first_detected_at）异常数；数量减少不得直接解释为策略有效",
    "false_positive_ratio": "分子：以每个异常最新反馈为准的 false_positive 数；分母：窗口内已反馈异常去重数；未反馈异常明确排除",
    "recovery_duration": "分子：窗口内首次发现且窗口内恢复异常的 (resolved_at - first_detected_at)；分母：该类已恢复异常数；无样本返回 insufficient_data",
    "cohort_overlap": "前后窗口终态巡检覆盖 experiment_id 集合的 Jaccard 重叠率；< 0.5 或任一为空不产生有效性结论",
    "data_completeness": "窗口内存在 pending/running 巡检或样本不足时返回 limited_observational / insufficient_data",
    "causality": CAUSALITY_DISCLAIMER,
    "min_terminal_runs": MIN_TERMINAL_RUNS,
    "min_cohort_overlap": MIN_COHORT_OVERLAP,
    "missing_data_handling": "指标不可计算时返回 null 与 insufficient_data，不以 0 冒充正常；关键证据缺失明确列于 missing_evidence",
}


def serialize_verification_review(
    row: GrowthExperimentMonitoringGovernanceVerificationReview,
) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "verification_id": str(row.verification_id),
        "action": row.action,
        "from_human_review_status": row.from_human_review_status,
        "to_human_review_status": row.to_human_review_status,
        "actor": row.actor,
        "note": row.note,
        "payload": row.payload,
        "idempotency_key": row.idempotency_key,
        "created_at": iso(row.created_at),
    }


def _reviews_of(db: Session, verification_id: uuid.UUID) -> list[GrowthExperimentMonitoringGovernanceVerificationReview]:
    return list(
        db.scalars(
            select(GrowthExperimentMonitoringGovernanceVerificationReview)
            .where(GrowthExperimentMonitoringGovernanceVerificationReview.verification_id == verification_id)
            .order_by(
                GrowthExperimentMonitoringGovernanceVerificationReview.created_at,
                GrowthExperimentMonitoringGovernanceVerificationReview.id,
            )
        ).all()
    )


def serialize_verification(
    row: GrowthExperimentMonitoringGovernanceVerification,
    *,
    db: Session,
) -> dict[str, Any]:
    reviews = _reviews_of(db, row.id)
    latest = reviews[-1] if reviews else None
    human_review_status = latest.to_human_review_status if latest else "pending_review"
    confirmed = human_review_status == "confirmed"
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "implementation_id": str(row.implementation_id),
        "before_window": window_descriptor(row.before_window_start, row.before_window_end),
        "after_window": window_descriptor(row.after_window_start, row.after_window_end),
        "before_policy_version": {
            "id": str(row.before_policy_version_id),
            "strategy_id": row.before_strategy_id,
            "version": row.before_version,
        },
        "after_policy_version": {
            "id": str(row.after_policy_version_id),
            "strategy_id": row.after_strategy_id,
            "version": row.after_version,
        },
        "data_sufficiency": row.data_sufficiency,
        "comparison_status": row.comparison_status,
        "conclusion": row.conclusion,
        "metrics": row.metrics,
        "definitions": row.definitions,
        "data_scope": row.data_scope,
        "cohort_info": row.cohort_info,
        "sample_sizes": row.sample_sizes,
        "numerator_denominator": row.numerator_denominator,
        "evidence_refs": row.evidence_refs,
        "missing_evidence": row.missing_evidence,
        "limitations": row.limitations,
        "evidence_hash": row.evidence_hash,
        "executed_by": row.executed_by,
        "executed_at": iso(row.executed_at),
        "human_review_status": human_review_status,
        "reviewer": latest.actor if latest else None,
        "reviewed_at": iso(latest.created_at) if latest else None,
        "review_note": latest.note if latest else None,
        "is_final_conclusion": confirmed,
        "final_conclusion": row.conclusion if confirmed else None,
        "review_history": [serialize_verification_review(r) for r in reviews],
        "causality_disclaimer": CAUSALITY_DISCLAIMER,
        "non_binding_notice": NON_BINDING_NOTICE,
    }


def _recovery_stats(ds: GovernanceDataset, strategy_id: str, version: int) -> dict[str, Any]:
    items = [
        a for a in ds.anomalies
        if a.strategy_id == strategy_id
        and a.strategy_version == version
        and a.first_detected_at is not None
        and a.resolved_at is not None
        and ds.start <= as_utc(a.first_detected_at) < ds.end
        and ds.start <= as_utc(a.resolved_at) < ds.end
    ]
    durations = sorted(
        max(0.0, (as_utc(a.resolved_at) - as_utc(a.first_detected_at)).total_seconds())
        for a in items
    )
    return {
        "observed_recovery_count": len(items),
        "median_recovery_seconds": round(statistics.median(durations), 2) if durations else None,
        "p95_recovery_seconds": round(durations[min(len(durations) - 1, int(len(durations) * 0.95))], 2) if durations else None,
        "data_status": "ok" if durations else "insufficient_data",
        "anomaly_ids": [str(a.id) for a in items[:50]],
    }


def _num_den(
    name: str,
    numerator: int | None,
    denominator: int | None,
    value: float | None,
    status: str,
    definition: str,
) -> dict[str, Any]:
    return {
        "metric": name,
        "numerator": numerator,
        "denominator": denominator,
        "value": value,
        "status": status,
        "definition": definition,
    }


def create_verification(
    db: Session,
    auth: AuthContext,
    *,
    implementation_id: uuid.UUID,
    before_window_start: datetime,
    before_window_end: datetime,
    after_window_start: datetime,
    after_window_end: datetime,
    anomaly_type: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    key = require_idempotency_key(idempotency_key)
    actor = actor_of(auth)
    row = _implementation_or_404(db, auth, implementation_id, lock=True)
    before_start, before_end = parse_window(before_window_start, before_window_end)
    after_start, after_end = parse_window(after_window_start, after_window_end)
    clean_type = (anomaly_type or "").strip() or None
    digest = payload_hash(
        {
            "implementation_id": str(implementation_id),
            "before_window_start": iso(before_start),
            "before_window_end": iso(before_end),
            "after_window_start": iso(after_start),
            "after_window_end": iso(after_end),
            "anomaly_type": clean_type,
            "executed_by": actor,
        }
    )
    existing = db.scalar(
        select(GrowthExperimentMonitoringGovernanceVerification).where(
            GrowthExperimentMonitoringGovernanceVerification.brand_id == row.brand_id,
            GrowthExperimentMonitoringGovernanceVerification.idempotency_key == key,
        )
    )
    if existing is not None:
        if (existing.data_scope or {}).get("request_hash") != digest:
            raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409)
        return {**serialize_verification(existing, db=db), "idempotent_replay": True}

    if row.status != "awaiting_verification":
        raise GovernanceError(
            "IMPLEMENTATION_NOT_READY_FOR_VERIFICATION",
            "实施记录必须先进入 awaiting_verification 状态才能执行复验",
            400,
        )
    evidence = evaluate_evidence(db, row)
    if not evidence["evidence_complete"]:
        raise GovernanceError("IMPLEMENTATION_EVIDENCE_INCOMPLETE", "实施证据不完整，禁止复验", 400)
    effective_from = as_utc(row.effective_from)
    if effective_from is None or before_end > effective_from or after_start < effective_from:
        raise GovernanceError(
            "INVALID_VERIFICATION_WINDOW",
            "实施前窗口必须在策略生效时间之前结束，实施后窗口必须在生效时间之后开始",
            400,
        )

    before_version = db.get(GrowthExperimentMonitoringPolicyVersion, row.before_policy_version_id)
    after_version = db.get(GrowthExperimentMonitoringPolicyVersion, row.after_policy_version_id)
    if before_version is None or after_version is None:
        raise GovernanceError("POLICY_VERSION_NOT_FOUND", "关联策略版本不存在", 404)

    common_filter = {
        "brand_id": str(row.brand_id),
        "anomaly_type": clean_type,
        "effective_from": iso(effective_from),
        "implementation_code": row.implementation_code,
        "publish_audit_id": str(row.publish_audit_id) if row.publish_audit_id else None,
    }
    before_ds = load_dataset(
        db, auth, brand_id=row.brand_id,
        window_start=before_start, window_end=before_end,
        strategy_id=before_version.strategy_id, strategy_version=before_version.version,
        anomaly_type=clean_type,
    )
    after_ds = load_dataset(
        db, auth, brand_id=row.brand_id,
        window_start=after_start, window_end=after_end,
        strategy_id=after_version.strategy_id, strategy_version=after_version.version,
        anomaly_type=clean_type,
    )
    before_stats = _version_stats(before_ds, strategy_id=before_version.strategy_id, version=before_version.version)
    after_stats = _version_stats(after_ds, strategy_id=after_version.strategy_id, version=after_version.version)
    before_recovery = _recovery_stats(before_ds, before_version.strategy_id, before_version.version)
    after_recovery = _recovery_stats(after_ds, after_version.strategy_id, after_version.version)

    before_cohort = set(before_stats["experiment_cohort"])
    after_cohort = set(after_stats["experiment_cohort"])
    union = before_cohort | after_cohort
    overlap = len(before_cohort & after_cohort) / len(union) if union else 0.0
    cohort_ok = overlap >= MIN_COHORT_OVERLAP and bool(before_cohort) and bool(after_cohort)
    sample_ok = bool(
        before_stats["sample_sufficient"]
        and after_stats["sample_sufficient"]
        and before_stats["data_status"] == "ok"
        and after_stats["data_status"] == "ok"
    )
    data_complete = bool(before_stats["data_complete"] and after_stats["data_complete"])
    missing_evidence: list[str] = list(evidence["missing_evidence"])
    if not sample_ok:
        missing_evidence.append("INSUFFICIENT_TERMINAL_INSPECTION_SAMPLES")
    if not cohort_ok:
        missing_evidence.append("INSUFFICIENT_COHORT_OVERLAP")
    if not data_complete:
        missing_evidence.append("INCOMPLETE_PENDING_INSPECTIONS")

    numerator_denominator = {
        "inspection_failure_rate": {
            "before": _num_den(
                "before_inspection_failure_rate",
                before_stats["inspection"]["failed"], before_stats["inspection"]["terminal"],
                before_stats["inspection"]["failure_rate"], before_stats["inspection"]["failure_rate_status"],
                VERIFICATION_DEFINITIONS["inspection_failure_rate"],
            ),
            "after": _num_den(
                "after_inspection_failure_rate",
                after_stats["inspection"]["failed"], after_stats["inspection"]["terminal"],
                after_stats["inspection"]["failure_rate"], after_stats["inspection"]["failure_rate_status"],
                VERIFICATION_DEFINITIONS["inspection_failure_rate"],
            ),
        },
        "data_unavailable_rate": {
            "before": _num_den(
                "before_data_unavailable_rate",
                before_stats["inspection"]["failed"] + before_stats["inspection"]["insufficient_data"],
                before_stats["inspection"]["terminal"],
                before_stats["inspection"]["data_unavailable_rate"],
                before_stats["inspection"]["data_unavailable_rate_status"],
                VERIFICATION_DEFINITIONS["data_unavailable_rate"],
            ),
            "after": _num_den(
                "after_data_unavailable_rate",
                after_stats["inspection"]["failed"] + after_stats["inspection"]["insufficient_data"],
                after_stats["inspection"]["terminal"],
                after_stats["inspection"]["data_unavailable_rate"],
                after_stats["inspection"]["data_unavailable_rate_status"],
                VERIFICATION_DEFINITIONS["data_unavailable_rate"],
            ),
        },
        "severe_anomaly_ratio": {
            "before": _num_den(
                "before_severe_anomaly_ratio",
                before_stats["observed_severe_anomaly_count"], before_stats["observed_anomaly_count"],
                before_stats["observed_severe_anomaly_ratio"], before_stats["severe_ratio_status"],
                VERIFICATION_DEFINITIONS["severe_anomaly_ratio"],
            ),
            "after": _num_den(
                "after_severe_anomaly_ratio",
                after_stats["observed_severe_anomaly_count"], after_stats["observed_anomaly_count"],
                after_stats["observed_severe_anomaly_ratio"], after_stats["severe_ratio_status"],
                VERIFICATION_DEFINITIONS["severe_anomaly_ratio"],
            ),
        },
        "false_positive_ratio": {
            "before": _num_den(
                "before_false_positive_ratio",
                before_stats["feedback"]["false_positive_count"],
                before_stats["feedback"]["effective_feedback_anomalies"],
                before_stats["feedback"]["false_positive_ratio"],
                before_stats["feedback"]["data_status"],
                VERIFICATION_DEFINITIONS["false_positive_ratio"],
            ),
            "after": _num_den(
                "after_false_positive_ratio",
                after_stats["feedback"]["false_positive_count"],
                after_stats["feedback"]["effective_feedback_anomalies"],
                after_stats["feedback"]["false_positive_ratio"],
                after_stats["feedback"]["data_status"],
                VERIFICATION_DEFINITIONS["false_positive_ratio"],
            ),
        },
    }

    if not sample_ok or not cohort_ok:
        comparison_status = "insufficient_data"
        data_sufficiency = "insufficient_data"
        conclusion = "insufficient_data"
    else:
        feedback_available = (
            before_stats["feedback"]["false_positive_ratio"] is not None
            and after_stats["feedback"]["false_positive_ratio"] is not None
        )
        if not data_complete or not feedback_available or before_recovery["data_status"] != "ok" or after_recovery["data_status"] != "ok":
            comparison_status = "limited_observational"
            data_sufficiency = "limited"
            conclusion = "inconclusive"
        else:
            comparison_status = "comparable_observational"
            data_sufficiency = "sufficient"
            deltas = []
            for metric in ("severe_anomaly_ratio", "inspection_failure_rate", "data_unavailable_rate", "false_positive_ratio"):
                b = numerator_denominator[metric]["before"]["value"]
                a = numerator_denominator[metric]["after"]["value"]
                if b is not None and a is not None:
                    deltas.append(round(a - b, 4))
            improvements = sum(1 for d in deltas if d < 0)
            regressions = sum(1 for d in deltas if d > 0)
            if regressions == 0 and improvements > 0:
                conclusion = "observed_improvement"
            elif regressions > 0 and improvements == 0:
                conclusion = "observed_regression"
            elif regressions == 0 and improvements == 0:
                conclusion = "no_observed_improvement"
            else:
                conclusion = "inconclusive"

    limitations = [
        CAUSALITY_DISCLAIMER,
        "异常数量减少不得直接解释为策略有效；数据缺失或巡检失败不得解释为风险下降。",
        "未反馈异常不计入误报率分母，也不自动视为有效异常或误报。",
        f"前后窗口 cohort Jaccard 重叠率 {round(overlap, 4)}（最低要求 {MIN_COHORT_OVERLAP}）。",
        f"终态巡检样本：前 {before_stats['inspection']['terminal']} 次，后 {after_stats['inspection']['terminal']} 次（最低各 {MIN_TERMINAL_RUNS} 次）。",
    ]
    if not sample_ok:
        limitations.append("至少一个窗口终态巡检样本不足或全部不可用，已返回 insufficient_data。")
    if not cohort_ok:
        limitations.append("实验 cohort 重叠不足或为空，不产生有效性结论。")
    if not data_complete:
        limitations.append("窗口内存在 pending/running 巡检记录，数据完整性受限。")
    if comparison_status == "limited_observational":
        limitations.append("部分指标（反馈/恢复耗时或数据完整性）不足，结论限定为 inconclusive。")

    metrics = {
        "before": {
            "version": f"{before_version.strategy_id}@v{before_version.version}",
            "policy_version_id": str(before_version.id),
            "observed_anomaly_count": before_stats["observed_anomaly_count"],
            "observed_severe_anomaly_count": before_stats["observed_severe_anomaly_count"],
            "observed_severe_anomaly_ratio": before_stats["observed_severe_anomaly_ratio"],
            "observed_anomaly_type_distribution": before_stats["observed_anomaly_type_distribution"],
            "inspection": before_stats["inspection"],
            "feedback": before_stats["feedback"],
            "recovery": before_recovery,
            "data_status": before_stats["data_status"],
        },
        "after": {
            "version": f"{after_version.strategy_id}@v{after_version.version}",
            "policy_version_id": str(after_version.id),
            "observed_anomaly_count": after_stats["observed_anomaly_count"],
            "observed_severe_anomaly_count": after_stats["observed_severe_anomaly_count"],
            "observed_severe_anomaly_ratio": after_stats["observed_severe_anomaly_ratio"],
            "observed_anomaly_type_distribution": after_stats["observed_anomaly_type_distribution"],
            "inspection": after_stats["inspection"],
            "feedback": after_stats["feedback"],
            "recovery": after_recovery,
            "data_status": after_stats["data_status"],
        },
        "observed_deltas": {
            "observed_anomaly_count_delta": (
                after_stats["observed_anomaly_count"] - before_stats["observed_anomaly_count"]
            ),
            "severe_anomaly_ratio_delta": (
                round(after_stats["observed_severe_anomaly_ratio"] - before_stats["observed_severe_anomaly_ratio"], 4)
                if after_stats["observed_severe_anomaly_ratio"] is not None
                and before_stats["observed_severe_anomaly_ratio"] is not None
                else None
            ),
            "inspection_failure_rate_delta": (
                round(after_stats["inspection"]["failure_rate"] - before_stats["inspection"]["failure_rate"], 4)
                if after_stats["inspection"]["failure_rate"] is not None
                and before_stats["inspection"]["failure_rate"] is not None
                else None
            ),
            "data_unavailable_rate_delta": (
                round(after_stats["inspection"]["data_unavailable_rate"] - before_stats["inspection"]["data_unavailable_rate"], 4)
                if after_stats["inspection"]["data_unavailable_rate"] is not None
                and before_stats["inspection"]["data_unavailable_rate"] is not None
                else None
            ),
            "false_positive_ratio_delta": (
                round(after_stats["feedback"]["false_positive_ratio"] - before_stats["feedback"]["false_positive_ratio"], 4)
                if after_stats["feedback"]["false_positive_ratio"] is not None
                and before_stats["feedback"]["false_positive_ratio"] is not None
                else None
            ),
            "interpretation": "仅为观察性差异，不构成因果证据或策略优劣结论。",
        },
    }
    sample_sizes = {
        "before": {
            "inspection_total": before_stats["inspection"]["total"],
            "terminal_runs": before_stats["inspection"]["terminal"],
            "pending_or_running": before_stats["inspection"]["pending_or_running"],
            "anomalies_created": before_stats["observed_anomaly_count"],
            "feedback_denominator": before_stats["feedback"]["effective_feedback_anomalies"],
            "excluded_unfed_anomalies": before_stats["feedback"]["excluded_unfed_anomaly_count"],
            "recovery_samples": before_recovery["observed_recovery_count"],
        },
        "after": {
            "inspection_total": after_stats["inspection"]["total"],
            "terminal_runs": after_stats["inspection"]["terminal"],
            "pending_or_running": after_stats["inspection"]["pending_or_running"],
            "anomalies_created": after_stats["observed_anomaly_count"],
            "feedback_denominator": after_stats["feedback"]["effective_feedback_anomalies"],
            "excluded_unfed_anomalies": after_stats["feedback"]["excluded_unfed_anomaly_count"],
            "recovery_samples": after_recovery["observed_recovery_count"],
        },
    }
    cohort_info = {
        "before_experiment_count": len(before_cohort),
        "after_experiment_count": len(after_cohort),
        "overlap_count": len(before_cohort & after_cohort),
        "overlap_union_count": len(union),
        "jaccard_overlap": round(overlap, 4),
        "cohort_comparable": cohort_ok,
        "min_required_overlap": MIN_COHORT_OVERLAP,
    }
    data_scope = {
        **common_filter,
        "before_window": window_descriptor(before_start, before_end),
        "after_window": window_descriptor(after_start, after_end),
        "boundary_comparable": True,
        "data_status": "insufficient_data" if comparison_status == "insufficient_data" else "ok",
        "request_hash": digest,
    }
    evidence_refs = {
        "before": before_stats["evidence_refs"],
        "after": after_stats["evidence_refs"],
        "publish_audit_id": str(row.publish_audit_id) if row.publish_audit_id else None,
    }
    snapshot_body = {
        "implementation_id": str(row.id),
        "brand_id": str(row.brand_id),
        "before_window": data_scope["before_window"],
        "after_window": data_scope["after_window"],
        "before_policy_version_id": str(before_version.id),
        "after_policy_version_id": str(after_version.id),
        "data_sufficiency": data_sufficiency,
        "comparison_status": comparison_status,
        "conclusion": conclusion,
        "metrics": metrics,
        "definitions": VERIFICATION_DEFINITIONS,
        "data_scope": data_scope,
        "cohort_info": cohort_info,
        "sample_sizes": sample_sizes,
        "numerator_denominator": numerator_denominator,
        "evidence_refs": evidence_refs,
        "missing_evidence": missing_evidence,
        "limitations": limitations,
        "executed_by": actor,
    }
    verification = GrowthExperimentMonitoringGovernanceVerification(
        brand_id=row.brand_id,
        implementation_id=row.id,
        before_window_start=before_start,
        before_window_end=before_end,
        after_window_start=after_start,
        after_window_end=after_end,
        before_policy_version_id=before_version.id,
        after_policy_version_id=after_version.id,
        before_strategy_id=before_version.strategy_id,
        before_version=before_version.version,
        after_strategy_id=after_version.strategy_id,
        after_version=after_version.version,
        data_sufficiency=data_sufficiency,
        comparison_status=comparison_status,
        conclusion=conclusion,
        metrics=metrics,
        definitions=VERIFICATION_DEFINITIONS,
        data_scope=data_scope,
        cohort_info=cohort_info,
        sample_sizes=sample_sizes,
        numerator_denominator=numerator_denominator,
        evidence_refs=evidence_refs,
        missing_evidence=missing_evidence,
        limitations=limitations,
        evidence_hash=payload_hash(snapshot_body),
        executed_by=actor,
        idempotency_key=key,
    )
    try:
        with db.begin_nested():
            db.add(verification)
            db.flush()
    except IntegrityError as exc:
        raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409) from exc
    return {**serialize_verification(verification, db=db), "idempotent_replay": False}


def list_verifications(
    db: Session,
    auth: AuthContext,
    *,
    implementation_id: uuid.UUID,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    require_permission(auth, VIEW_PERMISSION, "VERIFICATION_VIEW_FORBIDDEN")
    row = _implementation_or_404(db, auth, implementation_id)
    if page < 1 or page_size < 1 or page_size > 100:
        raise GovernanceError("INVALID_PAGINATION", "分页参数无效", 400)
    stmt = select(GrowthExperimentMonitoringGovernanceVerification).where(
        GrowthExperimentMonitoringGovernanceVerification.brand_id == row.brand_id,
        GrowthExperimentMonitoringGovernanceVerification.implementation_id == row.id,
    )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(
                GrowthExperimentMonitoringGovernanceVerification.executed_at.desc(),
                GrowthExperimentMonitoringGovernanceVerification.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [serialize_verification(v, db=db) for v in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "causality_disclaimer": CAUSALITY_DISCLAIMER,
        "non_binding_notice": NON_BINDING_NOTICE,
    }


def get_verification(
    db: Session, auth: AuthContext, verification_id: uuid.UUID
) -> dict[str, Any]:
    require_permission(auth, VIEW_PERMISSION, "VERIFICATION_VIEW_FORBIDDEN")
    row = db.get(GrowthExperimentMonitoringGovernanceVerification, verification_id)
    if row is None:
        raise GovernanceError("VERIFICATION_NOT_FOUND", "复验记录不存在", 404)
    require_brand(db, auth, row.brand_id)
    return serialize_verification(row, db=db)


def review_verification(
    db: Session,
    auth: AuthContext,
    *,
    verification_id: uuid.UUID,
    decision: str,
    note: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    require_permission(auth, APPROVE_PERMISSION, "VERIFICATION_REVIEW_FORBIDDEN")
    key = require_idempotency_key(idempotency_key)
    clean_note = (note or "").strip()
    if len(clean_note) < 2 or len(clean_note) > 2000:
        raise GovernanceError("REVIEW_NOTE_REQUIRED", "复核意见需为 2-2000 字", 400)
    if decision not in REVIEW_DECISIONS:
        raise GovernanceError("INVALID_REVIEW_DECISION", "复核决定无效", 400)
    actor = actor_of(auth)
    verification = db.scalar(
        select(GrowthExperimentMonitoringGovernanceVerification)
        .where(GrowthExperimentMonitoringGovernanceVerification.id == verification_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if verification is None:
        raise GovernanceError("VERIFICATION_NOT_FOUND", "复验记录不存在", 404)
    require_brand(db, auth, verification.brand_id)
    implementation = _implementation_or_404(
        db, auth, verification.implementation_id, lock=True
    )
    digest = payload_hash(
        {"verification_id": str(verification_id), "decision": decision, "note": clean_note}
    )
    any_key = db.scalar(
        select(GrowthExperimentMonitoringGovernanceVerificationReview).where(
            GrowthExperimentMonitoringGovernanceVerificationReview.brand_id == verification.brand_id,
            GrowthExperimentMonitoringGovernanceVerificationReview.idempotency_key == key,
        )
    )
    if any_key is not None and (
        any_key.action != REVIEW_DECISIONS[decision]
        or (any_key.payload or {}).get("request_hash") != digest
    ):
        raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409)
    existing = any_key
    if existing is not None:
        return {
            **serialize_verification(verification, db=db),
            "review": serialize_verification_review(existing),
            "idempotent_replay": True,
        }

    # 职责分离：实施记录创建者与复验执行者均不得复核自己的复验结论
    if actor in (implementation.created_by, implementation.owner_actor, verification.executed_by):
        raise GovernanceError(
            "SEPARATION_OF_DUTIES_VIOLATION",
            "实施记录创建者或复验执行者不能复核自己的复验结论",
            403,
        )
    reviews = _reviews_of(db, verification.id)
    current = reviews[-1].to_human_review_status if reviews else "pending_review"
    if decision in ("confirm", "reject") and current != "pending_review":
        raise GovernanceError("ALREADY_REVIEWED", "该复验结论已人工复核，禁止覆盖状态", 409)
    if decision == "correct" and current == "pending_review":
        raise GovernanceError("NO_REVIEW_TO_CORRECT", "尚无已复核结论可供更正", 400)

    target_status = "confirmed" if decision == "confirm" else ("rejected" if decision == "reject" else current)
    action = REVIEW_DECISIONS[decision]
    review = GrowthExperimentMonitoringGovernanceVerificationReview(
        brand_id=verification.brand_id,
        verification_id=verification.id,
        action=action,
        from_human_review_status=current,
        to_human_review_status=target_status,
        actor=actor,
        note=clean_note,
        payload={"request_hash": digest, "conclusion": verification.conclusion},
        idempotency_key=key,
    )
    try:
        with db.begin_nested():
            db.add(review)
            db.flush()
    except IntegrityError as exc:
        raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409) from exc
    replay = {**serialize_verification(verification, db=db), "review": serialize_verification_review(review), "idempotent_replay": False}
    # 人工确认复验结论后，由人工复核动作显式推进 M33 实施状态；不修改 M32 建议或 M31 策略
    if decision == "confirm" and implementation.status == "awaiting_verification":
        from app.growth_experiment_monitoring.implementation_tracking import (
            _append_audit_with_state,
            validate_status_transition,
        )
        validate_status_transition(db, implementation, "verified")
        implementation.status = "verified"
        _append_audit_with_state(
            db,
            brand_id=implementation.brand_id,
            implementation_id=implementation.id,
            action="status_transition",
            actor=actor,
            note=f"人工复核确认复验 {verification.id} 后标记已验证",
            payload={"verification_id": str(verification.id), "trigger": "human_review_confirm"},
            key=f"{key}:impl-verified",
            digest=digest,
            from_status="awaiting_verification",
            to_status="verified",
        )
        replay["implementation_status"] = "verified"
    return replay
