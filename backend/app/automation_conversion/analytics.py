"""P4-M20 自动化转化关联分析（只读统计服务）。

边界（必须遵守）：
- 本模块只读：不创建/修改任何关联记录、运行实例、转化记录；
  所有查询强制带 `brand_id` 过滤，跨品牌聚合一律拒绝；
- 统计必须显式指定 `attribution_model`，不同归因模型的结果**禁止混合累加**
  （M14 同一转化在多模型下各存一行，只在单一模型内计数）；
- 同一转化只计一次：所有"转化数"均按 `conversion_event_id` 去重；
- 关联覆盖率 ≠ 转化率：`linkage_coverage` 是运行实例的关联覆盖率，
  不是自动化导致的转化率；关联存在不代表因果；
- 分母为零返回 `None`（JSON `null`），不返回 0% 造成误导；
- 不可归因数据单独呈现，不猜测、不估算；
- 时区：时间边界按 `timezone_offset_minutes` 换算，分组先换算到业务时区再截断。

口径说明（时间轴）：
- 运行侧统计（运行实例数、可关联运行数）按 `growth_automation_runs.created_at`；
- 转化侧统计（可归因/不可归因转化数、趋势）按 `tracking_events.event_time`；
- 两条时间轴在响应中明确标注，不得混算。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.automation_conversion import service as link_service
from app.models.automation_conversion import AutomationConversionLink
from app.models.growth_automation import GrowthAutomationEvent, GrowthAutomationRun
from app.models.growth_execution import GrowthExecutionTask
from app.models.tracking import (
    ATTRIBUTION_MODELS,
    ConversionAttribution,
    ConversionDefinition,
    TrackingEvent,
)
from app.growth_automation.analytics import (
    MAX_TREND_BUCKETS,
    TREND_GRANULARITIES,
    resolve_window,
)

LINK_TYPE_LABELS: dict[str, str] = {
    "trigger_asset_shared": "触发事件与转化共享内容资产",
    "task_asset_shared": "自动化任务与转化共享内容资产",
    "task_campaign_shared": "自动化任务与转化共享营销活动",
}


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def _resolve_brand(auth: Any, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        _raise(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def _rate(numerator: int | None, denominator: int | None) -> float | None:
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


def _parse_rule_ids(raw: str | None) -> list[uuid.UUID] | None:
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


def _parse_definition_ids(raw: str | None) -> list[uuid.UUID] | None:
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
            _raise(422, "INVALID_DEFINITION_ID", f"转化定义 ID 非法：{text}")
    return ids or None


def _validate_attribution_model(attribution_model: str) -> str:
    if attribution_model not in ATTRIBUTION_MODELS:
        _raise(
            422,
            "INVALID_ATTRIBUTION_MODEL",
            f"归因模型非法：{attribution_model}，允许值：{', '.join(ATTRIBUTION_MODELS)}",
        )
    return attribution_model


# ============================================================
# 公共子查询：模型内 link（按 attribution_model 过滤，绝不混合模型）
# ============================================================


def _model_links(
    brand_id: uuid.UUID,
    start: datetime,
    end: datetime,
    attribution_model: str,
    rule_ids: list[uuid.UUID] | None = None,
    definition_ids: list[uuid.UUID] | None = None,
) -> Select[Any]:
    """窗口内（按转化事件时间）、指定归因模型的关联记录（每转化事件可能多行）。

    返回的查询已 join ConversionAttribution 与 TrackingEvent（模型与时间轴过滤依赖它们）；
    GrowthAutomationRun 的 join 由调用方按需追加（避免重复 join）。
    """
    stmt = (
        select(AutomationConversionLink)
        .join(
            ConversionAttribution,
            ConversionAttribution.id == AutomationConversionLink.conversion_attribution_id,
        )
        .join(
            TrackingEvent,
            TrackingEvent.id == AutomationConversionLink.conversion_event_id,
        )
        .where(
            AutomationConversionLink.brand_id == brand_id,
            ConversionAttribution.attribution_model == attribution_model,
            TrackingEvent.event_time >= start,
            TrackingEvent.event_time < end,
        )
    )
    if rule_ids:
        stmt = stmt.where(
            AutomationConversionLink.automation_run_id.in_(
                select(GrowthAutomationRun.id).where(
                    GrowthAutomationRun.brand_id == brand_id,
                    GrowthAutomationRun.rule_id.in_(rule_ids),
                )
            )
        )
    if definition_ids:
        stmt = stmt.where(
            AutomationConversionLink.conversion_definition_id.in_(definition_ids)
        )
    return stmt


def _window_conversion_event_ids(
    brand_id: uuid.UUID,
    start: datetime,
    end: datetime,
    attribution_model: str,
) -> Select[Any]:
    """窗口内有该模型归因记录的转化事件 ID 集（分母：总转化）。"""
    return (
        select(ConversionAttribution.conversion_event_id)
        .join(TrackingEvent, TrackingEvent.id == ConversionAttribution.conversion_event_id)
        .where(
            ConversionAttribution.brand_id == brand_id,
            ConversionAttribution.attribution_model == attribution_model,
            TrackingEvent.is_conversion.is_(True),
            TrackingEvent.event_time >= start,
            TrackingEvent.event_time < end,
        )
        .distinct()
    )


# ============================================================
# 运行侧关联覆盖分子（按 run.created_at 确定 cohort，与分母同轴）
# ============================================================
#
# R1 修复：关联覆盖率的分子与分母必须统一为"自动化运行 cohort"（按
# `growth_automation_runs.created_at` 确定窗口范围），不能按转化事件时间
# （`tracking_events.event_time`）过滤关联后再统计运行。
# 否则会：
#   - 将"运行在窗口外、但转化事件在窗口内"的运行误计入分子；
#   - 将"运行在窗口内、但转化事件在窗口外"的关联错误排除。
# 下列两个查询只按运行创建时间确定 cohort，join 归因仅用于取当前模型，
# **不按转化事件时间过滤**，保证分子严格是运行 cohort 的子集。


def _linked_run_ids_in_window(
    db: Session,
    brand_id: uuid.UUID,
    start: datetime,
    end: datetime,
    attribution_model: str,
    rule_ids: list[uuid.UUID] | None = None,
) -> set[uuid.UUID]:
    """窗口内（按 run.created_at）存在当前模型有效关联的运行 id 集合。

    分子：上述运行 cohort 中至少存在一条指定归因模型有效显式关联的运行实例
    （去重）。严格是分母（窗口内全部运行）的子集：只统计 created_at 位于
    窗口内的运行，不因转化事件时间在窗口外而排除。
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
            GrowthAutomationRun.created_at >= start,
            GrowthAutomationRun.created_at < end,
        )
    )
    if rule_ids:
        stmt = stmt.where(GrowthAutomationRun.rule_id.in_(rule_ids))
    return set(db.execute(stmt.distinct()).scalars().all())


