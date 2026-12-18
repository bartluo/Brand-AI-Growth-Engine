"""P4-M22 实施前后效果复盘对比服务（只读统计，快照追加式）。

边界（必须遵守）：
- 只读 M17-M20 数据，绝不修改规则配置、触发条件、动作参数、规则状态；
  复盘发现指标恶化也**绝不**自动暂停、启用、发布或回退规则；
- 统计口径完全复用 M21 `stats.py`（成功率分母 = 已完成运行，重试率分母 = 窗口内
  运行总数，关联覆盖率分子分母同 cohort，转化按 conversion_event_id 在单一归因
  模型内去重），保证实施前后可比较；
- 前后窗口按规则版本隔离：实施前窗口只统计原版本，实施后窗口只统计实施后版本，
  不同规则版本、不同归因模型绝不混合；
- 样本不足输出 `insufficient_data`，无法计算输出 `not_computable` 并给出原因，
  绝不为了显示"优化成功"强行计算；结论是客观指标观察，不是因果结论；
- 快照追加式写入，不覆盖历史；同一 (implementation, 前窗口, 后窗口) 幂等。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.automation_diagnostics.stats import (
    collect_linkage_stats,
    collect_run_stats,
    collect_task_stats,
)
from app.models.automation_diagnostics import AutomationDiagnostic
from app.models.automation_optimization import AutomationOptimizationComparison
from app.models.growth_automation import GrowthAutomationRun
from app.models.tracking import ATTRIBUTION_MODELS
from app.automation_optimization.implementations import resolve_windows

# 复盘阈值（默认值；可按调用覆盖已知键）
REVIEW_THRESHOLDS: dict[str, Any] = {
    "min_runs": 5,
    "min_conversion_sample": 3,
    "task_long_unfinished_days": 7,
    "improved_rate_delta": 0.05,   # 比率改善阈值（绝对值，个百分点）
    "degraded_rate_delta": 0.05,   # 比率恶化阈值（绝对值，个百分点）
    "improved_count_ratio": 0.2,   # 计数改善阈值（相对变化比例）
    "degraded_count_ratio": 0.2,   # 计数恶化阈值（相对变化比例）
}
OVERRIDABLE_REVIEW_THRESHOLD_KEYS = set(REVIEW_THRESHOLDS.keys())

# 复盘指标定义及分母（固化，保证实施前后口径一致、可解释）
METRIC_DEFINITIONS: dict[str, dict[str, dict[str, str]]] = {
    "execution_reliability": {
        "run_total": {"unit": "count", "denominator": "无（窗口内该规则版本运行总数）"},
        "succeeded": {"unit": "count", "denominator": "无"},
        "failed": {"unit": "count", "denominator": "无"},
        "success_rate": {"unit": "ratio", "denominator": "已完成运行（succeeded+failed+cancelled）"},
        "failure_rate": {"unit": "ratio", "denominator": "已完成运行（succeeded+failed+cancelled）"},
        "retry_rate": {"unit": "ratio", "denominator": "窗口内运行总数"},
    },
    "task_performance": {
        "task_total": {"unit": "count", "denominator": "无（可归因任务，run.execution_task_id 显式外键或稳定外部引用）"},
        "completed": {"unit": "count", "denominator": "无"},
        "cancelled": {"unit": "count", "denominator": "无"},
        "open": {"unit": "count", "denominator": "无"},
        "completion_rate": {"unit": "ratio", "denominator": "已完成任务 + 已取消任务"},
        "long_unfinished_count": {"unit": "count", "denominator": "无（全部未关闭任务，不受窗口起点限制）"},
    },
    "business_linkage": {
        "linkage_coverage": {"unit": "ratio", "denominator": "窗口内该规则版本运行总数（同 cohort）"},
        "linked_runs": {"unit": "count", "denominator": "无"},
        "attributable_conversions": {"unit": "count", "denominator": "无（按 conversion_event_id 在单一归因模型内去重）"},
        "unattributed_conversions": {"unit": "count", "denominator": "无"},
    },
    "data_quality": {
        "sample_sufficiency": {"unit": "flag", "denominator": "无（前后样本是否均达到 min_runs）"},
        "linkage_completeness": {"unit": "ratio", "denominator": "关联记录总数（按归因模型）"},
        "version_consistency": {"unit": "flag", "denominator": "无（窗口内运行是否全部为指定版本）"},
        "window_complete": {"unit": "flag", "denominator": "无（窗口是否已全部过去）"},
        "evidence_valid": {"unit": "flag", "denominator": "无（证据版本快照是否仍存在）"},
    },
}

COMPARISON_STATUS_LABELS: dict[str, str] = {
    "pending_review": "等待人工复核",
    "improved": "指标改善（客观观察）",
    "unchanged": "无明显变化（客观观察）",
    "degraded": "指标恶化（客观观察）",
    "insufficient_data": "数据不足（不做好坏结论）",
    "not_computable": "不可计算",
}

# 每个指标方向的改善/恶化语义（True 表示越大越好）
HIGHER_IS_BETTER: dict[str, bool] = {
    "success_rate": True,
    "failure_rate": False,
    "retry_rate": False,
    "completion_rate": True,
    "long_unfinished_count": False,
    "linkage_coverage": True,
    "linked_runs": True,
    "attributable_conversions": True,
    "unattributed_conversions": False,
}

# 计数型指标（按相对变化判定）
COUNT_METRICS = {
    "run_total",
    "succeeded",
    "failed",
    "task_total",
    "completed",
    "cancelled",
    "open",
    "long_unfinished_count",
    "linked_runs",
    "attributable_conversions",
    "unattributed_conversions",
}

# 参与方向对比的指标（其余为分布类明细，只做展示不参与方向判定）
COMPARABLE_METRICS = {
    "execution_reliability": ("run_total", "succeeded", "failed", "success_rate", "failure_rate", "retry_rate"),
    "task_performance": (
        "task_total",
        "completed",
        "cancelled",
        "open",
        "completion_rate",
        "long_unfinished_count",
    ),
    "business_linkage": (
        "linkage_coverage",
        "linked_runs",
        "attributable_conversions",
        "unattributed_conversions",
    ),
}


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def merge_thresholds(overrides: dict[str, Any] | None) -> dict[str, Any]:
    thresholds = dict(REVIEW_THRESHOLDS)
    for key, value in (overrides or {}).items():
        if key not in OVERRIDABLE_REVIEW_THRESHOLD_KEYS:
            _raise(422, "UNKNOWN_THRESHOLD", f"未知复盘阈值配置项：{key}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            _raise(422, "INVALID_THRESHOLD_VALUE", f"阈值 {key} 必须为数值")
        thresholds[key] = value
    return thresholds


def _ratio(num: int | None, den: int | None) -> float | None:
    if not den:
        return None
    return round(float(num or 0) / float(den), 4)


def _window_complete(end: datetime, now: datetime) -> bool:
    return end <= now


def _collect_dimension(
    db: Session,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    rule_version: int,
    start: datetime,
    end: datetime,
    now: datetime,
    thresholds: dict[str, Any],
) -> dict[str, Any]:
    """采集单版本单窗口的四类指标（与 M21 统计口径一致）。"""
    run_stats = collect_run_stats(db, brand_id, rule_id, rule_version, start, end)
    task_stats = collect_task_stats(
        db, brand_id, rule_id, rule_version, start, end, now, thresholds
    )
    linkage_stats = collect_linkage_stats(
        db, brand_id, rule_id, rule_version, start, end, thresholds
    )
    # 版本一致性：窗口内运行是否全部为该版本（真实查询，不与其它版本混合）
    version_rows = db.execute(
        select(GrowthAutomationRun.rule_version, func.count())
        .where(
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.rule_id == rule_id,
            GrowthAutomationRun.created_at >= start,
            GrowthAutomationRun.created_at < end,
        )
        .group_by(GrowthAutomationRun.rule_version)
    ).all()
    version_counts = {int(v): int(c) for v, c in version_rows}

    per_model: dict[str, dict[str, Any]] = {}
    for model in ATTRIBUTION_MODELS:
        model_stats = linkage_stats["per_model"][model]
        per_model[model] = {
            "run_total": run_stats["run_total"],
            "linked_runs": model_stats["linked_runs"],
            "linkage_coverage": model_stats["linkage_coverage"],
            "attributable_conversions": model_stats["attributable_conversions"],
            "unattributed_conversions": model_stats["unattributed_conversions"],
            "total_conversions": model_stats["total_conversions"],
            "total_links": model_stats["total_links"],
            "evidence_completeness": model_stats["evidence_completeness"],
        }

    return {
        "execution_reliability": {
            "run_total": run_stats["run_total"],
            "succeeded": run_stats["succeeded"],
            "failed": run_stats["failed"],
            "cancelled": run_stats["cancelled"],
            "completed": run_stats["completed"],
            "success_rate": run_stats["success_rate"],
            "failure_rate": run_stats["failure_rate"],
            "retry_total": run_stats["retry_total"],
            "retried_runs": run_stats["retried_runs"],
            "retry_rate": run_stats["retry_rate"],
            "failure_classes": run_stats["failure_classes"],
        },
        "task_performance": {
            "task_total": task_stats["task_total"],
            "completed": task_stats["completed"],
            "cancelled": task_stats["cancelled"],
            "open": task_stats["open"],
            "completion_rate": task_stats["completion_rate"],
            "long_unfinished_count": task_stats["long_unfinished_count"],
            "status_counts": task_stats["status_counts"],
        },
        "business_linkage": {
            "per_model": per_model,
            "models": list(ATTRIBUTION_MODELS),
            "run_total": run_stats["run_total"],
        },
        "data_quality": {
            "version_counts": {str(k): v for k, v in version_counts.items()},
            "version_consistent": set(version_counts.keys()) <= {rule_version},
        },
        "records": {
            "run_ids": [str(x) for x in _run_ids(db, brand_id, rule_id, rule_version, start, end)],
            "task_ids": task_stats["task_ids"],
        },
    }


def _run_ids(
    db: Session,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    rule_version: int,
    start: datetime,
    end: datetime,
) -> list[uuid.UUID]:
    return list(
        db.scalars(
            select(GrowthAutomationRun.id).where(
                GrowthAutomationRun.brand_id == brand_id,
                GrowthAutomationRun.rule_id == rule_id,
                GrowthAutomationRun.rule_version == rule_version,
                GrowthAutomationRun.created_at >= start,
                GrowthAutomationRun.created_at < end,
            )
        ).all()
    )


def _compare_metric(
    metric: str, before: float | int | None, after: float | int | None, thresholds: dict[str, Any]
) -> dict[str, Any]:
    """对比单个指标（客观观察：改善/恶化/无明显变化）。"""
    if before is None or after is None:
        return {"before": before, "after": after, "direction": "not_computable"}
    delta = float(after) - float(before)
    if metric in COUNT_METRICS:
        base = float(before)
        ratio = None if base == 0 else abs(delta) / base
        if base == 0 and float(after) > 0:
            # 基数为零、实施后有产出：方向由指标语义决定（如失败数从 0 增加为恶化）
            direction = "improved" if HIGHER_IS_BETTER.get(metric, True) else "degraded"
        elif ratio is None or ratio < float(thresholds["improved_count_ratio"]):
            direction = "unchanged"
        elif HIGHER_IS_BETTER.get(metric, True):
            direction = "improved" if delta > 0 else "degraded"
        else:
            direction = "improved" if delta < 0 else "degraded"
        return {"before": before, "after": after, "delta": round(delta, 4), "direction": direction}

    higher_better = HIGHER_IS_BETTER.get(metric, True)
    if abs(delta) < float(thresholds["improved_rate_delta"]):
        direction = "unchanged"
    elif (delta > 0) == higher_better:
        direction = "improved"
    else:
        direction = "degraded"
    return {"before": before, "after": after, "delta": round(delta, 4), "direction": direction}


def _collect_not_computable_reasons(
    before: dict[str, Any],
    after: dict[str, Any],
    implemented_at: datetime,
    after_start: datetime,
    after_end: datetime,
    now: datetime,
    version_consistent: bool,
    threshold_ok: bool,
) -> dict[str, str]:
    """不可计算原因（按维度 + 按归因模型）。"""
    reasons: dict[str, str] = {}
    if after_start < implemented_at:
        reasons["after_window"] = (
            "实施后窗口起点早于实施时间，无法区分实施前后，前后指标不可比较"
        )
    if after["execution_reliability"]["run_total"] == 0:
        reasons["business_linkage"] = "实施后窗口内没有该规则版本的运行实例，业务关联表现不可计算"
    if before["execution_reliability"]["run_total"] == 0:
        reasons["baseline_runs"] = "实施前窗口内没有该规则版本的运行实例，前后无法比较"
    if not version_consistent:
        reasons["version_consistency"] = (
            "实施后窗口内存在其它规则版本的运行实例，前后统计不可比较（口径不一致），不做结论"
        )
    if not threshold_ok:
        reasons["sample_size"] = "实施前或实施后窗口运行样本不足，数据不足，不做好坏结论"
    return reasons


def _judge_status(
    before: dict[str, Any],
    after: dict[str, Any],
    threshold_ok: bool,
    reasons: dict[str, str],
    version_consistent: bool,
    comparisons: dict[str, Any],
    linkage_comparisons: dict[str, dict[str, Any]] | None = None,
) -> tuple[str, str, str | None]:
    """判定复盘状态（客观观察，非因果结论）。返回 (status, conclusion, insufficiency_reason)。"""
    if not version_consistent:
        return (
            "not_computable",
            "实施后窗口内存在其它规则版本的运行实例，前后统计不可比较（口径不一致），不做结论。",
            "实施后窗口内存在其它规则版本的运行实例",
        )
    if reasons:
        return (
            "insufficient_data",
            "数据不足，本次不做优化成功/失败结论：" + "；".join(reasons.values()),
            "；".join(reasons.values()),
        )
    if not threshold_ok:
        return (
            "insufficient_data",
            "实施前或实施后窗口运行样本不足，数据不足，不做好坏结论。",
            "实施前或实施后窗口运行样本不足",
        )

    directions = [
        value.get("direction")
        for key in ("execution_reliability", "task_performance")
        for value in comparisons.get(key, {}).values()
        if isinstance(value, dict)
    ]
    # 业务关联按归因模型独立统计方向（不同归因模型不混合计算）
    per_model_directions = {
        model: [v.get("direction") for v in values.values() if isinstance(v, dict)]
        for model, values in (linkage_comparisons or {}).items()
    }
    model_improved = sum(1 for d in per_model_directions.values() if d.count("improved") and not d.count("degraded"))
    model_degraded = sum(1 for d in per_model_directions.values() if d.count("degraded") and not d.count("improved"))
    improved = directions.count("improved") + model_improved
    degraded = directions.count("degraded") + model_degraded
    mixed = directions.count("improved") and directions.count("degraded")
    if improved and not degraded and not mixed:
        return (
            "pending_review",
            f"客观观察：{improved} 项指标改善、0 项恶化（相关关系不等于因果关系，需人工复核）。",
            None,
        )
    if degraded and not improved and not mixed:
        return (
            "pending_review",
            f"客观观察：{degraded} 项指标恶化、0 项改善（相关关系不等于因果关系，需人工复核）。",
            None,
        )
    if improved or degraded:
        return (
            "pending_review",
            f"客观观察：{improved} 项改善、{degraded} 项恶化，指标方向不一致，需人工复核"
            "（相关关系不等于因果关系）。",
            None,
        )
    return ("unchanged", "客观观察：主要指标前后无明显变化。", None)


def build_comparison(
    db: Session,
    brand_id: uuid.UUID,
    implementation: Any,
    *,
    thresholds_override: dict[str, Any] | None,
    created_by: str,
    window_override: dict[str, Any] | None = None,
) -> tuple[AutomationOptimizationComparison, bool]:
    """生成实施前后复盘快照（幂等，不覆盖历史）。返回 (快照, 是否新建)。

    window_override 允许有权限的用户调整本次复盘的统计窗口（等长、不重叠），
    调整后的快照追加为新记录，既有快照不被覆盖。
    """
    thresholds = merge_thresholds(thresholds_override)

    base_start = implementation.baseline_window_start
    base_end = implementation.baseline_window_end
    after_start = implementation.after_window_start
    after_end = implementation.after_window_end
    if window_override:
        base_start, base_end, after_start, after_end = resolve_windows(
            implementation.implemented_at,
            int(implementation.offset_minutes),
            int(implementation.observation_days),
            window_override.get("baseline_window_start"),
            window_override.get("baseline_window_end"),
            window_override.get("after_window_start"),
            window_override.get("after_window_end"),
        )

    existing = db.scalar(
        select(AutomationOptimizationComparison).where(
            AutomationOptimizationComparison.implementation_id == implementation.id,
            AutomationOptimizationComparison.baseline_window_start == base_start,
            AutomationOptimizationComparison.baseline_window_end == base_end,
            AutomationOptimizationComparison.after_window_start == after_start,
            AutomationOptimizationComparison.after_window_end == after_end,
        )
    )
    if existing is not None:
        return existing, False

    now = datetime.now(timezone.utc)
    before = _collect_dimension(
        db,
        brand_id,
        implementation.rule_id,
        implementation.original_rule_version,
        base_start,
        base_end,
        now,
        thresholds,
    )
    after = _collect_dimension(
        db,
        brand_id,
        implementation.rule_id,
        implementation.implemented_rule_version,
        after_start,
        after_end,
        now,
        thresholds,
    )

    # 证据有效性：前后版本快照是否存在（失效则标记）
    version_evidence = implementation.version_evidence or {}
    evidence_valid = bool(
        version_evidence.get("original_version_row_id") and version_evidence.get("target_version_row_id")
    )

    threshold_ok = (
        before["execution_reliability"]["run_total"] >= int(thresholds["min_runs"])
        and after["execution_reliability"]["run_total"] >= int(thresholds["min_runs"])
    )
    reasons = _collect_not_computable_reasons(
        before,
        after,
        implementation.implemented_at,
        after_start,
        after_end,
        now,
        after["data_quality"]["version_consistent"],
        threshold_ok,
    )

    # 指标对比（执行可靠性 + 任务表现；业务关联按模型隔离，不做混合比较）
    comparisons: dict[str, dict[str, Any]] = {}
    for dimension in ("execution_reliability", "task_performance"):
        comparisons[dimension] = {}
        for metric in COMPARABLE_METRICS[dimension]:
            comparisons[dimension][metric] = _compare_metric(
                metric,
                before[dimension].get(metric),
                after[dimension].get(metric),
                thresholds,
            )

    # 业务关联：按归因模型独立对比（不混合模型）
    linkage_comparisons: dict[str, dict[str, Any]] = {}
    for model in ATTRIBUTION_MODELS:
        b = before["business_linkage"]["per_model"][model]
        a = after["business_linkage"]["per_model"][model]
        linkage_comparisons[model] = {
            metric: _compare_metric(metric, b.get(metric), a.get(metric), thresholds)
            for metric in COMPARABLE_METRICS["business_linkage"]
        }

    status, conclusion, insufficiency_reason = _judge_status(
        before,
        after,
        threshold_ok,
        reasons,
        after["data_quality"]["version_consistent"],
        comparisons,
        linkage_comparisons,
    )

    metrics = {
        "execution_reliability": {
            "before": before["execution_reliability"],
            "after": after["execution_reliability"],
            "comparisons": comparisons["execution_reliability"],
        },
        "task_performance": {
            "before": before["task_performance"],
            "after": after["task_performance"],
            "comparisons": comparisons["task_performance"],
        },
        "business_linkage": {
            "before": before["business_linkage"],
            "after": after["business_linkage"],
            "comparisons": linkage_comparisons,
        },
        "data_quality": {
            "sample_sufficiency": {
                "before": before["execution_reliability"]["run_total"] >= int(thresholds["min_runs"]),
                "after": after["execution_reliability"]["run_total"] >= int(thresholds["min_runs"]),
            },
            "linkage_completeness": {
                "before": {
                    m: before["business_linkage"]["per_model"][m]["evidence_completeness"]
                    for m in ATTRIBUTION_MODELS
                },
                "after": {
                    m: after["business_linkage"]["per_model"][m]["evidence_completeness"]
                    for m in ATTRIBUTION_MODELS
                },
            },
            "version_consistency": {
                "before": before["data_quality"]["version_consistent"],
                "after": after["data_quality"]["version_consistent"],
                "before_versions": before["data_quality"]["version_counts"],
                "after_versions": after["data_quality"]["version_counts"],
            },
            "evidence_valid": {"before": evidence_valid, "after": evidence_valid},
            "window_complete": {
                "before": _window_complete(base_end, now),
                "after": _window_complete(after_end, now),
            },
        },
    }

    sample_sizes = {
        "execution_reliability": {
            "before_runs": before["execution_reliability"]["run_total"],
            "after_runs": after["execution_reliability"]["run_total"],
        },
        "task_performance": {
            "before_tasks": before["task_performance"]["task_total"],
            "after_tasks": after["task_performance"]["task_total"],
        },
        "business_linkage": {
            model: {
                "before_linked_runs": before["business_linkage"]["per_model"][model]["linked_runs"],
                "after_linked_runs": after["business_linkage"]["per_model"][model]["linked_runs"],
            }
            for model in ATTRIBUTION_MODELS
        },
    }
    linked_record_ids = {
        "before": before["records"],
        "after": after["records"],
        "before_run_ids": before["records"]["run_ids"],
        "after_run_ids": after["records"]["run_ids"],
        "before_task_ids": before["records"]["task_ids"],
        "after_task_ids": after["records"]["task_ids"],
    }
    data_sufficiency = "insufficient" if status in ("insufficient_data", "not_computable") else "sufficient"

    row = AutomationOptimizationComparison(
        brand_id=brand_id,
        implementation_id=implementation.id,
        recommendation_id=implementation.recommendation_id,
        diagnostic_id=implementation.diagnostic_id,
        rule_id=implementation.rule_id,
        diagnosis_type=implementation.diagnosis_type,
        original_rule_version=implementation.original_rule_version,
        implemented_rule_version=implementation.implemented_rule_version,
        baseline_window_start=base_start,
        baseline_window_end=base_end,
        after_window_start=after_start,
        after_window_end=after_end,
        offset_minutes=implementation.offset_minutes,
        metric_definitions=METRIC_DEFINITIONS,
        metrics=metrics,
        sample_sizes=sample_sizes,
        data_sufficiency=data_sufficiency,
        insufficiency_reason=insufficiency_reason,
        linked_record_ids=linked_record_ids,
        not_computable_reasons=reasons,
        comparison_status=status,
        conclusion=conclusion,
        thresholds=thresholds,
        created_by=created_by,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(AutomationOptimizationComparison).where(
                AutomationOptimizationComparison.implementation_id == implementation.id,
                AutomationOptimizationComparison.baseline_window_start == implementation.baseline_window_start,
                AutomationOptimizationComparison.baseline_window_end == implementation.baseline_window_end,
                AutomationOptimizationComparison.after_window_start == implementation.after_window_start,
                AutomationOptimizationComparison.after_window_end == implementation.after_window_end,
            )
        )
        if existing is not None:
            return existing, False
        _raise(409, "COMPARISON_CONFLICT", "复盘快照创建冲突，请重试")
    return row, True
