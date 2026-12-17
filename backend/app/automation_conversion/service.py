"""P4-M20 自动化运行与业务转化显式关联服务。

本服务负责：验证证据链后，为「自动化运行实例」与「M14 转化归因」建立**显式、可证明**的关联。

边界（必须遵守）：
- 只接受系统实际能够证明的关联，**禁止**通过时间接近、相同标题、相同创建人、
  相同品牌等弱关系**单独**推断归属；
- **禁止**将自动化运行实例的任务产出直接认定为业务转化；
- **禁止**将普通 TrackingEvent 直接等同于 ConversionAttribution；
- 不改动 M14 归因模型定义，不把关联结果包装成因果关系；
- 每条关联必须记录关联依据（evidence）与证据来源（evidence_source）；
- 幂等：同一运行对同一转化只关联一次（唯一约束 + 存在即返回）；
- 跨品牌关联一律拒绝；
- 访客删除 / 转化删除 / consent 变化后，关联随源数据外键级联失效；
- 本模块只读时绝不写库；写库仅发生在显式 `build_*` 调用（服务端校验后）。

证据链（满足其一即建立「可证明关联」，且必须同时满足时间顺序与品牌一致）：
- E3 `trigger_asset_shared`：运行触发的事件 `object_type=content_asset` 且
  `object_id == conversion.content_asset_id`（非空）；
- E1 `task_asset_shared`：运行关联任务 `content_asset_id == conversion.content_asset_id`（非空）；
- E2 `task_campaign_shared`：运行关联任务 `campaign_id == conversion.campaign_id`（非空）。

附加条件（全部满足）：
- 运行与转化属于同一 brand_id；
- 转化事件 `is_conversion=True`；
- 转化事件时间 ≥ 运行开始时间（started_at 或 created_at）。

同一转化不得重复计入：统计按 `conversion_event_id` + `attribution_model` 去重，
不同 attribution_model 之间**禁止混合累加**。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.automation_conversion import AutomationConversionLink
from app.models.growth_automation import GrowthAutomationRun
from app.models.growth_execution import GrowthExecutionTask
from app.models.tracking import (
    ATTRIBUTION_MODELS,
    ConversionAttribution,
    ConversionDefinition,
    TrackingEvent,
)

# 触发事件为 content_asset 时的 object_type 值
TRIGGER_ASSET_OBJECT_TYPE = "content_asset"


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def _resolve_brand(auth: Any, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        _raise(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def _conversion_event(db: Session, attribution: ConversionAttribution) -> TrackingEvent | None:
    return db.get(TrackingEvent, attribution.conversion_event_id)


def _resolve_conversion_definition(
    db: Session, brand_id: uuid.UUID, event_name: str | None
) -> ConversionDefinition | None:
    if not event_name:
        return None
    return db.scalar(
        select(ConversionDefinition).where(
            ConversionDefinition.brand_id == brand_id,
            ConversionDefinition.event_name == event_name,
        )
    )


def _run_task(db: Session, run: GrowthAutomationRun) -> GrowthExecutionTask | None:
    if run.execution_task_id is None:
        return None
    return db.get(GrowthExecutionTask, run.execution_task_id)


def _run_trigger_object_id(db: Session, run: GrowthAutomationRun) -> uuid.UUID | None:
    """运行触发事件的 object_id（当 object_type=content_asset 时即 content_asset_id）。"""
    if run.event_id is None:
        return None
    from app.models.growth_automation import GrowthAutomationEvent

    event = db.get(GrowthAutomationEvent, run.event_id)
    if event is None or event.object_type != TRIGGER_ASSET_OBJECT_TYPE:
        return None
    return event.object_id


def _run_start_time(run: GrowthAutomationRun) -> datetime | None:
    return run.started_at or run.created_at


def _verify_evidence_chain(
    db: Session,
    run: GrowthAutomationRun,
    attribution: ConversionAttribution,
    conversion_event: TrackingEvent,
) -> dict[str, Any] | None:
    """验证证据链，返回 (link_type, evidence) 或 None（不可证明）。

    只接受真实数据库事实，不做启发式猜测。
    """
    if run.brand_id != attribution.brand_id:
        return None
    if not conversion_event.is_conversion:
        return None

    # 时间顺序：转化事件时间必须 ≥ 运行开始时间（转化在自动化执行之后或同时）
    run_start = _run_start_time(run)
    if run_start is not None and conversion_event.event_time < run_start:
        return None

    task = _run_task(db, run)
    trigger_asset_id = _run_trigger_object_id(db, run)

    # E3 触发-资产共享
    if (
        trigger_asset_id is not None
        and attribution.content_asset_id is not None
        and attribution.content_asset_id == trigger_asset_id
    ):
        return (
            "trigger_asset_shared",
            {
                "trigger_object_id": str(trigger_asset_id),
                "conversion_content_asset_id": str(attribution.content_asset_id),
                "run_event_id": str(run.event_id) if run.event_id else None,
                "conversion_event_id": str(conversion_event.id),
            },
        )

    if task is not None:
        # E1 任务-资产共享
        if (
            task.content_asset_id is not None
            and attribution.content_asset_id is not None
            and task.content_asset_id == attribution.content_asset_id
        ):
            return (
                "task_asset_shared",
                {
                    "task_id": str(task.id),
                    "task_content_asset_id": str(task.content_asset_id),
                    "conversion_content_asset_id": str(attribution.content_asset_id),
                    "conversion_event_id": str(conversion_event.id),
                },
            )
        # E2 任务-活动共享
        if (
            task.campaign_id is not None
            and attribution.campaign_id is not None
            and task.campaign_id == attribution.campaign_id
        ):
            return (
                "task_campaign_shared",
                {
                    "task_id": str(task.id),
                    "task_campaign_id": str(task.campaign_id),
                    "conversion_campaign_id": str(attribution.campaign_id),
                    "conversion_event_id": str(conversion_event.id),
                },
            )

    return None


def link_run_to_conversion(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    automation_run_id: uuid.UUID,
    conversion_attribution_id: uuid.UUID,
    *,
    created_by: str = "system",
) -> AutomationConversionLink:
    """为单个运行与单个转化建立关联（幂等）。

    服务端校验：权限、品牌一致、记录存在、证据链成立。证据链不成立时拒绝，
    绝不建立弱关联。
    """
    _resolve_brand(auth, brand_id)

    run = db.get(GrowthAutomationRun, automation_run_id)
    if run is None:
        _raise(404, "AUTOMATION_RUN_NOT_FOUND", "自动化运行实例不存在")
    if run.brand_id != brand_id:
        _raise(403, "BRAND_FORBIDDEN", "运行实例不属于该品牌")

    attribution = db.get(ConversionAttribution, conversion_attribution_id)
    if attribution is None:
        _raise(404, "CONVERSION_ATTRIBUTION_NOT_FOUND", "转化归因记录不存在")
    if attribution.brand_id != brand_id:
        _raise(403, "BRAND_FORBIDDEN", "转化归因不属于该品牌")

    # 幂等：已存在则直接返回（不重复写入）
    existing = db.scalar(
        select(AutomationConversionLink).where(
            AutomationConversionLink.automation_run_id == automation_run_id,
            AutomationConversionLink.conversion_attribution_id == conversion_attribution_id,
        )
    )
    if existing is not None:
        return existing

    conversion_event = _conversion_event(db, attribution)
    if conversion_event is None:
        _raise(422, "CONVERSION_EVENT_MISSING", "转化事件记录不存在，无法建立关联")

    chain = _verify_evidence_chain(db, run, attribution, conversion_event)
    if chain is None:
        _raise(
            422,
            "LINK_EVIDENCE_INSUFFICIENT",
            "关联证据不足：无法证明该自动化运行与该转化之间的可靠关联",
        )

    link_type, evidence = chain
    definition = _resolve_conversion_definition(db, brand_id, conversion_event.event_name)
    evidence_source = _evidence_source_for_link(link_type)

    link = AutomationConversionLink(
        brand_id=brand_id,
        automation_run_id=automation_run_id,
        conversion_attribution_id=conversion_attribution_id,
        conversion_event_id=conversion_event.id,
        conversion_definition_id=definition.id if definition else None,
        link_type=link_type,
        evidence=evidence,
        evidence_source=evidence_source,
        created_by=created_by,
    )
    db.add(link)
    db.flush()
    return link


def _evidence_source_for_link(link_type: str) -> str:
    if link_type == "trigger_asset_shared":
        return "automation_event.object_id;conversion.content_asset_id"
    if link_type == "task_asset_shared":
        return "task.content_asset_id;conversion.content_asset_id"
    if link_type == "task_campaign_shared":
        return "task.campaign_id;conversion.campaign_id"
    return ""


def build_links_for_run(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    automation_run_id: uuid.UUID,
    *,
    attribution_model: str | None = None,
    created_by: str = "system",
) -> dict[str, Any]:
    """为单个运行扫描所有可证明关联的转化并幂等构建关联。"""
    _resolve_brand(auth, brand_id)
    if attribution_model is not None and attribution_model not in ATTRIBUTION_MODELS:
        _raise(422, "INVALID_ATTRIBUTION_MODEL", f"归因模型非法：{attribution_model}")

    run = db.get(GrowthAutomationRun, automation_run_id)
    if run is None:
        _raise(404, "AUTOMATION_RUN_NOT_FOUND", "自动化运行实例不存在")
    if run.brand_id != brand_id:
        _raise(403, "BRAND_FORBIDDEN", "运行实例不属于该品牌")

    run_start = _run_start_time(run)
    conditions = [
        ConversionAttribution.brand_id == brand_id,
    ]
    if attribution_model is not None:
        conditions.append(ConversionAttribution.attribution_model == attribution_model)
    if run_start is not None:
        # 只考虑运行开始之后发生的转化事件
        conditions.append(
            ConversionAttribution.id.in_(
                select(ConversionAttribution.id)
                .join(TrackingEvent, TrackingEvent.id == ConversionAttribution.conversion_event_id)
                .where(
                    ConversionAttribution.brand_id == brand_id,
                    TrackingEvent.is_conversion.is_(True),
                    TrackingEvent.event_time >= run_start,
                )
            )
        )
    else:
        conditions.append(
            ConversionAttribution.id.in_(
                select(ConversionAttribution.id)
                .join(TrackingEvent, TrackingEvent.id == ConversionAttribution.conversion_event_id)
                .where(
                    ConversionAttribution.brand_id == brand_id,
                    TrackingEvent.is_conversion.is_(True),
                )
            )
        )

    candidates = db.execute(
        select(ConversionAttribution).where(*conditions)
    ).scalars().all()

    linked = 0
    rejected = 0
    for attribution in candidates:
        conversion_event = _conversion_event(db, attribution)
        if conversion_event is None:
            rejected += 1
            continue
        chain = _verify_evidence_chain(db, run, attribution, conversion_event)
        if chain is None:
            rejected += 1
            continue
        existing = db.scalar(
            select(AutomationConversionLink).where(
                AutomationConversionLink.automation_run_id == automation_run_id,
                AutomationConversionLink.conversion_attribution_id == attribution.id,
            )
        )
        if existing is not None:
            continue
        link_type, evidence = chain
        definition = _resolve_conversion_definition(db, brand_id, conversion_event.event_name)
        db.add(
            AutomationConversionLink(
                brand_id=brand_id,
                automation_run_id=automation_run_id,
                conversion_attribution_id=attribution.id,
                conversion_event_id=conversion_event.id,
                conversion_definition_id=definition.id if definition else None,
                link_type=link_type,
                evidence=evidence,
                evidence_source=_evidence_source_for_link(link_type),
                created_by=created_by,
            )
        )
        linked += 1

    db.flush()
    return {"run_id": str(automation_run_id), "linked": linked, "rejected": rejected}


def build_links_for_brand(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    *,
    attribution_model: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    created_by: str = "system",
) -> dict[str, Any]:
    """为品牌内所有运行批量构建关联（幂等，维护用）。

    只扫描指定时间窗口内的运行实例，验证证据链后写入关联。
    """
    _resolve_brand(auth, brand_id)
    if attribution_model is not None and attribution_model not in ATTRIBUTION_MODELS:
        _raise(422, "INVALID_ATTRIBUTION_MODEL", f"归因模型非法：{attribution_model}")

    run_conditions = [GrowthAutomationRun.brand_id == brand_id]
    if date_from is not None:
        run_conditions.append(GrowthAutomationRun.created_at >= date_from)
    if date_to is not None:
        run_conditions.append(GrowthAutomationRun.created_at < date_to)

    runs = db.execute(
        select(GrowthAutomationRun).where(*run_conditions).order_by(GrowthAutomationRun.created_at)
    ).scalars().all()

    total_runs = len(runs)
    linked_runs = 0
    total_links = 0
    for run in runs:
        result = build_links_for_run(
            db,
            auth,
            brand_id,
            run.id,
            attribution_model=attribution_model,
            created_by=created_by,
        )
        if result["linked"] > 0:
            linked_runs += 1
        total_links += result["linked"]

    db.flush()
    return {
        "brand_id": str(brand_id),
        "total_runs_scanned": total_runs,
        "runs_with_links": linked_runs,
        "total_links_created": total_links,
    }