def _linked_run_counts_by_rule(
    db: Session,
    brand_id: uuid.UUID,
    start: datetime,
    end: datetime,
    attribution_model: str,
    rule_ids: list[uuid.UUID] | None = None,
) -> dict[str, int]:
    """按规则分组的窗口内（按 run.created_at）存在当前模型关联的运行数。

    分子严格是各规则分母（窗口内该规则运行数）的子集；按 run.rule_id 分组，
    不将其他规则的运行计入，不按转化事件时间过滤。
    """
    stmt = (
        select(
            GrowthAutomationRun.rule_id,
            func.count(func.distinct(GrowthAutomationRun.id)),
        )
        .join(
            AutomationConversionLink,
            AutomationConversionLink.automation_run_id == GrowthAutomationRun.id,
        )
        .join(
            ConversionAttribution,
            ConversionAttribution.id == AutomationConversionLink.conversion_attribution_id,
        )
        .where(
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.created_at >= start,
            GrowthAutomationRun.created_at < end,
            AutomationConversionLink.brand_id == brand_id,
            ConversionAttribution.attribution_model == attribution_model,
        )
    )
    if rule_ids:
        stmt = stmt.where(GrowthAutomationRun.rule_id.in_(rule_ids))
    rows = db.execute(stmt.group_by(GrowthAutomationRun.rule_id)).all()
    return {str(rule_id): int(count) for rule_id, count in rows}


# ============================================================
# M20-03 分析 API：转化关联总览
# ============================================================


