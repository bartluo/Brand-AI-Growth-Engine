"""P4-M31 策略只读预览与判定差异对比（纯模拟，绝不产生真实副作用）。

- 复用 M30 `evaluate_health(persist=False)` 在品牌已有实验数据上只读计算；
- 对比当前 active 策略与待发布候选策略的异常候选差异；
- 不创建巡检运行、不写健康检查/异常、不修改流量/变体、
  不关闭或解决异常、不创建 GrowthDecision 或 GrowthExecutionPlan。
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.growth_experiment_monitoring.anomalies import _actor
from app.growth_experiment_monitoring.health import evaluate_health
from app.growth_experiment_monitoring.policy import (
    _append_audit,
    _version_or_404,
    active_version,
    serialize_version,
)
from app.growth_experiment_monitoring.policy_rules import (
    DEFAULT_CONFIG,
    validate_policy_config,
)
from app.models import GrowthExperiment

SIMULATION_WARNING = "模拟结果，仅供审批参考，不是真实巡检结论"


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _candidate_map(evaluation: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (c["anomaly_code"], str(c.get("variant_id") or "")): c
        for c in evaluation["candidates"]
    }


def preview_version(
    db: Session,
    auth: AuthContext,
    *,
    version_id: uuid.UUID,
    now: datetime | None = None,
    window_minutes: int | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """对品牌已有实验数据执行只读策略模拟，返回判定差异与模拟标记。"""
    version = _version_or_404(db, auth, version_id)
    validation = validate_policy_config(version.config)
    if not validation.valid:
        from app.growth_experiment_monitoring.policy import PolicyError
        raise PolicyError("INVALID_POLICY_CONFIG", "；".join(validation.errors), 422)

    now = _as_utc(now) or datetime.now(UTC)
    baseline = active_version(db, version.brand_id)
    baseline_config = baseline.config if baseline else DEFAULT_CONFIG
    candidate_config = validation.config
    effective_window = window_minutes or candidate_config["window_minutes"]

    experiments = list(
        db.scalars(
            select(GrowthExperiment)
            .where(
                GrowthExperiment.brand_id == version.brand_id,
                GrowthExperiment.status.in_(("running", "paused")),
            )
            .order_by(GrowthExperiment.created_at, GrowthExperiment.id)
            .limit(limit)
        ).all()
    )

    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    severity_changed: list[dict[str, Any]] = []
    status_changes: list[dict[str, Any]] = []
    affected_experiments = 0

    for experiment in experiments:
        before = evaluate_health(
            db,
            experiment,
            now=now,
            window_minutes=effective_window,
            policy_config=baseline_config,
            persist=False,
        )
        after = evaluate_health(
            db,
            experiment,
            now=now,
            window_minutes=effective_window,
            policy_config=candidate_config,
            persist=False,
        )
        left = _candidate_map(before)
        right = _candidate_map(after)
        experiment_changed = False
        for key, candidate in right.items():
            if key not in left:
                added.append({"experiment_id": str(experiment.id), "experiment_name": experiment.name, **candidate})
                experiment_changed = True
            elif left[key]["severity"] != candidate["severity"]:
                severity_changed.append(
                    {
                        "experiment_id": str(experiment.id),
                        "experiment_name": experiment.name,
                        "anomaly_code": candidate["anomaly_code"],
                        "variant_id": str(candidate.get("variant_id") or "") or None,
                        "before_severity": left[key]["severity"],
                        "after_severity": candidate["severity"],
                    }
                )
                experiment_changed = True
        for key, candidate in left.items():
            if key not in right:
                removed.append({"experiment_id": str(experiment.id), "experiment_name": experiment.name, **candidate})
                experiment_changed = True
        if before["status"] != after["status"]:
            status_changes.append(
                {
                    "experiment_id": str(experiment.id),
                    "experiment_name": experiment.name,
                    "before_status": before["status"],
                    "after_status": after["status"],
                }
            )
            experiment_changed = True
        if experiment_changed:
            affected_experiments += 1

    result = {
        "simulated": True,
        "is_simulation": True,
        "warning": SIMULATION_WARNING,
        "brand_id": str(version.brand_id),
        "policy_id": str(version.policy_id),
        "candidate_version": serialize_version(version),
        "baseline_version": serialize_version(baseline) if baseline else None,
        "baseline_source": "active" if baseline else "fallback_default",
        "baseline_rule_version": "M30-R1",
        "candidate_rule_version": "M30-R1",
        "config_validation": validation.to_dict(),
        "data_scope": {
            "brand_id": str(version.brand_id),
            "inspected_experiment_ids": [str(e.id) for e in experiments],
            "inspected_experiment_count": len(experiments),
            "window_start": (now - timedelta(minutes=effective_window)).isoformat(),
            "window_end": now.isoformat(),
            "as_of": now.isoformat(),
            "window_minutes": effective_window,
            "source": "growth_experiment_assignments_and_events(read_only)",
        },
        "affected_experiments": affected_experiments,
        "added_anomalies": added,
        "removed_anomalies": removed,
        "severity_changed_anomalies": severity_changed,
        "status_changes": status_changes,
        "side_effects": "none",
    }
    _append_audit(
        db,
        brand_id=version.brand_id,
        action="preview",
        actor=_actor(auth),
        policy_id=version.policy_id,
        version_id=version.id,
        to_status=version.status,
        note=SIMULATION_WARNING,
        payload={
            "inspected_experiment_count": len(experiments),
            "affected_experiments": affected_experiments,
            "baseline_source": result["baseline_source"],
            "baseline_version_id": str(baseline.id) if baseline else None,
            "candidate_config_hash": version.config_hash,
        },
    )
    return result
