"""P4-M17 规则 Schema、版本快照、事件匹配与运行实例创建。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models import (
    GrowthAutomationActionReceipt,
    GrowthAutomationEvent,
    GrowthAutomationRun,
    GrowthAutomationRunHistory,
    GrowthAutomationRule,
    GrowthAutomationRuleVersion,
)

# 允许的触发事件类型（结构化白名单，禁止任意代码执行）
ALLOWED_EVENT_TYPES = (
    "decision.approved",
    "decision.rejected",
    "decision.completed",
    "plan.submitted",
    "plan.started",
    "plan.completed",
    "task.created",
    "task.assigned",
    "task.completed",
    "task.blocked",
    "task.resumed",
    "seo_optimization.completed",
    "content.review_status_changed",
    "schedule.status_changed",
    "publishing.succeeded",
    "publishing.failed",
    "analytics.sync_completed",
)

# 允许的动作类型（白名单，禁止任意代码）
ALLOWED_ACTION_TYPES = (
    "create_task",
    "create_task_group",
    "check_dependencies",
    "remind_owner",
    "route_to_manual",
)

# 允许的前置条件类型
ALLOWED_PRECONDITION_TYPES = (
    "task_completed",
    "all_tasks_completed",
    "no_blocked_tasks",
    "dependency_satisfied",
)

# 运行实例与事件状态（与模型层常量一致，供统计与前端标签复用）
RUN_STATUSES = (
    "pending",
    "evaluating",
    "waiting",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    "manual_review",
)
EVENT_STATUSES = ("pending", "claimed", "processed", "failed", "skipped")

# 前端展示用中文标签（结构化常量，不来自用户输入）
LABELS: dict[str, dict[str, str]] = {
    "run_status": {
        "pending": "待处理",
        "evaluating": "条件评估中",
        "waiting": "等待前置",
        "running": "执行中",
        "succeeded": "已成功",
        "failed": "已失败",
        "cancelled": "已取消",
        "manual_review": "人工接管",
    },
    "event_status": {
        "pending": "待投递",
        "claimed": "已被领取",
        "processed": "已处理",
        "failed": "投递失败",
        "skipped": "已跳过",
    },
    "event_type": {event_type: event_type for event_type in ALLOWED_EVENT_TYPES},
    "action_type": {
        "create_task": "创建执行任务",
        "create_task_group": "按模板拆解任务组",
        "check_dependencies": "检查前置依赖",
        "remind_owner": "提醒负责人",
        "route_to_manual": "转人工处理",
    },
    "rule_status": {
        "draft": "草稿",
        "active": "已启用",
        "paused": "已暂停",
        "archived": "已归档",
    },
}


# ============================================================
# 规则 CRUD 与版本快照
# ============================================================

def _rule_snapshot(rule: GrowthAutomationRule) -> dict[str, Any]:
    """生成规则完整字段快照，用于版本记录。"""
    return {
        "name": rule.name,
        "description": rule.description,
        "trigger_event_type": rule.trigger_event_type,
        "trigger_conditions": dict(rule.trigger_conditions or {}),
        "precondition": dict(rule.precondition or {}),
        "action_type": rule.action_type,
        "action_params": dict(rule.action_params or {}),
        "priority": rule.priority,
        "max_retries": rule.max_retries,
        "retry_interval_seconds": rule.retry_interval_seconds,
        "effective_from": rule.effective_from.isoformat() if rule.effective_from else None,
        "effective_to": rule.effective_to.isoformat() if rule.effective_to else None,
        "status": rule.status,
    }


def _actor(auth: Any) -> str:
    if auth and getattr(auth, "user_id", None):
        return f"user:{auth.user_id}"
    if auth and getattr(auth, "api_key_id", None):
        return f"apikey:{auth.api_key_id}"
    return "system"


def _resolve_brand(db: Session, auth: Any, brand_id: uuid.UUID) -> uuid.UUID:
    from app.growth_execution.service import ApiException
    if not auth.can_access_brand(brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def create_rule(db: Session, auth: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """创建自动化规则，自动写入版本 1 快照。"""
    from app.growth_execution.service import ApiException

    brand_id = _resolve_brand(db, auth, uuid.UUID(str(payload["brand_id"])))
    name = str(payload.get("name", "")).strip()
    if not name:
        raise ApiException(422, "RULE_NAME_REQUIRED", "规则名称不能为空")

    trigger_event_type = str(payload.get("trigger_event_type", "")).strip()
    if trigger_event_type not in ALLOWED_EVENT_TYPES:
        raise ApiException(422, "INVALID_EVENT_TYPE", f"未知事件类型：{trigger_event_type}")

    action_type = str(payload.get("action_type", "create_task")).strip()
    if action_type not in ALLOWED_ACTION_TYPES:
        raise ApiException(422, "INVALID_ACTION_TYPE", f"未知动作类型：{action_type}")

    precondition = payload.get("precondition", {})
    precondition_type = precondition.get("type") if precondition else None
    if precondition_type and precondition_type not in ALLOWED_PRECONDITION_TYPES:
        raise ApiException(422, "INVALID_PRECONDITION", f"未知前置条件类型：{precondition_type}")

    actor = _actor(auth)
    row = GrowthAutomationRule(
        brand_id=brand_id,
        name=name[:200],
        description=str(payload.get("description", "")).strip(),
        trigger_event_type=trigger_event_type,
        trigger_conditions=dict(payload.get("trigger_conditions", {})),
        precondition=dict(precondition or {}),
        action_type=action_type,
        action_params=dict(payload.get("action_params", {})),
        priority=int(payload.get("priority", 100)),
        max_retries=int(payload.get("max_retries", 3)),
        retry_interval_seconds=int(payload.get("retry_interval_seconds", 60)),
        effective_from=payload.get("effective_from"),
        effective_to=payload.get("effective_to"),
        status=str(payload.get("status", "active")),
        created_by=actor,
    )
    db.add(row)
    db.flush()

    db.add(
        GrowthAutomationRuleVersion(
            rule_id=row.id,
            brand_id=brand_id,
            version=1,
            snapshot=_rule_snapshot(row),
            created_by=actor,
        )
    )
    db.commit()
    db.refresh(row)
    return serialize_rule(row)


def update_rule(
    db: Session, auth: Any, rule_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    """更新自动化规则，形成新版本快照（不可覆盖）。"""
    from app.growth_execution.service import ApiException

    rule = db.get(GrowthAutomationRule, rule_id)
    if rule is None:
        raise ApiException(404, "RULE_NOT_FOUND", "规则不存在")
    if not auth.can_access_brand(rule.brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")

    actor = _actor(auth)

    if "trigger_event_type" in payload:
        new_type = str(payload["trigger_event_type"]).strip()
        if new_type not in ALLOWED_EVENT_TYPES:
            raise ApiException(422, "INVALID_EVENT_TYPE", f"未知事件类型：{new_type}")
        rule.trigger_event_type = new_type

    if "trigger_conditions" in payload:
        rule.trigger_conditions = dict(payload.get("trigger_conditions") or {})

    if "precondition" in payload:
        precondition = payload.get("precondition") or {}
        precondition_type = precondition.get("type") if precondition else None
        if precondition_type and precondition_type not in ALLOWED_PRECONDITION_TYPES:
            raise ApiException(422, "INVALID_PRECONDITION", f"未知前置条件类型：{precondition_type}")
        rule.precondition = dict(precondition or {})

    if "action_type" in payload:
        new_action = str(payload.get("action_type", "create_task")).strip()
        if new_action not in ALLOWED_ACTION_TYPES:
            raise ApiException(422, "INVALID_ACTION_TYPE", f"未知动作类型：{new_action}")
        rule.action_type = new_action

    if "action_params" in payload:
        rule.action_params = dict(payload.get("action_params") or {})

    if "name" in payload:
        new_name = str(payload.get("name", "")).strip()
        if not new_name:
            raise ApiException(422, "RULE_NAME_REQUIRED", "规则名称不能为空")
        rule.name = new_name[:200]

    if "description" in payload:
        rule.description = str(payload.get("description", "")).strip()

    if "priority" in payload:
        rule.priority = int(payload.get("priority", 100))

    if "max_retries" in payload:
        rule.max_retries = int(payload.get("max_retries", 3))

    if "retry_interval_seconds" in payload:
        rule.retry_interval_seconds = int(payload.get("retry_interval_seconds", 60))

    if "effective_from" in payload:
        rule.effective_from = payload.get("effective_from")

    if "effective_to" in payload:
        rule.effective_to = payload.get("effective_to")

    if "status" in payload:
        rule.status = str(payload.get("status", "active"))

    rule.updated_by = actor

    # 版本号 +1 并写入新版本快照
    rule.current_version += 1
    db.add(
        GrowthAutomationRuleVersion(
            rule_id=rule.id,
            brand_id=rule.brand_id,
            version=rule.current_version,
            snapshot=_rule_snapshot(rule),
            created_by=actor,
        )
    )
    db.commit()
    db.refresh(rule)
    return serialize_rule(rule)


def list_rules(
    db: Session, auth: Any, brand_id: uuid.UUID, status: str | None = None
) -> list[dict[str, Any]]:
    """列出品牌下的自动化规则。"""
    _resolve_brand(db, auth, brand_id)
    stmt = select(GrowthAutomationRule).where(GrowthAutomationRule.brand_id == brand_id)
    if status:
        stmt = stmt.where(GrowthAutomationRule.status == status)
    stmt = stmt.order_by(GrowthAutomationRule.created_at.desc())
    rows = db.scalars(stmt).all()
    return [serialize_rule(row) for row in rows]


def rule_detail(
    db: Session, auth: Any, rule_id: uuid.UUID
) -> dict[str, Any]:
    """获取规则详情及版本历史。"""
    from app.growth_execution.service import ApiException

    rule = db.get(GrowthAutomationRule, rule_id)
    if rule is None:
        raise ApiException(404, "RULE_NOT_FOUND", "规则不存在")
    if not auth.can_access_brand(rule.brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")

    versions = db.scalars(
        select(GrowthAutomationRuleVersion)
        .where(GrowthAutomationRuleVersion.rule_id == rule_id)
        .order_by(GrowthAutomationRuleVersion.version.asc())
    ).all()

    return {
        **serialize_rule(rule),
        "versions": [
            {
                "version": row.version,
                "snapshot": row.snapshot,
                "created_by": row.created_by,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in versions
        ],
    }


def serialize_rule(rule: GrowthAutomationRule) -> dict[str, Any]:
    return {
        "id": str(rule.id),
        "brand_id": str(rule.brand_id),
        "name": rule.name,
        "description": rule.description,
        "trigger_event_type": rule.trigger_event_type,
        "trigger_conditions": rule.trigger_conditions,
        "precondition": rule.precondition,
        "action_type": rule.action_type,
        "action_params": rule.action_params,
        "priority": rule.priority,
        "max_retries": rule.max_retries,
        "retry_interval_seconds": rule.retry_interval_seconds,
        "effective_from": rule.effective_from.isoformat() if rule.effective_from else None,
        "effective_to": rule.effective_to.isoformat() if rule.effective_to else None,
        "status": rule.status,
        "current_version": rule.current_version,
        "created_by": rule.created_by,
        "updated_by": rule.updated_by,
        "created_at": rule.created_at.isoformat() if rule.created_at else None,
        "updated_at": rule.updated_at.isoformat() if rule.updated_at else None,
    }


# ============================================================
# 事件匹配与运行实例创建
# ============================================================

def _rule_in_effective_window(rule: GrowthAutomationRule) -> bool:
    """检查规则是否在生效时间范围内。"""
    now = datetime.now(timezone.utc)
    if rule.effective_from:
        effective_from = (
            rule.effective_from
            if rule.effective_from.tzinfo
            else rule.effective_from.replace(tzinfo=timezone.utc)
        )
        if now < effective_from:
            return False
    if rule.effective_to:
        effective_to = (
            rule.effective_to
            if rule.effective_to.tzinfo
            else rule.effective_to.replace(tzinfo=timezone.utc)
        )
        if now > effective_to:
            return False
    return True


def _conditions_match(
    conditions: dict[str, Any],
    event_payload: dict[str, Any],
    event: GrowthAutomationEvent,
) -> bool:
    """检查结构化过滤条件（禁止任意代码执行）。"""
    if not conditions:
        return True

    if "object_type" in conditions:
        if event.object_type != str(conditions["object_type"]):
            return False

    if "object_id" in conditions:
        if str(event.object_id) != str(conditions["object_id"]):
            return False

    payload_conditions = conditions.get("payload", {})
    if isinstance(payload_conditions, dict):
        for key, matcher in payload_conditions.items():
            actual = event_payload.get(key)
            if isinstance(matcher, dict):
                if "equals" in matcher:
                    if str(actual) != str(matcher["equals"]):
                        return False
                if "in" in matcher:
                    if str(actual) not in [str(v) for v in matcher["in"]]:
                        return False
                if "not_in" in matcher:
                    if str(actual) in [str(v) for v in matcher["not_in"]]:
                        return False
            else:
                if str(actual) != str(matcher):
                    return False

    return True


def match_rules(
    db: Session, brand_id: uuid.UUID, event_type: str
) -> list[GrowthAutomationRule]:
    """匹配品牌下 active 状态的规则（按优先级排序）。"""
    stmt = (
        select(GrowthAutomationRule)
        .where(
            GrowthAutomationRule.brand_id == brand_id,
            GrowthAutomationRule.status == "active",
            GrowthAutomationRule.trigger_event_type == event_type,
        )
        .order_by(GrowthAutomationRule.priority.asc())
    )
    return list(db.scalars(stmt).all())


def process_event(
    db: Session, event: GrowthAutomationEvent
) -> dict[str, Any]:
    """处理单个 Outbox 事件：规则匹配 + 创建运行实例。"""
    rules = match_rules(db, event.brand_id, event.event_type)

    matched: list[uuid.UUID] = []
    for rule in rules:
        if not _rule_in_effective_window(rule):
            continue
        if not _conditions_match(rule.trigger_conditions or {}, event.payload or {}, event):
            continue

        # 创建运行实例（幂等键 = event_id + rule_id + rule_version）
        idempotent_key = f"{event.id}:{rule.id}:{rule.current_version}"
        _ensure_run(db, rule, event, idempotent_key)
        matched.append(rule.id)

    return {"matched_rules": [str(r) for r in matched]}


def _ensure_run(
    db: Session,
    rule: GrowthAutomationRule,
    event: GrowthAutomationEvent,
    idempotent_key: str,
) -> GrowthAutomationRun:
    """创建运行实例，如果已存在（幂等键冲突）则返回已有实例。"""
    existing = db.scalar(
        select(GrowthAutomationRun).where(
            GrowthAutomationRun.idempotent_key == idempotent_key
        )
    )
    if existing is not None:
        return existing

    run = GrowthAutomationRun(
        rule_id=rule.id,
        rule_version=rule.current_version,
        rule_snapshot=_rule_snapshot(rule),
        event_id=event.id,
        brand_id=rule.brand_id,
        status="pending",
        planned_action=dict(rule.action_params or {}),
        idempotent_key=idempotent_key,
        retry_count=0,
    )
    db.add(run)
    db.flush()
    db.add(
        GrowthAutomationRunHistory(
            run_id=run.id,
            brand_id=rule.brand_id,
            action="created",
            from_status=None,
            to_status="pending",
            actor="system",
            note="事件触发创建运行实例",
            payload={"event_id": str(event.id), "rule_version": rule.current_version},
        )
    )
    return run


def list_runs(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """列出品牌下的运行实例。"""
    from app.growth_execution.service import ApiException

    _resolve_brand(db, auth, brand_id)
    stmt = select(GrowthAutomationRun).where(GrowthAutomationRun.brand_id == brand_id)
    if status:
        stmt = stmt.where(GrowthAutomationRun.status == status)
    total = db.scalar(
        select(func.count())
        .select_from(GrowthAutomationRun)
        .where(GrowthAutomationRun.brand_id == brand_id)
    ) or 0
    stmt = (
        stmt.offset((page - 1) * page_size)
        .limit(page_size)
        .order_by(GrowthAutomationRun.created_at.desc())
    )
    rows = db.scalars(stmt).all()
    return {
        "items": [serialize_run(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def run_detail(
    db: Session, auth: Any, run_id: uuid.UUID
) -> dict[str, Any]:
    """获取运行实例详情及历史。"""
    from app.growth_execution.service import ApiException

    run = db.get(GrowthAutomationRun, run_id)
    if run is None:
        raise ApiException(404, "RUN_NOT_FOUND", "运行实例不存在")
    if not auth.can_access_brand(run.brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")

    history = db.scalars(
        select(GrowthAutomationRunHistory)
        .where(GrowthAutomationRunHistory.run_id == run.id)
        .order_by(GrowthAutomationRunHistory.created_at.asc())
    ).all()

    receipts = db.scalars(
        select(GrowthAutomationActionReceipt)
        .where(GrowthAutomationActionReceipt.run_id == run.id)
        .order_by(GrowthAutomationActionReceipt.created_at.asc())
    ).all()

    return {
        **serialize_run(run),
        "history": [
            {
                "action": h.action,
                "from_status": h.from_status,
                "to_status": h.to_status,
                "actor": h.actor,
                "note": h.note,
                "payload": h.payload,
                "created_at": h.created_at.isoformat() if h.created_at else None,
            }
            for h in history
        ],
        "receipts": [
            {
                "action_type": r.action_type,
                "success": r.success,
                "idempotent_key": r.idempotent_key,
                "result": r.result,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in receipts
        ],
    }


def serialize_run(run: GrowthAutomationRun) -> dict[str, Any]:
    return {
        "id": str(run.id),
        "rule_id": str(run.rule_id),
        "rule_version": run.rule_version,
        "rule_snapshot": run.rule_snapshot,
        "event_id": str(run.event_id) if run.event_id else None,
        "brand_id": str(run.brand_id),
        "execution_plan_id": str(run.execution_plan_id) if run.execution_plan_id else None,
        "execution_task_id": str(run.execution_task_id) if run.execution_task_id else None,
        "status": run.status,
        "precondition_result": run.precondition_result,
        "planned_action": run.planned_action,
        "actual_action": run.actual_action,
        "idempotent_key": run.idempotent_key,
        "retry_count": run.retry_count,
        "lease_token": run.lease_token,
        "lease_expires_at": run.lease_expires_at.isoformat() if run.lease_expires_at else None,
        "lease_active": bool(run.lease_token and run.lease_expires_at and run.lease_expires_at > datetime.now(timezone.utc)),
        "failure_reason": run.failure_reason,
        "failure_class": run.failure_class,
        "manual_review_reason": run.manual_review_reason,
        "manual_review_by": run.manual_review_by,
        "manual_review_at": run.manual_review_at.isoformat() if run.manual_review_at else None,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
    }