def overview(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    attribution_model: str,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
) -> dict[str, Any]:
    _resolve_brand(auth, brand_id)
    _validate_attribution_model(attribution_model)
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)
    rule_ids = _parse_rule_ids(rule_ids_raw)

    # ---- 运行侧（按 run.created_at 时间轴）----
    run_filters = [
        GrowthAutomationRun.brand_id == brand_id,
        GrowthAutomationRun.created_at >= start,
        GrowthAutomationRun.created_at < end,
    ]
    if rule_ids:
        run_filters.append(GrowthAutomationRun.rule_id.in_(rule_ids))
    automation_runs_total = int(
        db.scalar(
            select(func.count()).select_from(GrowthAutomationRun).where(*run_filters)
        )
        or 0
    )

    # ---- 转化侧（按 event_time 时间轴，单一归因模型）----
    links_stmt = _model_links(brand_id, start, end, attribution_model, rule_ids)

    # 可可靠关联的运行实例数（运行侧：按 run.created_at 确定 cohort，与分母同轴；
    # 严格是分母子集，不因转化事件时间在窗口外而排除、不把窗口外运行计入）
    linked_run_ids = _linked_run_ids_in_window(
        db, brand_id, start, end, attribution_model, rule_ids
    )
    runs_with_links = len(linked_run_ids)

    # 可归因转化数：去重 conversion_event_id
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

    # 关联的 TrackingEvent 数 = 去重转化事件数（口径同上，单独字段呈现）
    linked_tracking_events = attributable_conversions

    # link 总数（不去重，含同一转化关联多个运行的情况）
    total_links = int(db.scalar(links_stmt.with_only_columns(func.count())) or 0)

    # 窗口内总转化（分母，单一模型）
    total_conversions = int(
        db.scalar(
            select(func.count()).select_from(
                _window_conversion_event_ids(brand_id, start, end, attribution_model).subquery()
            )
        )
        or 0
    )
    unattributed_conversions = total_conversions - attributable_conversions

    # ---- 关联证据完整度：evidence 非空且含 conversion_event_id 的 link 占比 ----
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

    # ---- 任务产出与最终转化的独立统计 ----
    # 任务产出：窗口内 link 涉及的运行中创建了执行任务的运行数（任务产出 ≠ 转化）
    runs_with_task_output = 0
    if linked_run_ids:
        runs_with_task_output = int(
            db.scalar(
                select(func.count())
                .select_from(GrowthAutomationRun)
                .where(
                    GrowthAutomationRun.brand_id == brand_id,
                    GrowthAutomationRun.id.in_(linked_run_ids),
                    GrowthAutomationRun.execution_task_id.isnot(None),
                )
            )
            or 0
        )

    # ---- 覆盖率（运行关联覆盖率，不是转化率）----
    linkage_coverage = _rate(runs_with_links, automation_runs_total)

    unavailable_reasons: list[str] = []
    if automation_runs_total == 0:
        unavailable_reasons.append("窗口内没有自动化运行实例，覆盖率不可计算")
    if total_conversions == 0:
        unavailable_reasons.append("窗口内没有该归因模型下的转化记录，转化占比不可计算")

    return {
        "brand_id": str(brand_id),
        "attribution_model": attribution_model,
        "window": {"start": _iso(start), "end": _iso(end), "timezone_offset_minutes": offset},
        "time_axes": {
            "runs": "growth_automation_runs.created_at（运行关联覆盖率以运行创建时间确定 cohort）",
            "conversions": "tracking_events.event_time（转化指标以转化事件时间确定统计窗口）",
        },
        "automation_runs_total": automation_runs_total,
        "runs_with_links": runs_with_links,
        "linked_tracking_events": linked_tracking_events,
        "attributable_conversions": attributable_conversions,
        "unattributed_conversions": unattributed_conversions,
        "total_conversions": total_conversions,
        "total_links": total_links,
        "linkage_coverage": linkage_coverage,
        "evidence_completeness": evidence_completeness,
        "task_output": {
            "runs_with_task_output": runs_with_task_output,
            "note": "任务产出是自动化创建的执行任务数，不是业务转化；任务产出不得直接计为转化",
        },
        "unavailable_reasons": unavailable_reasons,
        "metric_notes": [
            "linkage_coverage 是自动化运行实例的关联覆盖率（有可证明转化关联的运行 / 窗口内运行总数），不是转化率",
            "运行关联覆盖率按运行创建时间（growth_automation_runs.created_at）确定运行 cohort，分子严格是分母子集；转化指标按转化事件时间（tracking_events.event_time）确定统计窗口，两者时间轴不同，不得混算",
            "关联存在不代表因果关系：自动化运行与转化存在可证明关联，不代表自动化造成了转化",
            "所有转化计数按 conversion_event_id 去重，同一转化只计一次",
            f"统计只在单一归因模型 {attribution_model} 内进行，不同模型结果禁止混合累加",
        ],
    }


