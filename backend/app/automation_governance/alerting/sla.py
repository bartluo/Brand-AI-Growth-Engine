"""P4-M24 治理问题 SLA 与升级提醒。

只提醒，不执行治理：
- 不自动关闭治理问题，不自动标记 resolved，不自动修改规则；
- 不自动创建 M16 整改任务（只能由人工在 M23 工作台发起）；
- 用户确认 / 处理 / 关闭问题仍走 M23 正式状态机；
- 时间口径统一：所有比较基于带时区 UTC 时间（`now()`），品牌时区偏移只用于展示；
- 超期提醒本身也幂等（同一问题 + 同一提醒档位在重复间隔内只发一次）。
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.automation_governance.config import _raise, aware, now, resolve_brand
from app.models import Brand
from app.models.automation_governance import (
    ISSUE_STATUS_LABELS,
    RISK_LEVELS,
    RISK_LEVEL_LABELS,
    AutomationGovernanceIssue,
    AutomationGovernanceIssueHistory,
)
from app.models.automation_governance_alerting import (
    DEFAULT_SLA_HOURS,
    SLA_BUCKETS,
    SLA_DUE_SOON_RATIO,
    SLA_REPEAT_MINUTES,
    SLA_STALE_ACK_HOURS,
    AutomationGovernanceNotification,
    AutomationGovernanceSchedule,
)

OPEN_STATUSES = ("open", "acknowledged", "investigating", "reopened")


def resolve_sla_policy(db: Session, brand_id: uuid.UUID) -> dict[str, int | None]:
    """品牌 SLA 策略：取该品牌最近一次显式配置 sla_policy 的巡检计划，否则系统默认。"""
    rows = db.scalars(
        select(AutomationGovernanceSchedule)
        .where(AutomationGovernanceSchedule.brand_id == brand_id)
        .order_by(AutomationGovernanceSchedule.updated_at.desc())
    ).all()
    policy: dict[str, int | None] = dict(DEFAULT_SLA_HOURS)
    for row in rows:
        if row.sla_policy:
            for level, hours in (row.sla_policy or {}).items():
                if level in policy:
                    policy[level] = hours
            break
    return policy


def _first_open_at(db: Session, issue: AutomationGovernanceIssue) -> datetime:
    """SLA 起算时间：问题首次发现时间（统一 UTC，带时区）。"""
    return aware(issue.first_detected_at) or now()


def compute_deadline(
    issue: AutomationGovernanceIssue, policy: dict[str, int | None], first_open_at: datetime
) -> datetime | None:
    hours = policy.get(issue.risk_level)
    if hours is None:
        return None
    return first_open_at + timedelta(hours=int(hours))


def sla_state(
    db: Session,
    issue: AutomationGovernanceIssue,
    policy: dict[str, int | None],
    *,
    current: datetime | None = None,
) -> dict[str, Any]:
    current = current or now()
    first_open = _first_open_at(db, issue)
    deadline = compute_deadline(issue, policy, first_open)
    hours = policy.get(issue.risk_level)
    if deadline is None:
        bucket = "no_sla"
        remaining = None
    else:
        remaining = (deadline - current).total_seconds()
        due_soon_at = deadline - timedelta(hours=max(1, int(hours or 0) * (1 - SLA_DUE_SOON_RATIO)))
        if remaining <= 0:
            bucket = "overdue"
        elif current >= due_soon_at:
            bucket = "due_soon"
        else:
            bucket = "on_track"
    stale = False
    if (
        issue.status == "acknowledged"
        and issue.risk_level in ("critical", "high")
        and remaining is not None
        and remaining <= 0
        and (current - _acknowledged_at(db, issue)).total_seconds() >= SLA_STALE_ACK_HOURS * 3600
    ):
        stale = True
    return {
        "issue_id": str(issue.id),
        "brand_id": str(issue.brand_id),
        "title": issue.title,
        "risk_level": issue.risk_level,
        "risk_level_label": RISK_LEVEL_LABELS.get(issue.risk_level),
        "risk_type": issue.risk_type,
        "status": issue.status,
        "status_label": ISSUE_STATUS_LABELS.get(issue.status),
        "sla_hours": hours,
        "first_open_at": first_open.isoformat(),
        "deadline_at": deadline.isoformat() if deadline else None,
        "remaining_seconds": int(remaining) if remaining is not None else None,
        "bucket": "stale_acknowledged" if stale else bucket,
        "overdue": bucket == "overdue",
        "acknowledged_at": (
            _acknowledged_at(db, issue).isoformat() if issue.status == "acknowledged" else None
        ),
        "occurrence_count": int(issue.occurrence_count or 0),
        "last_detected_at": issue.last_detected_at.isoformat() if issue.last_detected_at else None,
    }


def _acknowledged_at(db: Session, issue: AutomationGovernanceIssue) -> datetime:
    """确认时间：取问题历史上最近一次进入 acknowledged 的时间（统一 UTC）。"""
    row = db.scalar(
        select(AutomationGovernanceIssueHistory)
        .where(
            AutomationGovernanceIssueHistory.issue_id == issue.id,
            AutomationGovernanceIssueHistory.to_status == "acknowledged",
        )
        .order_by(AutomationGovernanceIssueHistory.created_at.desc())
        .limit(1)
    )
    if row is not None and row.created_at is not None:
        return aware(row.created_at) or now()
    return aware(issue.updated_at) or aware(issue.first_detected_at) or now()


def open_issues(db: Session, brand_id: uuid.UUID) -> list[AutomationGovernanceIssue]:
    return list(
        db.scalars(
            select(AutomationGovernanceIssue).where(
                AutomationGovernanceIssue.brand_id == brand_id,
                AutomationGovernanceIssue.status.in_(OPEN_STATUSES),
            )
        ).all()
    )


def sla_overview(db: Session, auth: Any, brand_id: uuid.UUID) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    policy = resolve_sla_policy(db, brand_id)
    issues = open_issues(db, brand_id)
    current = now()
    states = [sla_state(db, issue, policy, current=current) for issue in issues]
    counts = {bucket: 0 for bucket in SLA_BUCKETS}
    counts["on_track"] = 0
    counts["no_sla"] = 0
    for state in states:
        counts[state["bucket"]] = counts.get(state["bucket"], 0) + 1
    return {
        "brand_id": str(brand_id),
        "policy": policy,
        "default_policy": dict(DEFAULT_SLA_HOURS),
        "open_issue_count": len(issues),
        "counts": counts,
        "generated_at": current.isoformat(),
    }


def sla_issues(
    db: Session, auth: Any, brand_id: uuid.UUID, *, bucket: str | None, risk_level: str | None
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    if bucket is not None and bucket not in (*SLA_BUCKETS, "on_track", "no_sla"):
        _raise(422, "INVALID_SLA_BUCKET", "不支持的 SLA 分档")
    if risk_level is not None and risk_level not in RISK_LEVELS:
        _raise(422, "INVALID_RISK_LEVEL", "不支持的风险等级")
    policy = resolve_sla_policy(db, brand_id)
    current = now()
    states = [
        sla_state(db, issue, policy, current=current) for issue in open_issues(db, brand_id)
    ]
    if bucket:
        states = [s for s in states if s["bucket"] == bucket]
    if risk_level:
        states = [s for s in states if s["risk_level"] == risk_level]
    states.sort(
        key=lambda s: (
            s["remaining_seconds"] is None,
            s["remaining_seconds"] if s["remaining_seconds"] is not None else 0,
        )
    )
    return {"items": states, "total": len(states), "policy": policy}


def _remind_dedup(brand_id: uuid.UUID, user_id: uuid.UUID, issue_id: uuid.UUID, kind: str) -> str:
    # kind 里带时间桶，截断会丢失窗口信息；固定用哈希
    raw = f"{brand_id}:{user_id}:{kind}:{issue_id}"
    return f"sla:{hashlib.sha256(raw.encode()).hexdigest()}"[:120]


def emit_sla_reminders(
    db: Session, *, brand_id: uuid.UUID, run_id: uuid.UUID | None = None
) -> dict[str, int]:
    """生成 SLA 提醒（幂等：同问题同档位在 SLA_REPEAT_MINUTES 内只发一次）。"""
    from app.automation_governance.alerting.notifications import (
        brand_recipients,
        create_notification,
        effective_subscription,
        GOVERNANCE_PATH,
    )

    brand = db.get(Brand, brand_id)
    policy = resolve_sla_policy(db, brand_id)
    issues = open_issues(db, brand_id)
    if not issues:
        return {"created": 0, "suppressed": 0}
    recipients = brand_recipients(db, brand_id)
    current = now()
    repeat_start = current - timedelta(minutes=SLA_REPEAT_MINUTES)
    created = 0
    suppressed = 0
    for issue in issues:
        state = sla_state(db, issue, policy, current=current)
        bucket = state["bucket"]
        if bucket not in SLA_BUCKETS:
            continue
        kind = {
            "due_soon": "sla_due_soon",
            "overdue": "sla_overdue",
            "stale_acknowledged": "sla_stale_ack",
        }[bucket]
        gate = {
            "sla_due_soon": "sla_due_soon_enabled",
            "sla_overdue": "sla_overdue_enabled",
            "sla_stale_ack": "sla_overdue_enabled",
        }[kind]
        title = {
            "sla_due_soon": "治理问题即将超期",
            "sla_overdue": "治理问题已超期",
            "sla_stale_ack": "治理问题已确认但长期未处理",
        }[kind]
        for user in recipients:
            sub = effective_subscription(db, brand_id, user.id)
            if not sub.get(gate, True) or not sub.get("enabled", True):
                suppressed += 1
                continue
            recent = db.scalar(
                select(AutomationGovernanceNotification).where(
                    AutomationGovernanceNotification.brand_id == brand_id,
                    AutomationGovernanceNotification.recipient_user_id == user.id,
                    AutomationGovernanceNotification.issue_id == issue.id,
                    AutomationGovernanceNotification.notification_type == kind,
                    AutomationGovernanceNotification.created_at >= repeat_start,
                )
            )
            if recent is not None:
                suppressed += 1
                continue
            row = create_notification(
                db,
                brand_id=brand_id,
                user_id=user.id,
                notification_type=kind,
                severity=issue.risk_level,
                title=f"{title}：{issue.title}",
                body=(
                    f"品牌 {brand.name if brand else ''} · 风险等级 {issue.risk_level} · "
                    f"SLA {state['sla_hours']} 小时 · 截止 {state['deadline_at']}"
                ),
                payload={
                    "brand_id": str(brand_id),
                    "brand_name": brand.name if brand else None,
                    "risk_level": issue.risk_level,
                    "risk_type": issue.risk_type,
                    "issue_id": str(issue.id),
                    "rule_ids": list(issue.rule_ids or []),
                    "rule_versions": dict(issue.rule_versions or {}),
                    "sla_hours": state["sla_hours"],
                    "deadline_at": state["deadline_at"],
                    "bucket": bucket,
                    "suggested_action": issue.suggested_action or "",
                    "issue_url": f"{GOVERNANCE_PATH}?issue={issue.id}",
                },
                target_path=f"{GOVERNANCE_PATH}?issue={issue.id}",
                dedup_key=_remind_dedup(brand_id, user.id, issue.id, f"{kind}:{int(current.timestamp()) // (SLA_REPEAT_MINUTES * 60)}"),
                issue_id=issue.id,
                run_id=run_id,
            )
            created += 1 if row is not None else 0
    db.flush()
    return {"created": created, "suppressed": suppressed}


def sla_counts(db: Session, brand_id: uuid.UUID) -> dict[str, int]:
    policy = resolve_sla_policy(db, brand_id)
    current = now()
    counts = {bucket: 0 for bucket in (*SLA_BUCKETS, "on_track", "no_sla")}
    for issue in open_issues(db, brand_id):
        state = sla_state(db, issue, policy, current=current)
        counts[state["bucket"]] = counts.get(state["bucket"], 0) + 1
    return counts


def issue_count(db: Session, brand_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(AutomationGovernanceIssue)
            .where(
                AutomationGovernanceIssue.brand_id == brand_id,
                AutomationGovernanceIssue.status.in_(OPEN_STATUSES),
            )
        )
        or 0
    )
