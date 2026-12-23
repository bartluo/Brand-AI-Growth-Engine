"""P4-M16 增长执行编排与任务闭环服务。

职责：
- 执行计划：只从 M15 已批准决策创建，固化决策只读快照，阻断跨品牌关联与重复计划；
- 执行任务：创建/编辑/分派/领取/开始/阻塞/恢复/完成/取消，全部写入追加式历史；
- 跨模块联动：只引用真实业务对象（内容资产与版本、M13 优化任务、M11 活动、
  M09 平台版本、M10 排期、M07 发布记录），只做关联与读取，不越权执行；
- 任务模板：按决策类型给出建议任务，仅生成本地待办，不触发任何外部动作。

硬性边界：
- 不修改 M15 决策与证据快照；
- 不新增第二套内容系统/发布日历，不绕过 M08 审核、M10 排期、M07 发布；
- 不修改预算、不投放广告、不扣款、不伪造发布结果或平台回执。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.core.exceptions import AppError, NotFoundError
from app.growth_execution import rules
from app.growth_automation.outbox import emit_business_event
from app.models import (
    Brand,
    ContentAsset,
    ContentPlatformVariant,
    ContentVersion,
    GrowthCampaign,
    GrowthDecision,
    GrowthExecutionPlan,
    GrowthExecutionPlanHistory,
    GrowthExecutionTask,
    GrowthExecutionTaskHistory,
    PublishingRecord,
    SEOOptimizationTask,
    User,
)
from app.models.content_schedule import ContentSchedule

DEFAULT_PAGE_SIZE = 20
DUE_SOON_DAYS = 3

# P4-M17-R1: 任务动作 → 自动化事件白名单类型。start/cancel 不在白名单，不触发自动化。
TASK_ACTION_EVENT = {
    "claim": "task.assigned",
    "assign": "task.assigned",
    "block": "task.blocked",
    "resume": "task.resumed",
    "complete": "task.completed",
}

PLAN_SORT_FIELDS = {
    "created_at": GrowthExecutionPlan.created_at,
    "due_at": GrowthExecutionPlan.due_at,
    "updated_at": GrowthExecutionPlan.updated_at,
}
TASK_SORT_FIELDS = {
    "created_at": GrowthExecutionTask.created_at,
    "due_at": GrowthExecutionTask.due_at,
    "updated_at": GrowthExecutionTask.updated_at,
    "priority": GrowthExecutionTask.priority,
}


class ApiException(AppError):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(code=code, message=message, status_code=status_code)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _actor(auth: AuthContext) -> str:
    if auth.user_id:
        return f"user:{auth.user_id}"
    if auth.api_key_id:
        return f"apikey:{auth.api_key_id}"
    return "system"


def resolve_brand(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    if db.get(Brand, brand_id) is None:
        raise ApiException(404, "BRAND_NOT_FOUND", "品牌不存在")
    return brand_id


def _range_bounds(begin: date, end: date) -> tuple[datetime, datetime]:
    return (
        datetime.combine(begin, datetime.min.time(), tzinfo=timezone.utc),
        datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc),
    )


def _validate_range(start_at: datetime | None, due_at: datetime | None) -> None:
    if start_at and due_at and _aware(start_at) > _aware(due_at):
        raise ApiException(422, "INVALID_RANGE", "开始时间不能晚于截止时间")


def _owner_or_422(db: Session, owner_user_id: uuid.UUID | None) -> uuid.UUID | None:
    if owner_user_id is None:
        return None
    if db.get(User, owner_user_id) is None:
        raise ApiException(422, "INVALID_OWNER", "负责人账号不存在")
    return owner_user_id


def _user_names(db: Session, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    wanted = {item for item in ids if item}
    if not wanted:
        return {}
    rows = db.execute(select(User.id, User.username).where(User.id.in_(wanted))).all()
    return {row[0]: row[1] for row in rows}


# ============================================================
# 决策只读快照
# ============================================================

def _decision_snapshot(decision: GrowthDecision) -> dict[str, Any]:
    """固化决策只读快照；写入后本模块不再提供任何修改入口。"""
    return {
        "decision_id": str(decision.id),
        "decision_type": decision.decision_type,
        "decision_type_label": _decision_type_label(decision.decision_type),
        "target_type": decision.target_type,
        "target_id": str(decision.target_id) if decision.target_id else None,
        "target_label": decision.target_label,
        "recommendation": decision.recommendation,
        "reasoning": decision.reasoning,
        "priority": decision.priority,
        "confidence": decision.confidence,
        "evidence_snapshot": dict(decision.evidence_snapshot or {}),
        "proposed_budget_change": (
            str(decision.proposed_budget_change) if decision.proposed_budget_change is not None else None
        ),
        "proposed_budget_currency": decision.proposed_budget_currency,
        "decision_status": decision.status,
        "decided_by": decision.decided_by,
        "decided_at": decision.decided_at.isoformat() if decision.decided_at else None,
    }


def _decision_type_label(value: str) -> str:
    from app.growth_performance.service import DECISION_TYPE_LABELS

    return DECISION_TYPE_LABELS.get(value, value)


def _decision_summary(decision: GrowthDecision | None) -> dict[str, Any] | None:
    if decision is None:
        return None
    return {
        "id": decision.id,
        "decision_type": decision.decision_type,
        "decision_type_label": _decision_type_label(decision.decision_type),
        "target_type": decision.target_type,
        "target_label": decision.target_label,
        "recommendation": decision.recommendation,
        "priority": decision.priority,
        "confidence": decision.confidence,
        "status": decision.status,
        "decided_by": decision.decided_by,
        "decided_at": decision.decided_at,
        # 证据快照只读展示，不提供修改入口
        "evidence_snapshot": dict(decision.evidence_snapshot or {}),
    }


# ============================================================
# 序列化
# ============================================================

def _serialize_history(row: GrowthExecutionTaskHistory | GrowthExecutionPlanHistory) -> dict[str, Any]:
    return {
        "id": row.id,
        "action": row.action,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "actor": row.actor,
        "note": row.note,
        "payload": dict(row.payload or {}),
        "created_at": row.created_at,
    }


def _progress(counts: dict[str, int]) -> float | None:
    total = counts.get("total", 0)
    completed = counts.get("completed", 0)
    cancelled = counts.get("cancelled", 0)
    denominator = total - cancelled
    if denominator <= 0:
        return None
    return round(completed / denominator, 4)


def _empty_counts() -> dict[str, int]:
    counts = {status: 0 for status in rules.TASK_STATUS_LABELS}
    counts["total"] = 0
    counts["unassigned"] = 0
    counts["overdue"] = 0
    return counts


def _plan_task_counts(db: Session, plan_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    if not plan_ids:
        return {}
    rows = db.execute(
        select(
            GrowthExecutionTask.execution_plan_id,
            GrowthExecutionTask.status,
            func.count(),
        )
        .where(GrowthExecutionTask.execution_plan_id.in_(plan_ids))
        .group_by(GrowthExecutionTask.execution_plan_id, GrowthExecutionTask.status)
    ).all()
    now = _now()
    overdue_rows = db.execute(
        select(GrowthExecutionTask.execution_plan_id, func.count())
        .where(
            GrowthExecutionTask.execution_plan_id.in_(plan_ids),
            GrowthExecutionTask.due_at.is_not(None),
            GrowthExecutionTask.due_at < now,
            GrowthExecutionTask.status.in_(rules.OPEN_TASK_STATUSES),
        )
        .group_by(GrowthExecutionTask.execution_plan_id)
    ).all()
    unassigned_rows = db.execute(
        select(GrowthExecutionTask.execution_plan_id, func.count())
        .where(
            GrowthExecutionTask.execution_plan_id.in_(plan_ids),
            GrowthExecutionTask.owner_user_id.is_(None),
            GrowthExecutionTask.status.in_(rules.OPEN_TASK_STATUSES),
        )
        .group_by(GrowthExecutionTask.execution_plan_id)
    ).all()
    result: dict[uuid.UUID, dict[str, int]] = {}
    for plan_id, status, count in rows:
        bucket = result.setdefault(plan_id, _empty_counts())
        if status in bucket:
            bucket[status] = int(count)
        bucket["total"] += int(count)
    for plan_id, count in overdue_rows:
        result.setdefault(plan_id, _empty_counts())["overdue"] = int(count)
    for plan_id, count in unassigned_rows:
        result.setdefault(plan_id, _empty_counts())["unassigned"] = int(count)
    return result


def serialize_plan(
    row: GrowthExecutionPlan,
    *,
    owner_name: str | None = None,
    campaign_name: str | None = None,
    decision: GrowthDecision | None = None,
    counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    counts = counts or _empty_counts()
    due_at = _aware(row.due_at)
    overdue = bool(
        due_at and due_at < _now() and row.status in ("draft", "pending_review", "in_progress")
    )
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "decision_id": row.decision_id,
        "campaign_id": row.campaign_id,
        "campaign_name": campaign_name,
        "plan_name": row.plan_name,
        "objective": row.objective,
        "execution_scope": row.execution_scope,
        "priority": row.priority,
        "priority_label": rules.PRIORITY_LABELS.get(row.priority, row.priority),
        "status": row.status,
        "status_label": rules.PLAN_STATUS_LABELS.get(row.status, row.status),
        "start_at": row.start_at,
        "due_at": row.due_at,
        "overdue": overdue,
        "owner_user_id": row.owner_user_id,
        "owner_name": owner_name,
        "unassigned": row.owner_user_id is None,
        "notes": row.notes,
        "decision_snapshot": dict(row.decision_snapshot or {}),
        "decision": _decision_summary(decision),
        "created_by": row.created_by,
        "approved_by": row.approved_by,
        "approved_at": row.approved_at,
        "completed_at": row.completed_at,
        "cancelled_at": row.cancelled_at,
        "cancel_reason": row.cancel_reason,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "task_counts": counts,
        "progress": _progress(counts),
    }


def serialize_task(
    row: GrowthExecutionTask,
    *,
    owner_name: str | None = None,
    plan_name: str | None = None,
    asset_title: str | None = None,
    campaign_name: str | None = None,
    seo_task: SEOOptimizationTask | None = None,
) -> dict[str, Any]:
    due_at = _aware(row.due_at)
    overdue = bool(due_at and due_at < _now() and row.status in rules.OPEN_TASK_STATUSES)
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "execution_plan_id": row.execution_plan_id,
        "plan_name": plan_name,
        "task_type": row.task_type,
        "task_type_label": rules.TASK_TYPE_LABELS.get(row.task_type, row.task_type),
        "title": row.title,
        "description": row.description,
        "priority": row.priority,
        "priority_label": rules.PRIORITY_LABELS.get(row.priority, row.priority),
        "status": row.status,
        "status_label": rules.TASK_STATUS_LABELS.get(row.status, row.status),
        "owner_user_id": row.owner_user_id,
        "owner_name": owner_name,
        "unassigned": row.owner_user_id is None and row.status in rules.OPEN_TASK_STATUSES,
        "due_at": row.due_at,
        "overdue": overdue,
        "content_asset_id": row.content_asset_id,
        "content_asset_title": asset_title,
        "content_version_id": row.content_version_id,
        "seo_optimization_task_id": row.seo_optimization_task_id,
        "seo_task": (
            {
                "id": seo_task.id,
                "opportunity_type": seo_task.opportunity_type,
                "task_status": seo_task.task_status,
                "priority": seo_task.priority,
            }
            if seo_task is not None
            else None
        ),
        "campaign_id": row.campaign_id,
        "campaign_name": campaign_name,
        "platform_variant_id": row.platform_variant_id,
        "platform": row.platform,
        "external_reference": row.external_reference,
        "completion_note": row.completion_note,
        "result_summary": row.result_summary,
        "blocked_reason": row.blocked_reason,
        "cancel_reason": row.cancel_reason,
        "template_key": row.template_key,
        "sequence": row.sequence,
        "created_by": row.created_by,
        "started_at": row.started_at,
        "completed_by": row.completed_by,
        "completed_at": row.completed_at,
        "cancelled_at": row.cancelled_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


# ============================================================
# 读取辅助
# ============================================================

def _plan_or_404(db: Session, auth: AuthContext, plan_id: uuid.UUID) -> GrowthExecutionPlan:
    row = db.get(GrowthExecutionPlan, plan_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("执行计划", str(plan_id))
    return row


def _task_or_404(db: Session, auth: AuthContext, task_id: uuid.UUID) -> GrowthExecutionTask:
    row = db.get(GrowthExecutionTask, task_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("执行任务", str(task_id))
    return row


def _decision_or_404(db: Session, auth: AuthContext, decision_id: uuid.UUID) -> GrowthDecision:
    row = db.get(GrowthDecision, decision_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("资源决策", str(decision_id))
    return row


def _campaign_or_409(db: Session, brand_id: uuid.UUID, campaign_id: uuid.UUID | None) -> GrowthCampaign | None:
    if campaign_id is None:
        return None
    campaign = db.get(GrowthCampaign, campaign_id)
    if campaign is None:
        raise ApiException(404, "CAMPAIGN_NOT_FOUND", "活动不存在")
    if campaign.brand_id != brand_id:
        raise ApiException(409, "CROSS_BRAND_CAMPAIGN", "活动不属于当前品牌，禁止关联")
    return campaign


def _asset_or_409(db: Session, brand_id: uuid.UUID, asset_id: uuid.UUID | None) -> ContentAsset | None:
    if asset_id is None:
        return None
    asset = db.get(ContentAsset, asset_id)
    if asset is None:
        raise ApiException(404, "CONTENT_NOT_FOUND", "内容资产不存在")
    if asset.brand_id != brand_id:
        raise ApiException(409, "CROSS_BRAND_CONTENT", "内容资产不属于当前品牌，禁止关联")
    return asset


def _version_or_409(
    db: Session, brand_id: uuid.UUID, version_id: uuid.UUID | None, asset_id: uuid.UUID | None
) -> ContentVersion | None:
    if version_id is None:
        return None
    version = db.get(ContentVersion, version_id)
    if version is None:
        raise ApiException(404, "CONTENT_VERSION_NOT_FOUND", "内容版本不存在")
    asset = db.get(ContentAsset, version.asset_id)
    if asset is None or asset.brand_id != brand_id:
        raise ApiException(409, "CROSS_BRAND_CONTENT", "内容版本不属于当前品牌，禁止关联")
    if asset_id is not None and version.asset_id != asset_id:
        raise ApiException(422, "VERSION_ASSET_MISMATCH", "内容版本不属于所选内容资产")
    return version


def _seo_task_or_409(
    db: Session, brand_id: uuid.UUID, seo_task_id: uuid.UUID | None
) -> SEOOptimizationTask | None:
    if seo_task_id is None:
        return None
    task = db.get(SEOOptimizationTask, seo_task_id)
    if task is None:
        raise ApiException(404, "SEO_TASK_NOT_FOUND", "SEO/GEO 优化任务不存在")
    if task.brand_id != brand_id:
        raise ApiException(409, "CROSS_BRAND_SEO_TASK", "优化任务不属于当前品牌，禁止关联")
    return task


def _variant_or_409(
    db: Session, brand_id: uuid.UUID, variant_id: uuid.UUID | None, asset_id: uuid.UUID | None
) -> ContentPlatformVariant | None:
    if variant_id is None:
        return None
    variant = db.get(ContentPlatformVariant, variant_id)
    if variant is None:
        raise ApiException(404, "PLATFORM_VARIANT_NOT_FOUND", "平台版本不存在")
    if variant.brand_id != brand_id:
        raise ApiException(409, "CROSS_BRAND_PLATFORM_VARIANT", "平台版本不属于当前品牌，禁止关联")
    if asset_id is not None and variant.asset_id != asset_id:
        raise ApiException(422, "VARIANT_ASSET_MISMATCH", "平台版本不属于所选内容资产")
    return variant


# ============================================================
# 总览
# ============================================================

def overview(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    now = _now()
    plan_filters = [GrowthExecutionPlan.brand_id == brand_id]
    if date_from and date_to:
        begin, end = _range_bounds(date_from, date_to)
        plan_filters.append(GrowthExecutionPlan.created_at >= begin)
        plan_filters.append(GrowthExecutionPlan.created_at < end)

    plan_rows = db.execute(
        select(GrowthExecutionPlan.status, func.count()).where(*plan_filters).group_by(GrowthExecutionPlan.status)
    ).all()
    plan_counts = {status: 0 for status in rules.PLAN_STATUS_LABELS}
    for status, count in plan_rows:
        if status in plan_counts:
            plan_counts[status] = int(count)
    plan_total = sum(plan_counts.values())

    task_rows = db.execute(
        select(GrowthExecutionTask.status, func.count())
        .where(GrowthExecutionTask.brand_id == brand_id)
        .group_by(GrowthExecutionTask.status)
    ).all()
    task_counts = {status: 0 for status in rules.TASK_STATUS_LABELS}
    for status, count in task_rows:
        if status in task_counts:
            task_counts[status] = int(count)
    task_total = sum(task_counts.values())

    open_statuses = list(rules.OPEN_TASK_STATUSES)
    unassigned = int(
        db.scalar(
            select(func.count())
            .select_from(GrowthExecutionTask)
            .where(
                GrowthExecutionTask.brand_id == brand_id,
                GrowthExecutionTask.owner_user_id.is_(None),
                GrowthExecutionTask.status.in_(open_statuses),
            )
        )
        or 0
    )
    overdue = int(
        db.scalar(
            select(func.count())
            .select_from(GrowthExecutionTask)
            .where(
                GrowthExecutionTask.brand_id == brand_id,
                GrowthExecutionTask.due_at.is_not(None),
                GrowthExecutionTask.due_at < now,
                GrowthExecutionTask.status.in_(open_statuses),
            )
        )
        or 0
    )
    due_soon = int(
        db.scalar(
            select(func.count())
            .select_from(GrowthExecutionTask)
            .where(
                GrowthExecutionTask.brand_id == brand_id,
                GrowthExecutionTask.due_at.is_not(None),
                GrowthExecutionTask.due_at >= now,
                GrowthExecutionTask.due_at <= now + timedelta(days=DUE_SOON_DAYS),
                GrowthExecutionTask.status.in_(open_statuses),
            )
        )
        or 0
    )
    linked_decisions = int(
        db.scalar(
            select(func.count(func.distinct(GrowthExecutionPlan.decision_id))).where(
                GrowthExecutionPlan.brand_id == brand_id
            )
        )
        or 0
    )
    return {
        "brand_id": brand_id,
        "date_from": date_from,
        "date_to": date_to,
        "generated_at": now,
        "plans": {
            **plan_counts,
            "total": plan_total,
            "pending_start": plan_counts["draft"] + plan_counts["pending_review"],
        },
        "tasks": {
            **task_counts,
            "total": task_total,
            "unassigned": unassigned,
            "overdue": overdue,
            "due_soon": due_soon,
        },
        "linked_decision_count": linked_decisions,
        "notes": [
            "计划计数按计划创建时间受时间筛选影响；任务分派/逾期/即将到期为当前品牌全量实时统计。",
            "逾期与即将到期只统计未结束任务（待分派/已分派/进行中/阻塞/待审核）。",
            "执行计划必须在决策批准后人工创建并显式启动，系统不会自动开始执行。",
        ],
        "labels": rules.labels(),
        "scope": {
            "task_scope": "brand_wide",
            "plan_scope": "created_at_range" if date_from and date_to else "brand_wide",
        },
    }


# ============================================================
# 执行计划
# ============================================================

def _plan_rows_payload(
    db: Session, auth: AuthContext, rows: list[GrowthExecutionPlan]
) -> list[dict[str, Any]]:
    if not rows:
        return []
    plan_ids = [row.id for row in rows]
    counts = _plan_task_counts(db, plan_ids)
    names = _user_names(db, [row.owner_user_id for row in rows])
    campaign_ids = {row.campaign_id for row in rows if row.campaign_id}
    campaigns = (
        {
            item.id: item.name
            for item in db.scalars(select(GrowthCampaign).where(GrowthCampaign.id.in_(campaign_ids))).all()
        }
        if campaign_ids
        else {}
    )
    decision_ids = {row.decision_id for row in rows}
    decisions = {
        item.id: item
        for item in db.scalars(select(GrowthDecision).where(GrowthDecision.id.in_(decision_ids))).all()
    }
    return [
        serialize_plan(
            row,
            owner_name=names.get(row.owner_user_id) if row.owner_user_id else None,
            campaign_name=campaigns.get(row.campaign_id) if row.campaign_id else None,
            decision=decisions.get(row.decision_id),
            counts=counts.get(row.id),
        )
        for row in rows
    ]


def list_plans(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    status: str | None = None,
    decision_id: uuid.UUID | None = None,
    campaign_id: uuid.UUID | None = None,
    owner: str | None = None,
    overdue: bool | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str = "created_at",
    direction: str = "desc",
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    stmt = select(GrowthExecutionPlan).where(GrowthExecutionPlan.brand_id == brand_id)
    if status:
        if not rules.is_valid_plan_status(status):
            raise ApiException(422, "INVALID_PLAN_STATUS", f"未知计划状态：{status}")
        stmt = stmt.where(GrowthExecutionPlan.status == status)
    if decision_id:
        stmt = stmt.where(GrowthExecutionPlan.decision_id == decision_id)
    if campaign_id:
        stmt = stmt.where(GrowthExecutionPlan.campaign_id == campaign_id)
    if owner:
        stmt = stmt.where(_owner_condition(auth, owner, GrowthExecutionPlan.owner_user_id))
    if overdue:
        stmt = stmt.where(
            GrowthExecutionPlan.due_at.is_not(None),
            GrowthExecutionPlan.due_at < _now(),
            GrowthExecutionPlan.status.in_(("draft", "pending_review", "in_progress")),
        )
    if date_from and date_to:
        begin, end = _range_bounds(date_from, date_to)
        stmt = stmt.where(GrowthExecutionPlan.created_at >= begin, GrowthExecutionPlan.created_at < end)

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    column = PLAN_SORT_FIELDS.get(sort, GrowthExecutionPlan.created_at)
    order = column.desc() if direction == "desc" else column.asc()
    rows = db.scalars(
        stmt.order_by(order).offset(max(0, (page - 1) * page_size)).limit(page_size)
    ).all()
    return {
        "brand_id": brand_id,
        "items": _plan_rows_payload(db, auth, list(rows)),
        "total": total,
        "page": page,
        "page_size": page_size,
        "labels": rules.labels(),
    }


def _owner_condition(auth: AuthContext, owner: str, column: Any) -> Any:
    """负责人筛选：me / unassigned / 用户ID。"""
    if owner == "me":
        if auth.user_id is None:
            raise ApiException(403, "OWNER_FILTER_REQUIRES_USER", "按“我的”筛选需要登录用户身份")
        return column == auth.user_id
    if owner == "unassigned":
        return column.is_(None)
    try:
        owner_id = uuid.UUID(owner)
    except (ValueError, TypeError):
        raise ApiException(422, "INVALID_OWNER_FILTER", "负责人筛选值必须是 me / unassigned / 用户ID")
    return column == owner_id


def create_plan(db: Session, auth: AuthContext, payload: dict[str, Any]) -> dict[str, Any]:
    """从已批准决策创建执行计划（draft，仍需 submit 走审批）。

    P4-M29：允许调用方通过 `_commit=False` 复用本函数，以便在同一事务内
    追加实验闭环的关联历史；默认行为与 M16 完全一致。
    """
    commit = bool(payload.pop("_commit", True))
    brand_id = resolve_brand(db, auth, payload["brand_id"])
    decision = _decision_or_404(db, auth, payload["decision_id"])
    if decision.brand_id != brand_id:
        raise ApiException(409, "CROSS_BRAND_DECISION", "决策不属于当前品牌，禁止创建执行计划")
    if decision.status == "completed":
        raise ApiException(409, "DECISION_ALREADY_COMPLETED", "该决策已执行完成，不得重复创建执行计划")
    if decision.status != "approved":
        raise ApiException(
            409,
            "DECISION_NOT_APPROVED",
            f"只有已批准（approved）的决策可以创建执行计划，当前状态：{decision.status}",
        )
    plan_name = (payload.get("plan_name") or "").strip()
    if not plan_name:
        raise ApiException(422, "PLAN_NAME_REQUIRED", "计划名称不能为空")
    _campaign_or_409(db, brand_id, payload.get("campaign_id"))
    _validate_range(payload.get("start_at"), payload.get("due_at"))
    owner_user_id = _owner_or_422(db, payload.get("owner_user_id"))

    duplicate = db.scalar(
        select(GrowthExecutionPlan.id).where(
            GrowthExecutionPlan.decision_id == decision.id,
            GrowthExecutionPlan.plan_name == plan_name,
            GrowthExecutionPlan.status != "cancelled",
        )
    )
    if duplicate is not None:
        raise ApiException(409, "DUPLICATE_PLAN", "同一决策下已存在同名执行计划")

    row = GrowthExecutionPlan(
        brand_id=brand_id,
        decision_id=decision.id,
        campaign_id=payload.get("campaign_id"),
        plan_name=plan_name,
        objective=(payload.get("objective") or "").strip(),
        execution_scope=(payload.get("execution_scope") or "mixed").strip()[:60] or "mixed",
        priority=payload.get("priority") or "medium",
        status="draft",
        start_at=payload.get("start_at"),
        due_at=payload.get("due_at"),
        owner_user_id=owner_user_id,
        decision_snapshot=_decision_snapshot(decision),
        notes=(payload.get("notes") or "").strip(),
        created_by=_actor(auth),
    )
    db.add(row)
    db.flush()
    db.add(
        GrowthExecutionPlanHistory(
            plan_id=row.id,
            brand_id=brand_id,
            action="created",
            from_status=None,
            to_status="draft",
            actor=row.created_by,
            note="从已批准决策创建执行计划草稿",
            payload={"decision_id": str(decision.id), "decision_status": decision.status},
        )
    )

    created_tasks: list[GrowthExecutionTask] = []
    if payload.get("apply_template", True):
        created_tasks = _materialize_template(db, auth, row, decision)

    if commit:
        db.commit()
        db.refresh(row)
    else:
        db.flush()
    task_payload = _task_rows_payload(db, auth, created_tasks) if created_tasks else []
    plan_payload = _plan_rows_payload(db, auth, [row])[0]
    return {
        "plan": plan_payload,
        "tasks": task_payload,
        "template_applied": bool(created_tasks),
    }


def _materialize_template(
    db: Session, auth: AuthContext, plan: GrowthExecutionPlan, decision: GrowthDecision
) -> list[GrowthExecutionTask]:
    """按决策类型生成建议任务（仅本地待办，不触发任何外部动作）。"""
    base = _aware(plan.start_at) or _now()
    tasks: list[GrowthExecutionTask] = []
    for index, item in enumerate(rules.template_for(decision.decision_type), start=1):
        task = GrowthExecutionTask(
            brand_id=plan.brand_id,
            execution_plan_id=plan.id,
            task_type=item["task_type"],
            title=item["title"],
            description=item.get("description", ""),
            priority=item.get("priority", "medium"),
            status="pending",
            owner_user_id=None,
            due_at=base + timedelta(days=int(item.get("due_offset_days", 3))),
            campaign_id=plan.campaign_id,
            template_key=f"{decision.decision_type}:{index}",
            sequence=index,
            created_by=_actor(auth),
        )
        db.add(task)
        tasks.append(task)
    if tasks:
        db.flush()
        for task in tasks:
            db.add(
                GrowthExecutionTaskHistory(
                    task_id=task.id,
                    brand_id=plan.brand_id,
                    plan_id=plan.id,
                    action="created",
                    from_status=None,
                    to_status="pending",
                    actor=_actor(auth),
                    note="按决策类型模板生成建议任务",
                    payload={"template_key": task.template_key},
                )
            )
            # P4-M17-R1: 模板任务创建事件（随 create_plan 的 commit 一起提交）。
            emit_business_event(
                db,
                event_type="task.created",
                brand_id=plan.brand_id,
                object_type="growth_execution_task",
                object_id=task.id,
                dedup_key=f"m16:task-event:created:{task.id}",
                payload={
                    "task_id": task.id,
                    "plan_id": plan.id,
                    "status": task.status,
                    "actor": _actor(auth),
                },
            )
    return tasks


def update_plan(
    db: Session, auth: AuthContext, plan_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    row = _plan_or_404(db, auth, plan_id)
    if row.status not in ("draft", "pending_review"):
        raise ApiException(409, "PLAN_LOCKED", "只有草稿或待启动确认状态的计划可以编辑")
    if "decision_id" in payload or "decision_snapshot" in payload:
        raise ApiException(409, "DECISION_SNAPSHOT_IMMUTABLE", "来源决策与证据快照只读，不允许修改")
    before = {
        "plan_name": row.plan_name,
        "objective": row.objective,
        "execution_scope": row.execution_scope,
        "priority": row.priority,
        "start_at": row.start_at.isoformat() if row.start_at else None,
        "due_at": row.due_at.isoformat() if row.due_at else None,
        "owner_user_id": str(row.owner_user_id) if row.owner_user_id else None,
        "notes": row.notes,
    }
    if payload.get("plan_name") is not None:
        name = str(payload["plan_name"]).strip()
        if not name:
            raise ApiException(422, "PLAN_NAME_REQUIRED", "计划名称不能为空")
        duplicate = db.scalar(
            select(GrowthExecutionPlan.id).where(
                GrowthExecutionPlan.decision_id == row.decision_id,
                GrowthExecutionPlan.plan_name == name,
                GrowthExecutionPlan.status != "cancelled",
                GrowthExecutionPlan.id != row.id,
            )
        )
        if duplicate is not None:
            raise ApiException(409, "DUPLICATE_PLAN", "同一决策下已存在同名执行计划")
        row.plan_name = name
    if payload.get("objective") is not None:
        row.objective = str(payload["objective"]).strip()
    if payload.get("execution_scope") is not None:
        row.execution_scope = str(payload["execution_scope"]).strip()[:60] or "mixed"
    if payload.get("priority") is not None:
        row.priority = payload["priority"]
    if payload.get("start_at") is not None:
        row.start_at = payload["start_at"]
    if payload.get("due_at") is not None:
        row.due_at = payload["due_at"]
    if "owner_user_id" in payload:
        row.owner_user_id = _owner_or_422(db, payload["owner_user_id"])
    if payload.get("notes") is not None:
        row.notes = str(payload["notes"]).strip()
    _validate_range(row.start_at, row.due_at)
    db.add(
        GrowthExecutionPlanHistory(
            plan_id=row.id,
            brand_id=row.brand_id,
            action="updated",
            from_status=row.status,
            to_status=row.status,
            actor=_actor(auth),
            note="编辑执行计划",
            payload={
                "before": before,
                "after": {
                    "plan_name": row.plan_name,
                    "objective": row.objective,
                    "execution_scope": row.execution_scope,
                    "priority": row.priority,
                    "start_at": row.start_at.isoformat() if row.start_at else None,
                    "due_at": row.due_at.isoformat() if row.due_at else None,
                    "owner_user_id": str(row.owner_user_id) if row.owner_user_id else None,
                    "notes": row.notes,
                },
            },
        )
    )
    db.commit()
    db.refresh(row)
    return _plan_rows_payload(db, auth, [row])[0]


def plan_detail(db: Session, auth: AuthContext, plan_id: uuid.UUID) -> dict[str, Any]:
    row = _plan_or_404(db, auth, plan_id)
    payload = _plan_rows_payload(db, auth, [row])[0]
    history = db.scalars(
        select(GrowthExecutionPlanHistory)
        .where(GrowthExecutionPlanHistory.plan_id == row.id)
        .order_by(GrowthExecutionPlanHistory.created_at.asc())
    ).all()
    payload["history"] = [_serialize_history(item) for item in history]
    return payload


def _apply_plan_action(
    db: Session, auth: AuthContext, plan_id: uuid.UUID, action: str, note: str | None
) -> dict[str, Any]:
    row = _plan_or_404(db, auth, plan_id)
    allowed_from, target = rules.PLAN_TRANSITIONS[action]
    if row.status not in allowed_from:
        raise ApiException(
            409,
            "INVALID_PLAN_TRANSITION",
            f"计划当前状态 {row.status} 不能执行 {action}",
        )
    previous = row.status
    actor = _actor(auth)
    now = _now()
    row.status = target
    if action == "start":
        if row.approved_by is None:
            row.approved_by = actor
            row.approved_at = now
    elif action == "complete":
        row.completed_at = now
    elif action == "cancel":
        row.cancelled_at = now
        row.cancel_reason = (note or "").strip()
    db.add(
        GrowthExecutionPlanHistory(
            plan_id=row.id,
            brand_id=row.brand_id,
            action=action,
            from_status=previous,
            to_status=target,
            actor=actor,
            note=(note or "").strip(),
            payload={},
        )
    )
    # P4-M17-R1: 真实业务事务内写 Outbox（随本函数唯一 commit 一起提交/回滚）。
    # 仅白名单内的 submit/start/complete 发事件；cancel 不在自动化事件白名单。
    _PLAN_EVENT = {"submit": "plan.submitted", "start": "plan.started", "complete": "plan.completed"}
    if action in _PLAN_EVENT:
        emit_business_event(
            db,
            event_type=_PLAN_EVENT[action],
            brand_id=row.brand_id,
            object_type="growth_execution_plan",
            object_id=row.id,
            dedup_key=f"m16:plan:{row.id}:{action}",
            payload={
                "plan_id": row.id,
                "decision_id": row.decision_id,
                "from_status": previous,
                "to_status": target,
                "actor": actor,
            },
        )
    db.commit()
    db.refresh(row)
    return _plan_rows_payload(db, auth, [row])[0]


def submit_plan(db: Session, auth: AuthContext, plan_id: uuid.UUID, note: str | None = None) -> dict[str, Any]:
    return _apply_plan_action(db, auth, plan_id, "submit", note)


def start_plan(db: Session, auth: AuthContext, plan_id: uuid.UUID, note: str | None = None) -> dict[str, Any]:
    return _apply_plan_action(db, auth, plan_id, "start", note)


def complete_plan(db: Session, auth: AuthContext, plan_id: uuid.UUID, note: str | None = None) -> dict[str, Any]:
    return _apply_plan_action(db, auth, plan_id, "complete", note)


def cancel_plan(db: Session, auth: AuthContext, plan_id: uuid.UUID, note: str | None = None) -> dict[str, Any]:
    return _apply_plan_action(db, auth, plan_id, "cancel", note)


def decision_plans(db: Session, auth: AuthContext, decision_id: uuid.UUID) -> dict[str, Any]:
    decision = _decision_or_404(db, auth, decision_id)
    rows = db.scalars(
        select(GrowthExecutionPlan)
        .where(
            GrowthExecutionPlan.decision_id == decision.id,
            GrowthExecutionPlan.brand_id == decision.brand_id,
        )
        .order_by(GrowthExecutionPlan.created_at.desc())
    ).all()
    can_create = decision.status == "approved"
    reason = None
    if decision.status == "completed":
        reason = "该决策已完成执行，不允许重复创建执行计划"
    elif decision.status != "approved":
        reason = f"决策当前状态为 {decision.status}，只有已批准决策可以创建执行计划"
    return {
        "decision": _decision_summary(decision),
        "items": _plan_rows_payload(db, auth, list(rows)),
        "total": len(rows),
        "can_create_plan": can_create,
        "create_block_reason": reason,
    }


def suggested_tasks(db: Session, auth: AuthContext, decision_id: uuid.UUID) -> dict[str, Any]:
    decision = _decision_or_404(db, auth, decision_id)
    items = rules.template_for(decision.decision_type)
    return {
        "decision": _decision_summary(decision),
        "items": items,
        "note": (
            "模板只提供建议任务，不会自动执行任何外部动作；"
            "可在创建计划时按模板生成待办，生成后可自由编辑、删除或新增。"
        ),
        "can_create_plan": decision.status == "approved",
    }


# ============================================================
# 执行任务
# ============================================================

def _task_rows_payload(
    db: Session, auth: AuthContext, rows: list[GrowthExecutionTask]
) -> list[dict[str, Any]]:
    if not rows:
        return []
    names = _user_names(db, [row.owner_user_id for row in rows])
    plan_ids = {row.execution_plan_id for row in rows}
    plans = {
        item.id: item
        for item in db.scalars(
            select(GrowthExecutionPlan).where(GrowthExecutionPlan.id.in_(plan_ids))
        ).all()
    }
    asset_ids = {row.content_asset_id for row in rows if row.content_asset_id}
    assets = (
        {
            item.id: item.title
            for item in db.scalars(select(ContentAsset).where(ContentAsset.id.in_(asset_ids))).all()
        }
        if asset_ids
        else {}
    )
    campaign_ids = {row.campaign_id for row in rows if row.campaign_id}
    campaigns = (
        {
            item.id: item.name
            for item in db.scalars(select(GrowthCampaign).where(GrowthCampaign.id.in_(campaign_ids))).all()
        }
        if campaign_ids
        else {}
    )
    seo_ids = {row.seo_optimization_task_id for row in rows if row.seo_optimization_task_id}
    seo_tasks = (
        {
            item.id: item
            for item in db.scalars(
                select(SEOOptimizationTask).where(SEOOptimizationTask.id.in_(seo_ids))
            ).all()
        }
        if seo_ids
        else {}
    )
    return [
        serialize_task(
            row,
            owner_name=names.get(row.owner_user_id) if row.owner_user_id else None,
            plan_name=plans[row.execution_plan_id].plan_name if row.execution_plan_id in plans else None,
            asset_title=assets.get(row.content_asset_id) if row.content_asset_id else None,
            campaign_name=campaigns.get(row.campaign_id) if row.campaign_id else None,
            seo_task=seo_tasks.get(row.seo_optimization_task_id) if row.seo_optimization_task_id else None,
        )
        for row in rows
    ]


def _task_status_counts(
    db: Session, brand_id: uuid.UUID, filters: list[Any]
) -> dict[str, int]:
    rows = db.execute(
        select(GrowthExecutionTask.status, func.count())
        .where(GrowthExecutionTask.brand_id == brand_id, *filters)
        .group_by(GrowthExecutionTask.status)
    ).all()
    counts = {status: 0 for status in rules.TASK_STATUS_LABELS}
    for status, count in rows:
        if status in counts:
            counts[status] = int(count)
    counts["total"] = sum(counts.values())
    return counts


def list_tasks(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    plan_id: uuid.UUID | None = None,
    status: str | None = None,
    task_type: str | None = None,
    owner: str | None = None,
    overdue: bool | None = None,
    campaign_id: uuid.UUID | None = None,
    content_asset_id: uuid.UUID | None = None,
    due_from: date | None = None,
    due_to: date | None = None,
    sort: str = "due_at",
    direction: str = "asc",
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    now = _now()
    base_filters: list[Any] = []
    if plan_id:
        base_filters.append(GrowthExecutionTask.execution_plan_id == plan_id)
    if task_type:
        if not rules.is_valid_task_type(task_type):
            raise ApiException(422, "INVALID_TASK_TYPE", f"未知任务类型：{task_type}")
        base_filters.append(GrowthExecutionTask.task_type == task_type)
    if overdue:
        base_filters.append(GrowthExecutionTask.due_at.is_not(None))
        base_filters.append(GrowthExecutionTask.due_at < now)
        base_filters.append(GrowthExecutionTask.status.in_(rules.OPEN_TASK_STATUSES))
    if campaign_id:
        base_filters.append(GrowthExecutionTask.campaign_id == campaign_id)
    if content_asset_id:
        base_filters.append(GrowthExecutionTask.content_asset_id == content_asset_id)
    if due_from:
        base_filters.append(GrowthExecutionTask.due_at >= _range_bounds(due_from, due_from)[0])
    if due_to:
        base_filters.append(GrowthExecutionTask.due_at < _range_bounds(due_to, due_to)[1])
    if owner:
        base_filters.append(_owner_condition(auth, owner, GrowthExecutionTask.owner_user_id))

    status_counts = _task_status_counts(db, brand_id, base_filters)

    stmt = select(GrowthExecutionTask).where(GrowthExecutionTask.brand_id == brand_id, *base_filters)
    if status:
        if not rules.is_valid_task_status(status):
            raise ApiException(422, "INVALID_TASK_STATUS", f"未知任务状态：{status}")
        stmt = stmt.where(GrowthExecutionTask.status == status)

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    column = TASK_SORT_FIELDS.get(sort, GrowthExecutionTask.due_at)
    order = column.desc() if direction == "desc" else column.asc()
    rows = db.scalars(
        stmt.order_by(order, GrowthExecutionTask.created_at.asc())
        .offset(max(0, (page - 1) * page_size))
        .limit(page_size)
    ).all()
    return {
        "brand_id": brand_id,
        "items": _task_rows_payload(db, auth, list(rows)),
        "total": total,
        "page": page,
        "page_size": page_size,
        "status_counts": status_counts,
        "labels": rules.labels(),
    }


def _task_refs_payload(db: Session, brand_id: uuid.UUID, payload: dict[str, Any]) -> dict[str, Any]:
    """校验并归一任务关联对象；返回应写入任务的关联字段。"""
    asset = _asset_or_409(db, brand_id, payload.get("content_asset_id"))
    version = _version_or_409(
        db, brand_id, payload.get("content_version_id"), asset.id if asset else None
    )
    seo_task = _seo_task_or_409(db, brand_id, payload.get("seo_optimization_task_id"))
    campaign = _campaign_or_409(db, brand_id, payload.get("campaign_id"))
    variant = _variant_or_409(
        db, brand_id, payload.get("platform_variant_id"), asset.id if asset else None
    )
    return {
        "content_asset_id": asset.id if asset else None,
        "content_version_id": version.id if version else None,
        "seo_optimization_task_id": seo_task.id if seo_task else None,
        "campaign_id": campaign.id if campaign else None,
        "platform_variant_id": variant.id if variant else None,
        "platform": (payload.get("platform") or (variant.platform if variant else None) or None),
    }


def create_task(db: Session, auth: AuthContext, payload: dict[str, Any]) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, payload["brand_id"])
    plan = db.get(GrowthExecutionPlan, payload["execution_plan_id"])
    if plan is None or not auth.can_access_brand(plan.brand_id) or plan.brand_id != brand_id:
        raise NotFoundError("执行计划", str(payload["execution_plan_id"]))
    if plan.status in ("completed", "cancelled"):
        raise ApiException(409, "PLAN_CLOSED", "已结束的执行计划不能再新增任务")
    if not rules.is_valid_task_type(payload.get("task_type") or ""):
        raise ApiException(422, "INVALID_TASK_TYPE", "任务类型不合法")
    title = (payload.get("title") or "").strip()
    if not title:
        raise ApiException(422, "TASK_TITLE_REQUIRED", "任务标题不能为空")
    owner_user_id = _owner_or_422(db, payload.get("owner_user_id"))
    refs = _task_refs_payload(db, brand_id, payload)
    sequence = int(
        db.scalar(
            select(func.coalesce(func.max(GrowthExecutionTask.sequence), 0)).where(
                GrowthExecutionTask.execution_plan_id == plan.id
            )
        )
        or 0
    ) + 1
    row = GrowthExecutionTask(
        brand_id=brand_id,
        execution_plan_id=plan.id,
        task_type=payload["task_type"],
        title=title[:300],
        description=(payload.get("description") or "").strip(),
        priority=payload.get("priority") or "medium",
        status="assigned" if owner_user_id else "pending",
        owner_user_id=owner_user_id,
        due_at=payload.get("due_at"),
        external_reference=(payload.get("external_reference") or None),
        sequence=sequence,
        created_by=_actor(auth),
        **refs,
    )
    db.add(row)
    db.flush()
    db.add(
        GrowthExecutionTaskHistory(
            task_id=row.id,
            brand_id=brand_id,
            plan_id=plan.id,
            action="created",
            from_status=None,
            to_status=row.status,
            actor=row.created_by,
            note="创建执行任务",
            payload={"owner_user_id": str(owner_user_id) if owner_user_id else None},
        )
    )
    # P4-M17-R1: 真实业务事务内写任务创建事件。
    # 由 M17 自动化动作创建的任务带 auto: 前缀 external_reference，抑制回环事件，
    # 避免 task.created → 规则 → 再建任务的自触发循环。
    if not (row.external_reference or "").startswith("auto:"):
        emit_business_event(
            db,
            event_type="task.created",
            brand_id=brand_id,
            object_type="growth_execution_task",
            object_id=row.id,
            dedup_key=f"m16:task-event:created:{row.id}",
            payload={
                "task_id": row.id,
                "plan_id": plan.id,
                "status": row.status,
                "actor": row.created_by,
            },
        )
    db.commit()
    db.refresh(row)
    return _task_rows_payload(db, auth, [row])[0]


def _assignment_edit_transition(
    current_status: str, owner_before: uuid.UUID | None, owner_after: uuid.UUID | None
) -> tuple[str, str]:
    """负责人编辑只派生 pending <-> assigned 两种显式状态流转。"""
    if owner_before == owner_after:
        return current_status, "updated"
    if owner_after is not None and current_status == "pending":
        action = "assign"
    elif owner_after is None and current_status == "assigned":
        action = "unassign"
    else:
        return current_status, "owner_updated"
    allowed_from, target = rules.TASK_TRANSITIONS[action]
    if current_status not in allowed_from:
        raise ApiException(
            409,
            "INVALID_TASK_TRANSITION",
            f"任务当前状态 {current_status} 不能因负责人编辑转为 {target}",
        )
    return target, action


def update_task(
    db: Session, auth: AuthContext, task_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    row = _task_or_404(db, auth, task_id)
    if row.status in ("completed", "cancelled"):
        raise ApiException(409, "TASK_LOCKED", "已完成或已取消的任务不可编辑；如需继续执行请新建任务")
    if "status" in payload:
        raise ApiException(
            409,
            "STATUS_REQUIRES_ACTION",
            "任务状态只能通过分派/领取/开始/阻塞/恢复/完成/取消接口变更",
        )

    def snapshot() -> dict[str, Any]:
        return {
            "status": row.status,
            "title": row.title,
            "description": row.description,
            "priority": row.priority,
            "owner_user_id": str(row.owner_user_id) if row.owner_user_id else None,
            "due_at": row.due_at.isoformat() if row.due_at else None,
            "content_asset_id": str(row.content_asset_id) if row.content_asset_id else None,
            "content_version_id": str(row.content_version_id) if row.content_version_id else None,
            "seo_optimization_task_id": (
                str(row.seo_optimization_task_id) if row.seo_optimization_task_id else None
            ),
            "campaign_id": str(row.campaign_id) if row.campaign_id else None,
            "platform_variant_id": str(row.platform_variant_id) if row.platform_variant_id else None,
            "platform": row.platform,
            "external_reference": row.external_reference,
        }

    before = snapshot()
    before_status = row.status
    before_owner = row.owner_user_id
    before_owner_value = str(before_owner) if before_owner else None
    history_action = "updated"

    if payload.get("title") is not None:
        title = str(payload["title"]).strip()
        if not title:
            raise ApiException(422, "TASK_TITLE_REQUIRED", "任务标题不能为空")
        row.title = title[:300]
    if payload.get("description") is not None:
        row.description = str(payload["description"]).strip()
    if payload.get("priority") is not None:
        row.priority = payload["priority"]
    if "owner_user_id" in payload:
        owner_user_id = _owner_or_422(db, payload["owner_user_id"])
        if owner_user_id != before_owner:
            target_status, history_action = _assignment_edit_transition(
                row.status, before_owner, owner_user_id
            )
            row.status = target_status
        row.owner_user_id = owner_user_id
    if payload.get("due_at") is not None:
        row.due_at = payload["due_at"]
    if payload.get("external_reference") is not None:
        row.external_reference = str(payload["external_reference"]).strip() or None

    ref_payload: dict[str, Any] = {}
    ref_keys = (
        "content_asset_id",
        "content_version_id",
        "seo_optimization_task_id",
        "campaign_id",
        "platform_variant_id",
        "platform",
    )
    if any(key in payload for key in ref_keys):
        # 未提交的关联字段沿用当前值；显式提交 null 表示解除关联
        for key in ref_keys:
            ref_payload[key] = payload[key] if key in payload else getattr(row, key)
        refs = _task_refs_payload(db, row.brand_id, ref_payload)
        for key, value in refs.items():
            setattr(row, key, value)

    after = snapshot()
    after_owner_value = str(row.owner_user_id) if row.owner_user_id else None
    note = (payload.get("note") or "编辑任务").strip() or "编辑任务"
    task_history_row = GrowthExecutionTaskHistory(
        task_id=row.id,
        brand_id=row.brand_id,
        plan_id=row.execution_plan_id,
        action=history_action,
        from_status=before_status,
        to_status=row.status,
        actor=_actor(auth),
        note=note,
        payload={
            "before": before,
            "after": after,
            "owner_before": before_owner_value,
            "owner_after": after_owner_value,
            "owner_changed": before_owner != row.owner_user_id,
        },
    )
    db.add(task_history_row)
    db.flush()
    # P4-M17-R1: 负责人编辑使 pending→assigned（action="assign"）时发 task.assigned。
    if history_action == "assign":
        emit_business_event(
            db,
            event_type="task.assigned",
            brand_id=row.brand_id,
            object_type="growth_execution_task",
            object_id=row.id,
            dedup_key=f"m16:task-event:{task_history_row.id}",
            payload={
                "task_id": row.id,
                "plan_id": row.execution_plan_id,
                "action": "assign",
                "from_status": before_status,
                "to_status": row.status,
                "actor": _actor(auth),
            },
        )
    db.commit()
    db.refresh(row)
    return _task_rows_payload(db, auth, [row])[0]


def task_detail(db: Session, auth: AuthContext, task_id: uuid.UUID) -> dict[str, Any]:
    row = _task_or_404(db, auth, task_id)
    payload = _task_rows_payload(db, auth, [row])[0]
    history = db.scalars(
        select(GrowthExecutionTaskHistory)
        .where(GrowthExecutionTaskHistory.task_id == row.id)
        .order_by(GrowthExecutionTaskHistory.created_at.asc())
    ).all()
    payload["history"] = [_serialize_history(item) for item in history]
    return payload


def task_history(db: Session, auth: AuthContext, task_id: uuid.UUID) -> dict[str, Any]:
    row = _task_or_404(db, auth, task_id)
    history = db.scalars(
        select(GrowthExecutionTaskHistory)
        .where(GrowthExecutionTaskHistory.task_id == row.id)
        .order_by(GrowthExecutionTaskHistory.created_at.asc())
    ).all()
    return {
        "task_id": row.id,
        "items": [_serialize_history(item) for item in history],
        "total": len(history),
    }


def _task_transition(
    db: Session,
    auth: AuthContext,
    task: GrowthExecutionTask,
    action: str,
    *,
    note: str = "",
    target_status: str | None = None,
    payload: dict[str, Any] | None = None,
    owner_before: uuid.UUID | None = None,
) -> GrowthExecutionTaskHistory:
    allowed_from, default_target = rules.TASK_TRANSITIONS[action]
    if task.status not in allowed_from:
        raise ApiException(
            409,
            "INVALID_TASK_TRANSITION",
            f"任务当前状态 {task.status} 不能执行 {action}",
        )
    previous = task.status
    if action == "block":
        target = target_status if target_status in ("blocked", "review_required") else "blocked"
    elif action == "assign":
        # 分派不改变已进入执行/阻塞的状态，只有待分派才升级为“已分派”
        target = "assigned" if task.status == "pending" else task.status
    else:
        target = default_target
    task.status = target
    history_payload = dict(payload or {})
    history_payload.setdefault("owner_before", str(owner_before) if owner_before else None)
    history_payload.setdefault("owner_after", str(task.owner_user_id) if task.owner_user_id else None)
    history = GrowthExecutionTaskHistory(
        task_id=task.id,
        brand_id=task.brand_id,
        plan_id=task.execution_plan_id,
        action=action,
        from_status=previous,
        to_status=target,
        actor=_actor(auth),
        note=note.strip(),
        payload=history_payload,
    )
    db.add(history)
    db.flush()
    # P4-M17-R1: 真实状态流转后写 Outbox，dedup 用 history.id（每次流转唯一）。
    # 只放 id/状态/actor 等非敏感字段，不带 note/结果摘要/自由文本。
    event_type = TASK_ACTION_EVENT.get(action)
    if event_type:
        emit_business_event(
            db,
            event_type=event_type,
            brand_id=task.brand_id,
            object_type="growth_execution_task",
            object_id=task.id,
            dedup_key=f"m16:task-event:{history.id}",
            payload={
                "task_id": task.id,
                "plan_id": task.execution_plan_id,
                "action": action,
                "from_status": previous,
                "to_status": target,
                "actor": _actor(auth),
            },
        )
    return history


def _actor_user_id(auth: AuthContext) -> uuid.UUID:
    if auth.user_id is None:
        raise ApiException(409, "USER_REQUIRED", "该操作需要登录用户身份（API Key 不适用）")
    return auth.user_id


def task_action(
    db: Session,
    auth: AuthContext,
    task_id: uuid.UUID,
    action: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = payload or {}
    row = _task_or_404(db, auth, task_id)
    owner_before = row.owner_user_id
    note = (payload.get("note") or "").strip()

    if action == "claim":
        if row.owner_user_id is not None:
            raise ApiException(409, "TASK_ALREADY_CLAIMED", "任务已被分派或领取，不能重复领取")
        row.owner_user_id = _actor_user_id(auth)
        _task_transition(db, auth, row, "claim", note=note or "领取任务", owner_before=owner_before)
    elif action == "assign":
        owner_user_id = payload.get("owner_user_id")
        if owner_user_id is None:
            raise ApiException(422, "OWNER_REQUIRED", "分派任务必须指定负责人")
        row.owner_user_id = _owner_or_422(db, owner_user_id)
        _task_transition(
            db,
            auth,
            row,
            "assign",
            note=note or "分派任务",
            payload={"owner_user_id": str(row.owner_user_id)},
            owner_before=owner_before,
        )
    elif action == "start":
        if row.owner_user_id is None:
            row.owner_user_id = _actor_user_id(auth)
        row.started_at = _now()
        _task_transition(db, auth, row, "start", note=note or "开始执行", owner_before=owner_before)
    elif action == "block":
        if not note:
            raise ApiException(422, "BLOCK_REASON_REQUIRED", "标记阻塞必须填写原因")
        target = payload.get("hold_status") or "blocked"
        row.blocked_reason = note
        _task_transition(
            db, auth, row, "block", note=note, target_status=target, owner_before=owner_before
        )
    elif action == "resume":
        if row.owner_user_id is None:
            row.owner_user_id = _actor_user_id(auth)
        row.blocked_reason = ""
        _task_transition(db, auth, row, "resume", note=note or "恢复执行", owner_before=owner_before)
    elif action == "complete":
        row.completion_note = (payload.get("completion_note") or note or "").strip()
        row.result_summary = (payload.get("result_summary") or "").strip()
        row.completed_by = _actor(auth)
        row.completed_at = _now()
        _task_transition(
            db,
            auth,
            row,
            "complete",
            note=row.completion_note or "完成任务",
            payload={"result_summary": row.result_summary},
            owner_before=owner_before,
        )
    elif action == "cancel":
        if not note:
            raise ApiException(422, "CANCEL_REASON_REQUIRED", "取消任务必须填写原因")
        row.cancel_reason = note
        row.cancelled_at = _now()
        _task_transition(db, auth, row, "cancel", note=note, owner_before=owner_before)
    else:  # pragma: no cover - 路由层已限定动作
        raise ApiException(422, "INVALID_TASK_ACTION", f"未知任务动作：{action}")

    db.commit()
    db.refresh(row)
    return _task_rows_payload(db, auth, [row])[0]


def delete_task(db: Session, auth: AuthContext, task_id: uuid.UUID, note: str | None = None) -> dict[str, Any]:
    """删除建议任务：转为已取消并保留审计历史（不做物理删除）。"""
    row = _task_or_404(db, auth, task_id)
    if row.status == "cancelled":
        return _task_rows_payload(db, auth, [row])[0]
    if row.status == "completed":
        raise ApiException(409, "TASK_LOCKED", "已完成任务不可删除")
    return task_action(
        db,
        auth,
        task_id,
        "cancel",
        {"note": (note or "用户删除任务（保留审计历史）").strip()},
    )


def list_plan_tasks(
    db: Session,
    auth: AuthContext,
    plan_id: uuid.UUID,
    *,
    status: str | None = None,
) -> dict[str, Any]:
    plan = _plan_or_404(db, auth, plan_id)
    stmt = select(GrowthExecutionTask).where(GrowthExecutionTask.execution_plan_id == plan.id)
    if status:
        if not rules.is_valid_task_status(status):
            raise ApiException(422, "INVALID_TASK_STATUS", f"未知任务状态：{status}")
        stmt = stmt.where(GrowthExecutionTask.status == status)
    rows = db.scalars(
        stmt.order_by(GrowthExecutionTask.sequence.asc(), GrowthExecutionTask.created_at.asc())
    ).all()
    counts = _plan_task_counts(db, [plan.id]).get(plan.id, _empty_counts())
    return {
        "plan": _plan_rows_payload(db, auth, [plan])[0],
        "items": _task_rows_payload(db, auth, list(rows)),
        "total": len(rows),
        "status_counts": counts,
    }


# ============================================================
# 跨模块联动查询（只读）
# ============================================================

def task_links(db: Session, auth: AuthContext, task_id: uuid.UUID) -> dict[str, Any]:
    task = _task_or_404(db, auth, task_id)
    plan = db.get(GrowthExecutionPlan, task.execution_plan_id)
    decision = db.get(GrowthDecision, plan.decision_id) if plan else None

    asset = db.get(ContentAsset, task.content_asset_id) if task.content_asset_id else None
    version = db.get(ContentVersion, task.content_version_id) if task.content_version_id else None
    seo_task = (
        db.get(SEOOptimizationTask, task.seo_optimization_task_id)
        if task.seo_optimization_task_id
        else None
    )
    campaign = db.get(GrowthCampaign, task.campaign_id) if task.campaign_id else None
    variant = (
        db.get(ContentPlatformVariant, task.platform_variant_id)
        if task.platform_variant_id
        else None
    )

    schedule_filters = [ContentSchedule.brand_id == task.brand_id]
    if task.content_asset_id:
        schedule_filters.append(ContentSchedule.content_asset_id == task.content_asset_id)
    elif task.platform_variant_id:
        schedule_filters.append(ContentSchedule.platform_variant_id == task.platform_variant_id)
    else:
        schedule_filters.append(ContentSchedule.id.is_(None))
    schedules = db.scalars(
        select(ContentSchedule)
        .where(*schedule_filters)
        .order_by(ContentSchedule.scheduled_at.desc())
        .limit(20)
    ).all()

    publishing_filters = [PublishingRecord.brand_id == task.brand_id]
    if task.content_version_id:
        publishing_filters.append(PublishingRecord.content_version_id == task.content_version_id)
    elif task.content_asset_id:
        publishing_filters.append(PublishingRecord.content_asset_id == task.content_asset_id)
    elif task.platform_variant_id:
        publishing_filters.append(PublishingRecord.platform_variant_id == task.platform_variant_id)
    else:
        publishing_filters.append(PublishingRecord.id.is_(None))
    records = db.scalars(
        select(PublishingRecord)
        .where(*publishing_filters)
        .order_by(PublishingRecord.created_at.desc())
        .limit(20)
    ).all()

    return {
        "task_id": task.id,
        "brand_id": task.brand_id,
        "plan": (
            {
                "id": plan.id,
                "plan_name": plan.plan_name,
                "status": plan.status,
                "due_at": plan.due_at,
            }
            if plan
            else None
        ),
        "decision": (
            {
                "id": decision.id,
                "decision_type": decision.decision_type,
                "decision_type_label": _decision_type_label(decision.decision_type),
                "status": decision.status,
                "confidence": decision.confidence,
                "recommendation": decision.recommendation,
                # 只读证据快照（创建计划时固化）
                "evidence_snapshot": dict((plan.decision_snapshot or {}).get("evidence_snapshot", {})),
                "decided_by": decision.decided_by,
                "decided_at": decision.decided_at,
            }
            if decision
            else None
        ),
        "content_asset": (
            {
                "id": asset.id,
                "title": asset.title,
                "status": asset.status,
                "current_version": asset.current_version,
                "canonical_url": asset.canonical_url,
                "published_at": asset.published_at,
            }
            if asset
            else None
        ),
        "content_version": (
            {
                "id": version.id,
                "asset_id": version.asset_id,
                "version": version.version,
                "status": version.status,
                "change_note": version.change_note,
                "created_at": version.created_at,
            }
            if version
            else None
        ),
        "seo_task": (
            {
                "id": seo_task.id,
                "opportunity_type": seo_task.opportunity_type,
                "task_status": seo_task.task_status,
                "priority": seo_task.priority,
                "content_asset_id": seo_task.content_asset_id,
                "source_page_url": seo_task.source_page_url,
                "updated_at": seo_task.updated_at,
            }
            if seo_task
            else None
        ),
        "campaign": (
            {
                "id": campaign.id,
                "name": campaign.name,
                "status": campaign.status,
                "start_at": campaign.start_at,
                "end_at": campaign.end_at,
            }
            if campaign
            else None
        ),
        "platform_variant": (
            {
                "id": variant.id,
                "platform": variant.platform,
                "current_version": variant.current_version,
                "review_status": variant.review_status,
            }
            if variant
            else None
        ),
        "schedules": [
            {
                "id": item.id,
                "platform": item.platform,
                "scheduled_at": item.scheduled_at,
                "schedule_status": item.schedule_status,
                "publish_mode": item.publish_mode,
                "publishing_record_id": item.publishing_record_id,
                "last_error_code": item.last_error_code,
                "last_error_message": item.last_error_message,
            }
            for item in schedules
        ],
        "publishing_records": [
            {
                "id": item.id,
                "platform": item.platform,
                "publish_mode": item.publish_mode,
                "publish_status": item.publish_status,
                "external_url": item.external_url,
                "published_at": item.published_at,
                "last_error_code": item.last_error_code,
                "last_error_message": item.last_error_message,
                "attempts": item.attempts,
            }
            for item in records
        ],
        "notes": [
            "排期与发布结果来自 M10 排期与 M07 发布记录，本模块只读取不写入。",
            "发布状态、失败原因与外部回执以现有发布记录为准，执行任务不会伪造发布结果。",
            "SEO/GEO 优化任务状态由 M13 独立维护，与本任务状态互不覆盖。",
        ],
    }