# ============================================================
# M20-03 分析 API：规则维度关联表现
# ============================================================


def rules(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    attribution_model: str,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    _resolve_brand(auth, brand_id)
    _validate_attribution_model(attribution_model)
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)
    rule_ids = _parse_rule_ids(rule_ids_raw)

    # 窗口内的运行（按 run.created_at）
    run_filters = [
        GrowthAutomationRun.brand_id == brand_id,
        GrowthAutomationRun.created_at >= start,
        GrowthAutomationRun.created_at < end,
    ]
    if rule_ids:
        run_filters.append(GrowthAutomationRun.rule_id.in_(rule_ids))
    runs = db.execute(
        select(
            GrowthAutomationRun.rule_id,
            func.count().label("run_count"),
        )
        .where(*run_filters)
        .group_by(GrowthAutomationRun.rule_id)
    ).all()
    run_counts = {str(r.rule_id): int(r.run_count) for r in runs}

    # 该模型下、窗口内（event_time）的 link 按规则分组（转化侧：linked_conversions 按 event_time 去重）
    links_stmt = (
        _model_links(brand_id, start, end, attribution_model, rule_ids)
        .join(
            GrowthAutomationRun,
            GrowthAutomationRun.id == AutomationConversionLink.automation_run_id,
        )
    )

    # 规则 → 去重转化数（转化侧，按 event_time 去重）
    distinct_conversions = db.execute(
        links_stmt.with_only_columns(
            GrowthAutomationRun.rule_id,
            func.count(func.distinct(AutomationConversionLink.conversion_event_id)).label("conv"),
        )
        .group_by(GrowthAutomationRun.rule_id)
    ).all()
    rule_conversions = {str(r.rule_id): int(r.conv) for r in distinct_conversions}

    # 规则 → link 数（转化侧，不去重；按 event_time）
    link_rows = db.execute(
        links_stmt.with_only_columns(
            GrowthAutomationRun.rule_id,
            func.count().label("links"),
        )
        .group_by(GrowthAutomationRun.rule_id)
    ).all()
    rule_links = {str(r.rule_id): int(r.links) for r in link_rows}

    # 规则 → 可关联运行数（运行侧：按 run.created_at 确定 cohort，严格是各规则分母子集）
    rule_linked_runs = _linked_run_counts_by_rule(
        db, brand_id, start, end, attribution_model, rule_ids
    )

    # 规则名称
    from app.models.growth_automation import GrowthAutomationRule

    rule_names: dict[str, str] = {}
    for rid in set(list(run_counts) + list(rule_conversions)):
        rule = db.get(GrowthAutomationRule, uuid.UUID(rid))
        rule_names[rid] = rule.name if rule else "(已删除规则)"

    all_rule_ids = sorted(set(list(run_counts) + list(rule_conversions)))
    total = len(all_rule_ids)
    page_ids = all_rule_ids[(page - 1) * page_size : (page - 1) * page_size + page_size]

    items = [
        {
            "rule_id": rid,
            "rule_name": rule_names.get(rid, "(已删除规则)"),
            "automation_runs_total": run_counts.get(rid, 0),
            "runs_with_links": rule_linked_runs.get(rid, 0),
            "linked_conversions": rule_conversions.get(rid, 0),
            "total_links": rule_links.get(rid, 0),
            "linkage_coverage": _rate(rule_linked_runs.get(rid, 0), run_counts.get(rid, 0)),
        }
        for rid in page_ids
    ]
    return {
        "brand_id": str(brand_id),
        "attribution_model": attribution_model,
        "window": {"start": _iso(start), "end": _iso(end)},
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "metric_notes": [
            "runs_with_links 与 automation_runs_total 均按运行创建时间（growth_automation_runs.created_at）确定运行 cohort，分子严格是分母子集；linked_conversions / total_links 按转化事件时间（tracking_events.event_time）统计，两条时间轴不同，不得混算",
            "linked_conversions 按转化事件去重，同一转化在同一规则下只计一次",
            "同一转化可能同时出现在多个规则的统计中（跨规则不去重），各规则行只反映该规则自身的关联规模",
        ],
    }


