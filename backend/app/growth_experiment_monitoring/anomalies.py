"""P4-M30 异常去重、生命周期转换、恢复验证与幂等通知。

- 唯一性由数据库约束 uq_experiment_anomaly_dedup(brand_id, dedup_key) 保证；
- 并发巡检通过 SELECT ... FOR UPDATE + SAVEPOINT 冲突重查保证不重复创建；
- 状态转换由服务端控制，所有动作追加不可覆盖历史；
- 通知复用 M24 站内通知与唯一去重键，通知失败不回滚异常记录。
"""
from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.automation_governance.alerting import notifications as m24_notifications
from app.core.exceptions import AppError
from app.growth_experiment_monitoring.rules import MONITORING_RULE_VERSION
from app.models import (
    Brand,
    GrowthExperimentAnomaly,
    GrowthExperimentAnomalyHistory,
    User,
)

logger = logging.getLogger(__name__)

ANOMALY_ACTIONS = ("acknowledge", "investigate", "resolve")
NOTIFICATION_TYPE = "experiment_anomaly"


class MonitoringError(AppError):
    """M30 业务错误。"""


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _actor(auth: AuthContext) -> str:
    return str(auth.user_id or auth.api_key_id or "system")


def _dedup_key(
    brand_id: uuid.UUID,
    experiment_id: uuid.UUID,
    candidate: dict[str, Any],
) -> str:
    variant_id = candidate.get("variant_id") or ""
    raw = (
        f"{brand_id}:{experiment_id}:{variant_id}:"
        f"{candidate['anomaly_type']}:{candidate['anomaly_code']}:{candidate['dedup_scope']}"
    )
    return f"{candidate['anomaly_code'][:40]}:{hashlib.sha256(raw.encode()).hexdigest()}"[:160]


def _append_history(
    db: Session,
    *,
    brand_id: uuid.UUID,
    anomaly_id: uuid.UUID,
    action: str,
    from_status: str | None,
    to_status: str | None,
    actor: str,
    note: str = "",
    payload: dict[str, Any] | None = None,
) -> GrowthExperimentAnomalyHistory:
    row = GrowthExperimentAnomalyHistory(
        brand_id=brand_id,
        anomaly_id=anomaly_id,
        action=action,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        note=note or "",
        payload=payload or {},
    )
    db.add(row)
    db.flush()
    return row


def _notify_recipients(
    db: Session,
    *,
    anomaly: GrowthExperimentAnomaly,
    experiment_name: str,
    action: str,
) -> int:
    """复用 M24 通知系统；每个异常对每个接收人只发一次，失败不影响异常记录。"""
    sent = 0
    try:
        recipients = m24_notifications.brand_recipients(db, anomaly.brand_id)
        for user in recipients:
            sub = m24_notifications.effective_subscription(db, anomaly.brand_id, user.id)
            if not m24_notifications._eligible(sub, NOTIFICATION_TYPE, anomaly.severity, anomaly.anomaly_type):
                continue
            dedup = m24_notifications._dedup(
                anomaly.brand_id, user.id, NOTIFICATION_TYPE, f"{anomaly.id}:{action}"
            )
            with db.begin_nested():
                created = m24_notifications.create_notification(
                    db,
                    brand_id=anomaly.brand_id,
                    user_id=user.id,
                    notification_type=NOTIFICATION_TYPE,
                    severity=anomaly.severity,
                    title=f"实验异常：{experiment_name} · {anomaly.anomaly_code}",
                    body=anomaly.description,
                    payload={
                        "brand_id": str(anomaly.brand_id),
                        "experiment_id": str(anomaly.experiment_id),
                        "anomaly_id": str(anomaly.id),
                        "anomaly_type": anomaly.anomaly_type,
                        "anomaly_code": anomaly.anomaly_code,
                        "severity": anomaly.severity,
                        "status": anomaly.status,
                        "rule_version": anomaly.rule_version,
                        "action": action,
                    },
                    target_path=f"/experiments?anomaly={anomaly.id}",
                    dedup_key=dedup,
                )
            if created is not None:
                sent += 1
    except Exception:
        logger.exception("M30 异常通知创建失败，异常记录已保留: %s", anomaly.id)
    return sent


