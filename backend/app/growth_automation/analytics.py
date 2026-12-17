"""P4-M19 自动化运行观测与运营分析（只读统计服务）。

边界（必须遵守）：
- 本模块只读：不创建/修改任何 M17 运行实例、事件、回执、规则状态、暂停记录，
  也不触碰 M16 执行计划/任务状态机；
- 不自动暂停规则、不自动重试、不自动改规则状态，异常识别只输出分析结果与建议；
- 所有查询强制带 `brand_id` 过滤，跨品牌聚合一律拒绝（由 `_resolve_brand` 校验）；
- 不同业务实体的数量严格分开：事件 / 规则匹配 / 运行实例 / 动作回执 / 执行任务
  各自独立统计，绝不合并为一个指标；
- 现有数据无法可靠计算的指标返回 `null` 并给出 `unavailable_reasons`，
  不用估算数据冒充真实数据；
- 分母为零时比率返回 `None`（JSON `null`），不返回 0%；
- 时区：所有时间边界按 `timezone_offset_minutes` 换算，再以 UTC 落入数据库查询，
  分组时先换算到业务时区再截断，避免跨时区/跨月/跨年错位。

口径说明：
- 规则匹配次数 = 运行实例数（M17 `matching.process_event` 每命中一条规则即创建
  一个运行实例，`growth_automation_runs.event_id` 有索引且幂等键为
  `event_id:rule_id:rule_version`），因此二者在真实数据中一一对应；
- 事件数量来自 `growth_automation_events`，其中 `processed` 表示至少命中一条规则，
  `skipped` 表示未命中任何规则，`failed` 表示投递处理失败，`expired` 表示超时过期；
- 执行任务归因只认 `growth_execution_tasks.external_reference` 的稳定格式
  `auto:<run_id>:task` 或 `auto:<run_id>:<seq>`（由 M17 `actions.py` 写入），
  以及 `growth_automation_runs.execution_task_id` 显式外键；不使用标题/创建人/时间猜测。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import String, Select, and_, case, func, literal, or_, select
from sqlalchemy.orm import Session

from app.models.growth_automation import (
    GrowthAutomationActionReceipt,
    GrowthAutomationEvent,
    GrowthAutomationPause,
    GrowthAutomationRun,
    GrowthAutomationRunHistory,
    GrowthAutomationRule,
)
from app.models.growth_execution import GrowthExecutionTask
from app.growth_execution import rules as execution_rules

# ============================================================
# 集中配置：默认时间窗口、粒度、异常阈值
# ============================================================

# 未指定时间范围时的默认回看天数
DEFAULT_WINDOW_DAYS = 30
# 单次查询允许的最大回看天数（防止无上限全表扫描）
MAX_WINDOW_DAYS = 366
# 趋势粒度
TREND_GRANULARITIES = ("day", "week", "month")
# 趋势单次返回的最大桶数（防止超长区间拖垮接口）
MAX_TREND_BUCKETS = 370

# 运行实例终态（已结束，可计入成功率分母）
COMPLETED_RUN_STATUSES = ("succeeded", "failed", "cancelled")
# 失败类状态（计入失败数）
FAILED_RUN_STATUSES = ("failed", "manual_review")

# 失败分类的中文说明（与 M17 `state.FAILURE_CLASSES` 对应，不新增分类）
FAILURE_CLASS_LABELS: dict[str, str] = {
    "validation": "参数或前置条件不合法（不可重试）",
    "permission": "权限边界拒绝（不可重试）",
    "business": "业务规则拒绝（不可重试）",
    "transient": "可重试的临时失败",
    "exhausted": "重试次数耗尽",
}

# 失败原因类型（仅依据现有状态码与真实数据推导，不发明运行状态）
FAILURE_KINDS: dict[str, str] = {
    "business_mismatch": "业务条件不匹配（事件未命中任何规则）",
    "precondition_unsatisfied": "前置条件不满足（运行实例停在等待前置）",
    "action_failed": "动作执行失败（动作层拒绝或校验不通过）",
    "worker_error": "Worker 执行异常（缺失动作/状态流转异常）",
    "retry_exhausted": "重试耗尽",
    "manual_review": "人工接管",
    "other": "其他可识别异常",
}

# 异常识别阈值（集中配置，不散落在业务代码中）
ANOMALY_THRESHOLDS: dict[str, Any] = {
    # 统计窗口（天）
    "window_days": 14,
    # 判定所需的最少运行样本数（不足则不出异常结论）
    "min_runs": 5,
    # 近期失败率明显升高：近期失败率 ≥ 该值且比基准期高出百分点 ≥ 提升阈值
    "failure_rate_recent": 0.3,
    "failure_rate_uplift": 0.2,
    # 持续执行失败：窗口内失败数 ≥ 该值且窗口内零成功
    "consecutive_failures": 3,
    # 长时间没有成功运行：距最近一次成功超过该天数
    "no_success_days": 7,
    # 重试次数异常：窗口内平均重试次数 ≥ 该值
    "avg_retry_threshold": 1.0,
    # 频繁触发但无有效任务产出：窗口内运行数 ≥ 该值且任务产出率为 0
    "no_task_min_runs": 10,
    # 人工接管频率异常：窗口内人工接管占比 ≥ 该值
    "manual_review_ratio": 0.2,
}

# 异常类型与建议（只读分析结果，不触发任何状态变更）
ANOMALY_TYPES: dict[str, dict[str, str]] = {
    "FAILURE_RATE_SPIKE": {
        "label": "近期失败率明显升高",
        "suggestion": "复核规则条件与动作参数，先在仿真中验证，再决定是否暂停规则或人工接管。",
    },
    "CONSECUTIVE_FAILURES": {
        "label": "持续执行失败",
        "suggestion": "检查动作前置条件与外部依赖，必要时人工接管失败运行实例并修复配置。",
    },
    "NO_RECENT_SUCCESS": {
        "label": "长时间没有成功运行",
        "suggestion": "确认规则是否仍处于启用状态、是否长期等待前置条件，评估是否调整规则或暂停。",
    },
    "RETRY_ANOMALY": {
        "label": "重试次数异常",
        "suggestion": "排查可重试失败的根因（外部依赖/锁冲突），避免重试风暴扩大影响。",
    },
    "NO_TASK_OUTPUT": {
        "label": "频繁触发但没有有效任务产出",
        "suggestion": "核对规则动作类型与任务创建参数，确认触发条件是否过宽或动作未真正落地。",
    },
    "MANUAL_REVIEW_SPIKE": {
        "label": "人工接管频率异常",
        "suggestion": "人工接管过多通常意味着规则配置不匹配实际业务，建议重新仿真后再发布。",
    },
}


# ============================================================
# 时间窗口与通用工具
# ============================================================


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def resolve_window(
    date_from: datetime | None,
    date_to: datetime | None,
    offset_minutes: int,
) -> tuple[datetime, datetime, int]:
    """解析并校验统计时间窗口，返回 (起, 止, 偏移分钟)，均为 UTC aware。

    未指定时默认最近 `DEFAULT_WINDOW_DAYS` 天（按业务时区对齐到自然日边界）。
    """
    if offset_minutes < -720 or offset_minutes > 840:
        _raise(422, "INVALID_TIMEZONE_OFFSET", "时区偏移超出允许范围（-720 ~ 840 分钟）")

    tz = timezone(timedelta(minutes=offset_minutes))
    now_local = datetime.now(timezone.utc).astimezone(tz)

    def _align(value: datetime) -> datetime:
        if value.tzinfo is None:
            # 无时区的入参按业务时区解释
            value = value.replace(tzinfo=tz)
        return value.astimezone(timezone.utc)

    if date_to is None:
        end_local = now_local.replace(hour=23, minute=59, second=59, microsecond=999999)
        end = end_local.astimezone(timezone.utc)
    else:
        end = _align(date_to)

    if date_from is None:
        start_local = (now_local - timedelta(days=DEFAULT_WINDOW_DAYS)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        start = start_local.astimezone(timezone.utc)
    else:
        start = _align(date_from)

    if end <= start:
        _raise(422, "INVALID_TIME_RANGE", "结束时间必须晚于开始时间")
    if (end - start) > timedelta(days=MAX_WINDOW_DAYS):
        _raise(
            422,
            "TIME_RANGE_TOO_LARGE",
            f"统计时间跨度不得超过 {MAX_WINDOW_DAYS} 天",
        )
    return start, end, offset_minutes


def _rate(numerator: int | None, denominator: int | None) -> float | None:
    """比率：分母为零返回 None（JSON null），不返回 0% 造成误导。"""
    if not denominator:
        return None
    return round(float(numerator or 0) / float(denominator), 4)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _local(value: datetime | None, offset_minutes: int) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone(timedelta(minutes=offset_minutes))).isoformat()


def _resolve_brand(auth: Any, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        _raise(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def _count(db: Session, stmt: Select[Any]) -> int:
    return int(db.scalar(stmt) or 0)


def _base_run_filters(
    brand_id: uuid.UUID,
    start: datetime,
    end: datetime,
    rule_ids: list[uuid.UUID] | None = None,
) -> list[Any]:
    filters: list[Any] = [
        GrowthAutomationRun.brand_id == brand_id,
        GrowthAutomationRun.created_at >= start,
        GrowthAutomationRun.created_at < end,
    ]
    if rule_ids:
        filters.append(GrowthAutomationRun.rule_id.in_(rule_ids))
    return filters


def _base_event_filters(
    brand_id: uuid.UUID, start: datetime, end: datetime
) -> list[Any]:
    return [
        GrowthAutomationEvent.brand_id == brand_id,
        GrowthAutomationEvent.created_at >= start,
        GrowthAutomationEvent.created_at < end,
    ]


def _parse_rule_ids(raw: str | None) -> list[uuid.UUID] | None:
    """解析逗号分隔的规则 ID 列表，非法 ID 明确报错。"""
    if not raw:
        return None
    ids: list[uuid.UUID] = []
    for chunk in str(raw).split(","):
        text = chunk.strip()
        if not text:
            continue
        try:
            ids.append(uuid.UUID(text))
        except ValueError:
            _raise(422, "INVALID_RULE_ID", f"规则 ID 非法：{text}")
    return ids or None


# ============================================================
# M19-01 运行总览
# ============================================================


def overview(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
) -> dict[str, Any]:
    """运行总览：按业务实体分别统计，互不混算。"""
    _resolve_brand(auth, brand_id)
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)
    rule_ids = _parse_rule_ids(rule_ids_raw)

    event_filters = _base_event_filters(brand_id, start, end)
    run_filters = _base_run_filters(brand_id, start, end, rule_ids)

    # ---- 事件（独立实体）----
    event_total = _count(
        db, select(func.count()).select_from(GrowthAutomationEvent).where(*event_filters)
    )
    event_status_rows = db.execute(
        select(GrowthAutomationEvent.status, func.count())
        .where(*event_filters)
        .group_by(GrowthAutomationEvent.status)
    ).all()
    event_status_counts = {str(status): int(count) for status, count in event_status_rows}

    # ---- 运行实例（独立实体）----
    run_total = _count(
        db, select(func.count()).select_from(GrowthAutomationRun).where(*run_filters)
    )
    run_status_rows = db.execute(
        select(GrowthAutomationRun.status, func.count())
        .where(*run_filters)
        .group_by(GrowthAutomationRun.status)
    ).all()
    run_status_counts = {str(status): int(count) for status, count in run_status_rows}

    # ---- 规则匹配：命中规则即创建运行实例，按 (event_id, rule_id) 去重计数 ----
    match_total = _count(
        db,
        select(func.count(func.distinct(GrowthAutomationRun.idempotent_key)))
        .select_from(GrowthAutomationRun)
        .where(*run_filters),
    )

    # ---- 重试 / 人工接管 / 耗时 ----
    retry_total = int(
        db.scalar(
            select(func.coalesce(func.sum(GrowthAutomationRun.retry_count), 0)).where(*run_filters)
        )
        or 0
    )
    retried_runs = _count(
        db,
        select(func.count())
        .select_from(GrowthAutomationRun)
        .where(*run_filters, GrowthAutomationRun.retry_count > 0),
    )
    manual_total = _count(
        db,
        select(func.count())
        .select_from(GrowthAutomationRun)
        .where(*run_filters, GrowthAutomationRun.manual_review_at.is_not(None)),
    )
    manual_history_total = _count(
        db,
        select(func.count())
        .select_from(GrowthAutomationRunHistory)
        .join(GrowthAutomationRun, GrowthAutomationRun.id == GrowthAutomationRunHistory.run_id)
        .where(*run_filters, GrowthAutomationRunHistory.action == "manual_review"),
    )

    # ---- 动作回执（独立实体）----
    receipt_filters: list[Any] = [
        GrowthAutomationActionReceipt.brand_id == brand_id,
        GrowthAutomationActionReceipt.created_at >= start,
        GrowthAutomationActionReceipt.created_at < end,
    ]
    if rule_ids:
        receipt_filters.append(
            GrowthAutomationActionReceipt.run_id.in_(
                select(GrowthAutomationRun.id).where(*run_filters)
            )
        )
    receipt_total = _count(
        db,
        select(func.count()).select_from(GrowthAutomationActionReceipt).where(*receipt_filters),
    )
    receipt_success = _count(
        db,
        select(func.count())
        .select_from(GrowthAutomationActionReceipt)
        .where(*receipt_filters, GrowthAutomationActionReceipt.success.is_(True)),
    )
    receipt_failed = receipt_total - receipt_success

    # ---- 执行任务（独立实体，仅统计可可靠归因的自动化任务）----
    task_rows = db.execute(
        select(
            GrowthExecutionTask.status,
            func.count(),
        )
        .select_from(GrowthExecutionTask)
        .where(
            GrowthExecutionTask.brand_id == brand_id,
            GrowthExecutionTask.created_at >= start,
            GrowthExecutionTask.created_at < end,
            GrowthExecutionTask.external_reference.like("auto:%"),
        )
        .group_by(GrowthExecutionTask.status)
    ).all()
    task_status_counts = {str(status): int(count) for status, count in task_rows}
    task_total = sum(task_status_counts.values())
    task_completed = int(task_status_counts.get("completed", 0))
    task_cancelled = int(task_status_counts.get("cancelled", 0))
    task_open = sum(
        int(task_status_counts.get(status, 0)) for status in execution_rules.OPEN_TASK_STATUSES
    )
    task_in_progress = int(task_status_counts.get("in_progress", 0))
    task_pending = int(task_status_counts.get("pending", 0)) + int(
        task_status_counts.get("assigned", 0)
    )

    # ---- 未归因的自动化任务：引用格式不符合稳定约定（历史/异常数据）----
    unattributed_tasks = _count(
        db,
        select(func.count())
        .select_from(GrowthExecutionTask)
        .where(
            GrowthExecutionTask.brand_id == brand_id,
            GrowthExecutionTask.created_at >= start,
            GrowthExecutionTask.created_at < end,
            GrowthExecutionTask.external_reference.is_not(None),
            GrowthExecutionTask.external_reference.not_like("auto:%"),
        ),
    )

    # ---- 当前规则状态（取数据库当前状态，不读历史快照）----
    rule_stmt = select(GrowthAutomationRule).where(GrowthAutomationRule.brand_id == brand_id)
    if rule_ids:
        rule_stmt = rule_stmt.where(GrowthAutomationRule.id.in_(rule_ids))
    rule_rows = list(db.scalars(rule_stmt).all())
    rule_status_counts: dict[str, int] = {}
    for rule in rule_rows:
        status = str(rule.status or "")
        rule_status_counts[status] = rule_status_counts.get(status, 0) + 1

    active_pause_rows = db.execute(
        select(GrowthAutomationPause.scope, func.count())
        .where(
            GrowthAutomationPause.resumed_at.is_(None),
            or_(
                GrowthAutomationPause.scope == "global",
                and_(
                    GrowthAutomationPause.scope == "brand",
                    GrowthAutomationPause.brand_id == brand_id,
                ),
                and_(
                    GrowthAutomationPause.scope == "rule",
                    GrowthAutomationPause.brand_id == brand_id,
                ),
            ),
        )
        .group_by(GrowthAutomationPause.scope)
    ).all()
    pause_counts = {str(scope): int(count) for scope, count in active_pause_rows}

    completed_runs = sum(int(run_status_counts.get(s, 0)) for s in COMPLETED_RUN_STATUSES)
    succeeded_runs = int(run_status_counts.get("succeeded", 0))
    failed_runs = int(run_status_counts.get("failed", 0))
    manual_runs = int(run_status_counts.get("manual_review", 0))
    skipped_runs = int(run_status_counts.get("cancelled", 0))

    unavailable: list[dict[str, str]] = []
    if rule_ids:
        unavailable.append(
            {
                "metric": "events_scope",
                "reason": "事件按品牌与时间统计，不支持按规则过滤（事件在匹配前不存在规则归属）",
            }
        )

    return {
        "brand_id": str(brand_id),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "window": {
            "from": _local(start, offset),
            "to": _local(end, offset),
            "timezone_offset_minutes": offset,
        },
        "rules": {
            "rule_count": len(rule_rows),
            "status_counts": rule_status_counts,
        },
        "events": {
            "event_total": event_total,
            "status_counts": event_status_counts,
            "processed": int(event_status_counts.get("processed", 0)),
            "skipped": int(event_status_counts.get("skipped", 0)),
            "failed": int(event_status_counts.get("failed", 0)),
            "expired": int(event_status_counts.get("expired", 0)),
            "pending": int(event_status_counts.get("pending", 0))
            + int(event_status_counts.get("claimed", 0)),
        },
        "rule_matches": {
            "match_total": match_total,
            "definition": "命中规则即创建运行实例，按运行实例幂等键去重计数",
        },
        "runs": {
            "run_total": run_total,
            "status_counts": run_status_counts,
            "succeeded": succeeded_runs,
            "failed": failed_runs,
            "manual_review": manual_runs,
            "cancelled": skipped_runs,
            "completed": completed_runs,
            "success_rate": _rate(succeeded_runs, completed_runs),
            "failure_rate": _rate(failed_runs, completed_runs),
            "in_flight": run_total - completed_runs - manual_runs,
        },
        "retries": {
            "retry_total": retry_total,
            "retried_runs": retried_runs,
            "avg_retry_per_run": _rate(retry_total, run_total),
        },
        "manual_review": {
            "manual_review_runs": manual_runs,
            "manual_review_events": manual_history_total,
            "manual_review_total": manual_total,
        },
        "receipts": {
            "receipt_total": receipt_total,
            "success": receipt_success,
            "failed": receipt_failed,
        },
        "tasks": {
            "task_total": task_total,
            "status_counts": task_status_counts,
            "pending": task_pending,
            "in_progress": task_in_progress,
            "open": task_open,
            "completed": task_completed,
            "cancelled": task_cancelled,
            "completion_rate": _rate(task_completed, task_completed + task_cancelled),
            "unattributed": unattributed_tasks,
        },
        "pauses": pause_counts,
        "unavailable_reasons": unavailable,
        "notes": [
            "事件、规则匹配、运行实例、动作回执、执行任务分属不同业务实体，各自独立统计，不合并为同一指标。",
            "规则匹配次数按运行实例幂等键去重统计（M17 每命中一条规则创建一个运行实例）。",
            "成功率分母为已完成运行实例（succeeded + failed + cancelled）；分母为零返回 null。",
            "执行任务仅统计 external_reference 以 auto: 开头的可归因任务，未归因任务单独列示。",
        ],
    }


# ============================================================
# M19-02 规则效果分析
# ============================================================


def rule_effect(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """按规则统计效果指标；规则状态取数据库当前 `rule.status`，不读历史快照。"""
    _resolve_brand(auth, brand_id)
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)
    rule_ids = _parse_rule_ids(rule_ids_raw)
    if page < 1:
        _raise(422, "INVALID_PAGE", "页码必须大于等于 1")
    if page_size < 1 or page_size > 100:
        _raise(422, "INVALID_PAGE_SIZE", "每页数量必须在 1 ~ 100 之间")

    # 规则清单（当前状态）
    rule_stmt = select(GrowthAutomationRule).where(GrowthAutomationRule.brand_id == brand_id)
    if rule_ids:
        rule_stmt = rule_stmt.where(GrowthAutomationRule.id.in_(rule_ids))
    if status:
        rule_stmt = rule_stmt.where(GrowthAutomationRule.status == status)
    all_rules = list(db.scalars(rule_stmt.order_by(GrowthAutomationRule.priority.asc())).all())
    total = len(all_rules)
    offset_rows = (page - 1) * page_size
    page_rules = all_rules[offset_rows : offset_rows + page_size]
    if not page_rules:
        return {
            "items": [],
            "total": total,
            "page": page,
            "page_size": page_size,
            "window": {
                "from": _local(start, offset),
                "to": _local(end, offset),
                "timezone_offset_minutes": offset,
            },
            "definitions": _metric_definitions(),
        }

    page_rule_ids = [rule.id for rule in page_rules]

    # 单次聚合查询：按规则汇总运行实例状态（避免 N+1）
    run_filters = [
        GrowthAutomationRun.brand_id == brand_id,
        GrowthAutomationRun.created_at >= start,
        GrowthAutomationRun.created_at < end,
        GrowthAutomationRun.rule_id.in_(page_rule_ids),
    ]
    agg_stmt = (
        select(
            GrowthAutomationRun.rule_id,
            func.count().label("run_total"),
            func.sum(case((GrowthAutomationRun.status == "succeeded", 1), else_=0)).label("succeeded"),
            func.sum(case((GrowthAutomationRun.status == "failed", 1), else_=0)).label("failed"),
            func.sum(case((GrowthAutomationRun.status == "manual_review", 1), else_=0)).label("manual_review"),
            func.sum(case((GrowthAutomationRun.status == "cancelled", 1), else_=0)).label("cancelled"),
            func.sum(case((GrowthAutomationRun.retry_count > 0, 1), else_=0)).label("retried_runs"),
            func.coalesce(func.sum(GrowthAutomationRun.retry_count), 0).label("retry_total"),
            func.count(func.distinct(GrowthAutomationRun.event_id)).label("matched_events"),
            func.max(GrowthAutomationRun.created_at).label("last_run_at"),
        )
        .where(*run_filters)
        .group_by(GrowthAutomationRun.rule_id)
    )
    stats = {row.rule_id: row for row in db.execute(agg_stmt).all()}

    # 事件侧：品牌内按事件类型统计「处理事件数」，作为匹配率的分母来源
    event_filters = [
        GrowthAutomationEvent.brand_id == brand_id,
        GrowthAutomationEvent.created_at >= start,
        GrowthAutomationEvent.created_at < end,
        GrowthAutomationEvent.status.in_(("processed", "skipped")),
    ]
    event_type_stmt = select(
        GrowthAutomationEvent.event_type, func.count()
    ).where(*event_filters).group_by(GrowthAutomationEvent.event_type)
    evaluated_by_type = {
        str(event_type): int(count)
        for event_type, count in db.execute(event_type_stmt).all()
    }

    # 任务产出（按规则，通过 external_reference 可靠归因；格式与 M17 actions.py 一致）
    task_stmt = (
        select(
            GrowthAutomationRun.rule_id,
            func.count().label("task_total"),
            func.sum(case((GrowthExecutionTask.status == "completed", 1), else_=0)).label("task_completed"),
        )
        .select_from(GrowthExecutionTask)
        .join(
            GrowthAutomationRun,
            GrowthExecutionTask.external_reference.like(
                func.concat(literal("auto:"), func.cast(GrowthAutomationRun.id, String), literal(":%"))
            ),
        )
        .where(
            GrowthExecutionTask.brand_id == brand_id,
            GrowthExecutionTask.created_at >= start,
            GrowthExecutionTask.created_at < end,
            GrowthAutomationRun.rule_id.in_(page_rule_ids),
        )
        .group_by(GrowthAutomationRun.rule_id)
    )
    task_stats = {row.rule_id: row for row in db.execute(task_stmt).all()}

    items: list[dict[str, Any]] = []
    for rule in page_rules:
        row = stats.get(rule.id)
        run_total = int(getattr(row, "run_total", 0) or 0) if row else 0
        succeeded = int(getattr(row, "succeeded", 0) or 0) if row else 0
        failed = int(getattr(row, "failed", 0) or 0) if row else 0
        manual_review = int(getattr(row, "manual_review", 0) or 0) if row else 0
        cancelled = int(getattr(row, "cancelled", 0) or 0) if row else 0
        retried_runs = int(getattr(row, "retried_runs", 0) or 0) if row else 0
        retry_total = int(getattr(row, "retry_total", 0) or 0) if row else 0
        matched_events = int(getattr(row, "matched_events", 0) or 0) if row else 0
        completed_runs = succeeded + failed + cancelled
        evaluated = int(evaluated_by_type.get(str(rule.trigger_event_type), 0))
        task_row = task_stats.get(rule.id)
        task_total = int(getattr(task_row, "task_total", 0) or 0) if task_row else 0
        task_completed = int(getattr(task_row, "task_completed", 0) or 0) if task_row else 0

        items.append(
            {
                "rule_id": str(rule.id),
                "rule_name": rule.name,
                "current_version": int(rule.current_version or 0),
                "status": str(rule.status or ""),
                "trigger_event_type": rule.trigger_event_type,
                "action_type": rule.action_type,
                "event_count": evaluated,
                "match_count": matched_events,
                "match_rate": _rate(matched_events, evaluated),
                "run_total": run_total,
                "succeeded": succeeded,
                "failed": failed,
                "manual_review": manual_review,
                "cancelled": cancelled,
                "completed_runs": completed_runs,
                "success_rate": _rate(succeeded, completed_runs),
                "failure_rate": _rate(failed, completed_runs),
                "retried_runs": retried_runs,
                "retry_total": retry_total,
                "task_total": task_total,
                "task_completed": task_completed,
                "task_completion_rate": _rate(task_completed, task_total),
                "last_run_at": _local(
                    getattr(row, "last_run_at", None) if row else None, offset
                ),
            }
        )

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "window": {
            "from": _local(start, offset),
            "to": _local(end, offset),
            "timezone_offset_minutes": offset,
        },
        "definitions": _metric_definitions(),
    }


def _metric_definitions() -> dict[str, str]:
    return {
        "event_count": "统计区间内、该规则触发事件类型的已评估事件数（processed + skipped）",
        "match_count": "统计区间内该规则命中的事件数（按运行实例去重，命中即创建运行实例）",
        "match_rate": "匹配率 = 匹配事件数 / 已评估事件数；分母为零返回 null",
        "success_rate": "运行成功率 = 成功运行实例数 / 已完成运行实例数（succeeded + failed + cancelled）；分母为零返回 null",
        "failure_rate": "运行失败率 = 失败运行实例数 / 已完成运行实例数；分母为零返回 null",
        "task_completion_rate": "任务完成率 = 已完成任务数 / 可归因自动化任务数；分母为零返回 null",
        "rule_status": "取数据库当前 rule.status，不使用历史版本快照中的 status",
    }


# ============================================================
# M19-03 失败原因分析
# ============================================================


def _failure_kind_of(failure_class: str | None, retry_count: int, manual: bool) -> str:
    """按真实状态码归类失败类型（不发明新的运行状态）。"""
    if failure_class == "exhausted":
        return "retry_exhausted"
    if failure_class in ("validation", "permission", "business"):
        return "action_failed"
    if failure_class == "transient":
        return "worker_error" if not manual else "manual_review"
    if manual:
        return "manual_review"
    return "other"


def failures(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
    failure_kind: str | None = None,
) -> dict[str, Any]:
    """失败原因聚合：按真实 failure_class / 原因代码 / 事件状态聚合。"""
    _resolve_brand(auth, brand_id)
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)
    rule_ids = _parse_rule_ids(rule_ids_raw)
    if failure_kind and failure_kind not in FAILURE_KINDS:
        _raise(422, "INVALID_FAILURE_KIND", f"未知失败类型：{failure_kind}")

    run_filters = _base_run_filters(brand_id, start, end, rule_ids)

    # ---- 失败运行实例按 failure_class 聚合 ----
    class_rows = db.execute(
        select(
            GrowthAutomationRun.failure_class,
            func.count().label("run_count"),
            func.count(func.distinct(GrowthAutomationRun.rule_id)).label("rule_count"),
            func.max(GrowthAutomationRun.updated_at).label("last_at"),
            func.sum(case((GrowthAutomationRun.manual_review_at.is_not(None), 1), else_=0)).label("manual_count"),
            func.sum(GrowthAutomationRun.retry_count).label("retry_total"),
        )
        .where(*run_filters, GrowthAutomationRun.status.in_(FAILED_RUN_STATUSES))
        .group_by(GrowthAutomationRun.failure_class)
    ).all()

    items: list[dict[str, Any]] = []
    for row in class_rows:
        failure_class = str(row.failure_class or "")
        manual_count = int(row.manual_count or 0)
        kind = _failure_kind_of(failure_class, 0, manual_count > 0)
        items.append(
            {
                "failure_code": failure_class or "UNCLASSIFIED",
                "failure_class": failure_class or None,
                "failure_kind": kind,
                "reason": FAILURE_CLASS_LABELS.get(failure_class, "未标记失败分类的历史运行实例"),
                "rule_count": int(row.rule_count or 0),
                "run_count": int(row.run_count or 0),
                "retry_total": int(row.retry_total or 0),
                "manual_review_count": manual_count,
                "manual_review": manual_count > 0,
                "last_occurred_at": _local(row.last_at, offset),
            }
        )

    # ---- 动作回执失败（错误信息聚合）----
    # 规则筛选时通过 receipt.run_id → run.id 关联，并复用 run_filters 中的品牌/时间/规则约束，
    # 保证其他规则或跨品牌的失败回执不会混入；不通过错误信息/动作类型/时间接近度猜测归属。
    receipt_filters: list[Any] = [
        GrowthAutomationActionReceipt.brand_id == brand_id,
        GrowthAutomationActionReceipt.created_at >= start,
        GrowthAutomationActionReceipt.created_at < end,
        GrowthAutomationActionReceipt.success.is_(False),
    ]
    if rule_ids:
        receipt_filters.append(
            GrowthAutomationActionReceipt.run_id.in_(
                select(GrowthAutomationRun.id).where(*run_filters)
            )
        )
    receipt_rows = db.execute(
        select(
            GrowthAutomationActionReceipt.action_type,
            GrowthAutomationActionReceipt.error_message,
            func.count().label("run_count"),
            func.count(func.distinct(GrowthAutomationActionReceipt.run_id)).label("run_distinct"),
            func.max(GrowthAutomationActionReceipt.created_at).label("last_at"),
        )
        .where(*receipt_filters)
        .group_by(
            GrowthAutomationActionReceipt.action_type,
            GrowthAutomationActionReceipt.error_message,
        )
    ).all()
    for row in receipt_rows:
        items.append(
            {
                "failure_code": f"ACTION:{row.action_type}",
                "failure_class": "business",
                "failure_kind": "action_failed",
                "reason": (row.error_message or "动作执行失败")[:300],
                "rule_count": None,
                "run_count": int(row.run_distinct or 0),
                "receipt_count": int(row.run_count or 0),
                "retry_total": None,
                "manual_review_count": 0,
                "manual_review": False,
                "last_occurred_at": _local(row.last_at, offset),
            }
        )

    # ---- 业务条件不匹配：事件未命中任何规则 ----
    # 事件本身没有规则归属，规则筛选下不能把品牌级事件数量伪装成指定规则的失败数量，
    # 因此从结果中剔除并写入 unavailable_reasons，不做任何归属猜测。
    event_filters = _base_event_filters(brand_id, start, end)
    unavailable: list[dict[str, str]] = []
    if rule_ids:
        unavailable.append(
            {
                "metric": "event_level_failures",
                "reason": (
                    "规则筛选下无法计算事件级失败：EVENT_SKIPPED / EVENT_DELIVERY_FAILED 属于品牌级事件，"
                    "现有数据模型没有事件到规则的可靠归属字段（运行实例 idempotent_key 只覆盖已匹配事件），"
                    "因此已从规则筛选结果中排除。"
                ),
            }
        )
    else:
        skipped_events = _count(
            db,
            select(func.count())
            .select_from(GrowthAutomationEvent)
            .where(*event_filters, GrowthAutomationEvent.status == "skipped"),
        )
        skipped_last = db.scalar(
            select(func.max(GrowthAutomationEvent.processed_at)).where(
                *event_filters, GrowthAutomationEvent.status == "skipped"
            )
        )
        items.append(
            {
                "failure_code": "EVENT_SKIPPED",
                "failure_class": None,
                "failure_kind": "business_mismatch",
                "reason": FAILURE_KINDS["business_mismatch"],
                "rule_count": None,
                "run_count": 0,
                "event_count": skipped_events,
                "retry_total": 0,
                "manual_review_count": 0,
                "manual_review": False,
                "last_occurred_at": _local(skipped_last, offset),
            }
        )

    # ---- 前置条件不满足：运行实例停在等待前置 ----
    waiting_rows = db.execute(
        select(
            func.count().label("run_count"),
            func.count(func.distinct(GrowthAutomationRun.rule_id)).label("rule_count"),
            func.max(GrowthAutomationRun.updated_at).label("last_at"),
        )
        .where(*run_filters, GrowthAutomationRun.status == "waiting")
    ).one()
    items.append(
        {
            "failure_code": "PRECONDITION_UNSATISFIED",
            "failure_class": None,
            "failure_kind": "precondition_unsatisfied",
            "reason": FAILURE_KINDS["precondition_unsatisfied"],
            "rule_count": int(waiting_rows.rule_count or 0),
            "run_count": int(waiting_rows.run_count or 0),
            "retry_total": 0,
            "manual_review_count": 0,
            "manual_review": False,
            "last_occurred_at": _local(waiting_rows.last_at, offset),
        }
    )

    # ---- 事件投递失败（Worker/Outbox 异常）----
    # 同事件级失败：规则筛选下无法可靠归因，从结果剔除并说明。
    if not rule_ids:
        event_failed = _count(
            db,
            select(func.count())
            .select_from(GrowthAutomationEvent)
            .where(*event_filters, GrowthAutomationEvent.status == "failed"),
        )
        event_failed_last = db.scalar(
            select(func.max(GrowthAutomationEvent.updated_at)).where(
                *event_filters, GrowthAutomationEvent.status == "failed"
            )
        )
        items.append(
            {
                "failure_code": "EVENT_DELIVERY_FAILED",
                "failure_class": None,
                "failure_kind": "worker_error",
                "reason": "事件投递处理失败（Outbox 处理异常）",
                "rule_count": None,
                "run_count": 0,
                "event_count": event_failed,
                "retry_total": 0,
                "manual_review_count": 0,
                "manual_review": False,
                "last_occurred_at": _local(event_failed_last, offset),
            }
        )

    if failure_kind:
        items = [row for row in items if row["failure_kind"] == failure_kind]

    items.sort(key=lambda row: (-int(row.get("run_count") or 0), row["failure_code"]))
    kind_counts: dict[str, int] = {}
    for row in items:
        kind_counts[row["failure_kind"]] = kind_counts.get(row["failure_kind"], 0) + int(
            row.get("run_count") or row.get("event_count") or 0
        )

    return {
        "items": items,
        "failure_kind_counts": kind_counts,
        "failure_kind_labels": FAILURE_KINDS,
        "window": {
            "from": _local(start, offset),
            "to": _local(end, offset),
            "timezone_offset_minutes": offset,
        },
        "filters": {"rule_ids": [str(r) for r in rule_ids] if rule_ids else [], "failure_kind": failure_kind},
        "unavailable_reasons": unavailable,
        "notes": [
            "失败类型只依据现有 failure_class、事件状态与回执结果推导，未新增运行状态。",
            "「业务条件不匹配」以事件 skipped 计数（未命中任何规则），不产生运行实例。",
            "「前置条件不满足」以运行实例停在 waiting 计数。",
            "rule_count 为 null 表示该失败来源不归属具体规则（事件级/回执级）。",
            "传入 rule_ids 时，动作回执按 receipt.run_id → run.rule_id 关联并按规则过滤；"
            "事件级失败（EVENT_SKIPPED / EVENT_DELIVERY_FAILED）因无事件到规则的可靠归属字段，已从规则筛选结果中排除，详见 unavailable_reasons。",
        ],
    }


# ============================================================
# M19-04 自动化任务转化分析
# ============================================================


def _attributable_task_stmt(brand_id: uuid.UUID, start: datetime, end: datetime) -> Select[Any]:
    """可归因自动化任务：external_reference 形如 `auto:<run_id>:task` 或 `auto:<run_id>:<seq>`。

    只使用 M17 actions.py 写入的稳定外部引用格式与 run.execution_task_id 显式外键，
    绝不通过标题/创建人/时间接近程度猜测归属。
    """
    return (
        select(GrowthExecutionTask, GrowthAutomationRun.id.label("run_id"))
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
        )
    )


def task_conversion(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """自动化运行 → 执行计划 → 执行任务 的转化分析（只读，不改 M16 状态机）。"""
    _resolve_brand(auth, brand_id)
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)
    rule_ids = _parse_rule_ids(rule_ids_raw)
    if page < 1:
        _raise(422, "INVALID_PAGE", "页码必须大于等于 1")
    if page_size < 1 or page_size > 100:
        _raise(422, "INVALID_PAGE_SIZE", "每页数量必须在 1 ~ 100 之间")

    run_filters = _base_run_filters(brand_id, start, end, rule_ids)

    # ---- 汇总统计 ----
    task_filters = [
        GrowthExecutionTask.brand_id == brand_id,
        GrowthExecutionTask.created_at >= start,
        GrowthExecutionTask.created_at < end,
        GrowthExecutionTask.external_reference.like("auto:%"),
    ]
    if rule_ids:
        # 规则过滤下，仅保留能归因到这些规则运行实例的任务（外键或稳定外部引用前缀）
        attributable_run_ids = select(GrowthAutomationRun.id).where(*run_filters)
        attributable_task_ids = select(GrowthAutomationRun.execution_task_id).where(
            *run_filters, GrowthAutomationRun.execution_task_id.is_not(None)
        )
        task_filters.append(
            or_(
                GrowthExecutionTask.id.in_(attributable_task_ids),
                select(literal(1))
                .where(
                    GrowthAutomationRun.id.in_(attributable_run_ids),
                    GrowthExecutionTask.external_reference.like(
                        func.concat(
                            literal("auto:"),
                            func.cast(GrowthAutomationRun.id, String),
                            literal(":%"),
                        )
                    ),
                )
                .exists(),
            )
        )
    status_rows = db.execute(
        select(GrowthExecutionTask.status, func.count())
        .where(*task_filters)
        .group_by(GrowthExecutionTask.status)
    ).all()
    status_counts = {str(status): int(count) for status, count in status_rows}
    task_total = sum(status_counts.values())
    completed = int(status_counts.get("completed", 0))
    cancelled = int(status_counts.get("cancelled", 0))
    open_tasks = sum(int(status_counts.get(s, 0)) for s in execution_rules.OPEN_TASK_STATUSES)

    # 计划关联：运行实例已关联执行计划的数量
    runs_with_plan = _count(
        db,
        select(func.count())
        .select_from(GrowthAutomationRun)
        .where(*run_filters, GrowthAutomationRun.execution_plan_id.is_not(None)),
    )
    runs_with_task = _count(
        db,
        select(func.count())
        .select_from(GrowthAutomationRun)
        .where(*run_filters, GrowthAutomationRun.execution_task_id.is_not(None)),
    )
    run_total = _count(
        db, select(func.count()).select_from(GrowthAutomationRun).where(*run_filters)
    )

    # 耗时：仅统计已完成且起止时间完整可用的任务
    duration_rows = db.execute(
        select(
            GrowthExecutionTask.created_at,
            GrowthExecutionTask.started_at,
            GrowthExecutionTask.completed_at,
        )
        .where(*task_filters, GrowthExecutionTask.status == "completed")
        .where(GrowthExecutionTask.completed_at.is_not(None))
    ).all()
    durations = [
        (row.completed_at - (row.started_at or row.created_at)).total_seconds()
        for row in duration_rows
    ]
    durations = [d for d in durations if d >= 0]
    avg_duration = round(sum(durations) / len(durations), 1) if durations else None

    # ---- 明细列表（分页，按可靠关联取任务）----
    detail_stmt = (
        _attributable_task_stmt(brand_id, start, end)
        .where(GrowthExecutionTask.external_reference.like("auto:%"))
        .order_by(GrowthExecutionTask.created_at.desc())
    )
    if rule_ids:
        detail_stmt = detail_stmt.where(GrowthAutomationRun.rule_id.in_(rule_ids))
    detail_total = _count(
        db,
        select(func.count()).select_from(detail_stmt.order_by(None).subquery()),
    )
    rows = db.execute(
        detail_stmt.offset((page - 1) * page_size).limit(page_size)
    ).all()

    items: list[dict[str, Any]] = []
    for task, run_id in rows:
        duration_seconds = None
        if task.completed_at:
            duration_seconds = round(
                (task.completed_at - (task.started_at or task.created_at)).total_seconds(), 1
            )
        items.append(
            {
                "task_id": str(task.id),
                "task_title": task.title,
                "task_type": task.task_type,
                "task_status": task.status,
                "task_status_label": execution_rules.TASK_STATUS_LABELS.get(
                    task.status, task.status
                ),
                "owner_user_id": str(task.owner_user_id) if task.owner_user_id else None,
                "plan_id": str(task.execution_plan_id) if task.execution_plan_id else None,
                "run_id": str(run_id),
                "external_reference": task.external_reference,
                "attribution": "external_reference",
                "created_at": _local(task.created_at, offset),
                "completed_at": _local(task.completed_at, offset),
                "duration_seconds": duration_seconds,
            }
        )

    # ---- 无法归因的历史任务（存在外部引用但不符合稳定格式）----
    unattributed = db.execute(
        select(
            GrowthExecutionTask.external_reference,
            func.count(),
        )
        .where(
            GrowthExecutionTask.brand_id == brand_id,
            GrowthExecutionTask.created_at >= start,
            GrowthExecutionTask.created_at < end,
            GrowthExecutionTask.external_reference.is_not(None),
            GrowthExecutionTask.external_reference.not_like("auto:%"),
        )
        .group_by(GrowthExecutionTask.external_reference)
        .limit(50)
    ).all()
    unattributed_items = [
        {"external_reference": ref, "task_count": int(count)} for ref, count in unattributed
    ]

    return {
        "summary": {
            "run_total": run_total,
            "runs_with_plan": runs_with_plan,
            "runs_with_task": runs_with_task,
            "task_total": task_total,
            "status_counts": status_counts,
            "status_labels": execution_rules.TASK_STATUS_LABELS,
            "pending": int(status_counts.get("pending", 0)) + int(status_counts.get("assigned", 0)),
            "in_progress": int(status_counts.get("in_progress", 0)),
            "blocked": int(status_counts.get("blocked", 0)),
            "review_required": int(status_counts.get("review_required", 0)),
            "open": open_tasks,
            "completed": completed,
            "cancelled": cancelled,
            "completion_rate": _rate(completed, completed + cancelled),
            "avg_duration_seconds": avg_duration,
            "duration_sample_size": len(durations),
        },
        "items": items,
        "total": detail_total,
        "page": page,
        "page_size": page_size,
        "unattributed": {
            "task_count": sum(row["task_count"] for row in unattributed_items),
            "items": unattributed_items,
            "note": "外部引用不符合 `auto:<run_id>:...` 稳定格式，无法可靠归因到自动化运行实例",
        },
        "window": {
            "from": _local(start, offset),
            "to": _local(end, offset),
            "timezone_offset_minutes": offset,
        },
        "notes": [
            "任务归属只使用 run.execution_task_id 显式外键与 `auto:<run_id>:...` 外部引用，不做启发式猜测。",
            "任务完成率分母为已完成 + 已取消任务；分母为零返回 null。",
            "平均耗时仅统计已完成且起止时间完整可用的任务，样本数单独给出。",
        ],
    }


# ============================================================
# M19-05 趋势分析
# ============================================================


def _bucket_start(value: datetime, granularity: str, tz: timezone) -> date:
    """把 UTC 时间换算到业务时区后截断到桶起点（正确处理跨月/跨年）。"""
    local = value.astimezone(tz).date()
    if granularity == "day":
        return local
    if granularity == "week":
        # ISO 周：周一为起点
        return local - timedelta(days=local.weekday())
    return local.replace(day=1)


def _next_bucket(value: date, granularity: str) -> date:
    if granularity == "day":
        return value + timedelta(days=1)
    if granularity == "week":
        return value + timedelta(days=7)
    if value.month == 12:
        return value.replace(year=value.year + 1, month=1, day=1)
    return value.replace(month=value.month + 1, day=1)


def _bucket_range(start: datetime, end: datetime, granularity: str, tz: timezone) -> list[date]:
    """枚举窗口内全部桶（含空桶），保证空数据区间显式展示为零。"""
    first = _bucket_start_of(start, granularity, tz)
    last = _bucket_start_of(end - timedelta(microseconds=1), granularity, tz)
    buckets: list[date] = []
    cursor = first
    while cursor <= last and len(buckets) < MAX_TREND_BUCKETS:
        buckets.append(cursor)
        cursor = _next_bucket(cursor, granularity)
    return buckets


def _bucket_start_of(value: datetime, granularity: str, tz: timezone) -> date:
    return _bucket_start(value, granularity, tz)


def trends(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    granularity: str = "day",
    rule_ids_raw: str | None = None,
) -> dict[str, Any]:
    """按日/周/月趋势：触发量、成功率、失败率、任务完成率、异常数量。

    空桶显式返回计数 0 与比率 null（不是 0%），绝不把缺失数据解释为成功。
    """
    _resolve_brand(auth, brand_id)
    if granularity not in TREND_GRANULARITIES:
        _raise(422, "INVALID_GRANULARITY", "趋势粒度必须是 day / week / month")
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)
    rule_ids = _parse_rule_ids(rule_ids_raw)
    tz = timezone(timedelta(minutes=offset))
    run_filters = _base_run_filters(brand_id, start, end, rule_ids)
    event_filters = _base_event_filters(brand_id, start, end)

    # 单次查询取出必要列，在内存按业务时区分桶（避免多次往返与 N+1）
    run_rows = db.execute(
        select(
            GrowthAutomationRun.created_at,
            GrowthAutomationRun.status,
            GrowthAutomationRun.retry_count,
            GrowthAutomationRun.manual_review_at,
        ).where(*run_filters)
    ).all()
    event_rows = db.execute(
        select(
            GrowthAutomationEvent.created_at,
            GrowthAutomationEvent.status,
        ).where(*event_filters)
    ).all()

    task_rows = db.execute(
        select(
            GrowthExecutionTask.created_at,
            GrowthExecutionTask.status,
        ).where(
            GrowthExecutionTask.brand_id == brand_id,
            GrowthExecutionTask.created_at >= start,
            GrowthExecutionTask.created_at < end,
            GrowthExecutionTask.external_reference.like("auto:%"),
        )
    ).all()

    buckets = _bucket_range(start, end, granularity, tz)
    index = {bucket: i for i, bucket in enumerate(buckets)}
    size = len(buckets)

    def _empty() -> list[int]:
        return [0] * size

    event_total = _empty()
    event_processed = _empty()
    event_skipped = _empty()
    run_total = _empty()
    run_succeeded = _empty()
    run_failed = _empty()
    run_cancelled = _empty()
    run_manual = _empty()
    retry_total = _empty()
    task_total = _empty()
    task_completed = _empty()
    task_cancelled = _empty()

    for row in event_rows:
        idx = index.get(_bucket_start_of(row.created_at, granularity, tz))
        if idx is None:
            continue
        event_total[idx] += 1
        if row.status == "processed":
            event_processed[idx] += 1
        elif row.status == "skipped":
            event_skipped[idx] += 1

    for row in run_rows:
        idx = index.get(_bucket_start_of(row.created_at, granularity, tz))
        if idx is None:
            continue
        run_total[idx] += 1
        retry_total[idx] += int(row.retry_count or 0)
        if row.status == "succeeded":
            run_succeeded[idx] += 1
        elif row.status == "failed":
            run_failed[idx] += 1
        elif row.status == "cancelled":
            run_cancelled[idx] += 1
        elif row.status == "manual_review":
            run_manual[idx] += 1

    for row in task_rows:
        idx = index.get(_bucket_start_of(row.created_at, granularity, tz))
        if idx is None:
            continue
        task_total[idx] += 1
        if row.status == "completed":
            task_completed[idx] += 1
        elif row.status == "cancelled":
            task_cancelled[idx] += 1

    points: list[dict[str, Any]] = []
    for i, bucket in enumerate(buckets):
        completed_runs = run_succeeded[i] + run_failed[i] + run_cancelled[i]
        task_closed = task_completed[i] + task_cancelled[i]
        anomalies = run_failed[i] + run_manual[i] + event_skipped[i]
        points.append(
            {
                "bucket": bucket.isoformat(),
                "label": bucket.isoformat() if granularity != "week" else f"{bucket.isoformat()} 周",
                "event_total": event_total[i],
                "event_processed": event_processed[i],
                "event_skipped": event_skipped[i],
                "run_total": run_total[i],
                "run_succeeded": run_succeeded[i],
                "run_failed": run_failed[i],
                "run_cancelled": run_cancelled[i],
                "run_manual_review": run_manual[i],
                "completed_runs": completed_runs,
                "success_rate": _rate(run_succeeded[i], completed_runs),
                "failure_rate": _rate(run_failed[i], completed_runs),
                "retry_total": retry_total[i],
                "task_total": task_total[i],
                "task_completed": task_completed[i],
                "task_completion_rate": _rate(task_completed[i], task_closed),
                "anomaly_count": anomalies,
                "has_data": bool(
                    event_total[i] or run_total[i] or task_total[i]
                ),
            }
        )

    return {
        "granularity": granularity,
        "buckets": points,
        "bucket_count": len(points),
        "empty_bucket_count": sum(1 for p in points if not p["has_data"]),
        "totals": {
            "event_total": sum(event_total),
            "run_total": sum(run_total),
            "run_succeeded": sum(run_succeeded),
            "run_failed": sum(run_failed),
            "run_manual_review": sum(run_manual),
            "retry_total": sum(retry_total),
            "task_total": sum(task_total),
            "task_completed": sum(task_completed),
            "success_rate": _rate(sum(run_succeeded), sum(run_succeeded) + sum(run_failed) + sum(run_cancelled)),
            "failure_rate": _rate(sum(run_failed), sum(run_succeeded) + sum(run_failed) + sum(run_cancelled)),
            "task_completion_rate": _rate(sum(task_completed), sum(task_completed) + sum(task_cancelled)),
            "anomaly_count": sum(run_failed) + sum(run_manual) + sum(event_skipped),
        },
        "window": {
            "from": _local(start, offset),
            "to": _local(end, offset),
            "timezone_offset_minutes": offset,
        },
        "notes": [
            "桶按业务时区截断：day 为自然日，week 为 ISO 周一，month 为自然月首日。",
            "空数据区间显式返回 0 与 null 比率，不把缺失数据解释为成功。",
            "异常数量 = 失败运行 + 人工接管 + 未命中规则的事件（业务条件不匹配）。",
        ],
    }


# ============================================================
# M19-06 异常规则识别（只读，不修改任何规则状态）
# ============================================================


def anomalies(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
) -> dict[str, Any]:
    """异常规则识别：只输出分析结果与建议，不自动暂停/重试/改状态。"""
    _resolve_brand(auth, brand_id)
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)
    rule_ids = _parse_rule_ids(rule_ids_raw)
    thresholds = dict(ANOMALY_THRESHOLDS)

    # 基准期 = 紧邻当前窗口、等长的一段，用于比较失败率是否「明显升高」
    span = end - start
    baseline_start = start - span
    baseline_end = start

    rule_stmt = select(GrowthAutomationRule).where(GrowthAutomationRule.brand_id == brand_id)
    if rule_ids:
        rule_stmt = rule_stmt.where(GrowthAutomationRule.id.in_(rule_ids))
    rules = list(db.scalars(rule_stmt).all())
    if not rules:
        return {
            "items": [],
            "total": 0,
            "thresholds": thresholds,
            "anomaly_types": ANOMALY_TYPES,
            "window": {
                "from": _local(start, offset),
                "to": _local(end, offset),
                "timezone_offset_minutes": offset,
            },
            "notes": ["未找到可分析规则。"],
        }

    rule_id_list = [rule.id for rule in rules]

    def _aggregate(window_start: datetime, window_end: datetime) -> dict[uuid.UUID, dict[str, Any]]:
        rows = db.execute(
            select(
                GrowthAutomationRun.rule_id,
                func.count().label("run_total"),
                func.sum(case((GrowthAutomationRun.status == "succeeded", 1), else_=0)).label("succeeded"),
                func.sum(case((GrowthAutomationRun.status == "failed", 1), else_=0)).label("failed"),
                func.sum(case((GrowthAutomationRun.status == "manual_review", 1), else_=0)).label("manual"),
                func.coalesce(func.sum(GrowthAutomationRun.retry_count), 0).label("retry_total"),
                func.max(GrowthAutomationRun.created_at).label("last_run_at"),
            )
            .where(
                GrowthAutomationRun.brand_id == brand_id,
                GrowthAutomationRun.rule_id.in_(rule_id_list),
                GrowthAutomationRun.created_at >= window_start,
                GrowthAutomationRun.created_at < window_end,
            )
            .group_by(GrowthAutomationRun.rule_id)
        ).all()
        return {
            row.rule_id: {
                "run_total": int(row.run_total or 0),
                "succeeded": int(row.succeeded or 0),
                "failed": int(row.failed or 0),
                "manual": int(row.manual or 0),
                "retry_total": int(row.retry_total or 0),
                "last_run_at": row.last_run_at,
            }
            for row in rows
        }

    current = _aggregate(start, end)
    baseline = _aggregate(baseline_start, baseline_end)

    # 最近一次成功时间（不限窗口，用于「长时间没有成功运行」）
    last_success_rows = db.execute(
        select(
            GrowthAutomationRun.rule_id,
            func.max(GrowthAutomationRun.finished_at).label("last_success_at"),
        )
        .where(
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.rule_id.in_(rule_id_list),
            GrowthAutomationRun.status == "succeeded",
        )
        .group_by(GrowthAutomationRun.rule_id)
    ).all()
    last_success = {row.rule_id: row.last_success_at for row in last_success_rows}

    # 任务产出（窗口内，按稳定外部引用归因）
    task_rows = db.execute(
        select(
            GrowthAutomationRun.rule_id,
            func.count().label("task_total"),
        )
        .select_from(GrowthExecutionTask)
        .join(
            GrowthAutomationRun,
            GrowthExecutionTask.external_reference.like(
                func.concat(
                    literal("auto:"),
                    func.cast(GrowthAutomationRun.id, String),
                    literal(":%"),
                )
            ),
        )
        .where(
            GrowthExecutionTask.brand_id == brand_id,
            GrowthAutomationRun.rule_id.in_(rule_id_list),
            GrowthExecutionTask.created_at >= start,
            GrowthExecutionTask.created_at < end,
        )
        .group_by(GrowthAutomationRun.rule_id)
    ).all()
    task_counts = {row.rule_id: int(row.task_total or 0) for row in task_rows}

    items: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc)
    for rule in rules:
        cur = current.get(rule.id, {})
        base = baseline.get(rule.id, {})
        run_total = int(cur.get("run_total", 0))
        succeeded = int(cur.get("succeeded", 0))
        failed = int(cur.get("failed", 0))
        manual = int(cur.get("manual", 0))
        retry_total = int(cur.get("retry_total", 0))
        completed = succeeded + failed
        base_total = int(base.get("run_total", 0))
        base_completed = int(base.get("succeeded", 0)) + int(base.get("failed", 0))
        task_total = int(task_counts.get(rule.id, 0))
        recent_success = last_success.get(rule.id)
        days_since_success = (
            round((now - recent_success.astimezone(timezone.utc)).total_seconds() / 86400, 1)
            if recent_success
            else None
        )

        detected: list[dict[str, Any]] = []

        def _add(atype: str, basis: str, data: dict[str, Any], threshold: dict[str, Any]) -> None:
            detected.append(
                {
                    "anomaly_type": atype,
                    "label": ANOMALY_TYPES[atype]["label"],
                    "basis": basis,
                    "data": data,
                    "threshold": threshold,
                    "suggestion": ANOMALY_TYPES[atype]["suggestion"],
                }
            )

        # 1. 近期失败率明显升高
        if completed >= thresholds["min_runs"] and base_completed >= thresholds["min_runs"]:
            recent_rate = failed / completed
            base_rate = int(base.get("failed", 0)) / base_completed
            if (
                recent_rate >= thresholds["failure_rate_recent"]
                and recent_rate - base_rate >= thresholds["failure_rate_uplift"]
            ):
                _add(
                    "FAILURE_RATE_SPIKE",
                    "当前窗口失败率与前一等长基准窗口比较",
                    {
                        "recent_failure_rate": round(recent_rate, 4),
                        "baseline_failure_rate": round(base_rate, 4),
                        "uplift": round(recent_rate - base_rate, 4),
                        "completed_runs": completed,
                        "baseline_completed_runs": base_completed,
                    },
                    {
                        "min_runs": thresholds["min_runs"],
                        "failure_rate_recent": thresholds["failure_rate_recent"],
                        "failure_rate_uplift": thresholds["failure_rate_uplift"],
                    },
                )

        # 2. 持续执行失败
        if failed >= thresholds["consecutive_failures"] and succeeded == 0:
            _add(
                "CONSECUTIVE_FAILURES",
                "窗口内失败数达到阈值且窗口内零成功",
                {"failed": failed, "succeeded": succeeded, "run_total": run_total},
                {"consecutive_failures": thresholds["consecutive_failures"]},
            )

        # 3. 长时间没有成功运行
        if days_since_success is not None and days_since_success >= thresholds["no_success_days"]:
            _add(
                "NO_RECENT_SUCCESS",
                "距最近一次成功运行的天数",
                {
                    "days_since_success": days_since_success,
                    "last_success_at": _local(recent_success, offset),
                },
                {"no_success_days": thresholds["no_success_days"]},
            )

        # 4. 重试次数异常
        if run_total >= thresholds["min_runs"]:
            avg_retry = retry_total / run_total
            if avg_retry >= thresholds["avg_retry_threshold"]:
                _add(
                    "RETRY_ANOMALY",
                    "窗口内平均每次运行的重试次数",
                    {"avg_retry_per_run": round(avg_retry, 4), "retry_total": retry_total, "run_total": run_total},
                    {"avg_retry_threshold": thresholds["avg_retry_threshold"], "min_runs": thresholds["min_runs"]},
                )

        # 5. 频繁触发但没有有效任务产出
        if run_total >= thresholds["no_task_min_runs"] and task_total == 0:
            _add(
                "NO_TASK_OUTPUT",
                "窗口内运行数达到阈值但可归因任务产出为零",
                {"run_total": run_total, "task_total": task_total},
                {"no_task_min_runs": thresholds["no_task_min_runs"]},
            )

        # 6. 人工接管频率异常
        if run_total >= thresholds["min_runs"] and manual / run_total >= thresholds["manual_review_ratio"]:
            _add(
                "MANUAL_REVIEW_SPIKE",
                "窗口内人工接管运行占比",
                {"manual_review": manual, "run_total": run_total, "ratio": round(manual / run_total, 4)},
                {"manual_review_ratio": thresholds["manual_review_ratio"], "min_runs": thresholds["min_runs"]},
            )

        if detected:
            items.append(
                {
                    "rule_id": str(rule.id),
                    "rule_name": rule.name,
                    "current_version": int(rule.current_version or 0),
                    "status": str(rule.status or ""),
                    "trigger_event_type": rule.trigger_event_type,
                    "run_total": run_total,
                    "succeeded": succeeded,
                    "failed": failed,
                    "manual_review": manual,
                    "retry_total": retry_total,
                    "task_total": task_total,
                    "success_rate": _rate(succeeded, completed),
                    "failure_rate": _rate(failed, completed),
                    "last_run_at": _local(cur.get("last_run_at"), offset),
                    "last_success_at": _local(recent_success, offset),
                    "anomalies": detected,
                    "anomaly_count": len(detected),
                }
            )

    items.sort(key=lambda row: (-row["anomaly_count"], -row["failed"]))
    type_counts: dict[str, int] = {}
    for row in items:
        for anomaly in row["anomalies"]:
            atype = anomaly["anomaly_type"]
            type_counts[atype] = type_counts.get(atype, 0) + 1

    return {
        "items": items,
        "total": len(items),
        "type_counts": type_counts,
        "thresholds": thresholds,
        "anomaly_types": ANOMALY_TYPES,
        "window": {
            "from": _local(start, offset),
            "to": _local(end, offset),
            "timezone_offset_minutes": offset,
        },
        "baseline_window": {
            "from": _local(baseline_start, offset),
            "to": _local(baseline_end, offset),
        },
        "notes": [
            "异常识别为只读分析：不修改规则状态、不自动暂停、不自动重试。",
            "所有阈值集中在 ANALYTICS_ANOMALY_THRESHOLDS，未散落在业务代码中。",
            "样本量不足（run_total < min_runs）时不出异常结论，避免误判。",
        ],
    }