# ============================================================
# M20-03 分析 API：转化趋势
# ============================================================


def _bucket_start(value: datetime, granularity: str, tz: timezone) -> date:
    """把 UTC 时间换算到业务时区后截断到桶起点（正确处理跨月/跨年）。"""
    local = value.astimezone(tz).date()
    if granularity == "day":
        return local
    if granularity == "week":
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
    first = _bucket_start(start, granularity, tz)
    last = _bucket_start(end - timedelta(microseconds=1), granularity, tz)
    buckets: list[date] = []
    cursor = first
    while cursor <= last and len(buckets) < MAX_TREND_BUCKETS:
        buckets.append(cursor)
        cursor = _next_bucket(cursor, granularity)
    return buckets


def trends(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    attribution_model: str,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    granularity: str = "day",
    rule_ids_raw: str | None = None,
) -> dict[str, Any]:
    """按日/周/月的转化趋势：可归因转化 / 总转化 / 不可归因转化。

    内存分桶（与 M19 trends 相同口径），空桶显式返回 0。
    """
    _resolve_brand(auth, brand_id)
    _validate_attribution_model(attribution_model)
    if granularity not in TREND_GRANULARITIES:
        _raise(422, "INVALID_GRANULARITY", f"粒度非法：{granularity}")
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)
    rule_ids = _parse_rule_ids(rule_ids_raw)
    tz = timezone(timedelta(minutes=offset))

    buckets = _bucket_range(start, end, granularity, tz)
    index = {b: i for i, b in enumerate(buckets)}
    size = len(buckets)
    total_counts = [0] * size

    # 全部转化（分母，单一模型；每转化事件一行归因）
    total_rows = db.execute(
        select(TrackingEvent.event_time)
        .join(ConversionAttribution, ConversionAttribution.conversion_event_id == TrackingEvent.id)
        .where(
            ConversionAttribution.brand_id == brand_id,
            ConversionAttribution.attribution_model == attribution_model,
            TrackingEvent.is_conversion.is_(True),
            TrackingEvent.event_time >= start,
            TrackingEvent.event_time < end,
        )
    ).all()
    for (event_time,) in total_rows:
        idx = index.get(_bucket_start(event_time, granularity, tz))
        if idx is not None:
            total_counts[idx] += 1

    # 可归因转化（分子，去重 conversion_event_id）
    links_stmt = _model_links(brand_id, start, end, attribution_model, rule_ids)
    attr_event_times = db.execute(
        links_stmt.with_only_columns(
            AutomationConversionLink.conversion_event_id, TrackingEvent.event_time
        ).distinct(AutomationConversionLink.conversion_event_id)
    ).all()
    seen_events: set[uuid.UUID] = set()
    attr_counts = [0] * size
    for row in attr_event_times:
        event_id, event_time = row[0], row[1]
        if event_id in seen_events:
            continue
        seen_events.add(event_id)
        idx = index.get(_bucket_start(event_time, granularity, tz))
        if idx is not None:
            attr_counts[idx] += 1

    series = [
        {
            "bucket": b.isoformat(),
            "attributable_conversions": attr_counts[i],
            "total_conversions": total_counts[i],
            "unattributed_conversions": total_counts[i] - attr_counts[i],
        }
        for i, b in enumerate(buckets)
    ]

    return {
        "brand_id": str(brand_id),
        "attribution_model": attribution_model,
        "granularity": granularity,
        "window": {"start": _iso(start), "end": _iso(end)},
        "series": series,
        "metric_notes": [
            "时间轴为转化事件时间（tracking_events.event_time，按业务时区分桶）",
            "attributable_conversions 按转化事件去重；unattributed = total - attributable",
            "空桶显式返回 0（真实零值），不是数据缺失",
        ],
    }


# ============================================================
# M20-03 分析 API：关联证据明细
# ============================================================