def reconcile_anomalies(
    db: Session,
    evaluation: dict[str, Any],
    *,
    now: datetime | None = None,
    actor: str = "system",
    check_id: uuid.UUID | None = None,
    experiment_name: str = "",
) -> dict[str, Any]:
    """按本轮检测候选去重创建/更新异常，并自动关闭已恢复异常。"""
    now = _as_utc(now) or datetime.now(UTC)
    brand_id = uuid.UUID(evaluation["brand_id"])
    experiment_id = uuid.UUID(evaluation["experiment_id"])
    candidates = evaluation["candidates"]
    strategy_id = evaluation.get("strategy_id")
    strategy_version = evaluation.get("strategy_version")
    detected_keys: set[str] = set()
    created = 0
    updated = 0
    reopened = 0
    recovered = 0
    notifications = 0

    for candidate in candidates:
        key = _dedup_key(brand_id, experiment_id, candidate)
        detected_keys.add(key)
        # 跨进程按去重键串行化「查询 + 创建/更新」，避免并发首检时唯一约束冲突丢失计数
        db.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))
        anomaly = db.scalar(
            select(GrowthExperimentAnomaly)
            .where(
                GrowthExperimentAnomaly.brand_id == brand_id,
                GrowthExperimentAnomaly.dedup_key == key,
            )
            .with_for_update()
        )
        if anomaly is None:
            anomaly = GrowthExperimentAnomaly(
                brand_id=brand_id,
                experiment_id=experiment_id,
                variant_id=candidate.get("variant_id"),
                anomaly_type=candidate["anomaly_type"],
                anomaly_code=candidate["anomaly_code"],
                severity=candidate["severity"],
                dedup_key=key,
                status="open",
                first_detected_at=now,
                last_detected_at=now,
                last_check_id=check_id,
                rule_version=MONITORING_RULE_VERSION,
                strategy_id=strategy_id,
                strategy_version=strategy_version,
                description=candidate["description"],
                evidence=candidate["evidence"],
                occurrence_count=1,
            )
            try:
                with db.begin_nested():
                    db.add(anomaly)
                    db.flush()
                created += 1
                _append_history(
                    db,
                    brand_id=brand_id,
                    anomaly_id=anomaly.id,
                    action="detected",
                    from_status=None,
                    to_status="open",
                    actor=actor,
                    note=candidate["description"],
                    payload={"check_id": str(check_id) if check_id else None, "evidence": candidate["evidence"]},
                )
                notifications += _notify_recipients(
                    db, anomaly=anomaly, experiment_name=experiment_name, action="detected"
                )
            except IntegrityError:
                # 并发 Worker 已创建同一异常：SAVEPOINT 已自动回滚，重查并更新，绝不产生第二条
                anomaly = db.scalar(
                    select(GrowthExperimentAnomaly)
                    .where(
                        GrowthExperimentAnomaly.brand_id == brand_id,
                        GrowthExperimentAnomaly.dedup_key == key,
                    )
                    .with_for_update()
                )
                if anomaly is None:
                    continue
                updated += 1
        else:
            previous_status = anomaly.status
            updated += 1
            anomaly.last_detected_at = now
            anomaly.last_check_id = check_id
            anomaly.severity = candidate["severity"]
            anomaly.description = candidate["description"]
            anomaly.evidence = candidate["evidence"]
            anomaly.rule_version = MONITORING_RULE_VERSION
            anomaly.strategy_id = strategy_id
            anomaly.strategy_version = strategy_version
            anomaly.occurrence_count += 1
            if previous_status == "resolved":
                anomaly.status = "reopened"
                anomaly.resolved_at = None
                anomaly.reopen_count += 1
                reopened += 1
                action = "reopened"
                notes = "异常再次出现，已重新打开"
            else:
                action = "persisted"
                notes = "连续巡检仍存在该异常，已更新证据"
            _append_history(
                db,
                brand_id=brand_id,
                anomaly_id=anomaly.id,
                action=action,
                from_status=previous_status,
                to_status=anomaly.status,
                actor=actor,
                note=notes,
                payload={"check_id": str(check_id) if check_id else None, "evidence": candidate["evidence"]},
            )
            if previous_status == "resolved":
                notifications += _notify_recipients(
                    db, anomaly=anomaly, experiment_name=experiment_name, action="reopened"
                )

    # 恢复验证：本轮未再发现的未解决异常自动关闭（人工已解决的不再重复处理）
    active = list(
        db.scalars(
            select(GrowthExperimentAnomaly)
            .where(
                GrowthExperimentAnomaly.brand_id == brand_id,
                GrowthExperimentAnomaly.experiment_id == experiment_id,
                GrowthExperimentAnomaly.status.in_(
                    ("open", "acknowledged", "investigating", "reopened")
                ),
            )
            .with_for_update(skip_locked=True)
        ).all()
    )
    for anomaly in active:
        if anomaly.dedup_key in detected_keys:
            continue
        previous_status = anomaly.status
        anomaly.status = "resolved"
        anomaly.resolved_at = now
        anomaly.resolution_note = "恢复验证：本轮巡检未再发现该异常"
        recovered += 1
        _append_history(
            db,
            brand_id=brand_id,
            anomaly_id=anomaly.id,
            action="auto_resolved",
            from_status=previous_status,
            to_status="resolved",
            actor=actor,
            note=anomaly.resolution_note,
            payload={"check_id": str(check_id) if check_id else None},
        )
    return {
        "created": created,
        "updated": updated,
        "reopened": reopened,
        "recovered": recovered,
        "notifications": notifications,
    }


