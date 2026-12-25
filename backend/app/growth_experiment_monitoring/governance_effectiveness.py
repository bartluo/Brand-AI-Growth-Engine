"""P4-M32 策略版本效果对比 Service（仅观察关联，严禁因果推断）。

基于 M31 策略版本追溯字段与 M30 巡检/异常证据进行计算；
对比前校验时间窗口、实验 cohort、样本量和数据完整性；
所有结果字段以 observed_* 表述，均附相关性非因果性声明。
"""
from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.growth_experiment_monitoring.governance_common import (
    CAUSALITY_DISCLAIMER,
    MIN_TERMINAL_RUNS,
    NON_BINDING_NOTICE,
    SEVERE_SEVERITIES,
    TERMINAL_RUN_STATUSES,
    GovernanceError,
    as_utc,
    iso,
)
from app.growth_experiment_monitoring.governance_metrics import (
    GovernanceDataset,
    feedback_distribution,
    load_dataset,
)
from app.models import GrowthExperimentAnomaly, GrowthExperimentInspectionRun

MIN_COHORT_OVERLAP = 0.5


def _ratio(num: int, den: int, min_den: int = MIN_TERMINAL_RUNS) -> tuple[float | None, str]:
    if den < min_den:
        return None, "insufficient_data"
    return round(num / den, 4), "ok"