def evidence(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    attribution_model: str,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
    definition_ids_raw: str | None = None,
    link_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    _resolve_brand(auth, brand_id)
    _validate_attribution_model(attribution_model)
    if link_type is not None and link_type not in LINK_TYPE_LABELS:
        _raise(422, "INVALID_LINK_TYPE", f"关联类型非法：{link_type}")
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)
    rule_ids = _parse_rule_ids(rule_ids_raw)
    definition_ids = _parse_definition_ids(definition_ids_raw)

    stmt = _model_links(brand_id, start, end, attribution_model, rule_ids, definition_ids)
    if link_type:
        stmt = stmt.where(AutomationConversionLink.link_type == link_type)

    total = int(db.scalar(stmt.with_only_columns(func.count())) or 0)
    rows = db.execute(
        stmt.order_by(AutomationConversionLink.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    # 附加运行与规则信息（用于从证据回溯到运行实例与规则）
    from app.models.growth_automation import GrowthAutomationRule

    run_ids = {r.automation_run_id for r in rows}
    runs = {
        str(r.id): r
        for r in (
            db.execute(
                select(GrowthAutomationRun).where(GrowthAutomationRun.id.in_(run_ids))
            ).scalars().all()
            if run_ids
            else []
        )
    }
    rule_cache: dict[str, str | None] = {}
    items = []
    for r in rows:
        run = runs.get(str(r.automation_run_id))
        rule_name = None
        if run is not None:
            rid = str(run.rule_id)
            if rid not in rule_cache:
                rule = db.get(GrowthAutomationRule, run.rule_id)
                rule_cache[rid] = rule.name if rule else "(已删除规则)"
            rule_name = rule_cache[rid]
        definition = (
            db.get(ConversionDefinition, r.conversion_definition_id)
            if r.conversion_definition_id
            else None
        )
        items.append(
            {
                "link_id": str(r.id),
                "automation_run_id": str(r.automation_run_id),
                "rule_id": str(run.rule_id) if run else None,
                "rule_name": rule_name,
                "run_status": run.status if run else None,
                "conversion_attribution_id": str(r.conversion_attribution_id),
                "conversion_event_id": str(r.conversion_event_id),
                "conversion_definition_id": str(r.conversion_definition_id)
                if r.conversion_definition_id
                else None,
                "conversion_definition_name": definition.display_name if definition else None,
                "link_type": r.link_type,
                "link_type_label": LINK_TYPE_LABELS.get(r.link_type, r.link_type),
                "evidence": r.evidence,
                "evidence_source": r.evidence_source,
                "created_by": r.created_by,
                "created_at": _local(r.created_at, offset),
            }
        )
    return {
        "brand_id": str(brand_id),
        "attribution_model": attribution_model,
        "window": {"start": _iso(start), "end": _iso(end)},
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


# ============================================================
# M20-03 分析 API：不可归因记录
# ============================================================


# 不可归因原因分类（只基于可验证的数据事实，不猜测）
UNATTRIBUTED_REASONS: dict[str, str] = {
    "no_object_reference": "转化事件未引用任何内容资产或营销活动，不存在建立对象级证据的基础",
    "no_matching_automation_run": "转化引用的业务对象在窗口内没有任何自动化运行（触发或任务）指向同一对象",
    "time_order_insufficient": "存在指向同一对象的自动化运行，但转化发生在运行开始之前，时间顺序证据不成立",
    "unknown": "存在对象级候选但证据链校验未通过（不猜测具体原因）",
}


def unattributed(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    attribution_model: str,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    offset_minutes: int = 480,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    _resolve_brand(auth, brand_id)
    _validate_attribution_model(attribution_model)
    start, end, offset = resolve_window(date_from, date_to, offset_minutes)

    # 窗口内该模型下有归因记录的转化事件
    conversion_stmt = (
        select(TrackingEvent, ConversionAttribution.id.label("attribution_id"))
        .join(
            ConversionAttribution,
            ConversionAttribution.conversion_event_id == TrackingEvent.id,
        )
        .where(
            ConversionAttribution.brand_id == brand_id,
            ConversionAttribution.attribution_model == attribution_model,
            TrackingEvent.is_conversion.is_(True),
            TrackingEvent.event_time >= start,
            TrackingEvent.event_time < end,
        )
        .order_by(TrackingEvent.event_time.desc())
    )
    rows = db.execute(conversion_stmt).all()

    # 已建立关联的转化事件集合（该品牌、该模型——不同模型结果禁止混合）
    model_linked = set(
        db.execute(
            select(AutomationConversionLink.conversion_event_id)
            .join(
                ConversionAttribution,
                ConversionAttribution.id == AutomationConversionLink.conversion_attribution_id,
            )
            .where(
                AutomationConversionLink.brand_id == brand_id,
                ConversionAttribution.attribution_model == attribution_model,
            )
        ).scalars().all()
    )

    unattributed_rows = [r for r in rows if r[0].id not in model_linked]
    total = len(unattributed_rows)
    page_rows = unattributed_rows[(page - 1) * page_size : (page - 1) * page_size + page_size]

    # 原因分类（逐条基于数据事实判断）
    reason_counts: dict[str, int] = {}
    items = []
    for row in page_rows:
        ev, attribution_id = row[0], row[1]
        reason = _classify_unattributed(db, brand_id, ev)
        reason_counts[reason] = reason_counts.get(reason, 0) + 1
        items.append(
            {
                "conversion_event_id": str(ev.id),
                "conversion_attribution_id": str(attribution_id),
                "event_name": ev.event_name,
                "event_time": _local(ev.event_time, offset),
                "content_asset_id": str(ev.content_asset_id) if ev.content_asset_id else None,
                "campaign_id": str(ev.campaign_id) if ev.campaign_id else None,
                "reason": reason,
                "reason_label": UNATTRIBUTED_REASONS.get(reason, reason),
            }
        )

    return {
        "brand_id": str(brand_id),
        "attribution_model": attribution_model,
        "window": {"start": _iso(start), "end": _iso(end)},
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "reasons": [
            {"reason": k, "label": v, "count": reason_counts.get(k, 0)}
            for k, v in UNATTRIBUTED_REASONS.items()
            if k in reason_counts
        ],
        "metric_notes": [
            "不可归因记录是窗口内（该归因模型下）没有任何可证明自动化关联的转化事件",
            "原因分类只基于可验证的数据事实，不代表这些转化与自动化存在任何关系",
        ],
    }


def _classify_unattributed(
    db: Session, brand_id: uuid.UUID, ev: TrackingEvent
) -> str:
    """基于数据事实分类不可归因原因（不猜测）。"""
    if ev.content_asset_id is None and ev.campaign_id is None:
        return "no_object_reference"

    # 查找指向同一对象的自动化运行（触发事件或任务）
    run_ids: set[uuid.UUID] = set()
    if ev.content_asset_id is not None:
        # 触发事件共享资产
        trigger_runs = db.execute(
            select(GrowthAutomationRun.id)
            .join(GrowthAutomationEvent, GrowthAutomationEvent.id == GrowthAutomationRun.event_id)
            .where(
                GrowthAutomationRun.brand_id == brand_id,
                GrowthAutomationEvent.object_type == link_service.TRIGGER_ASSET_OBJECT_TYPE,
                GrowthAutomationEvent.object_id == ev.content_asset_id,
            )
        ).scalars().all()
        run_ids.update(trigger_runs)
        # 任务共享资产
        task_runs_asset = db.execute(
            select(GrowthAutomationRun.id)
            .join(GrowthExecutionTask, GrowthExecutionTask.id == GrowthAutomationRun.execution_task_id)
            .where(
                GrowthAutomationRun.brand_id == brand_id,
                GrowthExecutionTask.content_asset_id == ev.content_asset_id,
            )
        ).scalars().all()
        run_ids.update(task_runs_asset)
    if ev.campaign_id is not None:
        task_runs = db.execute(
            select(GrowthAutomationRun.id)
            .join(GrowthExecutionTask, GrowthExecutionTask.id == GrowthAutomationRun.execution_task_id)
            .where(
                GrowthAutomationRun.brand_id == brand_id,
                GrowthExecutionTask.campaign_id == ev.campaign_id,
            )
        ).scalars().all()
        run_ids.update(task_runs)

    if not run_ids:
        return "no_matching_automation_run"

    # 存在共享对象的运行：检查是否有任何一个满足时间顺序
    for rid in run_ids:
        run = db.get(GrowthAutomationRun, rid)
        if run is None:
            continue
        run_start = run.started_at or run.created_at
        if run_start is not None and ev.event_time >= run_start:
            return "unknown"  # 有候选但完整证据链校验未通过（不猜测具体原因）
    return "time_order_insufficient"
