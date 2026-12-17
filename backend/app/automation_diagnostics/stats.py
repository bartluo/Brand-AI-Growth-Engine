"""P4-M21 自动化规则效果诊断统计服务（只读统计，可解释阈值驱动）。

边界（必须遵守）：
- 本模块只读 M17-M20 数据，绝不修改规则配置、触发条件、动作参数、规则状态；
- 诊断必须基于真实证据：样本不足输出 `insufficient_data`，无法计算输出
  `not_computable` 并给出明确原因，绝不强行给出好坏结论；
- 不同规则、不同规则版本、不同归因模型一律隔离，不得混合；
- 同一转化（conversion_event_id）在单一归因模型内去重，绝不重复计数；
- 任务完成数量 ≠ 业务转化数量；关联覆盖率 ≠ 转化率；关联存在 ≠ 因果关系；
- 成功率/失败率/重试率分母必须明确：成功率分母 = 已完成运行实例
  （succeeded + failed + cancelled）；失败率分母同成功率；重试率分母 = 窗口内运行总数；
- 统计窗口与阈值均可配置，默认值集中定义并明确说明。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import String, Select, and_, case, func, literal, or_, select
from sqlalchemy.orm import Session

from app.automation_conversion.analytics import _rate
from app.growth_automation.analytics import MAX_WINDOW_DAYS
from app.models.automation_conversion import AutomationConversionLink
from app.models.growth_automation import GrowthAutomationRun
from app.models.growth_execution import GrowthExecutionTask
from app.growth_execution import rules as execution_rules
from app.models.tracking import (
    ATTRIBUTION_MODELS,
    ConversionAttribution,
    TrackingEvent,
)

# 已结束运行（成功率分母）
COMPLETED_RUN_STATUSES = ("succeeded", "failed", "cancelled")
# 失败类状态
FAILED_RUN_STATUSES = ("failed", "manual_review")
# 可重试失败分类（动作/外部依赖异常）
TRANSIENT_FAILURE_CLASSES = ("transient", "exhausted")

# ============================================================
# 诊断阈值（集中配置，默认值明确说明；可按品牌/调用覆盖）
# ============================================================
# 说明：
# - min_runs：执行可靠性/任务表现/业务关联所需的最少运行样本数，不足则输出
#   insufficient_data，不做好坏结论；
# - failure_rate_high：失败率 ≥ 该值判定执行可靠性异常（分母为已完成运行）；
# - failure_rate_uplift：近期失败率比上一等长基准期高出 ≥ 该百分点判定明显恶化
#   （两期样本均需 ≥ min_runs）；
# - retry_rate_high：重试率 ≥ 该值判定重试异常（分母为窗口内运行总数）；
# - consecutive_failures：窗口内失败数 ≥ 该值且零成功判定持续失败；
# - failure_class_top1_ratio：单一失败原因占比 ≥ 该值判定失败原因集中；
# - no_task_min_runs：窗口内运行数 ≥ 该值且可归因任务产出为 0 时提示无任务产出；
# - task_completion_low：任务完成率 < 该值判定任务完成偏低（分母为已完成+已取消）；
# - task_long_unfinished_days：任务创建超过该天数仍未关闭判定长期未完成；
# - linkage_coverage_low：运行关联覆盖率 < 该值判定关联覆盖率低（不是转化率）；
# - no_conversion_min_runs：窗口内运行数 ≥ 该值且无可归因转化时提示缺转化证据；
# - min_conversion_sample：转化侧最少样本，不足则业务关联维度输出 insufficient_data。
DIAGNOSTIC_THRESHOLDS: dict[str, Any] = {
    "min_runs": 5,
    "failure_rate_high": 0.3,
    "failure_rate_uplift": 0.2,
    "retry_rate_high": 0.3,
    "consecutive_failures": 3,
    "failure_class_top1_ratio": 0.7,
    "no_task_min_runs": 10,
    "task_completion_low": 0.3,
    "task_long_unfinished_days": 7,
    "linkage_coverage_low": 0.3,
    "no_conversion_min_runs": 10,
    "min_conversion_sample": 3,
}

# 默认诊断回看窗口（天）
DEFAULT_DIAGNOSIS_WINDOW_DAYS = 14
# 允许覆盖的阈值键（防止任意字段注入）
OVERRIDABLE_THRESHOLD_KEYS = set(DIAGNOSTIC_THRESHOLDS.keys())


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def _resolve_brand(auth: Any, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        _raise(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def merge_thresholds(overrides: dict[str, Any] | None) -> dict[str, Any]:
    """合并阈值覆盖（只接受已知键与数值类型，未知键忽略）。"""
    thresholds = dict(DIAGNOSTIC_THRESHOLDS)
    if not overrides:
        return thresholds
    for key, value in overrides.items():
        if key not in OVERRIDABLE_THRESHOLD_KEYS:
            _raise(422, "UNKNOWN_THRESHOLD", f"未知阈值配置项：{key}")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            _raise(422, "INVALID_THRESHOLD_VALUE", f"阈值 {key} 必须为数值")
        thresholds[key] = value
    return thresholds


def resolve_diagnosis_window(
    date_from: datetime | None,
    date_to: datetime | None,
    offset_minutes: int,
    window_days: int | None,
) -> tuple[datetime, datetime, int]:
    """解析诊断统计窗口（默认最近 DEFAULT_DIAGNOSIS_WINDOW_DAYS 天）。"""
    if window_days is not None and (window_days < 1 or window_days > MAX_WINDOW_DAYS):
        _raise(422, "INVALID_WINDOW_DAYS", f"诊断回看天数必须在 1 ~ {MAX_WINDOW_DAYS} 之间")
    if offset_minutes < -720 or offset_minutes > 840:
        _raise(422, "INVALID_TIMEZONE_OFFSET", "时区偏移超出允许范围（-720 ~ 840 分钟）")

    tz = timezone(timedelta(minutes=offset_minutes))
    now_local = datetime.now(timezone.utc).astimezone(tz)

    def _align(value: datetime) -> datetime:
        if value.tzinfo is None:
            value = value.replace(tzinfo=tz)
        return value.astimezone(timezone.utc)

    if date_to is None:
        end_local = now_local.replace(hour=23, minute=59, second=59, microsecond=999999)
        end = end_local.astimezone(timezone.utc)
    else:
        end = _align(date_to)

    if date_from is None:
        days = window_days or DEFAULT_DIAGNOSIS_WINDOW_DAYS
        start_local = (now_local - timedelta(days=days)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        start = start_local.astimezone(timezone.utc)
    else:
        start = _align(date_from)

    if end <= start:
        _raise(422, "INVALID_TIME_RANGE", "结束时间必须晚于开始时间")
    if (end - start) > timedelta(days=MAX_WINDOW_DAYS):
        _raise(422, "TIME_RANGE_TOO_LARGE", f"统计时间跨度不得超过 {MAX_WINDOW_DAYS} 天")
    return start, end, offset_minutes


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _local(value: datetime | None, offset_minutes: int) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone(timedelta(minutes=offset_minutes))).isoformat()


# ============================================================
# 单规则统计采集（真实数据库查询）
# ============================================================


def _run_filters(
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    rule_version: int,
    start: datetime,
    end: datetime,
) -> list[Any]:
    return [
        GrowthAutomationRun.brand_id == brand_id,
        GrowthAutomationRun.rule_id == rule_id,
        GrowthAutomationRun.rule_version == rule_version,
        GrowthAutomationRun.created_at >= start,
        GrowthAutomationRun.created_at < end,
    ]


def collect_run_stats(
    db: Session,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    rule_version: int,
    start: datetime,
    end: datetime,
) -> dict[str, Any]:
    """窗口内该规则指定版本的运行实例统计（真实数据）。"""
    run_filters = _run_filters(brand_id, rule_id, rule_version, start, end)
    rows = db.execute(
        select(
            func.count().label("run_total"),
            func.sum(case((GrowthAutomationRun.status == "succeeded", 1), else_=0)).label("succeeded"),
            func.sum(case((GrowthAutomationRun.status == "failed", 1), else_=0)).label("failed"),
            func.sum(case((GrowthAutomationRun.status == "manual_review", 1), else_=0)).label("manual"),
            func.sum(case((GrowthAutomationRun.status == "cancelled", 1), else_=0)).label("cancelled"),
            func.sum(case((GrowthAutomationRun.status == "waiting", 1), else_=0)).label("waiting"),
            func.coalesce(func.sum(GrowthAutomationRun.retry_count), 0).label("retry_total"),
            func.sum(case((GrowthAutomationRun.retry_count > 0, 1), else_=0)).label("retried_runs"),
            func.max(GrowthAutomationRun.created_at).label("last_run_at"),
            func.max(GrowthAutomationRun.finished_at).label("last_finished_at"),
        )
        .where(*run_filters)
    ).one()

    run_total = int(rows.run_total or 0)
    succeeded = int(rows.succeeded or 0)
    failed = int(rows.failed or 0)
    manual = int(rows.manual or 0)
    cancelled = int(rows.cancelled or 0)
    waiting = int(rows.waiting or 0)
    completed = succeeded + failed + cancelled
    retry_total = int(rows.retry_total or 0)
    retried_runs = int(rows.retried_runs or 0)

    # 失败原因分布（failure_class 聚合，集中度）
    class_rows = db.execute(
        select(GrowthAutomationRun.failure_class, func.count())
        .where(*run_filters, GrowthAutomationRun.status.in_(FAILED_RUN_STATUSES))
        .group_by(GrowthAutomationRun.failure_class)
    ).all()
    failure_classes = {
        str(row[0] or "UNCLASSIFIED"): int(row[1]) for row in class_rows
    }

    return {
        "run_total": run_total,
        "succeeded": succeeded,
        "failed": failed,
        "manual_review": manual,
        "cancelled": cancelled,
        "waiting": waiting,
        "completed": completed,
        "success_rate": _rate(succeeded, completed),
        "failure_rate": _rate(failed, completed),
        "retry_total": retry_total,
        "retried_runs": retried_runs,
        "retry_rate": _rate(retried_runs, run_total),
        "last_run_at": rows.last_run_at,
        "last_finished_at": rows.last_finished_at,
        "failure_classes": failure_classes,
    }


def collect_baseline_run_stats(
    db: Session,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    rule_version: int,
    start: datetime,
    end: datetime,
) -> dict[str, Any]:
    """紧邻窗口前一等长基准期的运行统计（用于失败率抬升比较）。"""
    span = end - start
    baseline_start = start - span
    baseline_end = start
    stats = collect_run_stats(db, brand_id, rule_id, rule_version, baseline_start, baseline_end)
    stats["baseline_window"] = {"start": _iso(baseline_start), "end": _iso(baseline_end)}
    return stats


def _attributable_task_stmt(
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    rule_version: int,
    start: datetime,
    end: datetime,
) -> Select[Any]:
    """可归因自动化任务（M17 稳定外部引用 + 显式外键），只归因到该规则。

    与 M19 `_attributable_task_stmt` 口径一致：只使用
    `run.execution_task_id` 显式外键与 `auto:<run_id>:...` 稳定外部引用，
    绝不用标题/创建人/时间接近猜测归属。
    """
    return (
        select(GrowthExecutionTask)
        .join(
            GrowthAutomationRun,
            or_(
                GrowthAutomationRun.execution_task_id == GrowthExecutionTask.id,
                and_(
                    GrowthExecutionTask.external_reference.like(
                        func.concat(
                            literal("auto:"),
                            func.cast(GrowthAutomationRun.id, String),
                            literal(":%"),
                        )
                    ),
                    GrowthAutomationRun.brand_id == GrowthExecutionTask.brand_id,
                ),
            ),
        )
        .where(
            GrowthExecutionTask.brand_id == brand_id,
            GrowthExecutionTask.created_at >= start,
            GrowthExecutionTask.created_at < end,
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.rule_id == rule_id,
            GrowthAutomationRun.rule_version == rule_version,
        )
    )


def collect_task_stats(
    db: Session,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    rule_version: int,
    start: datetime,
    end: datetime,
    now: datetime,
    thresholds: dict[str, Any],
) -> dict[str, Any]:
    """窗口内该规则指定版本的可归因任务表现（真实数据）。"""
    task_sub = _attributable_task_stmt(brand_id, rule_id, rule_version, start, end).subquery()
    rows = db.execute(
        select(task_sub.c.status, func.count())
        .select_from(task_sub)
        .group_by(task_sub.c.status)
    ).all()
    status_counts = {str(status): int(count) for status, count in rows}
    task_total = sum(status_counts.values())
    completed = int(status_counts.get("completed", 0))
    cancelled = int(status_counts.get("cancelled", 0))
    open_tasks = sum(int(status_counts.get(s, 0)) for s in execution_rules.OPEN_TASK_STATUSES)
    pending = int(status_counts.get("pending", 0)) + int(status_counts.get("assigned", 0))
    in_progress = int(status_counts.get("in_progress", 0))
    blocked = int(status_counts.get("blocked", 0))
    review_required = int(status_counts.get("review_required", 0))

    # 长期未完成：已创建超过 task_long_unfinished_days 天且仍未关闭。
    # 积压类问题不限于统计窗口（窗口内无新任务的旧积压同样需要诊断），
    # 因此这里对全部未关闭任务取数，时间范围放宽到窗口起点之前。
    backlog_sub = _attributable_task_stmt(
        brand_id, rule_id, rule_version, datetime.min.replace(tzinfo=timezone.utc), end
    ).subquery()
    unfinished_cutoff = now - timedelta(days=int(thresholds["task_long_unfinished_days"]))
    long_unfinished_ids = db.execute(
        select(backlog_sub.c.id)
        .select_from(backlog_sub)
        .where(
            backlog_sub.c.status.in_(execution_rules.OPEN_TASK_STATUSES),
            backlog_sub.c.created_at < unfinished_cutoff,
        )
    ).scalars().all()
    task_ids = db.execute(select(task_sub.c.id).select_from(task_sub)).scalars().all()

    return {
        "task_total": task_total,
        "status_counts": status_counts,
        "completed": completed,
        "cancelled": cancelled,
        "open": open_tasks,
        "pending": pending,
        "in_progress": in_progress,
        "blocked": blocked,
        "review_required": review_required,
        "completion_rate": _rate(completed, completed + cancelled),
        "long_unfinished_count": len(long_unfinished_ids),
        "long_unfinished_task_ids": [str(tid) for tid in long_unfinished_ids],
        "task_ids": [str(tid) for tid in task_ids],
    }


def _model_links_for_version(
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    rule_version: int,
    start: datetime,
    end: datetime,
    attribution_model: str,
) -> Select[Any]:
    """窗口内（按转化事件时间）、指定归因模型、该规则指定版本的关联记录。"""
    return (
        select(AutomationConversionLink)
        .join(
            ConversionAttribution,
            ConversionAttribution.id == AutomationConversionLink.conversion_attribution_id,
        )
        .join(
            TrackingEvent,
            TrackingEvent.id == AutomationConversionLink.conversion_event_id,
        )
        .join(
            GrowthAutomationRun,
            GrowthAutomationRun.id == AutomationConversionLink.automation_run_id,
        )
        .where(
            AutomationConversionLink.brand_id == brand_id,
            ConversionAttribution.attribution_model == attribution_model,
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.rule_id == rule_id,
            GrowthAutomationRun.rule_version == rule_version,
            TrackingEvent.event_time >= start,
            TrackingEvent.event_time < end,
        )
    )


def _linked_run_ids_for_version(
    db: Session,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    rule_version: int,
    start: datetime,
    end: datetime,
    attribution_model: str,
) -> set[uuid.UUID]:
    """窗口内（按 run.created_at cohort）该规则指定版本存在关联的运行 id 集合。

    与 M20 口径一致：只按运行创建时间确定 cohort，join 归因仅用于取当前模型，
    不按转化事件时间过滤，分子严格是分母（同版本窗口内运行）的子集。
    """
    stmt = (
        select(AutomationConversionLink.automation_run_id)
        .join(
            ConversionAttribution,
            ConversionAttribution.id == AutomationConversionLink.conversion_attribution_id,
        )
        .join(
            GrowthAutomationRun,
            GrowthAutomationRun.id == AutomationConversionLink.automation_run_id,
        )
        .where(
            AutomationConversionLink.brand_id == brand_id,
            ConversionAttribution.attribution_model == attribution_model,
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.rule_id == rule_id,
            GrowthAutomationRun.rule_version == rule_version,
            GrowthAutomationRun.created_at >= start,
            GrowthAutomationRun.created_at < end,
        )
    )
    return set(db.execute(stmt.distinct()).scalars().all())


def collect_linkage_stats(
    db: Session,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    rule_version: int,
    start: datetime,
    end: datetime,
    thresholds: dict[str, Any],
) -> dict[str, Any]:
    """按归因模型分别统计业务关联表现（M20 显式证据，绝不混合模型）。

    口径与 M20 分析完全一致：
    - 运行侧（run cohort）：按 growth_automation_runs.created_at 确定窗口，
      仅统计该规则指定版本；
    - 转化侧：按 tracking_events.event_time 确定窗口；
    - 关联覆盖率 = 有可证明关联的运行数 / 窗口内运行总数（不是转化率）；
    - 可归因转化数按 conversion_event_id 去重（单一模型内）。
    """
    per_model: dict[str, dict[str, Any]] = {}
    for model in ATTRIBUTION_MODELS:
        run_total = int(
            db.scalar(
                select(func.count()).select_from(GrowthAutomationRun).where(
                    *_run_filters(brand_id, rule_id, rule_version, start, end)
                )
            )
            or 0
        )
        linked_run_ids = _linked_run_ids_for_version(
            db, brand_id, rule_id, rule_version, start, end, model
        )
        linked_runs = len(linked_run_ids)

        links_stmt = _model_links_for_version(
            brand_id, rule_id, rule_version, start, end, model
        )
        attributable_conversions = int(
            db.scalar(
                select(func.count()).select_from(
                    links_stmt.with_only_columns(
                        func.distinct(AutomationConversionLink.conversion_event_id)
                    ).subquery()
                )
            )
            or 0
        )
        total_conversions = int(
            db.scalar(
                select(func.count()).select_from(
                    select(
                        ConversionAttribution.conversion_event_id
                    )
                    .join(
                        TrackingEvent,
                        TrackingEvent.id == ConversionAttribution.conversion_event_id,
                    )
                    .where(
                        ConversionAttribution.brand_id == brand_id,
                        ConversionAttribution.attribution_model == model,
                        TrackingEvent.is_conversion.is_(True),
                        TrackingEvent.event_time >= start,
                        TrackingEvent.event_time < end,
                    )
                    .distinct()
                    .subquery()
                )
            )
            or 0
        )
        unattributed_conversions = total_conversions - attributable_conversions
        total_links = int(db.scalar(links_stmt.with_only_columns(func.count())) or 0)
        complete_links = int(
            db.scalar(
                links_stmt.where(
                    AutomationConversionLink.evidence_source != "",
                    AutomationConversionLink.evidence.isnot(None),
                ).with_only_columns(func.count())
            )
            or 0
        )
        evidence_completeness = _rate(complete_links, total_links)

        runs_with_task_output = 0
        if linked_run_ids:
            runs_with_task_output = int(
                db.scalar(
                    select(func.count())
                    .select_from(GrowthAutomationRun)
                    .where(
                        GrowthAutomationRun.brand_id == brand_id,
                        GrowthAutomationRun.rule_id == rule_id,
                        GrowthAutomationRun.rule_version == rule_version,
                        GrowthAutomationRun.id.in_(linked_run_ids),
                        GrowthAutomationRun.execution_task_id.isnot(None),
                    )
                )
                or 0
            )

        link_ids = [
            str(row.id)
            for row in db.execute(
                links_stmt.with_only_columns(AutomationConversionLink.id)
            )
        ]

        per_model[model] = {
            "run_total": run_total,
            "linked_runs": linked_runs,
            "linkage_coverage": _rate(linked_runs, run_total),
            "attributable_conversions": attributable_conversions,
            "unattributed_conversions": unattributed_conversions,
            "total_conversions": total_conversions,
            "total_links": total_links,
            "evidence_completeness": evidence_completeness,
            "runs_with_task_output": runs_with_task_output,
            "linked_run_ids": [str(rid) for rid in linked_run_ids],
            "link_ids": link_ids,
        }
    return {"per_model": per_model}
