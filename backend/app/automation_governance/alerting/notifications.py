"""P4-M24 站内治理预警通知与订阅服务。

说明：系统内原本没有任何通知 / 站内消息基础设施（P4-M24 前全仓零命中），
因此本模块建设**站内**通知（不做外部短信 / 邮件）。通知生成与扫描结果同事务，
投递与重试同样在 Worker 事务内完成。

硬约束：
- 通知幂等：唯一 dedup_key，Worker 重试不重复发送相同预警；
- 通知只投递给**有权访问该品牌**的用户（订阅不构成品牌访问授权）；
- 不把敏感证据或凭证写进通知内容（只保留证据摘要与 ID）；
- critical 风险升级可以突破静默窗口，但仍必须去重；
- 通知状态只能由用户动作改变 read / acknowledged / dismissed，不能伪造送达状态。
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.automation_governance.config import _raise, now, resolve_brand
from app.models import Brand, User, UserBrandPermission
from app.models.automation_governance import (
    RISK_LEVELS,
    RISK_TYPES,
    AutomationGovernanceIssue,
    AutomationGovernanceScan,
)
from app.models.automation_governance_alerting import (
    DEFAULT_QUIET_WINDOW_MINUTES,
    DEFAULT_RISK_LEVELS,
    DEFAULT_SLA_HOURS,
    MAX_QUIET_WINDOW_MINUTES,
    NOTIFICATION_STATUS_LABELS,
    NOTIFICATION_TYPE_LABELS,
    SUBSCRIPTION_GATED_TYPES,
    USER_ACTIONABLE_STATUSES,
    AutomationGovernanceChange,
    AutomationGovernanceNotification,
    AutomationGovernanceScheduleRun,
    AutomationGovernanceSubscription,
)

# 送达状态集合（不可由用户动作伪造）
DELIVERED_STATUSES = ("sent", "read", "acknowledged", "dismissed")

# 严重度权重（同一问题取最高）
_SEVERITY_ORDER = ("critical", "high", "medium", "low", "informational")

GOVERNANCE_PATH = "/growth-automation/governance"


# ============================================================
# 接收人解析
# ============================================================

def brand_recipients(db: Session, brand_id: uuid.UUID) -> list[User]:
    """有权访问该品牌的活跃用户（品牌授权，而非订阅）。"""
    brand = db.get(Brand, brand_id)
    if brand is None:
        return []
    user_ids: set[uuid.UUID] = set()
    for uid in db.scalars(
        select(UserBrandPermission.user_id).where(UserBrandPermission.brand_id == brand_id)
    ).all():
        user_ids.add(uid)
    if brand.org_id is not None:
        from app.models.rbac import UserOrgMember

        for uid in db.scalars(
            select(UserOrgMember.user_id).where(UserOrgMember.org_id == brand.org_id)
        ).all():
            user_ids.add(uid)
    if not user_ids:
        return []
    return list(
        db.scalars(
            select(User).where(User.id.in_(user_ids), User.status == "active")
        ).all()
    )


def _org_admins(db: Session, brand: Brand) -> list[User]:
    if brand.org_id is None:
        return []
    from app.models.rbac import UserOrgMember

    uids = db.scalars(
        select(UserOrgMember.user_id).where(
            UserOrgMember.org_id == brand.org_id,
            UserOrgMember.role_code == "org_admin",
        )
    ).all()
    if not uids:
        return []
    return list(db.scalars(select(User).where(User.id.in_(uids), User.status == "active")).all())


def effective_subscription(
    db: Session, brand_id: uuid.UUID, user_id: uuid.UUID
) -> dict[str, Any]:
    """用户生效订阅：用户配置 > 品牌默认策略 > 系统默认。"""
    user_row = db.scalar(
        select(AutomationGovernanceSubscription).where(
            AutomationGovernanceSubscription.brand_id == brand_id,
            AutomationGovernanceSubscription.user_id == user_id,
            AutomationGovernanceSubscription.scope == "user",
        )
    )
    if user_row is not None:
        return _subscription_dict(user_row)
    default_row = db.scalar(
        select(AutomationGovernanceSubscription).where(
            AutomationGovernanceSubscription.brand_id == brand_id,
            AutomationGovernanceSubscription.scope == "brand_default",
        )
    )
    if default_row is not None:
        data = _subscription_dict(default_row)
        data["scope"] = "brand_default"
        return data
    return {
        "id": None,
        "brand_id": str(brand_id),
        "user_id": None,
        "scope": "system_default",
        "enabled": True,
        "risk_levels": list(DEFAULT_RISK_LEVELS),
        "risk_types": [],
        "persistent_enabled": False,
        "scan_failed_enabled": True,
        "sla_due_soon_enabled": True,
        "sla_overdue_enabled": True,
        "resolved_enabled": False,
        "quiet_window_minutes": DEFAULT_QUIET_WINDOW_MINUTES,
    }


def _subscription_dict(row: AutomationGovernanceSubscription) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "user_id": str(row.user_id),
        "scope": row.scope,
        "enabled": bool(row.enabled),
        "risk_levels": list(row.risk_levels or []),
        "risk_types": list(row.risk_types or []),
        "persistent_enabled": bool(row.persistent_enabled),
        "scan_failed_enabled": bool(row.scan_failed_enabled),
        "sla_due_soon_enabled": bool(row.sla_due_soon_enabled),
        "sla_overdue_enabled": bool(row.sla_overdue_enabled),
        "resolved_enabled": bool(row.resolved_enabled),
        "quiet_window_minutes": int(row.quiet_window_minutes or 0),
        "created_by": row.created_by,
        "updated_by": row.updated_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


# ============================================================
# 通知生成（与扫描同事务）
# ============================================================

def _severity(levels: list[str | None]) -> str:
    for level in _SEVERITY_ORDER:
        if level in levels:
            return level
    return "medium"


def _persisted_id(change) -> uuid.UUID | None:
    """只有已落库的变化事件才能作为外键引用，避免未持久化 id 触发外键失败。"""
    state = inspect(change, raiseerr=False)
    if state is not None and state.persistent:
        return change.id
    return None


def _dedup(
    brand_id: uuid.UUID, user_id: uuid.UUID, notification_type: str, scope_key: str
) -> str:
    # 全键可能超过列宽（36+36+类型名+key）；固定用 sha256 保证唯一且不截断碰撞
    raw = f"{brand_id}:{user_id}:{notification_type}:{scope_key}"
    return f"{notification_type[:40]}:{hashlib.sha256(raw.encode()).hexdigest()}"[:120]


def _target(issue: AutomationGovernanceIssue | None, change: AutomationGovernanceChange | None) -> str:
    if issue is not None:
        return f"{GOVERNANCE_PATH}?issue={issue.id}"
    if change is not None:
        return f"{GOVERNANCE_PATH}?change={change.id}"
    return f"{GOVERNANCE_PATH}?tab=notifications"


def _issue_payload(
    issue: AutomationGovernanceIssue,
    scan: AutomationGovernanceScan | None,
    brand: Brand,
) -> dict[str, Any]:
    """通知结构化内容：只放证据摘要与 ID，不放敏感证据原文或凭证。"""
    rule_versions = dict(issue.rule_versions or {})
    evidence_ids = dict(issue.evidence_ids or {})
    return {
        "brand_id": str(issue.brand_id),
        "brand_name": brand.name if brand is not None else None,
        "risk_level": issue.risk_level,
        "risk_type": issue.risk_type,
        "risk_type_label": RISK_TYPES.get(issue.risk_type),
        "risk_category": issue.risk_category,
        "title": issue.title,
        "rule_ids": list(issue.rule_ids or []),
        "rule_versions": rule_versions,
        "issue_id": str(issue.id),
        "evidence_summary": {
            key: (len(value) if isinstance(value, list) else value)
            for key, value in evidence_ids.items()
        },
        "evidence_keys": sorted(evidence_ids.keys()),
        "judgment_basis": (issue.judgment_basis or "")[:500],
        "suggested_action": issue.suggested_action or "",
        "first_detected_at": issue.first_detected_at.isoformat() if issue.first_detected_at else None,
        "last_detected_at": issue.last_detected_at.isoformat() if issue.last_detected_at else None,
        "last_scan_at": scan.finished_at.isoformat() if scan and scan.finished_at else None,
        "scan_id": str(scan.id) if scan is not None else None,
        "issue_url": f"{GOVERNANCE_PATH}?issue={issue.id}",
        "data_sufficiency": issue.data_sufficiency,
        "confidence": issue.confidence,
    }


def _eligible(sub: dict[str, Any], notification_type: str, level: str | None, risk_type: str | None = None) -> bool:
    if not sub.get("enabled", True):
        return False
    gate = SUBSCRIPTION_GATED_TYPES.get(notification_type)
    if gate is not None and not sub.get(gate, True):
        return False
    levels = sub.get("risk_levels") or []
    if level is not None and level not in levels:
        return False
    types = sub.get("risk_types") or []
    if types and risk_type is not None and risk_type not in types:
        return False
    return True


def _quiet_blocked(
    db: Session,
    *,
    brand_id: uuid.UUID,
    user_id: uuid.UUID,
    notification_type: str,
    issue_id: uuid.UUID | None,
    level: str | None,
    quiet_minutes: int,
) -> bool:
    if issue_id is None or quiet_minutes <= 0:
        return False
    window_start = now() - timedelta(minutes=quiet_minutes)
    # critical 升级可突破普通静默限制
    escalated_critical = notification_type == "escalated_risk" and level == "critical"
    if escalated_critical:
        return False
    last = db.scalar(
        select(AutomationGovernanceNotification)
        .where(
            AutomationGovernanceNotification.brand_id == brand_id,
            AutomationGovernanceNotification.recipient_user_id == user_id,
            AutomationGovernanceNotification.issue_id == issue_id,
            AutomationGovernanceNotification.notification_type.in_(
                ("new_risk", "escalated_risk", "persistent_risk", "reopened_risk")
            ),
            AutomationGovernanceNotification.created_at >= window_start,
        )
        .order_by(AutomationGovernanceNotification.created_at.desc())
        .limit(1)
    )
    return last is not None


def create_notification(
    db: Session,
    *,
    brand_id: uuid.UUID,
    user_id: uuid.UUID,
    notification_type: str,
    severity: str,
    title: str,
    body: str,
    payload: dict[str, Any],
    target_path: str,
    dedup_key: str,
    issue_id: uuid.UUID | None = None,
    change_id: uuid.UUID | None = None,
    scan_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
    schedule_id: uuid.UUID | None = None,
) -> AutomationGovernanceNotification | None:
    exists = db.scalar(
        select(AutomationGovernanceNotification).where(
            AutomationGovernanceNotification.brand_id == brand_id,
            AutomationGovernanceNotification.dedup_key == dedup_key,
        )
    )
    if exists is not None:
        return None
    row = AutomationGovernanceNotification(
        brand_id=brand_id,
        recipient_user_id=user_id,
        schedule_id=schedule_id,
        run_id=run_id,
        scan_id=scan_id,
        issue_id=issue_id,
        change_id=change_id,
        notification_type=notification_type,
        severity=severity,
        title=title[:300],
        body=body,
        payload=payload,
        target_path=target_path[:300],
        dedup_key=dedup_key,
        status="pending",
    )
    try:
        with db.begin_nested():
            db.add(row)
    except IntegrityError:
        return None
    return row


_TYPE_FOR_CHANGE = {
    "new": "new_risk",
    "escalated": "escalated_risk",
    "persistent": "persistent_risk",
    "reopened": "reopened_risk",
    "resolved": "resolved_risk",
    "dismissed": "dismissed_risk",
    "scan_failed": "scan_failed",
}

_TYPE_TITLES = {
    "new_risk": "发现新的治理风险",
    "escalated_risk": "治理风险等级升高",
    "persistent_risk": "治理风险持续存在",
    "reopened_risk": "治理风险重新出现",
    "resolved_risk": "治理风险已消失（证据充分）",
    "dismissed_risk": "治理风险被判定为误报",
    "scan_failed": "治理巡检扫描失败",
    "consecutive_failure": "治理巡检连续失败",
}


def notify_consecutive_failures(
    db: Session,
    *,
    schedule,
    run: AutomationGovernanceScheduleRun,
    counts: dict[str, int],
) -> dict[str, int]:
    """连续巡检失败提醒（同一失败执行只提醒一次，幂等）。

    只提醒，不自动暂停或修改巡检计划；是否暂停由人工决定。
    """
    brand = db.get(Brand, schedule.brand_id)
    failures = int(schedule.consecutive_failures or 0)
    if brand is None or failures < 2:
        return counts
    result = {"created": int(counts.get("created", 0)), "suppressed": int(counts.get("suppressed", 0))}
    path = f"{GOVERNANCE_PATH}?tab=runs&schedule={schedule.id}"
    for user in _org_admins(db, brand):
        sub = effective_subscription(db, schedule.brand_id, user.id)
        if not sub.get("scan_failed_enabled", True):
            result["suppressed"] += 1
            continue
        row = create_notification(
            db,
            brand_id=schedule.brand_id,
            user_id=user.id,
            notification_type="consecutive_failure",
            severity="high",
            title=_TYPE_TITLES["consecutive_failure"],
            body=(
                f"品牌 {brand.name} 治理巡检已连续失败 {failures} 次，"
                f"最近一次错误：{run.error_code or 'UNKNOWN'}"
            ),
            payload={
                "brand_id": str(schedule.brand_id),
                "brand_name": brand.name,
                "risk_level": "high",
                "schedule_id": str(schedule.id),
                "schedule_name": schedule.name,
                "consecutive_failures": failures,
                "run_id": str(run.id),
                "run_status": run.status,
                "error_code": run.error_code,
                "issue_url": path,
            },
            target_path=path,
            dedup_key=_dedup(schedule.brand_id, user.id, "consecutive_failure", str(run.id)),
            run_id=run.id,
            schedule_id=schedule.id,
        )
        result["created"] += 1 if row is not None else 0
    db.flush()
    return result


def notify_changes(
    db: Session,
    *,
    schedule,
    run_id: uuid.UUID | None,
    scan: AutomationGovernanceScan | None,
    changes: list[AutomationGovernanceChange],
    brand_id: uuid.UUID | None = None,
) -> dict[str, int]:
    """按订阅与静默窗口把风险变化转成站内通知（幂等）。"""
    changes = [change for change in changes if change is not None]
    if not changes and brand_id is None:
        return {"created": 0, "suppressed": 0}
    if brand_id is None:
        brand_id = changes[0].brand_id
    if brand_id is None:
        return {"created": 0, "suppressed": 0}
    brand = db.get(Brand, brand_id)
    recipients = brand_recipients(db, brand_id)
    created = 0
    suppressed = 0
    for change in changes:
        issue = db.get(AutomationGovernanceIssue, change.issue_id) if change.issue_id else None
        if issue is None and scan is None:
            # 扫描失败：按品牌默认策略通知管理员
            for user in _org_admins(db, brand) if brand is not None else []:
                sub = effective_subscription(db, brand_id, user.id)
                if not sub.get("scan_failed_enabled", True):
                    suppressed += 1
                    continue
                row = create_notification(
                    db,
                    brand_id=brand_id,
                    user_id=user.id,
                    notification_type="scan_failed",
                    severity="high",
                    title=_TYPE_TITLES["scan_failed"],
                    body=f"品牌 {brand.name} 治理巡检失败：{change.evidence.get('message', '')}",
                    payload={
                        "brand_id": str(brand_id),
                        "brand_name": brand.name,
                        "risk_level": "high",
                        "error_code": change.evidence.get("error_code"),
                        "message": change.evidence.get("message"),
                        "run_id": str(run_id) if run_id else None,
                        "change_id": str(change.id),
                        "issue_url": f"{GOVERNANCE_PATH}?tab=runs",
                    },
                    target_path=f"{GOVERNANCE_PATH}?tab=runs",
                    dedup_key=_dedup(brand_id, user.id, "scan_failed", str(change.id)),
                    change_id=change.id,
                    run_id=run_id,
                    schedule_id=getattr(schedule, "id", None),
                )
                created += 1 if row is not None else 0
            continue
        notification_type = _TYPE_FOR_CHANGE[change.change_type]
        level = change.current_level or change.previous_level
        payload = (
            _issue_payload(issue, scan, brand)
            if issue is not None
            else {"brand_id": str(brand_id), "risk_level": level, "change_id": str(change.id)}
        )
        payload["change_id"] = str(change.id)
        payload["change_type"] = change.change_type
        payload["previous_level"] = change.previous_level
        payload["current_level"] = change.current_level
        payload["previous_rule_versions"] = change.previous_rule_versions or {}
        payload["current_rule_versions"] = change.current_rule_versions or {}
        for user in recipients:
            sub = effective_subscription(db, brand_id, user.id)
            if not _eligible(sub, notification_type, level, change.risk_type):
                suppressed += 1
                continue
            if _quiet_blocked(
                db,
                brand_id=brand_id,
                user_id=user.id,
                notification_type=notification_type,
                issue_id=change.issue_id,
                level=level,
                quiet_minutes=int(sub.get("quiet_window_minutes") or 0),
            ):
                suppressed += 1
                continue
            title = _TYPE_TITLES[notification_type]
            if issue is not None:
                title = f"{title}：{issue.title}"
            body = (
                f"品牌 {payload.get('brand_name') or ''} · 风险等级 {level} · "
                f"{RISK_TYPES.get(change.risk_type or '', change.risk_type or '')}"
            )
            row = create_notification(
                db,
                brand_id=brand_id,
                user_id=user.id,
                notification_type=notification_type,
                severity=level or "medium",
                title=title,
                body=body,
                payload=payload,
                target_path=_target(issue, change),
                dedup_key=_dedup(brand_id, user.id, notification_type, str(change.id)),
                issue_id=change.issue_id,
                change_id=_persisted_id(change),
                scan_id=change.scan_id,
                run_id=run_id,
                schedule_id=getattr(schedule, "id", None),
            )
            created += 1 if row is not None else 0
    db.flush()
    return {"created": created, "suppressed": suppressed}


def deliver_pending(db: Session, *, limit: int = 200) -> dict[str, int]:
    """站内投递：pending / failed 通知标记为 sent（幂等，重复执行不重复发送）。"""
    rows = db.scalars(
        select(AutomationGovernanceNotification)
        .where(AutomationGovernanceNotification.status.in_(("pending", "failed")))
        .order_by(AutomationGovernanceNotification.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(limit)
    ).all()
    delivered = 0
    current = now()
    for row in rows:
        row.attempts = int(row.attempts or 0) + 1
        row.status = "sent"
        row.sent_at = row.sent_at or current
        row.delivery_error = None
        delivered += 1
    db.flush()
    return {"delivered": delivered}


# ============================================================
# 查询与用户动作
# ============================================================

def _notification_dict(row: AutomationGovernanceNotification) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "recipient_user_id": str(row.recipient_user_id),
        "notification_type": row.notification_type,
        "notification_type_label": NOTIFICATION_TYPE_LABELS.get(row.notification_type),
        "severity": row.severity,
        "title": row.title,
        "body": row.body,
        "payload": row.payload or {},
        "target_path": row.target_path,
        "status": row.status,
        "status_label": NOTIFICATION_STATUS_LABELS.get(row.status),
        "attempts": row.attempts,
        "delivery_error": row.delivery_error,
        "issue_id": str(row.issue_id) if row.issue_id else None,
        "change_id": str(row.change_id) if row.change_id else None,
        "scan_id": str(row.scan_id) if row.scan_id else None,
        "run_id": str(row.run_id) if row.run_id else None,
        "schedule_id": str(row.schedule_id) if row.schedule_id else None,
        "sent_at": row.sent_at.isoformat() if row.sent_at else None,
        "read_at": row.read_at.isoformat() if row.read_at else None,
        "acknowledged_at": row.acknowledged_at.isoformat() if row.acknowledged_at else None,
        "dismissed_at": row.dismissed_at.isoformat() if row.dismissed_at else None,
        "action_by": row.action_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def list_notifications(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    *,
    status: str | None,
    notification_type: str | None,
    severity: str | None,
    unread_only: bool,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    if status and status not in NOTIFICATION_STATUS_LABELS:
        _raise(422, "INVALID_NOTIFICATION_STATUS", "不支持的通知状态")
    if severity and severity not in RISK_LEVELS:
        _raise(422, "INVALID_RISK_LEVEL", "不支持的风险等级")
    stmt = select(AutomationGovernanceNotification).where(
        AutomationGovernanceNotification.brand_id == brand_id,
        AutomationGovernanceNotification.recipient_user_id == auth.user_id,
    )
    if status:
        stmt = stmt.where(AutomationGovernanceNotification.status == status)
    if notification_type:
        stmt = stmt.where(AutomationGovernanceNotification.notification_type == notification_type)
    if severity:
        stmt = stmt.where(AutomationGovernanceNotification.severity == severity)
    if unread_only:
        stmt = stmt.where(
            AutomationGovernanceNotification.read_at.is_(None),
            AutomationGovernanceNotification.status.in_(("sent", "read")),
        )
    from sqlalchemy import func

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(AutomationGovernanceNotification.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    unread = int(
        db.scalar(
            select(func.count())
            .select_from(AutomationGovernanceNotification)
            .where(
                AutomationGovernanceNotification.brand_id == brand_id,
                AutomationGovernanceNotification.recipient_user_id == auth.user_id,
                AutomationGovernanceNotification.read_at.is_(None),
                AutomationGovernanceNotification.status.in_(("sent", "read")),
            )
        )
        or 0
    )
    return {
        "items": [_notification_dict(row) for row in rows],
        "total": total,
        "unread": unread,
        "page": page,
        "page_size": page_size,
    }


def load_notification(
    db: Session, auth: Any, notification_id: uuid.UUID
) -> AutomationGovernanceNotification:
    row = db.get(AutomationGovernanceNotification, notification_id)
    # 只允许接收人本人读取；无品牌访问权限一律 404（不泄露存在性）
    if (
        row is None
        or not auth.can_access_brand(row.brand_id)
        or (auth.user_id is not None and row.recipient_user_id != auth.user_id)
    ):
        _raise(404, "GOVERNANCE_NOTIFICATION_NOT_FOUND", "通知不存在")
    return row


def act_on_notification(
    db: Session, auth: Any, notification_id: uuid.UUID, action: str, actor: str
) -> AutomationGovernanceNotification:
    row = load_notification(db, auth, notification_id)
    current = now()
    if action == "read":
        if row.status in USER_ACTIONABLE_STATUSES and row.read_at is None:
            row.read_at = current
            row.status = "read"
    elif action == "acknowledge":
        if row.status in USER_ACTIONABLE_STATUSES:
            row.status = "acknowledged"
            row.acknowledged_at = current
            row.read_at = row.read_at or current
        elif row.status != "acknowledged":
            _raise(409, "INVALID_NOTIFICATION_STATE", "该通知当前状态不可确认")
    elif action == "dismiss":
        if row.status in USER_ACTIONABLE_STATUSES:
            row.status = "dismissed"
            row.dismissed_at = current
            row.read_at = row.read_at or current
        elif row.status != "dismissed":
            _raise(409, "INVALID_NOTIFICATION_STATE", "该通知当前状态不可忽略")
    else:  # pragma: no cover
        _raise(422, "INVALID_ACTION", "不支持的通知操作")
    row.action_by = actor
    db.flush()
    return row


# ============================================================
# 订阅配置
# ============================================================

def _validate_subscription(payload: dict[str, Any]) -> dict[str, Any]:
    levels = payload.get("risk_levels", list(DEFAULT_RISK_LEVELS))
    if not isinstance(levels, list) or any(level not in RISK_LEVELS for level in levels):
        _raise(422, "INVALID_RISK_LEVEL", "risk_levels 含非法风险等级")
    if "critical" not in levels or "high" not in levels:
        # critical / high 风险必须通知，不允许关闭
        _raise(422, "REQUIRED_RISK_LEVEL", "critical 与 high 风险必须接收通知")
    types = payload.get("risk_types", [])
    if not isinstance(types, list) or any(t not in RISK_TYPES for t in types):
        _raise(422, "INVALID_RISK_TYPE", "risk_types 含非法风险类型")
    quiet = payload.get("quiet_window_minutes", DEFAULT_QUIET_WINDOW_MINUTES)
    if isinstance(quiet, bool) or not isinstance(quiet, int) or quiet < 0 or quiet > MAX_QUIET_WINDOW_MINUTES:
        _raise(422, "INVALID_QUIET_WINDOW", f"静默窗口必须在 0 ~ {MAX_QUIET_WINDOW_MINUTES} 分钟之间")
    for key in ("enabled", "persistent_enabled", "scan_failed_enabled",
                "sla_due_soon_enabled", "sla_overdue_enabled", "resolved_enabled"):
        if key in payload and not isinstance(payload[key], bool):
            _raise(422, "INVALID_SUBSCRIPTION_FLAG", f"{key} 必须为布尔值")
    return {
        "risk_levels": sorted(set(levels)),
        "risk_types": sorted(set(types)),
        "quiet_window_minutes": quiet,
    }


def upsert_subscription(
    db: Session,
    auth: Any,
    payload: dict[str, Any],
    actor: str,
    *,
    target_user_id: uuid.UUID | None = None,
) -> tuple[AutomationGovernanceSubscription, bool]:
    from app.automation_governance.config import as_uuid

    brand_id = as_uuid(payload.get("brand_id"))
    if brand_id is None:
        _raise(422, "BRAND_REQUIRED", "brand_id 必填且必须为合法 UUID")
    resolve_brand(auth, brand_id)
    validated = _validate_subscription(payload)

    if target_user_id is not None and target_user_id != auth.user_id:
        # 管理员管理品牌级默认策略；只读用户不能修改他人订阅
        if not auth.has_permission("content.edit"):
            _raise(403, "PERMISSION_DENIED", "无权修改他人的通知订阅")
        scope = "brand_default"
    else:
        target_user_id = auth.user_id
        scope = "user"
    if target_user_id is None:
        _raise(422, "USER_REQUIRED", "缺少订阅用户")

    row = db.scalar(
        select(AutomationGovernanceSubscription).where(
            AutomationGovernanceSubscription.brand_id == brand_id,
            AutomationGovernanceSubscription.user_id == target_user_id,
        )
    )
    created = False
    if row is None:
        row = AutomationGovernanceSubscription(
            brand_id=brand_id,
            user_id=target_user_id,
            scope=scope,
            created_by=actor,
            updated_by=actor,
        )
        db.add(row)
        created = True
    row.scope = scope
    row.risk_levels = validated["risk_levels"]
    row.risk_types = validated["risk_types"]
    row.quiet_window_minutes = validated["quiet_window_minutes"]
    for key in ("enabled", "persistent_enabled", "scan_failed_enabled",
                "sla_due_soon_enabled", "sla_overdue_enabled", "resolved_enabled"):
        if key in payload:
            setattr(row, key, bool(payload[key]))
    row.updated_by = actor
    row.updated_at = now()
    db.flush()
    return row, created


def list_subscriptions(
    db: Session, auth: Any, brand_id: uuid.UUID
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    rows = db.scalars(
        select(AutomationGovernanceSubscription).where(
            AutomationGovernanceSubscription.brand_id == brand_id
        )
    ).all()
    mine = [row for row in rows if auth.user_id is not None and row.user_id == auth.user_id]
    defaults = [row for row in rows if row.scope == "brand_default"]
    return {
        "items": [_subscription_dict(row) for row in mine + defaults],
        "effective": (
            effective_subscription(db, brand_id, auth.user_id) if auth.user_id else None
        ),
        "defaults": {
            "risk_levels": list(DEFAULT_RISK_LEVELS),
            "quiet_window_minutes": DEFAULT_QUIET_WINDOW_MINUTES,
            "persistent_enabled": False,
            "scan_failed_enabled": True,
            "sla_due_soon_enabled": True,
            "sla_overdue_enabled": True,
            "resolved_enabled": False,
        },
        "sla_policy_default": dict(DEFAULT_SLA_HOURS),
    }


def get_subscription(db: Session, auth: Any, subscription_id: uuid.UUID) -> dict[str, Any]:
    row = db.get(AutomationGovernanceSubscription, subscription_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        _raise(404, "GOVERNANCE_SUBSCRIPTION_NOT_FOUND", "通知订阅不存在")
    if row.scope == "brand_default":
        if not auth.has_permission("content.edit"):
            _raise(403, "PERMISSION_DENIED", "无权查看品牌默认订阅策略")
    elif auth.user_id is not None and row.user_id != auth.user_id:
        if not auth.has_permission("content.edit"):
            _raise(403, "PERMISSION_DENIED", "无权查看他人的通知订阅")
    return _subscription_dict(row)


def brand_default_subscription(
    db: Session, brand_id: uuid.UUID, user_id: uuid.UUID
) -> dict[str, Any]:
    return effective_subscription(db, brand_id, user_id)


def notification_detail(
    db: Session, row: AutomationGovernanceNotification
) -> dict[str, Any]:
    """通知详情：附带治理问题与变化的最新状态（只读，不修改任何数据）。"""
    data = _notification_dict(row)
    issue = db.get(AutomationGovernanceIssue, row.issue_id) if row.issue_id else None
    change = db.get(AutomationGovernanceChange, row.change_id) if row.change_id else None
    data["issue"] = (
        {
            "id": str(issue.id),
            "status": issue.status,
            "risk_level": issue.risk_level,
            "risk_type": issue.risk_type,
            "title": issue.title,
            "occurrence_count": issue.occurrence_count,
            "last_detected_at": issue.last_detected_at.isoformat() if issue.last_detected_at else None,
        }
        if issue is not None
        else None
    )
    data["change"] = (
        {
            "id": str(change.id),
            "change_type": change.change_type,
            "previous_level": change.previous_level,
            "current_level": change.current_level,
            "detected_at": change.detected_at.isoformat() if change.detected_at else None,
        }
        if change is not None
        else None
    )
    return data


def subscription_detail(
    db: Session, row: AutomationGovernanceSubscription
) -> dict[str, Any]:
    data = _subscription_dict(row)
    data["effective_for_scope"] = row.scope
    return data
