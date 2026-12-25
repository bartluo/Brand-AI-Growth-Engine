"""P4-M32 品牌级监控治理指标计算与趋势分析 Service。

只读关联 M30 巡检/健康检查/异常/异常历史、M31 策略版本与 M32 人工反馈，
全部复杂查询在有限次数内完成（无 N+1），所有指标口径见 `metric_definitions`。
"""
from __future__ import annotations

import statistics
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.growth_experiment_monitoring.governance_common import (
    CAUSALITY_DISCLAIMER,
    DURATION_BUCKET_LABELS,
    LONG_UNRESOLVED_HOURS,
    MIN_TERMINAL_RUNS,
    SEVERE_SEVERITIES,
    SEVERITY_RANK,
    TERMINAL_RUN_STATUSES,
    VIEW_PERMISSION,
    as_utc,
    iso,
    metric_definitions,
    parse_window,
    require_brand,
    require_permission,
    VIEW_PERMISSION,
    window_descriptor,
)
from app.models import (
    GrowthExperiment,
    GrowthExperimentAnomaly,
    GrowthExperimentAnomalyHistory,
    GrowthExperimentHealthCheck,
    GrowthExperimentInspectionRun,
    GrowthExperimentMonitoringGovernanceFeedback,
    GrowthExperimentMonitoringPolicyVersion,
    GrowthExperimentVariant,
)

FEEDBACK_TYPES = (
    "confirmed",
    "false_positive",
    "needs_investigation",
    "insufficient_evidence",
    "resolved_with_action",
)


@dataclass
class FeedbackTuple:
    id: uuid.UUID
    anomaly_id: uuid.UUID
    feedback_type: str
    created_at: datetime
    created_order: int


@dataclass
class HistoryTuple:
    id: uuid.UUID
    anomaly_id: uuid.UUID
    action: str
    created_at: datetime


@dataclass
class GovernanceDataset:
    """一次窗口查询的只读证据集（固定查询次数，供总览/趋势/对比/建议复用）。"""

    brand_id: uuid.UUID
    start: datetime
    end: datetime
    runs: list[GrowthExperimentInspectionRun] = field(default_factory=list)
    anomalies: list[GrowthExperimentAnomaly] = field(default_factory=list)
    histories: list[HistoryTuple] = field(default_factory=list)
    feedback: list[FeedbackTuple] = field(default_factory=list)
    health_checks: list[GrowthExperimentHealthCheck] = field(default_factory=list)
    experiments: dict[uuid.UUID, str] = field(default_factory=dict)
    variants: dict[uuid.UUID, str] = field(default_factory=dict)
    policy_versions: dict[uuid.UUID, GrowthExperimentMonitoringPolicyVersion] = field(default_factory=dict)
    run_experiment_ids: set[uuid.UUID] = field(default_factory=set)
    filters: dict[str, Any] = field(default_factory=dict)

    @property
    def descriptor(self) -> dict[str, Any]:
        return window_descriptor(self.start, self.end)

    @property
    def terminal_runs(self) -> list[GrowthExperimentInspectionRun]:
        return [r for r in self.runs if r.status in TERMINAL_RUN_STATUSES]

    @property
    def created_anomalies(self) -> list[GrowthExperimentAnomaly]:
        return [a for a in self.anomalies if self.start <= as_utc(a.first_detected_at) < self.end]

    @property
    def data_status(self) -> str:
        if not self.runs:
            return "no_inspection"
        if len(self.terminal_runs) < MIN_TERMINAL_RUNS:
            return "insufficient_data"
        if all(r.status in ("failed", "insufficient_data") for r in self.terminal_runs):
            return "insufficient_data"
        return "ok"

    @property
    def has_sufficient_data(self) -> bool:
        return self.data_status == "ok"

    @property
    def effective_feedback(self) -> dict[uuid.UUID, FeedbackTuple]:
        """每个异常以最新一条反馈为有效复盘结论；历史全部保留。"""
        latest: dict[uuid.UUID, FeedbackTuple] = {}
        for row in self.feedback:
            prev = latest.get(row.anomaly_id)
            if prev is None or (row.created_at, row.created_order) >= (prev.created_at, prev.created_order):
                latest[row.anomaly_id] = row
        return latest


