"""P4-M24 治理预警只读查询（巡检计划 / 执行历史 / 风险变化 / 通知 / 运营概览）。

所有接口无写入副作用；所有数字来自真实数据库记录。
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.automation_governance.alerting import sla as sla_svc
from app.automation_governance.config import _raise, now, resolve_brand
from app.models.automation_governance import (
    RISK_LEVEL_LABELS,
    RISK_TYPES,
    AutomationGovernanceIssue,
)
from app.models.automation_governance_alerting import (
    CHANGE_TYPE_LABELS,
    NOTIFICATION_STATUS_LABELS,
    NOTIFICATION_TYPE_LABELS,
    RUN_STATUS_LABELS,
    SCHEDULE_FREQUENCY_LABELS,
    SCHEDULE_STATUSES,
    AutomationGovernanceChange,
    AutomationGovernanceNotification,
    AutomationGovernanceSchedule,
    AutomationGovernanceScheduleRun,
)

_OPEN_ISSUE_STATUSES = ("open", "acknowledged", "investigating", "reopened")


# ============================================================
# 巡检计划
# ============================================================

def schedule_detail(db: Session, row: AutomationGovernanceSchedule) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "name": row.name,
        "frequency": row.frequency,
        "frequency_label": SCHEDULE_FREQUENCY_LABELS.get(row.frequency),
        "interval_minutes": row.interval_minutes,
        "timezone_offset_minutes": row.timezone_offset_minutes,
        "window_days": row.window_days,
        "scan_scope": row.scan_scope,
        "scope_rule_ids": list(row.scope_rule_ids or []),
        "thresholds": dict(row.thresholds or {}),
        "sla_policy": dict(row.sla_policy or {}),
        "status": row.status,
        "config_version": row.config_version,
        "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None,
        "next_run_at": row.next_run_at.isoformat() if row.next_run_at else None,
        "last_run_status": row.last_run_status,
        "last_run_status_label": RUN_STATUS_LABELS.get(row.last_run_status or ""),
        "last_success_run_id": str(row.last_success_run_id) if row.last_success_run_id else None,
        "last_success_scan_id": str(row.last_success_scan_id) if row.last_success_scan_id else None,
        "consecutive_failures": int(row.consecutive_failures or 0),
        "created_by": row.created_by,
        "updated_by": row.updated_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_schedules(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    status: str | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    if status and status not in SCHEDULE_STATUSES:
        _raise(422, "INVALID_SCHEDULE_STATUS", "不支持的巡检计划状态")
    stmt = select(AutomationGovernanceSchedule).where(
        AutomationGovernanceSchedule.brand_id == brand_id
    )
    if status:
        stmt = stmt.where(AutomationGovernanceSchedule.status == status)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(AutomationGovernanceSchedule.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [schedule_detail(db, row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "frequencies": SCHEDULE_FREQUENCY_LABELS,
    }


# ============================================================
# 执行历史
# ============================================================

def run_detail(db: Session, row: AutomationGovernanceScheduleRun) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "schedule_id": str(row.schedule_id),
        "brand_id": str(row.brand_id),
        "config_version": row.config_version,
        "config_snapshot": dict(row.config_snapshot or {}),
        "scheduled_for": row.scheduled_for.isoformat() if row.scheduled_for else None,
        "trigger": row.trigger,
        "status": row.status,
        "status_label": RUN_STATUS_LABELS.get(row.status),
        "attempts": row.attempts,
        "worker_id": row.worker_id,
        "scan_id": str(row.scan_id) if row.scan_id else None,
        "scan_created": row.scan_created,
        "change_counts": dict(row.change_counts or {}),
        "notification_counts": dict(row.notification_counts or {}),
        "superseded": bool(row.superseded),
        "error_code": row.error_code,
        "error_message": row.error_message,
        "requested_by": row.requested_by,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def list_runs(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    schedule_id: uuid.UUID | None,
    status: str | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    if status and status not in RUN_STATUS_LABELS:
        _raise(422, "INVALID_RUN_STATUS", "不支持的巡检执行状态")
    stmt = select(AutomationGovernanceScheduleRun).where(
        AutomationGovernanceScheduleRun.brand_id == brand_id
    )
    if schedule_id is not None:
        stmt = stmt.where(AutomationGovernanceScheduleRun.schedule_id == schedule_id)
    if status:
        stmt = stmt.where(AutomationGovernanceScheduleRun.status == status)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(AutomationGovernanceScheduleRun.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [run_detail(db, row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def _load_run(db: Session, auth: Any, run_id: uuid.UUID) -> AutomationGovernanceScheduleRun:
    row = db.get(AutomationGovernanceScheduleRun, run_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        _raise(404, "GOVERNANCE_RUN_NOT_FOUND", "巡检执行记录不存在")
    return row


def run_detail_by_id(db: Session, auth: Any, run_id: uuid.UUID) -> dict[str, Any]:
    row = _load_run(db, auth, run_id)
    data = run_detail(db, row)
    changes = db.scalars(
        select(AutomationGovernanceChange)
        .where(AutomationGovernanceChange.run_id == row.id)
        .order_by(AutomationGovernanceChange.created_at.asc())
    ).all()
    data["changes"] = [change_detail(db, item) for item in changes]
    data["notifications"] = int(
        db.scalar(
            select(func.count())
            .select_from(AutomationGovernanceNotification)
            .where(AutomationGovernanceNotification.run_id == row.id)
        )
        or 0
    )
    return data


def retry_run(db: Session, auth: Any, run_id: uuid.UUID, actor: str) -> dict[str, Any]:
    """人工恢复：为同一计划重新生成一条执行（原执行历史保留，不改写）。"""
    from app.automation_governance.alerting import schedules as schedules_svc
    from app.automation_governance.alerting import worker as worker_svc

    row = _load_run(db, auth, run_id)
    if row.status not in ("failed", "abandoned"):
        _raise(409, "RUN_NOT_RETRYABLE", "只有失败或需人工处理的执行可以重新排队")
    schedule = db.get(AutomationGovernanceSchedule, row.schedule_id)
    if schedule is None:
        _raise(404, "GOVERNANCE_SCHEDULE_NOT_FOUND", "巡检计划不存在")
    if schedule.status != "active":
        _raise(409, "SCHEDULE_PAUSED", "巡检计划已暂停，恢复后才能执行")
    new_run, created = schedules_svc.create_run(
        db, schedule, trigger="manual", requested_by=actor
    )
    db.flush()
    if created:
        worker_svc.execute_run(db, new_run, worker_id="manual-retry")
    db.commit()
    db.refresh(new_run)
    return {"run": run_detail(db, new_run), "created": created, "source_run_id": str(row.id)}


# ============================================================
# 风险变化
# ============================================================

def change_detail(db: Session, row: AutomationGovernanceChange) -> dict[str, Any]:
    issue = (
        db.get(AutomationGovernanceIssue, row.issue_id) if row.issue_id is not None else None
    )
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "schedule_id": str(row.schedule_id) if row.schedule_id else None,
        "run_id": str(row.run_id) if row.run_id else None,
        "scan_id": str(row.scan_id) if row.scan_id else None,
        "previous_scan_id": str(row.previous_scan_id) if row.previous_scan_id else None,
        "issue_id": str(row.issue_id) if row.issue_id else None,
        "fingerprint": row.fingerprint,
        "risk_type": row.risk_type,
        "risk_type_label": RISK_TYPES.get(row.risk_type or ""),
        "change_type": row.change_type,
        "change_type_label": CHANGE_TYPE_LABELS.get(row.change_type),
        "previous_level": row.previous_level,
        "previous_level_label": RISK_LEVEL_LABELS.get(row.previous_level or ""),
        "current_level": row.current_level,
        "current_level_label": RISK_LEVEL_LABELS.get(row.current_level or ""),
        "previous_rule_versions": dict(row.previous_rule_versions or {}),
        "current_rule_versions": dict(row.current_rule_versions or {}),
        "evidence": dict(row.evidence or {}),
        "data_sufficiency": row.data_sufficiency,
        "issue_title": issue.title if issue is not None else None,
        "issue_status": issue.status if issue is not None else None,
        "detected_at": row.detected_at.isoformat() if row.detected_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def list_changes(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    change_type: str | None,
    issue_id: uuid.UUID | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    if change_type and change_type not in CHANGE_TYPE_LABELS:
        _raise(422, "INVALID_CHANGE_TYPE", "不支持的风险变化类型")
    stmt = select(AutomationGovernanceChange).where(
        AutomationGovernanceChange.brand_id == brand_id
    )
    if change_type:
        stmt = stmt.where(AutomationGovernanceChange.change_type == change_type)
    if issue_id is not None:
        stmt = stmt.where(AutomationGovernanceChange.issue_id == issue_id)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(AutomationGovernanceChange.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [change_detail(db, row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "types": CHANGE_TYPE_LABELS,
    }


def change_detail_by_id(db: Session, auth: Any, change_id: uuid.UUID) -> dict[str, Any]:
    row = db.get(AutomationGovernanceChange, change_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        _raise(404, "GOVERNANCE_CHANGE_NOT_FOUND", "风险变化事件不存在")
    return change_detail(db, row)


# ============================================================
# 运营概览
# ============================================================

def alerting_overview(db: Session, auth: Any, brand_id: uuid.UUID) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    schedules = db.scalars(
        select(AutomationGovernanceSchedule).where(
            AutomationGovernanceSchedule.brand_id == brand_id
        )
    ).all()
    active = [row for row in schedules if row.status == "active"]
    latest_run = db.scalar(
        select(AutomationGovernanceScheduleRun)
        .where(AutomationGovernanceScheduleRun.brand_id == brand_id)
        .order_by(AutomationGovernanceScheduleRun.created_at.desc())
        .limit(1)
    )
    failed_runs = int(
        db.scalar(
            select(func.count())
            .select_from(AutomationGovernanceScheduleRun)
            .where(
                AutomationGovernanceScheduleRun.brand_id == brand_id,
                AutomationGovernanceScheduleRun.status.in_(("failed", "abandoned")),
            )
        )
        or 0
    )
    change_counts: dict[str, int] = {}
    for row in db.execute(
        select(AutomationGovernanceChange.change_type, func.count())
        .where(AutomationGovernanceChange.brand_id == brand_id)
        .group_by(AutomationGovernanceChange.change_type)
    ).all():
        change_counts[row[0]] = int(row[1])
    unread = 0
    if auth.user_id is not None:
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
    open_issues = int(
        db.scalar(
            select(func.count())
            .select_from(AutomationGovernanceIssue)
            .where(
                AutomationGovernanceIssue.brand_id == brand_id,
                AutomationGovernanceIssue.status.in_(_OPEN_ISSUE_STATUSES),
            )
        )
        or 0
    )
    return {
        "brand_id": str(brand_id),
        "generated_at": now().isoformat(),
        "schedule_count": len(schedules),
        "active_schedule_count": len(active),
        "paused_schedule_count": len(schedules) - len(active),
        "next_run_at": (
            min(row.next_run_at for row in active).isoformat() if active else None
        ),
        "latest_run": run_detail(db, latest_run) if latest_run is not None else None,
        "failed_run_count": failed_runs,
        "change_counts": change_counts,
        "change_type_labels": CHANGE_TYPE_LABELS,
        "notification_status_labels": NOTIFICATION_STATUS_LABELS,
        "notification_type_labels": NOTIFICATION_TYPE_LABELS,
        "unread_notification_count": unread,
        "open_issue_count": open_issues,
        "sla_counts": sla_svc.sla_counts(db, brand_id),
    }
