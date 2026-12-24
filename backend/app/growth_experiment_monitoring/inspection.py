"""P4-M30 自动巡检调度、租约并发控制与失败恢复。

- 同一品牌 + 时间槽位由数据库唯一约束保证幂等，重复入队不产生第二条任务；
- 领取使用 FOR UPDATE SKIP LOCKED + 租约 + fencing token，多 Worker 并发安全；
- 巡检失败只写巡检运行记录，绝不写实验健康结论；租约过期可恢复重试；
- 手动巡检受权限与品牌隔离校验，不提供任何实验生命周期管理捷径。
"""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.automation_governance.alerting import notifications as m24_notifications
from app.growth_experiment_monitoring.anomalies import (
    MonitoringError,
    _actor,
    reconcile_anomalies,
)
from app.growth_experiment_monitoring.health import evaluate_health
from app.growth_experiment_monitoring.rules import (
    DEFAULT_WINDOW_MINUTES,
    MONITORING_RULE_VERSION,
)
from app.models import Brand, GrowthExperiment, GrowthExperimentInspectionRun

logger = logging.getLogger(__name__)

INSPECTION_LEASE_SECONDS = 900
DEFAULT_SLOT_MINUTES = 15
INSPECTABLE_EXPERIMENT_STATUSES = ("running", "paused")


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _truncate_slot(now: datetime, slot_minutes: int) -> datetime:
    minute = (now.minute // slot_minutes) * slot_minutes
    return now.replace(minute=minute, second=0, microsecond=0)


def serialize_run(row: GrowthExperimentInspectionRun) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "experiment_id": str(row.experiment_id) if row.experiment_id else None,
        "slot_at": row.slot_at.isoformat(),
        "idempotency_key": row.idempotency_key,
        "trigger": row.trigger,
        "status": row.status,
        "attempts": row.attempts,
        "max_attempts": row.max_attempts,
        "worker_id": row.worker_id,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "error_code": row.error_code,
        "error_message": row.error_message,
        "result_summary": row.result_summary,
        "requested_by": row.requested_by,
        "rule_version": row.rule_version,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def enqueue_due_inspections(
    db: Session,
    *,
    now: datetime | None = None,
    slot_minutes: int = DEFAULT_SLOT_MINUTES,
    limit: int = 100,
) -> int:
    """为有运行中实验的活跃品牌创建到期巡检槽位（幂等）。"""
    now = _as_utc(now) or datetime.now(UTC)
    slot_at = _truncate_slot(now, slot_minutes)
    brand_ids = list(
        db.scalars(
            select(GrowthExperiment.brand_id)
            .join(Brand, Brand.id == GrowthExperiment.brand_id)
            .where(
                Brand.status == "active",
                GrowthExperiment.status.in_(INSPECTABLE_EXPERIMENT_STATUSES),
            )
            .distinct()
        ).all()
    )[:limit]
    created = 0
    for brand_id in brand_ids:
        key = f"scheduled:{brand_id}:{slot_at.isoformat()}"
        exists = db.scalar(
            select(GrowthExperimentInspectionRun.id).where(
                GrowthExperimentInspectionRun.brand_id == brand_id,
                GrowthExperimentInspectionRun.idempotency_key == key,
            )
        )
        if exists is not None:
            continue
        run = GrowthExperimentInspectionRun(
            brand_id=brand_id,
            slot_at=slot_at,
            idempotency_key=key,
            trigger="scheduled",
            status="pending",
            requested_by="system",
            rule_version=MONITORING_RULE_VERSION,
        )
        try:
            with db.begin_nested():
                db.add(run)
                db.flush()
            created += 1
        except IntegrityError:
            # SAVEPOINT 已自动回滚，仅跳过重复入队，不回滚外层事务
            pass
    return created


def recover_stale_inspection_runs(
    db: Session,
    *,
    now: datetime | None = None,
    worker_id: str = "experiment-monitor-recovery",
) -> int:
    """回收租约过期的巡检任务；超过最大重试次数则标记为失败。"""
    now = _as_utc(now) or datetime.now(UTC)
    stale = list(
        db.scalars(
            select(GrowthExperimentInspectionRun)
            .where(
                GrowthExperimentInspectionRun.status == "running",
                GrowthExperimentInspectionRun.lease_expires_at <= now,
            )
            .with_for_update(skip_locked=True)
            .limit(100)
        ).all()
    )
    for run in stale:
        if run.attempts >= run.max_attempts:
            run.status = "failed"
            run.error_code = "LEASE_EXPIRED"
            run.error_message = "巡检租约过期且已达最大重试次数"
            run.finished_at = now
            run.lease_token = None
            run.lease_expires_at = None
            run.worker_id = worker_id
        else:
            run.status = "pending"
            run.lease_token = None
            run.lease_expires_at = None
            run.worker_id = None
    db.commit()
    return len(stale)


def claim_runs(
    db: Session,
    *,
    now: datetime | None = None,
    worker_id: str = "experiment-monitor",
    limit: int = 10,
    run_ids: list[uuid.UUID] | None = None,
) -> list[uuid.UUID]:
    """领取到期巡检任务（短事务提交租约，避免多 Worker 重复执行）。"""
    now = _as_utc(now) or datetime.now(UTC)
    stmt = (
        select(GrowthExperimentInspectionRun)
        .where(
            GrowthExperimentInspectionRun.attempts < GrowthExperimentInspectionRun.max_attempts,
            (GrowthExperimentInspectionRun.status == "pending")
            | (
                (GrowthExperimentInspectionRun.status == "running")
                & (GrowthExperimentInspectionRun.lease_expires_at <= now)
            ),
        )
        .order_by(GrowthExperimentInspectionRun.slot_at, GrowthExperimentInspectionRun.created_at)
        .with_for_update(skip_locked=True)
        .limit(limit)
    )
    if run_ids is not None:
        stmt = stmt.where(GrowthExperimentInspectionRun.id.in_(run_ids))
    rows = list(db.scalars(stmt).all())
    ids: list[uuid.UUID] = []
    for row in rows:
        row.status = "running"
        row.attempts += 1
        row.lease_token = uuid.uuid4().hex
        row.lease_expires_at = now + timedelta(seconds=INSPECTION_LEASE_SECONDS)
        row.worker_id = worker_id
        row.started_at = now
        row.finished_at = None
        row.error_code = None
        row.error_message = None
        ids.append(row.id)
    db.commit()
    return ids


def settle_failure(
    db: Session,
    run_id: uuid.UUID,
    *,
    error_code: str,
    error_message: str,
    worker_id: str,
    now: datetime | None = None,
) -> None:
    """巡检执行失败留痕，不写任何实验健康结论。"""
    now = _as_utc(now) or datetime.now(UTC)
    run = db.get(GrowthExperimentInspectionRun, run_id)
    if run is None or run.status == "succeeded":
        return
    run.status = "failed"
    run.error_code = error_code[:60]
    run.error_message = error_message[:1000]
    run.finished_at = now
    run.worker_id = worker_id
    run.lease_token = None
    run.lease_expires_at = None
    db.commit()


def execute_run(
    db: Session,
    run_id: uuid.UUID,
    *,
    worker_id: str = "experiment-monitor",
    now: datetime | None = None,
    window_minutes: int = DEFAULT_WINDOW_MINUTES,
) -> dict[str, Any]:
    """执行一次巡检：评估健康 → 去重记录异常 → 恢复验证 → 投递通知。"""
    now = _as_utc(now) or datetime.now(UTC)
    run = db.scalar(
        select(GrowthExperimentInspectionRun)
        .where(GrowthExperimentInspectionRun.id == run_id)
        .with_for_update()
    )
    if run is None:
        raise MonitoringError("INSPECTION_NOT_FOUND", "巡检任务不存在", 404)
    if run.status != "running" or worker_id not in (None, run.worker_id):
        raise MonitoringError("INSPECTION_LEASE_INVALID", "巡检任务租约已失效或被其他 Worker 领取", 409)

    actor = run.requested_by or "system"
    try:
        if run.experiment_id is not None:
            experiments = list(
                db.scalars(
                    select(GrowthExperiment).where(
                        GrowthExperiment.id == run.experiment_id,
                        GrowthExperiment.brand_id == run.brand_id,
                    )
                ).all()
            )
        else:
            experiments = list(
                db.scalars(
                    select(GrowthExperiment).where(
                        GrowthExperiment.brand_id == run.brand_id,
                        GrowthExperiment.status.in_(INSPECTABLE_EXPERIMENT_STATUSES),
                    )
                ).all()
            )
        health_statuses: dict[str, str] = {}
        anomaly_totals = {"created": 0, "updated": 0, "reopened": 0, "recovered": 0, "notifications": 0}
        for experiment in experiments:
            evaluation = evaluate_health(
                db,
                experiment,
                now=now,
                window_minutes=window_minutes,
                inspection_run_id=run.id,
                actor=actor,
                persist=True,
            )
            health_statuses[str(experiment.id)] = evaluation["status"]
            result = reconcile_anomalies(
                db,
                evaluation,
                now=now,
                actor=actor,
                check_id=uuid.UUID(evaluation["persisted_check_id"]),
                experiment_name=experiment.name,
            )
            for key in anomaly_totals:
                anomaly_totals[key] += result[key]

        if any(v in ("unavailable", "insufficient_data") for v in health_statuses.values()) and not any(
            anomaly_totals[k] > 0 for k in ("created", "updated", "reopened")
        ):
            run.status = "insufficient_data"
        elif any(anomaly_totals[k] > 0 for k in ("created", "updated", "reopened")):
            run.status = "succeeded_with_anomalies"
        else:
            run.status = "succeeded"
        run.finished_at = now
        run.lease_token = None
        run.lease_expires_at = None
        run.result_summary = {
            "brand_id": str(run.brand_id),
            "inspected_experiments": len(experiments),
            "health_statuses": health_statuses,
            "anomalies": anomaly_totals,
            "rule_version": MONITORING_RULE_VERSION,
        }
        # 复用 M24 投递站内通知；失败不阻断巡检结论
        try:
            m24_notifications.deliver_pending(db)
        except Exception:
            logger.exception("M30 巡检通知投递失败: %s", run.id)
        db.commit()
        return serialize_run(run)
    except Exception as exc:
        db.rollback()
        settle_failure(
            db,
            run_id,
            error_code="INSPECTION_EXECUTION_FAILED",
            error_message=str(exc),
            worker_id=worker_id,
            now=now,
        )
        raise


def run_due_inspections(
    db: Session,
    *,
    worker_id: str = "experiment-monitor",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Worker 周期入口：创建到期槽位 → 领取 → 逐条执行（单条失败隔离）。"""
    now = _as_utc(now) or datetime.now(UTC)
    enqueued = enqueue_due_inspections(db, now=now)
    ids = claim_runs(db, now=now, worker_id=worker_id)
    executed = 0
    failed = 0
    for run_id in ids:
        try:
            execute_run(db, run_id, worker_id=worker_id, now=now)
            executed += 1
        except Exception:
            logger.exception("M30 巡检任务执行失败: %s", run_id)
            failed += 1
    return {"status": "completed", "enqueued": enqueued, "claimed": len(ids), "executed": executed, "failed": failed}


def manual_inspection(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    experiment_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """授权范围内手动触发一次巡检（只做监控，不改变实验状态）。"""
    now = _as_utc(now) or datetime.now(UTC)
    if not auth.can_access_brand(brand_id):
        raise MonitoringError("BRAND_FORBIDDEN", "无权访问该品牌", 403)
    brand = db.get(Brand, brand_id)
    if brand is None:
        raise MonitoringError("BRAND_NOT_FOUND", "品牌不存在", 404)
    if experiment_id is not None:
        experiment = db.get(GrowthExperiment, experiment_id)
        if experiment is None or experiment.brand_id != brand_id:
            raise MonitoringError("CROSS_BRAND_EXPERIMENT", "实验不存在或不属于该品牌", 404)
    run = GrowthExperimentInspectionRun(
        brand_id=brand_id,
        experiment_id=experiment_id,
        slot_at=now,
        idempotency_key=f"manual:{brand_id}:{experiment_id or 'all'}:{uuid.uuid4().hex}",
        trigger="manual",
        status="pending",
        requested_by=_actor(auth),
        rule_version=MONITORING_RULE_VERSION,
    )
    db.add(run)
    db.commit()
    claimed = claim_runs(db, now=now, worker_id="manual-inspection", limit=1, run_ids=[run.id])
    if run.id not in claimed:
        raise MonitoringError("INSPECTION_CLAIM_FAILED", "巡检任务领取失败，请重试", 409)
    return execute_run(db, run.id, worker_id="manual-inspection", now=now)


def last_inspection_at(db: Session, brand_id: uuid.UUID) -> datetime | None:
    value = db.scalar(
        select(func.max(GrowthExperimentInspectionRun.finished_at)).where(
            GrowthExperimentInspectionRun.brand_id == brand_id,
            GrowthExperimentInspectionRun.status.in_(
                ("succeeded", "succeeded_with_anomalies", "insufficient_data")
            ),
        )
    )
    return _as_utc(value)