def _ratio(numerator: int, denominator: int, *, min_denominator: int = 1) -> tuple[float | None, str]:
    if denominator < min_denominator:
        return None, "insufficient_data"
    return round(numerator / denominator, 4), "ok"


def _version_key(strategy_id: str | None, strategy_version: int | None, source: str | None) -> tuple[str, int | None, str]:
    if source == "fallback_default" or strategy_id is None:
        return ("fallback_default", None, "fallback_default")
    return (strategy_id, strategy_version, source or "active")


def _format_version_label(key: tuple[str, int | None, str]) -> str:
    if key[0] == "fallback_default":
        return "fallback_default（无 active 策略）"
    return f"{key[0]}@v{key[1]}" if key[1] is not None else f"{key[0]}@unknown_version"


def load_dataset(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    strategy_id: str | None = None,
    strategy_version: int | None = None,
    anomaly_type: str | None = None,
) -> GovernanceDataset:
    require_permission(auth, VIEW_PERMISSION, "GOVERNANCE_VIEW_FORBIDDEN")
    require_brand(db, auth, brand_id)
    start, end = parse_window(window_start, window_end)
    ds = GovernanceDataset(
        brand_id=brand_id,
        start=start,
        end=end,
        filters={
            "brand_id": str(brand_id),
            "strategy_id": strategy_id,
            "strategy_version": strategy_version,
            "anomaly_type": anomaly_type,
        },
    )

    # 1) 巡检运行
    run_stmt = select(GrowthExperimentInspectionRun).where(
        GrowthExperimentInspectionRun.brand_id == brand_id,
        GrowthExperimentInspectionRun.created_at >= start,
        GrowthExperimentInspectionRun.created_at < end,
    )
    if strategy_id:
        run_stmt = run_stmt.where(GrowthExperimentInspectionRun.strategy_id == strategy_id)
    if strategy_version is not None:
        run_stmt = run_stmt.where(GrowthExperimentInspectionRun.strategy_version == strategy_version)
    ds.runs = list(db.scalars(run_stmt.order_by(GrowthExperimentInspectionRun.created_at)).all())
    run_experiment_ids = {r.experiment_id for r in ds.runs if r.experiment_id is not None}

    # 2) 异常（窗口内创建、窗口内恢复或尚未恢复）
    anomaly_stmt = select(GrowthExperimentAnomaly).where(
        GrowthExperimentAnomaly.brand_id == brand_id,
        (
            (GrowthExperimentAnomaly.first_detected_at >= start)
            | (GrowthExperimentAnomaly.resolved_at >= start)
            | (GrowthExperimentAnomaly.status != "resolved")
        ),
    )
    if strategy_id:
        anomaly_stmt = anomaly_stmt.where(GrowthExperimentAnomaly.strategy_id == strategy_id)
    if strategy_version is not None:
        anomaly_stmt = anomaly_stmt.where(GrowthExperimentAnomaly.strategy_version == strategy_version)
    if anomaly_type:
        anomaly_stmt = anomaly_stmt.where(GrowthExperimentAnomaly.anomaly_type == anomaly_type)
    ds.anomalies = list(db.scalars(anomaly_stmt).all())
    anomaly_ids = {a.id for a in ds.anomalies}

    # 3) 异常动作历史（窗口内，关联异常属性用于一致过滤）
    history_rows = db.execute(
        select(
            GrowthExperimentAnomalyHistory.id,
            GrowthExperimentAnomalyHistory.anomaly_id,
            GrowthExperimentAnomalyHistory.action,
            GrowthExperimentAnomalyHistory.created_at,
            GrowthExperimentAnomaly.anomaly_type,
            GrowthExperimentAnomaly.strategy_id,
            GrowthExperimentAnomaly.strategy_version,
        )
        .join(GrowthExperimentAnomaly, GrowthExperimentAnomaly.id == GrowthExperimentAnomalyHistory.anomaly_id)
        .where(
            GrowthExperimentAnomalyHistory.brand_id == brand_id,
            GrowthExperimentAnomalyHistory.created_at >= start,
            GrowthExperimentAnomalyHistory.created_at < end,
        )
    ).all()
    for hid, aid, action, created_at, atype, sid, sver in history_rows:
        if aid not in anomaly_ids:
            continue
        if strategy_id and sid != strategy_id:
            continue
        if strategy_version is not None and sver != strategy_version:
            continue
        if anomaly_type and atype != anomaly_type:
            continue
        ds.histories.append(HistoryTuple(hid, aid, action, as_utc(created_at) or created_at))

    # 4) 人工复盘反馈（窗口内，关联异常属性用于一致过滤）
    feedback_rows = db.execute(
        select(
            GrowthExperimentMonitoringGovernanceFeedback.id,
            GrowthExperimentMonitoringGovernanceFeedback.anomaly_id,
            GrowthExperimentMonitoringGovernanceFeedback.feedback_type,
            GrowthExperimentMonitoringGovernanceFeedback.created_at,
            GrowthExperimentAnomaly.anomaly_type,
            GrowthExperimentAnomaly.strategy_id,
            GrowthExperimentAnomaly.strategy_version,
        )
        .join(GrowthExperimentAnomaly, GrowthExperimentAnomaly.id == GrowthExperimentMonitoringGovernanceFeedback.anomaly_id)
        .where(
            GrowthExperimentMonitoringGovernanceFeedback.brand_id == brand_id,
            GrowthExperimentMonitoringGovernanceFeedback.created_at >= start,
            GrowthExperimentMonitoringGovernanceFeedback.created_at < end,
        )
        .order_by(GrowthExperimentMonitoringGovernanceFeedback.created_at, GrowthExperimentMonitoringGovernanceFeedback.id)
    ).all()
    for idx, (fid, aid, ftype, created_at, atype, sid, sver) in enumerate(feedback_rows):
        if aid not in anomaly_ids:
            continue
        if strategy_id and sid != strategy_id:
            continue
        if strategy_version is not None and sver != strategy_version:
            continue
        if anomaly_type and atype != anomaly_type:
            continue
        ds.feedback.append(FeedbackTuple(fid, aid, ftype, as_utc(created_at) or created_at, idx))

    # 5) 健康检查（窗口内）
    ds.health_checks = list(
        db.scalars(
            select(GrowthExperimentHealthCheck).where(
                GrowthExperimentHealthCheck.brand_id == brand_id,
                GrowthExperimentHealthCheck.created_at >= start,
                GrowthExperimentHealthCheck.created_at < end,
            )
        ).all()
    )

    # 6-8) 实验/变体/策略版本元数据（单次批量查询）
    ds.experiments = {
        r.id: r.name
        for r in db.scalars(select(GrowthExperiment).where(GrowthExperiment.brand_id == brand_id)).all()
    }
    ds.variants = {
        r.id: r.name
        for r in db.scalars(
            select(GrowthExperimentVariant).where(GrowthExperimentVariant.experiment_id.in_(ds.experiments))
        ).all()
    } if ds.experiments else {}
    ds.policy_versions = {
        r.id: r
        for r in db.scalars(
            select(GrowthExperimentMonitoringPolicyVersion).where(
                GrowthExperimentMonitoringPolicyVersion.brand_id == brand_id
            )
        ).all()
    }
    ds.run_experiment_ids = run_experiment_ids
    return ds