def apply_manual_action(
    db: Session,
    auth: AuthContext,
    anomaly_id: uuid.UUID,
    action: str,
    *,
    note: str = "",
    assignee_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """服务端控制的人工状态转换；拒绝非法转换并追加审计历史。"""
    now = _as_utc(now) or datetime.now(UTC)
    if action not in ANOMALY_ACTIONS:
        raise MonitoringError("INVALID_ANOMALY_ACTION", "不支持的异常处理动作", 422)
    anomaly = db.get(GrowthExperimentAnomaly, anomaly_id)
    if anomaly is None:
        raise MonitoringError("ANOMALY_NOT_FOUND", "异常记录不存在", 404)
    if not auth.can_access_brand(anomaly.brand_id):
        raise MonitoringError("BRAND_FORBIDDEN", "无权访问该品牌异常", 403)
    actor = _actor(auth)

    if assignee_id is not None:
        assignee = db.get(User, assignee_id)
        if assignee is None or assignee.status != "active":
            raise MonitoringError("ASSIGNEE_NOT_FOUND", "指派的处理人不存在或未激活", 422)
        # 用户品牌授权由 UserBrandPermission 或同组织成员决定
        from app.models.rbac import UserBrandPermission, UserOrgMember

        brand = db.get(Brand, anomaly.brand_id)
        allowed = db.scalar(
            select(UserBrandPermission.user_id).where(
                UserBrandPermission.user_id == assignee_id,
                UserBrandPermission.brand_id == anomaly.brand_id,
            )
        )
        if allowed is None and brand is not None and brand.org_id is not None:
            allowed = db.scalar(
                select(UserOrgMember.user_id).where(
                    UserOrgMember.user_id == assignee_id,
                    UserOrgMember.org_id == brand.org_id,
                )
            )
        if allowed is None:
            raise MonitoringError("ASSIGNEE_NOT_AUTHORIZED", "指派的处理人无权访问该品牌", 403)

    from app.models.growth_experiment_monitoring import ANOMALY_TRANSITIONS

    previous_status = anomaly.status
    if action not in ANOMALY_TRANSITIONS.get(previous_status, ()):
        _append_history(
            db,
            brand_id=anomaly.brand_id,
            anomaly_id=anomaly.id,
            action=f"rejected_{action}",
            from_status=previous_status,
            to_status=previous_status,
            actor=actor,
            note=note,
            payload={"reason": "ILLEGAL_ANOMALY_TRANSITION", "attempted_action": action},
        )
        db.commit()
        raise MonitoringError(
            "INVALID_ANOMALY_TRANSITION",
            f"非法异常状态转换：{previous_status} 不允许 {action}",
            409,
        )

    target = {"acknowledge": "acknowledged", "investigate": "investigating", "resolve": "resolved"}[action]
    anomaly.status = target
    if action == "acknowledge":
        anomaly.acknowledged_by = auth.user_id
        anomaly.acknowledged_at = now
    if assignee_id is not None:
        anomaly.assignee_id = assignee_id
    if action == "resolve":
        anomaly.resolved_at = now
        anomaly.resolution_note = note or "人工标记已解决"
    _append_history(
        db,
        brand_id=anomaly.brand_id,
        anomaly_id=anomaly.id,
        action=action,
        from_status=previous_status,
        to_status=target,
        actor=actor,
        note=note,
        payload={"assignee_id": str(assignee_id) if assignee_id else None},
    )
    return serialize_anomaly(anomaly)


def serialize_anomaly(row: GrowthExperimentAnomaly) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "experiment_id": str(row.experiment_id),
        "variant_id": str(row.variant_id) if row.variant_id else None,
        "anomaly_type": row.anomaly_type,
        "anomaly_code": row.anomaly_code,
        "severity": row.severity,
        "status": row.status,
        "first_detected_at": row.first_detected_at.isoformat(),
        "last_detected_at": row.last_detected_at.isoformat(),
        "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
        "last_check_id": str(row.last_check_id) if row.last_check_id else None,
        "rule_version": row.rule_version,
        "description": row.description,
        "evidence": row.evidence,
        "occurrence_count": row.occurrence_count,
        "reopen_count": row.reopen_count,
        "acknowledged_by": str(row.acknowledged_by) if row.acknowledged_by else None,
        "acknowledged_at": row.acknowledged_at.isoformat() if row.acknowledged_at else None,
        "assignee_id": str(row.assignee_id) if row.assignee_id else None,
        "resolution_note": row.resolution_note,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def serialize_history(row: GrowthExperimentAnomalyHistory) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "anomaly_id": str(row.anomaly_id),
        "action": row.action,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "actor": row.actor,
        "note": row.note,
        "payload": row.payload,
        "created_at": row.created_at.isoformat(),
    }