def _version_stats(
    ds: GovernanceDataset,
    *,
    strategy_id: str,
    version: int,
) -> dict[str, Any]:
    runs = [
        r for r in ds.runs
        if r.strategy_id == strategy_id and r.strategy_version == version
    ]
    terminal = [r for r in runs if r.status in TERMINAL_RUN_STATUSES]
    terminal_count = len(terminal)
    failed = sum(1 for r in terminal if r.status == "failed")
    insufficient = sum(1 for r in terminal if r.status == "insufficient_data")
    fail_rate, fail_status = _ratio(failed, terminal_count)
    unavailable_rate, unavailable_status = _ratio(failed + insufficient, terminal_count)

    anomalies = [
        a for a in ds.created_anomalies
        if a.strategy_id == strategy_id and a.strategy_version == version
    ]
    severe = sum(1 for a in anomalies if a.severity in SEVERE_SEVERITIES)
    severe_ratio, severe_status = _ratio(severe, len(anomalies), min_den=1)
    if not anomalies:
        severe_status = "zero_anomalies" if terminal_count >= MIN_TERMINAL_RUNS else "insufficient_data"

    recovered = [
        a for a in ds.anomalies
        if a.strategy_id == strategy_id
        and a.strategy_version == version
        and a.resolved_at is not None
        and ds.start <= as_utc(a.resolved_at) < ds.end
    ]

    version_anomaly_ids = {a.id for a in anomalies}
    scoped_ds = GovernanceDataset(
        brand_id=ds.brand_id,
        start=ds.start,
        end=ds.end,
        runs=runs,
        anomalies=anomalies,
        histories=[h for h in ds.histories if h.anomaly_id in version_anomaly_ids],
        feedback=[f for f in ds.feedback if f.anomaly_id in version_anomaly_ids],
        health_checks=ds.health_checks,
        experiments=ds.experiments,
        variants=ds.variants,
        policy_versions=ds.policy_versions,
        filters=ds.filters,
    )
    fb = feedback_distribution(scoped_ds)
    by_type = Counter(a.anomaly_type for a in anomalies)
    observed_start = min((as_utc(r.created_at) for r in terminal if r.created_at), default=None)
    observed_end = max((as_utc(r.created_at) for r in terminal if r.created_at), default=None)
    policy_row = next(
        (v for v in ds.policy_versions.values() if v.strategy_id == strategy_id and v.version == version),
        None,
    )

    return {
        "strategy_id": strategy_id,
        "strategy_version": version,
        "policy_version_id": str(policy_row.id) if policy_row else None,
        "status": policy_row.status if policy_row else "unknown",
        "published_at": iso(policy_row.published_at) if policy_row else None,
        "effective_from": iso(policy_row.effective_from) if policy_row else None,
        "observed_window": {
            "start": iso(observed_start),
            "end": iso(observed_end),
            "coverage_ratio_of_requested_window": (
                round(
                    (min(observed_end, ds.end) - max(observed_start, ds.start)).total_seconds()
                    / (ds.end - ds.start).total_seconds(),
                    4,
                )
                if observed_start and observed_end and observed_end > observed_start
                else 0.0
            ),
        },
        "inspection": {
            "total": len(runs),
            "terminal": terminal_count,
            "pending_or_running": len(runs) - terminal_count,
            "failed": failed,
            "insufficient_data": insufficient,
            "failure_rate": fail_rate,
            "failure_rate_status": fail_status,
            "data_unavailable_rate": unavailable_rate,
            "data_unavailable_rate_status": unavailable_status,
        },
        "observed_anomaly_count": len(anomalies),
        "observed_severe_anomaly_count": severe,
        "observed_severe_anomaly_ratio": severe_ratio,
        "severe_ratio_status": severe_status,
        "observed_recovery_count": len(recovered),
        "observed_median_recovery_seconds": None,
        "observed_anomaly_type_distribution": [
            {"anomaly_type": t, "count": c} for t, c in sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "feedback": {
            "effective_feedback_anomalies": fb["effective_feedback_anomalies"],
            "false_positive_count": fb["false_positive_count"],
            "false_positive_ratio": fb["false_positive_ratio"],
            "data_status": fb["data_status"],
            "excluded_unfed_anomaly_count": fb["excluded_unfed_anomaly_count"],
        },
        "experiment_cohort": sorted(
            str(r.experiment_id) for r in terminal if r.experiment_id is not None
        ),
        "evidence_refs": {
            "inspection_run_ids": [str(r.id) for r in runs[:50]],
            "anomaly_ids": [str(a.id) for a in anomalies[:50]],
        },
        "sample_sufficient": terminal_count >= MIN_TERMINAL_RUNS,
        "data_complete": terminal_count == len(runs),
        "data_status": (
            "no_inspection" if not runs
            else ("insufficient_data" if terminal_count < MIN_TERMINAL_RUNS else "ok")
        ),
    }


def _delta(current: float | None, baseline: float | None) -> float | None:
    if current is None or baseline is None:
        return None
    return round(current - baseline, 4)


def _publish_split(ds: GovernanceDataset, effective_from: datetime) -> dict[str, Any]:
    """发布前后趋势比较（仅观察，不推断因果）。"""
    pre_runs = [r for r in ds.runs if as_utc(r.created_at) < effective_from]
    post_runs = [r for r in ds.runs if as_utc(r.created_at) >= effective_from]
    pre_anomalies = [a for a in ds.created_anomalies if as_utc(a.first_detected_at) < effective_from]
    post_anomalies = [a for a in ds.created_anomalies if as_utc(a.first_detected_at) >= effective_from]

    def _side(runs: list[GrowthExperimentInspectionRun], anomalies: list[GrowthExperimentAnomaly]) -> dict[str, Any]:
        terminal = [r for r in runs if r.status in TERMINAL_RUN_STATUSES]
        failed = sum(1 for r in terminal if r.status == "failed")
        unavailable = sum(1 for r in terminal if r.status in ("failed", "insufficient_data"))
        severe = sum(1 for a in anomalies if a.severity in SEVERE_SEVERITIES)
        fail_rate, _ = _ratio(failed, len(terminal))
        unavail_rate, _ = _ratio(unavailable, len(terminal))
        severe_ratio, _ = _ratio(severe, len(anomalies), min_den=1)
        return {
            "inspection_total": len(runs),
            "terminal_runs": len(terminal),
            "failed_runs": failed,
            "insufficient_data_runs": sum(1 for r in terminal if r.status == "insufficient_data"),
            "failure_rate": fail_rate,
            "data_unavailable_rate": unavail_rate,
            "observed_anomaly_count": len(anomalies),
            "observed_severe_anomaly_count": severe,
            "observed_severe_anomaly_ratio": severe_ratio if anomalies else None,
        }

    pre = _side(pre_runs, pre_anomalies)
    post = _side(post_runs, post_anomalies)
    sufficient = (
        pre["terminal_runs"] >= MIN_TERMINAL_RUNS
        and post["terminal_runs"] >= MIN_TERMINAL_RUNS
    )
    return {
        "effective_from": iso(effective_from),
        "pre": pre,
        "post": post,
        "observed_anomaly_count_delta": post["observed_anomaly_count"] - pre["observed_anomaly_count"],
        "status": "comparable_observational" if sufficient else "insufficient_data",
        "limitation": "发布前后差异可能来自实验 cohort、流量、数据质量或外部因素变化，不能归因于策略版本变化。",
    }


def compare_versions(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    strategy_id: str | None = None,
    compare_version: int | None = None,
) -> dict[str, Any]:
    ds = load_dataset(
        db, auth, brand_id=brand_id, window_start=window_start, window_end=window_end,
        strategy_id=strategy_id,
    )
    active_rows = [
        (v.strategy_id, v.version)
        for v in ds.policy_versions.values()
        if v.status == "active" and (strategy_id is None or v.strategy_id == strategy_id)
    ]
    observed = sorted(
        {(r.strategy_id, r.strategy_version) for r in ds.runs if r.strategy_id is not None and r.strategy_version is not None}
    )
    known = sorted(set(observed) | set(active_rows))
    active_key = active_rows[0] if active_rows else (known[-1] if known else None)
    if compare_version is not None:
        target_sid = strategy_id or (active_rows[0][0] if active_rows else (known[-1][0] if known else None))
        if target_sid is None:
            raise GovernanceError("NO_STRATEGY_VERSION", "品牌尚无策略版本观测数据", 404)
        baseline_key = (target_sid, compare_version)
        selected = sorted({baseline_key, active_key} - {None})
    else:
        selected = known
        if active_key is not None and active_key not in selected:
            selected = [active_key, *selected]

    versions = [_version_stats(ds, strategy_id=sid, version=ver) for sid, ver in selected]
    by_key = {(v["strategy_id"], v["strategy_version"]): v for v in versions}

    if compare_version is not None:
        current_key = active_key
    else:
        current_key = active_key
        candidates = [k for k in known if k != current_key]
        baseline_key = max(candidates, key=lambda k: (k[1], k[0])) if candidates else None

    current = by_key.get(current_key) if current_key else None
    baseline = by_key.get(baseline_key) if baseline_key else (by_key.get(selected[0]) if selected else None)
    if baseline is None:
        baseline = current
    if current is None:
        current = baseline

    validation: dict[str, Any] = {
        "window": ds.descriptor,
        "window_comparable": False,
        "cohort_overlap": None,
        "cohort_comparable": False,
        "sample_sufficient": bool(current and baseline and current["sample_sufficient"] and baseline["sample_sufficient"]),
        "data_complete": bool(current and baseline and current["data_complete"] and baseline["data_complete"]),
        "warnings": [],
        "comparison_status": "insufficient_data",
    }
    observed_changes: dict[str, Any] = {}
    if current and baseline:
        cur_cohort = set(current["experiment_cohort"])
        base_cohort = set(baseline["experiment_cohort"])
        union = cur_cohort | base_cohort
        overlap = len(cur_cohort & base_cohort) / len(union) if union else 0.0
        cur_w = current["observed_window"]
        base_w = baseline["observed_window"]
        observed_overlap = bool(
            cur_w["start"] and base_w["end"] and cur_w["start"] <= base_w["end"]
            and base_w["start"] and cur_w["end"] and base_w["start"] <= cur_w["end"]
        )
        publish_inside_window = any(
            v.effective_from is not None
            and ds.start <= as_utc(v.effective_from) < ds.end
            and (strategy_id is None or v.strategy_id == strategy_id)
            for v in ds.policy_versions.values()
        )
        within_requested = bool(
            cur_w["start"] and cur_w["end"] and base_w["start"] and base_w["end"]
            and all(
                ds.start <= datetime.fromisoformat(value) <= ds.end
                for value in (cur_w["start"], cur_w["end"], base_w["start"], base_w["end"])
            )
            and datetime.fromisoformat(cur_w["start"]) <= datetime.fromisoformat(cur_w["end"])
            and datetime.fromisoformat(base_w["start"]) <= datetime.fromisoformat(base_w["end"])
        )
        window_comparable = within_requested and (observed_overlap or publish_inside_window)
        validation.update(
            {
                "window_comparable": window_comparable,
                "observed_windows_overlap": observed_overlap,
                "publish_effective_from_inside_window": publish_inside_window,
                "cohort_overlap": round(overlap, 4),
                "cohort_comparable": overlap >= MIN_COHORT_OVERLAP and len(cur_cohort) > 0 and len(base_cohort) > 0,
                "current_experiment_count": len(cur_cohort),
                "baseline_experiment_count": len(base_cohort),
                "min_terminal_runs": MIN_TERMINAL_RUNS,
                "min_cohort_overlap": MIN_COHORT_OVERLAP,
            }
        )
        if not validation["window_comparable"]:
            validation["warnings"].append("两版本实际观测窗口覆盖不足或无可重叠时段，窗口可比性受限。")
        if not validation["cohort_comparable"]:
            validation["warnings"].append("两版本的实验 cohort 重叠不足，异常数量差异不能直接比较。")
        if not validation["sample_sufficient"]:
            validation["warnings"].append(f"至少一个版本终态巡检样本不足 {MIN_TERMINAL_RUNS} 条。")
        if not validation["data_complete"]:
            validation["warnings"].append("窗口内存在未完成的 pending/running 巡检记录，数据完整性受限。")
        if validation["sample_sufficient"] and validation["cohort_comparable"] and validation["data_complete"] and window_comparable:
            validation["comparison_status"] = "comparable_observational"
        elif validation["sample_sufficient"] and validation["cohort_comparable"]:
            validation["comparison_status"] = "limited_observational"
        else:
            validation["comparison_status"] = "insufficient_data"

        cur_types = {x["anomaly_type"]: x["count"] for x in current["observed_anomaly_type_distribution"]}
        base_types = {x["anomaly_type"]: x["count"] for x in baseline["observed_anomaly_type_distribution"]}
        observed_changes = {
            "current_version": f"{current['strategy_id']}@v{current['strategy_version']}",
            "baseline_version": f"{baseline['strategy_id']}@v{baseline['strategy_version']}",
            "observed_anomaly_count_delta": current["observed_anomaly_count"] - baseline["observed_anomaly_count"],
            "observed_severe_ratio_delta": _delta(
                current["observed_severe_anomaly_ratio"], baseline["observed_severe_anomaly_ratio"]
            ),
            "inspection_failure_rate_delta": _delta(
                current["inspection"]["failure_rate"], baseline["inspection"]["failure_rate"]
            ),
            "data_unavailable_rate_delta": _delta(
                current["inspection"]["data_unavailable_rate"], baseline["inspection"]["data_unavailable_rate"]
            ),
            "false_positive_ratio_delta": _delta(
                current["feedback"]["false_positive_ratio"], baseline["feedback"]["false_positive_ratio"]
            ),
            "observed_anomaly_type_deltas": [
                {
                    "anomaly_type": t,
                    "current": cur_types.get(t, 0),
                    "baseline": base_types.get(t, 0),
                    "delta": cur_types.get(t, 0) - base_types.get(t, 0),
                }
                for t in sorted(set(cur_types) | set(base_types))
            ],
            "interpretation": "以上仅为观察值差异；不得解释为策略版本优劣或因果效果。",
        }

    # 发布前后趋势：优先使用带 effective_from 且在窗口内的版本
    publish_split = None
    candidates = [
        v for v in ds.policy_versions.values()
        if v.effective_from is not None
        and ds.start <= as_utc(v.effective_from) < ds.end
        and (strategy_id is None or v.strategy_id == strategy_id)
    ]
    if candidates:
        chosen = max(candidates, key=lambda v: as_utc(v.effective_from) or ds.start)
        publish_split = _publish_split(ds, as_utc(chosen.effective_from) or ds.start)
        publish_split["strategy_id"] = chosen.strategy_id
        publish_split["strategy_version"] = chosen.version
        publish_split["policy_version_id"] = str(chosen.id)

    return {
        "brand_id": str(ds.brand_id),
        "window": ds.descriptor,
        "filters_applied": ds.filters,
        "data_status": ds.data_status,
        "versions": versions,
        "current": current,
        "baseline": baseline,
        "validation": validation,
        "observed_changes": observed_changes,
        "publish_before_after_trend": publish_split,
        "definitions": {
            "version_attribution": "巡检运行按首次领取固定的 (strategy_id, strategy_version) 归属；历史 NULL 版本单列 unknown，不隐式归入 active",
            "window": "所有版本统计共享同一请求窗口，另给出各版本实际观测窗口与覆盖率",
            "cohort": "以终态巡检运行覆盖的 experiment_id 集合计算 Jaccard 重叠率",
            "sample_size": f"每版本至少 {MIN_TERMINAL_RUNS} 条终态巡检运行方可计算失败率/不可用率",
            "data_completeness": "pending/running 巡检单列并要求全部运行达到终态方可判定 data_complete",
            "false_positive_rate": "分母仅含已反馈异常去重数，未反馈异常不进入分母",
            "missing_data_handling": "无足够样本时比率为 null 且状态为 insufficient_data，零异常在样本充分时单列 zero_anomalies",
        },
        "causality_disclaimer": CAUSALITY_DISCLAIMER,
        "non_binding_notice": NON_BINDING_NOTICE,
        "window_boundary_note": "策略版本发布生效时间来自 M31 effective_from；发布前后时段仅做观察性趋势切分，不构成因果证据。",
    }