def duration_bucket(seconds: float) -> str:
    if seconds < 3600:
        return "<1h"
    if seconds < 6 * 3600:
        return "1-6h"
    if seconds < 24 * 3600:
        return "6-24h"
    if seconds < 7 * 86400:
        return "1-7d"
    return ">7d"


def feedback_distribution(ds: GovernanceDataset) -> dict[str, Any]:
    events_by_type = Counter(f.feedback_type for f in ds.feedback)
    effective = ds.effective_feedback
    effective_by_type = Counter(f.feedback_type for f in effective.values())
    denom = len(effective)
    fp_count = effective_by_type["false_positive"]
    ratio, status = _ratio(fp_count, denom, min_denominator=1)
    created_ids = {a.id for a in ds.created_anomalies}
    unfed_created = len(created_ids - set(effective.keys()))
    return {
        "total_feedback_events": len(ds.feedback),
        "effective_feedback_anomalies": denom,
        "by_type": {t: events_by_type.get(t, 0) for t in FEEDBACK_TYPES},
        "effective_by_type": {t: effective_by_type.get(t, 0) for t in FEEDBACK_TYPES},
        "false_positive_count": fp_count,
        "false_positive_ratio": ratio,
        "false_positive_denominator": denom,
        "false_positive_denominator_definition": "窗口内已反馈异常去重数（以每个异常最新一条反馈为准；未反馈异常不进入分母）",
        "excluded_unfed_anomaly_count": unfed_created,
        "data_status": status,
        "boundary_notice": "未反馈异常既不计入误报率分母，也不自动视为有效异常或误报。",
    }


