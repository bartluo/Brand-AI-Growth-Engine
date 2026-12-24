"""P4-M30 实验健康度评估与异常候选识别。

只产出风险提示与证据，不修改 M28 实验状态、配置、分流与不可变结果快照；
不自动调整流量、切换变体、宣布胜出或执行任何投放动作。
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.growth_experiment_monitoring.metrics import compute_monitoring_metrics
from app.growth_experiment_monitoring.policy_rules import (
    DEFAULT_CONFIG,
    effective_severity,
    rule_enabled,
    srm_parameters,
)
from app.growth_experiment_monitoring.rules import (
    MONITORING_RULE_VERSION,
    definitions,
    srm_check,
)
from app.models import GrowthExperiment, GrowthExperimentHealthCheck


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def evaluate_health(
    db: Session,
    experiment: GrowthExperiment,
    *,
    now: datetime | None = None,
    window_minutes: int | None = None,
    inspection_run_id: uuid.UUID | None = None,
    actor: str = "system",
    persist: bool = False,
    policy_config: dict[str, Any] | None = None,
    strategy_id: str | None = None,
    strategy_version: int | None = None,
) -> dict[str, Any]:
    """评估实验运行健康度，返回带口径与追溯信息的评估结果。

    policy_config 为空时使用经确认的 M30 默认规则，保证默认行为与 M30-R1 完全一致。
    """
    now = _as_utc(now) or datetime.now(UTC)
    cfg = policy_config or DEFAULT_CONFIG
    window_minutes = window_minutes if window_minutes is not None else cfg["window_minutes"]
    metrics = compute_monitoring_metrics(db, experiment, now=now, window_minutes=window_minutes)
    limitations: list[str] = [
        "监控只描述数据状态与相关变化，不构成因果证明",
        "监控结果不会写回 M28 不可变实验结果快照，也不自动修改实验或流量",
    ]
    candidates: list[dict[str, Any]] = []

    def add(
        *,
        anomaly_type: str,
        anomaly_code: str,
        severity: str,
        description: str,
        evidence: dict[str, Any],
        variant_id: uuid.UUID | None = None,
        dedup_scope: str = "experiment",
    ) -> None:
        candidates.append(
            {
                "anomaly_type": anomaly_type,
                "anomaly_code": anomaly_code,
                "severity": effective_severity(cfg, anomaly_code, severity),
                "variant_id": variant_id,
                "description": description,
                "evidence": evidence,
                "dedup_scope": dedup_scope,
            }
        )

    exp_status = experiment.status
    exposure = metrics["exposure"]
    quality = metrics["data_quality"]
    assignment = metrics["assignment"]
    variants = metrics["variants"]
    total_assigned = assignment["total_visitors"]
    valid_exposed = exposure["valid_distinct_visitors"]
    collection_state = quality["collection_state"]

    # 1. 采集链路缺失 / 退化：不能解释为「实验表现差」
    if collection_state == "missing":
        if exp_status in ("running", "paused"):
            add(
                anomaly_type="data_collection",
                anomaly_code="COLLECTION_MISSING",
                severity="critical",
                description="运行中的实验尚未收到任何曝光或转化事件，无法区分真实零曝光与采集缺失",
                evidence={
                    "collection_state": collection_state,
                    "total_assigned": total_assigned,
                    "experiment_status": exp_status,
                },
            )
        else:
            limitations.append("实验尚未产生事件数据，采集状态无法判断")
    elif collection_state == "degraded":
        add(
            anomaly_type="data_collection",
            anomaly_code="EXPOSURE_NOT_BOUND_TO_ASSIGNMENT",
            severity="critical",
            description="存在较高比例的曝光事件未关联实验分配或变体不一致，采集链路可能异常",
            evidence={
                "invalid_exposure_event_count": quality["invalid_exposure_event_count"],
                "invalid_exposure_ratio": quality["invalid_exposure_ratio"],
            },
        )

    # 2. SRM 样本比例异常（卡方检验，样本不足不判断）
    srm = srm_check(assignment["counts"], assignment["weights"], **srm_parameters(cfg))
    if srm["anomaly"] and rule_enabled(cfg, "srm_check"):
        add(
            anomaly_type="sample_ratio",
            anomaly_code="SRM_CHI_SQUARE",
            severity=srm["severity"],
            description=(
                f"样本比例异常：卡方统计量 {srm['chi_square']}，自由度 {srm['df']}，"
                f"p={srm['p_value']:.3g} 低于 {srm['alpha']}；仅标记风险，不直接判定实验无效"
            ),
            evidence=srm,
        )
    elif not srm["sufficient"]:
        limitations.append(srm["reason"] + "，不报告 SRM")

    # 3. 流量分配偏差与变体数据完整性
    for item in variants:
        vid = uuid.UUID(item["variant_id"])
        expected = item["expected_ratio"]
        actual = item["actual_ratio"]
        if expected is not None and actual is not None:
            deviation = abs(actual - expected)
            if rule_enabled(cfg, "ratio_deviation") and deviation > cfg["ratio_deviation_warning"]:
                small_sample = total_assigned < 200
                severity = (
                    "low" if small_sample
                    else ("high" if deviation > cfg["ratio_deviation_critical"] else "medium")
                )
                add(
                    anomaly_type="traffic_allocation",
                    anomaly_code="TRAFFIC_RATIO_DEVIATION",
                    severity=severity,
                    description=(
                        f"变体「{item['variant_name']}」实际分配比例 {actual:.1%} "
                        f"偏离预期 {expected:.1%}（偏差 {deviation:.1%}）"
                    ),
                    evidence={
                        "variant_id": item["variant_id"],
                        "expected_ratio": expected,
                        "actual_ratio": actual,
                        "deviation": round(deviation, 6),
                        "assigned_visitors": item["assigned_visitors"],
                        "method": "绝对比例偏差阈值",
                        "warning_threshold": cfg["ratio_deviation_warning"],
                        "critical_threshold": cfg["ratio_deviation_critical"],
                    },
                    variant_id=vid,
                    dedup_scope=f"variant:{vid}",
                )
        if rule_enabled(cfg, "exposure_rate") and item["assigned_visitors"] > 0 and item["exposure_rate"] is not None and item["exposure_rate"] < cfg["exposure_rate_warning"]:
            code = "EXPOSURE_MISSING" if item["exposed_visitors"] == 0 else "EXPOSURE_DROP"
            add(
                anomaly_type="exposure",
                anomaly_code=code,
                severity="high" if item["exposed_visitors"] == 0 else "medium",
                description=(
                    f"变体「{item['variant_name']}」分配 {item['assigned_visitors']} 人，"
                    f"有效曝光 {item['exposed_visitors']} 人（曝光率 {item['exposure_rate']:.1%}）"
                ),
                evidence={
                    "variant_id": item["variant_id"],
                    "assigned_visitors": item["assigned_visitors"],
                    "exposed_visitors": item["exposed_visitors"],
                    "exposure_rate": item["exposure_rate"],
                    "threshold": cfg["exposure_rate_warning"],
                },
                variant_id=vid,
                dedup_scope=f"variant:{vid}",
            )
        if rule_enabled(cfg, "conversion_zero_unverified") and item["exposed_visitors"] > 0 and item["converted_visitors"] == 0:
            add(
                anomaly_type="conversion_data",
                anomaly_code="CONVERSION_ZERO_UNVERIFIED",
                severity="medium",
                description=(
                    f"变体「{item['variant_name']}」有 {item['exposed_visitors']} 名有效曝光访客但无有效转化事件："
                    "转化数据状态未验证，不等同于真实零转化或采集失败"
                ),
                evidence={
                    "variant_id": item["variant_id"],
                    "exposed_visitors": item["exposed_visitors"],
                    "converted_visitors": 0,
                    "conversion_state": "unverified",
                },
                variant_id=vid,
                dedup_scope=f"variant:{vid}",
            )

    # 4. 数据延迟与新鲜度（同时检查最近接收延迟与事件->接收采集滞后）
    ingestion_delay = quality["ingestion_delay_minutes"]
    max_ingestion_lag = quality["max_ingestion_lag_minutes"]
    effective_delay = max(
        value for value in (ingestion_delay, max_ingestion_lag) if value is not None
    ) if (ingestion_delay is not None or max_ingestion_lag is not None) else None
    if rule_enabled(cfg, "ingestion_delay") and effective_delay is not None and effective_delay > cfg["ingestion_delay_warning_minutes"]:
        add(
            anomaly_type="data_delay",
            anomaly_code="INGESTION_DELAY",
            severity="critical" if effective_delay > cfg["ingestion_delay_critical_minutes"] else "medium",
            description=f"数据接收延迟 {effective_delay} 分钟，超过阈值 {cfg['ingestion_delay_warning_minutes']} 分钟",
            evidence={
                "ingestion_delay_minutes": ingestion_delay,
                "max_ingestion_lag_minutes": max_ingestion_lag,
                "effective_delay_minutes": effective_delay,
                "last_received_at": quality["last_received_at"],
                "warning_threshold": cfg["ingestion_delay_warning_minutes"],
                "critical_threshold": cfg["ingestion_delay_critical_minutes"],
            },
        )
    freshness = quality["freshness_minutes"]
    if (
        rule_enabled(cfg, "freshness")
        and exp_status == "running"
        and freshness is not None
        and freshness > cfg["freshness_warning_minutes"]
    ):
        add(
            anomaly_type="data_delay",
            anomaly_code="FRESHNESS_STALE",
            severity="critical" if freshness > cfg["freshness_critical_minutes"] else "medium",
            description=f"最近曝光事件距今 {freshness} 分钟，数据新鲜度不足",
            evidence={
                "freshness_minutes": freshness,
                "last_exposure_at": exposure["last_event_at"],
                "warning_threshold": cfg["freshness_warning_minutes"],
                "critical_threshold": cfg["freshness_critical_minutes"],
            },
        )

    # 5. 指标异常波动：重复事件与不合理增长（仅在分母可靠时计算）
    repeat_ratio = exposure["repeat_event_ratio"]
    if rule_enabled(cfg, "repeat_exposure") and repeat_ratio is not None and exposure["event_count"] >= 50 and repeat_ratio > cfg["duplicate_event_ratio_warning"]:
        add(
            anomaly_type="metric_deviation",
            anomaly_code="REPEAT_EXPOSURE_HIGH",
            severity="medium",
            description=f"重复曝光事件占比 {repeat_ratio:.1%}，超过阈值 {cfg['duplicate_event_ratio_warning']:.1%}",
            evidence={
                "repeat_event_ratio": repeat_ratio,
                "exposure_event_count": exposure["event_count"],
                "distinct_visitors": exposure["distinct_visitors"],
                "denominator": exposure["event_count"],
            },
        )
    distribution = metrics["event_distribution"]
    previous = [b["exposure_events"] for b in distribution[:-1]]
    current_exposure = distribution[-1]["exposure_events"] if distribution else 0
    if rule_enabled(cfg, "event_spike") and previous and current_exposure >= cfg["event_spike_min_count"]:
        avg_prev = sum(previous) / len(previous)
        if avg_prev > 0 and current_exposure > avg_prev * cfg["event_spike_factor"]:
            add(
                anomaly_type="metric_deviation",
                anomaly_code="EXPOSURE_EVENT_SPIKE",
                severity="medium",
                description=f"最近时段曝光事件 {current_exposure} 条，为前序均值 {avg_prev:.1f} 的 {cfg['event_spike_factor']} 倍以上",
                evidence={
                    "current_bucket_exposure_events": current_exposure,
                    "previous_average": round(avg_prev, 3),
                    "factor_threshold": cfg["event_spike_factor"],
                    "min_count": cfg["event_spike_min_count"],
                },
            )

    # 6. 运行状态与时间窗口
    end_at = _as_utc(experiment.end_at)
    observed_end = _as_utc(experiment.start_at)
    if observed_end is not None and experiment.observation_window_minutes:
        observed_end = observed_end + timedelta(minutes=experiment.observation_window_minutes)
    if rule_enabled(cfg, "experiment_overdue") and exp_status in ("running", "paused") and (
        (end_at is not None and now > end_at)
        or (observed_end is not None and now > observed_end)
    ):
        add(
            anomaly_type="experiment_state",
            anomaly_code="EXPERIMENT_OVERDUE",
            severity="low",
            description="实验仍在运行/暂停但已超过计划结束或观察窗口，建议人工评估是否结束",
            evidence={
                "experiment_status": exp_status,
                "end_at": end_at.isoformat() if end_at else None,
                "observation_end": observed_end.isoformat() if observed_end else None,
            },
        )

    # 7. 健康度状态判定：不把未知数据伪装成实验表现差
    severities = {c["severity"] for c in candidates}
    if collection_state == "missing":
        # 没有任何事件：无法判断实验表现，明确为 unavailable，不解释为「表现差」
        status = "unavailable"
    elif "critical" in severities:
        status = "critical"
    elif "high" in severities:
        status = "warning"
    elif total_assigned == 0 and valid_exposed == 0:
        status = "unavailable"
    elif valid_exposed < cfg["min_sample_for_metric"] or not srm["sufficient"]:
        status = "insufficient_data"
        limitations.append(f"有效曝光人数 {valid_exposed}，低于指标判断最低样本 {cfg['min_sample_for_metric']}")
    elif candidates:
        status = "warning"
    else:
        status = "healthy"

    window_start = now - timedelta(minutes=window_minutes)
    result: dict[str, Any] = {
        "brand_id": str(experiment.brand_id),
        "experiment_id": str(experiment.id),
        "experiment_status": exp_status,
        "status": status,
        "window_start": window_start.isoformat(),
        "window_end": now.isoformat(),
        "as_of": now.isoformat(),
        "metrics": metrics,
        "definitions": definitions(window_start, now, rule_version=MONITORING_RULE_VERSION, config=cfg),
        "limitations": limitations,
        "srm": srm,
        "detected_codes": sorted({c["anomaly_code"] for c in candidates}),
        "candidates": candidates,
        "rule_version": MONITORING_RULE_VERSION,
        "strategy_id": strategy_id,
        "strategy_version": strategy_version,
        "data_source": metrics["data_source"],
        "created_by": actor,
        "inspection_run_id": str(inspection_run_id) if inspection_run_id else None,
        "persisted_check_id": None,
    }
    if persist:
        check = GrowthExperimentHealthCheck(
            brand_id=experiment.brand_id,
            experiment_id=experiment.id,
            inspection_run_id=inspection_run_id,
            status=status,
            window_start=window_start,
            window_end=now,
            as_of=now,
            metrics=metrics,
            definitions=result["definitions"],
            limitations=limitations,
            detected_codes=result["detected_codes"],
            rule_version=MONITORING_RULE_VERSION,
            strategy_id=strategy_id,
            strategy_version=strategy_version,
            data_source=metrics["data_source"],
            created_by=actor,
        )
        db.add(check)
        db.flush()
        result["persisted_check_id"] = str(check.id)
    return result
