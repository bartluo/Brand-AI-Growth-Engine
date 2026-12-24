"""P4-M30 监控指标计算（只读 M28 分配/事件，不修改 M28 快照）。

所有指标带 brand_id / experiment_id / variant_id（适用时）/ 统计窗口 / 数据来源 /
计算时间 / 规则版本，可逐项追溯；数据缺失显式返回 None 与状态，不伪造零值。
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, overload

from sqlalchemy import and_, func, select, tuple_
from sqlalchemy.orm import Session

from app.growth_experiment_monitoring.rules import (
    DEFAULT_WINDOW_MINUTES,
    EVENT_DISTRIBUTION_BUCKETS,
    MIN_SAMPLE_FOR_METRIC,
    MONITORING_RULE_VERSION,
    definitions,
)
from app.models import (
    GrowthExperiment,
    GrowthExperimentAssignment,
    GrowthExperimentEvent,
    GrowthExperimentVariant,
)


@overload
def _as_utc(value: datetime) -> datetime: ...


@overload
def _as_utc(value: None) -> None: ...


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _rate(converted: int | None, exposed: int | None) -> float | None:
    if not exposed or exposed <= 0:
        return None
    return round((converted or 0) / exposed, 6)


def compute_monitoring_metrics(
    db: Session,
    experiment: GrowthExperiment,
    *,
    now: datetime | None = None,
    window_minutes: int = DEFAULT_WINDOW_MINUTES,
) -> dict[str, Any]:
    """计算实验运行监控指标。"""
    now = _as_utc(now) or datetime.now(UTC)
    window_end = now
    window_start = now - timedelta(minutes=window_minutes)
    experiment_id = experiment.id
    brand_id = experiment.brand_id
    data_source = "growth_experiment_assignments_and_events"

    variants = list(
        db.scalars(
            select(GrowthExperimentVariant)
            .where(GrowthExperimentVariant.experiment_id == experiment_id)
            .order_by(GrowthExperimentVariant.created_at, GrowthExperimentVariant.id)
        ).all()
    )
    total_weight = sum(v.traffic_weight for v in variants)
    weights = {str(v.id): v.traffic_weight for v in variants}

    assignment_rows = db.execute(
        select(GrowthExperimentAssignment.variant_id, func.count(GrowthExperimentAssignment.id))
        .where(GrowthExperimentAssignment.experiment_id == experiment_id)
        .group_by(GrowthExperimentAssignment.variant_id)
    ).all()
    assignments: dict[str, int] = {str(v.id): 0 for v in variants}
    for vid, count in assignment_rows:
        assignments[str(vid)] = int(count)
    total_assigned = sum(assignments.values())

    # 全部有效曝光（存在真实分配且曝光变体与分配变体一致）
    valid_exposure_join = and_(
        GrowthExperimentAssignment.experiment_id == GrowthExperimentEvent.experiment_id,
        GrowthExperimentAssignment.visitor_id == GrowthExperimentEvent.visitor_id,
        GrowthExperimentAssignment.variant_id == GrowthExperimentEvent.variant_id,
    )
    valid_exposure_rows = db.execute(
        select(
            GrowthExperimentEvent.variant_id,
            func.count(GrowthExperimentEvent.id),
            func.count(func.distinct(GrowthExperimentEvent.visitor_id)),
        )
        .join(GrowthExperimentAssignment, valid_exposure_join)
        .where(
            GrowthExperimentEvent.experiment_id == experiment_id,
            GrowthExperimentEvent.event_type == "experiment_exposure",
        )
        .group_by(GrowthExperimentEvent.variant_id)
    ).all()
    valid_exposures: dict[str, tuple[int, int]] = {
        str(vid): (int(event_count), int(visitor_count))
        for vid, event_count, visitor_count in valid_exposure_rows
    }

    # 全部曝光（含未绑定分配或变体不一致，用于采集完整性判断）
    exposure_total_row = db.execute(
        select(
            func.count(GrowthExperimentEvent.id),
            func.count(func.distinct(GrowthExperimentEvent.visitor_id)),
            func.min(GrowthExperimentEvent.event_time),
            func.max(GrowthExperimentEvent.event_time),
            func.max(GrowthExperimentEvent.received_at),
        ).where(
            GrowthExperimentEvent.experiment_id == experiment_id,
            GrowthExperimentEvent.event_type == "experiment_exposure",
        )
    ).one()
    exposure_event_count = int(exposure_total_row[0] or 0)
    exposure_visitors = int(exposure_total_row[1] or 0)
    first_exposure_at = _as_utc(exposure_total_row[2])
    last_exposure_at = _as_utc(exposure_total_row[3])
    last_received_at = _as_utc(exposure_total_row[4])
    valid_exposure_event_count = sum(c for c, _ in valid_exposures.values())
    valid_exposed_visitors = sum(v for _, v in valid_exposures.values())

    # 有效转化：分配变体 == 转化变体，且同一访客在该变体有有效曝光
    valid_exposure_subq = (
        select(
            GrowthExperimentEvent.visitor_id.label("visitor_id"),
            GrowthExperimentEvent.variant_id.label("variant_id"),
        )
        .join(GrowthExperimentAssignment, valid_exposure_join)
        .where(
            GrowthExperimentEvent.experiment_id == experiment_id,
            GrowthExperimentEvent.event_type == "experiment_exposure",
        )
        .subquery()
    )
    valid_conversion_rows = db.execute(
        select(
            GrowthExperimentEvent.variant_id,
            func.count(GrowthExperimentEvent.id),
            func.count(func.distinct(GrowthExperimentEvent.visitor_id)),
        )
        .join(GrowthExperimentAssignment, valid_exposure_join)
        .where(
            GrowthExperimentEvent.experiment_id == experiment_id,
            GrowthExperimentEvent.event_type == "experiment_conversion",
            tuple_(
                GrowthExperimentEvent.visitor_id, GrowthExperimentEvent.variant_id
            ).in_(select(valid_exposure_subq.c.visitor_id, valid_exposure_subq.c.variant_id)),
        )
        .group_by(GrowthExperimentEvent.variant_id)
    ).all()
    valid_conversions: dict[str, tuple[int, int]] = {
        str(vid): (int(event_count), int(visitor_count))
        for vid, event_count, visitor_count in valid_conversion_rows
    }
    conversion_event_count = int(
        db.scalar(
            select(func.count(GrowthExperimentEvent.id)).where(
                GrowthExperimentEvent.experiment_id == experiment_id,
                GrowthExperimentEvent.event_type == "experiment_conversion",
            )
        )
        or 0
    )
    valid_conversion_event_count = sum(c for c, _ in valid_conversions.values())
    converted_visitors = sum(v for _, v in valid_conversions.values())

    # 窗口内增长与事件时间分布（[window_start, window_end)）
    window_counts = db.execute(
        select(GrowthExperimentEvent.event_type, func.count(GrowthExperimentEvent.id))
        .where(
            GrowthExperimentEvent.experiment_id == experiment_id,
            GrowthExperimentEvent.event_time >= window_start,
            GrowthExperimentEvent.event_time < window_end,
            GrowthExperimentEvent.event_type.in_(("experiment_exposure", "experiment_conversion")),
        )
        .group_by(GrowthExperimentEvent.event_type)
    ).all()
    window_by_type = {str(k): int(v) for k, v in window_counts}
    bucket_minutes = max(1, window_minutes // EVENT_DISTRIBUTION_BUCKETS)
    distribution: list[dict[str, Any]] = []
    for idx in range(EVENT_DISTRIBUTION_BUCKETS):
        start = window_end - timedelta(minutes=(EVENT_DISTRIBUTION_BUCKETS - idx) * bucket_minutes)
        end = start + timedelta(minutes=bucket_minutes)
        row = db.execute(
            select(GrowthExperimentEvent.event_type, func.count(GrowthExperimentEvent.id))
            .where(
                GrowthExperimentEvent.experiment_id == experiment_id,
                GrowthExperimentEvent.event_time >= start,
                GrowthExperimentEvent.event_time < end,
                GrowthExperimentEvent.event_type.in_(("experiment_exposure", "experiment_conversion")),
            )
            .group_by(GrowthExperimentEvent.event_type)
        ).all()
        counts = {str(k): int(v) for k, v in row}
        distribution.append(
            {
                "bucket_start": start.isoformat(),
                "bucket_end": end.isoformat(),
                "exposure_events": counts.get("experiment_exposure", 0),
                "conversion_events": counts.get("experiment_conversion", 0),
            }
        )

    max_ingestion_lag_seconds = db.scalar(
        select(
            func.max(
                func.extract("epoch", GrowthExperimentEvent.received_at)
                - func.extract("epoch", GrowthExperimentEvent.event_time)
            )
        ).where(GrowthExperimentEvent.experiment_id == experiment_id)
    )

    invalid_exposure_events = max(0, exposure_event_count - valid_exposure_event_count)
    invalid_conversion_events = max(0, conversion_event_count - valid_conversion_event_count)
    has_any_event = exposure_event_count > 0 or conversion_event_count > 0
    collection_state = "available"
    if not has_any_event:
        collection_state = "missing"
    elif exposure_event_count > 0 and invalid_exposure_events / exposure_event_count > 0.1:
        collection_state = "degraded"

    if collection_state == "missing":
        conversion_state = "missing_collection"
    elif valid_exposed_visitors == 0:
        conversion_state = "no_exposure"
    elif converted_visitors > 0:
        conversion_state = "observed"
    else:
        conversion_state = "unverified"

    freshness_minutes = (
        round((now - last_exposure_at).total_seconds() / 60, 3)
        if last_exposure_at is not None
        else None
    )
    ingestion_delay_minutes = (
        round((now - last_received_at).total_seconds() / 60, 3)
        if last_received_at is not None
        else None
    )
    max_ingestion_lag_minutes = (
        round(float(max_ingestion_lag_seconds) / 60, 3)
        if max_ingestion_lag_seconds is not None
        else None
    )

    variant_metrics: list[dict[str, Any]] = []
    for variant in variants:
        vid = str(variant.id)
        ex_events, ex_visitors = valid_exposures.get(vid, (0, 0))
        cv_events, cv_visitors = valid_conversions.get(vid, (0, 0))
        assigned = assignments.get(vid, 0)
        variant_metrics.append(
            {
                "brand_id": str(brand_id),
                "experiment_id": str(experiment_id),
                "variant_id": vid,
                "variant_name": variant.name,
                "is_control": bool(variant.is_control),
                "traffic_weight": variant.traffic_weight,
                "expected_ratio": round(weights.get(vid, 0) / total_weight, 6) if total_weight else None,
                "actual_ratio": round(assigned / total_assigned, 6) if total_assigned else None,
                "assigned_visitors": assigned,
                "exposure_events": ex_events,
                "exposed_visitors": ex_visitors,
                "exposure_rate": round(ex_visitors / assigned, 6) if assigned else None,
                "conversion_events": cv_events,
                "converted_visitors": cv_visitors,
                "conversion_rate": _rate(cv_visitors, ex_visitors),
                "conversion_state": (
                    "no_exposure" if ex_visitors == 0
                    else ("observed" if cv_visitors > 0 else "unverified")
                ),
                "sample_sufficient": ex_visitors >= MIN_SAMPLE_FOR_METRIC,
            }
        )

    metrics = {
        "brand_id": str(brand_id),
        "experiment_id": str(experiment_id),
        "variant_id": None,
        "window_start": window_start.isoformat(),
        "window_end": window_end.isoformat(),
        "computed_at": now.isoformat(),
        "data_source": data_source,
        "rule_version": MONITORING_RULE_VERSION,
        "experiment_status": experiment.status,
        "started_at": _as_utc(experiment.started_at).isoformat() if experiment.started_at else None,
        "start_at": _as_utc(experiment.start_at).isoformat() if experiment.start_at else None,
        "end_at": _as_utc(experiment.end_at).isoformat() if experiment.end_at else None,
        "running_duration_minutes": (
            round((now - _as_utc(experiment.started_at)).total_seconds() / 60, 3)
            if experiment.started_at
            else None
        ),
        "assignment": {
            "total_visitors": total_assigned,
            "weights": weights,
            "counts": assignments,
        },
        "exposure": {
            "event_count": exposure_event_count,
            "distinct_visitors": exposure_visitors,
            "valid_event_count": valid_exposure_event_count,
            "valid_distinct_visitors": valid_exposed_visitors,
            "invalid_event_count": invalid_exposure_events,
            "window_event_count": window_by_type.get("experiment_exposure", 0),
            "first_event_at": first_exposure_at.isoformat() if first_exposure_at else None,
            "last_event_at": last_exposure_at.isoformat() if last_exposure_at else None,
            "repeat_event_ratio": (
                round((exposure_event_count - exposure_visitors) / exposure_event_count, 6)
                if exposure_event_count > 0 else None
            ),
        },
        "conversion": {
            "event_count": conversion_event_count,
            "valid_event_count": valid_conversion_event_count,
            "distinct_visitors": converted_visitors,
            "invalid_event_count": invalid_conversion_events,
            "window_event_count": window_by_type.get("experiment_conversion", 0),
            "conversion_rate": _rate(converted_visitors, valid_exposed_visitors),
            "state": conversion_state,
        },
        "data_quality": {
            "collection_state": collection_state,
            "invalid_exposure_event_count": invalid_exposure_events,
            "invalid_conversion_event_count": invalid_conversion_events,
            "invalid_exposure_ratio": (
                round(invalid_exposure_events / exposure_event_count, 6)
                if exposure_event_count > 0 else None
            ),
            "freshness_minutes": freshness_minutes,
            "last_received_at": last_received_at.isoformat() if last_received_at else None,
            "ingestion_delay_minutes": ingestion_delay_minutes,
            "max_ingestion_lag_minutes": max_ingestion_lag_minutes,
            "sample_sufficient": valid_exposed_visitors >= MIN_SAMPLE_FOR_METRIC,
        },
        "event_distribution": distribution,
        "variants": variant_metrics,
        "definitions": definitions(window_start, window_end),
    }
    return metrics