def compute_overview(ds: GovernanceDataset) -> dict[str, Any]:
    runs = ds.runs
    terminal = ds.terminal_runs
    status_counts = Counter(r.status for r in runs)
    terminal_count = len(terminal)
    failed = status_counts["failed"]
    insufficient = status_counts["insufficient_data"]
    fail_rate, fail_status = _ratio(failed, terminal_count, min_denominator=MIN_TERMINAL_RUNS)
    unavailable_rate, unavailable_status = _ratio(
        insufficient + failed, terminal_count, min_denominator=MIN_TERMINAL_RUNS
    )

    action_counts = Counter(h.action for h in ds.histories)
    lifecycle = {
        "created": action_counts.get("detected", 0),
        "updated": action_counts.get("persisted", 0),
        "recovered": action_counts.get("auto_resolved", 0) + action_counts.get("resolve", 0),
        "reopened": action_counts.get("reopened", 0),
        "by_action": dict(sorted(action_counts.items())),
    }

    created = ds.created_anomalies
    sev_counts = Counter(a.severity for a in created)
    type_counts = Counter(a.anomaly_type for a in created)
    sev_dist = [
        {
            "severity": s,
            "count": sev_counts.get(s, 0),
            "ratio": round(sev_counts.get(s, 0) / len(created), 4) if created else None,
        }
        for s in sorted(sev_counts, key=lambda x: SEVERITY_RANK.get(x, -1), reverse=True)
    ]
    type_dist = [
        {
            "anomaly_type": t,
            "count": count,
            "ratio": round(count / len(created), 4) if created else None,
        }
        for t, count in sorted(type_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    by_version_runs: dict[tuple[str, int | None, str], int] = Counter()
    for r in runs:
        by_version_runs[_version_key(r.strategy_id, r.strategy_version, r.policy_source)] += 1
    by_version_anomalies: dict[tuple[str, int | None, str], list[GrowthExperimentAnomaly]] = defaultdict(list)
    for a in created:
        key = _version_key(a.strategy_id, a.strategy_version, "active" if a.strategy_id else "fallback_default")
        by_version_anomalies[key].append(a)
    version_keys = sorted(
        set(by_version_runs) | set(by_version_anomalies),
        key=lambda k: (k[0], k[1] or -1, k[2]),
    )
    version_rows = []
    for key in version_keys:
        items = by_version_anomalies.get(key, [])
        severe = sum(1 for a in items if a.severity in SEVERE_SEVERITIES)
        ver_runs = by_version_runs.get(key, 0)
        version_rows.append(
            {
                "strategy_id": None if key[0] == "fallback_default" else key[0],
                "strategy_version": key[1],
                "policy_source": key[2],
                "label": _format_version_label(key),
                "inspection_runs": ver_runs,
                "inspection_coverage_ratio": round(ver_runs / len(runs), 4) if runs else None,
                "anomaly_count": len(items),
                "severe_anomaly_count": severe,
                "severe_anomaly_ratio": round(severe / len(items), 4) if items else None,
            }
        )

    # 恢复耗时分布
    durations = [
        max(0.0, (as_utc(a.resolved_at) - as_utc(a.first_detected_at)).total_seconds())
        for a in ds.anomalies
        if a.resolved_at is not None
        and as_utc(a.first_detected_at) is not None
        and ds.start <= as_utc(a.resolved_at) < ds.end
    ]
    buckets = {label: 0 for label in DURATION_BUCKET_LABELS}
    for d in durations:
        buckets[duration_bucket(d)] += 1
    if durations:
        ordered = sorted(durations)
        p95_idx = min(len(ordered) - 1, int(len(ordered) * 0.95))
        duration = {
            "resolved_sample_count": len(ordered),
            "buckets": buckets,
            "median_seconds": round(statistics.median(ordered), 2),
            "p95_seconds": round(ordered[p95_idx], 2),
            "min_seconds": round(ordered[0], 2),
            "max_seconds": round(ordered[-1], 2),
            "data_status": "ok",
        }
    else:
        duration = {
            "resolved_sample_count": 0,
            "buckets": buckets,
            "median_seconds": None,
            "p95_seconds": None,
            "min_seconds": None,
            "max_seconds": None,
            "data_status": "insufficient_data",
        }

    # 长期未处理风险
    long_items = []
    for a in ds.anomalies:
        if a.status == "resolved" or as_utc(a.first_detected_at) is None:
            continue
        age_hours = (ds.end - as_utc(a.first_detected_at)).total_seconds() / 3600
        if age_hours >= LONG_UNRESOLVED_HOURS:
            long_items.append(
                {
                    "anomaly_id": str(a.id),
                    "experiment_id": str(a.experiment_id),
                    "experiment_name": ds.experiments.get(a.experiment_id),
                    "variant_id": str(a.variant_id) if a.variant_id else None,
                    "anomaly_type": a.anomaly_type,
                    "anomaly_code": a.anomaly_code,
                    "severity": a.severity,
                    "status": a.status,
                    "first_detected_at": iso(a.first_detected_at),
                    "age_hours_at_window_end": round(age_hours, 2),
                    "strategy_id": a.strategy_id,
                    "strategy_version": a.strategy_version,
                }
            )
    long_items.sort(key=lambda item: (-item["age_hours_at_window_end"], item["anomaly_id"]))

    # 实验与变体风险分布
    exp_groups: dict[uuid.UUID, list[GrowthExperimentAnomaly]] = defaultdict(list)
    var_groups: dict[uuid.UUID | None, list[GrowthExperimentAnomaly]] = defaultdict(list)
    for a in created:
        exp_groups[a.experiment_id].append(a)
        var_groups[a.variant_id].append(a)

    def _risk_summary(items: list[GrowthExperimentAnomaly]) -> dict[str, Any]:
        counts = Counter(a.severity for a in items)
        score = sum(SEVERITY_RANK.get(a.severity, 0) for a in items)
        return {
            "anomaly_count": len(items),
            "severe_count": sum(counts[s] for s in SEVERE_SEVERITIES),
            "severity_distribution": {s: counts.get(s, 0) for s in SEVERITY_RANK},
            "risk_score": score,
            "ratio_of_window_anomalies": round(len(items) / len(created), 4) if created else None,
        }

    experiment_risk = [
        {
            "experiment_id": str(eid),
            "experiment_name": ds.experiments.get(eid),
            **_risk_summary(items),
        }
        for eid, items in sorted(exp_groups.items(), key=lambda kv: (-len(kv[1]), str(kv[0])))
    ]
    variant_risk = [
        {
            "variant_id": str(vid) if vid else None,
            "variant_name": ds.variants.get(vid) if vid else "unassigned",
            "experiment_id": str(items[0].experiment_id) if items else None,
            **_risk_summary(items),
        }
        for vid, items in sorted(
            var_groups.items(), key=lambda kv: (-len(kv[1]), str(kv[0]) if kv[0] else "")
        )
    ]

    health_by_status = Counter(h.status for h in ds.health_checks)
    warnings: list[str] = []
    if ds.data_status == "no_inspection":
        warnings.append("窗口内无巡检运行记录，所有巡检与异常比率不可计算（no_inspection）。")
    elif ds.data_status == "insufficient_data":
        warnings.append(f"终态巡检运行不足 {MIN_TERMINAL_RUNS} 条或无可观测终态结果，比率为 insufficient_data。")
    if lifecycle["reopened"] > 0:
        warnings.append(f"窗口内发生 {lifecycle['reopened']} 次异常重新打开，建议人工复核恢复验证逻辑。")
    if long_items:
        warnings.append(f"存在 {len(long_items)} 条持续超过 {LONG_UNRESOLVED_HOURS} 小时未恢复的异常。")
    if not ds.feedback:
        warnings.append("窗口内无人工复盘反馈，误报率不可计算；未反馈异常未计入分母。")

    return {
        "brand_id": str(ds.brand_id),
        "window": ds.descriptor,
        "filters_applied": ds.filters,
        "data_status": ds.data_status,
        "anomaly_observation": "zero_anomalies" if ds.has_sufficient_data and not created else ("observed" if created else "no_observation"),
        "inspection": {
            "total": len(runs),
            "succeeded": status_counts.get("succeeded", 0),
            "succeeded_with_anomalies": status_counts.get("succeeded_with_anomalies", 0),
            "success_total": status_counts.get("succeeded", 0) + status_counts.get("succeeded_with_anomalies", 0),
            "failed": failed,
            "insufficient_data": insufficient,
            "pending_or_running": status_counts.get("pending", 0) + status_counts.get("running", 0),
            "terminal": terminal_count,
            "failure_rate": fail_rate,
            "failure_rate_status": fail_status,
            "data_unavailable_rate": unavailable_rate,
            "data_unavailable_rate_status": unavailable_status,
            "coverage_by_strategy_version": version_rows,
        },
        "anomaly_lifecycle": lifecycle,
        "severity_distribution": sev_dist,
        "anomaly_type_distribution": type_dist,
        "strategy_version_anomalies": version_rows,
        "duration": duration,
        "long_unresolved": {
            "threshold_hours": LONG_UNRESOLVED_HOURS,
            "count": len(long_items),
            "items": long_items[:100],
        },
        "experiment_risk": experiment_risk,
        "variant_risk": variant_risk,
        "health_checks": {
            "total": len(ds.health_checks),
            "by_status": dict(sorted(health_by_status.items())),
        },
        "feedback_distribution": feedback_distribution(ds),
        "data_quality": {
            "warnings": warnings,
            "limitations": ["统计仅覆盖本时间窗口与所选过滤条件；缺少数据时返回 insufficient_data 而不伪造零值。"],
        },
        "evidence_refs": {
            "inspection_run_ids": [str(r.id) for r in runs[:100]],
            "anomaly_ids": [str(a.id) for a in created[:100]],
            "feedback_ids": [str(f.id) for f in ds.feedback[:100]],
            "policy_version_ids": [str(v.id) for v in ds.policy_versions.values()],
        },
        "definitions": metric_definitions(ds.descriptor),
        "causality_disclaimer": CAUSALITY_DISCLAIMER,
    }


def compute_trends(ds: GovernanceDataset) -> dict[str, Any]:
    span = ds.end - ds.start
    bucket_minutes = 360 if span <= timedelta(days=2) else 1440
    bucket_seconds = bucket_minutes * 60
    bucket_count = max(1, int(span.total_seconds() // bucket_seconds) + (1 if span.total_seconds() % bucket_seconds else 0))

    def _bucket_index(ts: datetime) -> int:
        idx = int((ts - ds.start).total_seconds() // bucket_seconds)
        return max(0, min(bucket_count - 1, idx))

    buckets: list[dict[str, Any]] = [
        {
            "bucket_start": iso(ds.start + timedelta(seconds=i * bucket_seconds)),
            "bucket_end": iso(min(ds.end, ds.start + timedelta(seconds=(i + 1) * bucket_seconds))),
            "inspection_total": 0,
            "succeeded": 0,
            "failed": 0,
            "insufficient_data": 0,
            "anomalies_created": 0,
            "anomalies_updated": 0,
            "anomalies_recovered": 0,
            "anomalies_reopened": 0,
            "feedback_events": 0,
        }
        for i in range(bucket_count)
    ]
    for r in ds.runs:
        b = buckets[_bucket_index(as_utc(r.created_at) or r.created_at)]
        b["inspection_total"] += 1
        if r.status in ("succeeded", "succeeded_with_anomalies"):
            b["succeeded"] += 1
        elif r.status == "failed":
            b["failed"] += 1
        elif r.status == "insufficient_data":
            b["insufficient_data"] += 1
    for h in ds.histories:
        b = buckets[_bucket_index(h.created_at)]
        if h.action == "detected":
            b["anomalies_created"] += 1
        elif h.action == "persisted":
            b["anomalies_updated"] += 1
        elif h.action in ("auto_resolved", "resolve"):
            b["anomalies_recovered"] += 1
        elif h.action == "reopened":
            b["anomalies_reopened"] += 1
    for f in ds.feedback:
        buckets[_bucket_index(f.created_at)]["feedback_events"] += 1

    return {
        "brand_id": str(ds.brand_id),
        "window": ds.descriptor,
        "filters_applied": ds.filters,
        "bucket_minutes": bucket_minutes,
        "data_status": ds.data_status,
        "buckets": buckets,
        "definitions": {
            "bucket_window": "按窗口起点等分，左闭右开",
            "inspection_fields": "按巡检运行 created_at 聚合；pending/running 仅计入 inspection_total",
            "anomaly_fields": "按异常历史动作 created_at 聚合",
            "feedback_events": "按人工反馈 created_at 聚合（含更正事件）",
            "missing_data_handling": "无数据时桶内计数为 0，但顶层 data_status 明确为 no_inspection / insufficient_data",
        },
        "causality_disclaimer": CAUSALITY_DISCLAIMER,
    }


def get_overview(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    strategy_id: str | None = None,
    strategy_version: int | None = None,
    anomaly_type: str | None = None,
) -> dict[str, Any]:
    ds = load_dataset(
        db, auth, brand_id=brand_id, window_start=window_start, window_end=window_end,
        strategy_id=strategy_id, strategy_version=strategy_version, anomaly_type=anomaly_type,
    )
    return compute_overview(ds)


def get_trends(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    strategy_id: str | None = None,
    strategy_version: int | None = None,
    anomaly_type: str | None = None,
) -> dict[str, Any]:
    ds = load_dataset(
        db, auth, brand_id=brand_id, window_start=window_start, window_end=window_end,
        strategy_id=strategy_id, strategy_version=strategy_version, anomaly_type=anomaly_type,
    )
    return compute_trends(ds)
