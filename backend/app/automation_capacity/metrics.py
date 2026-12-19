"""容量统计与压力状态机。

所有指标来自持久化真实数据（runs / events / job_records / worker_heartbeats /
snapshots），不使用进程内存或前端静态值。压力状态带滞回（hysteresis），通过
连续低于低水位的快照数避免频繁启停抖动。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.automation_capacity.policies import EffectivePolicy
from app.models.automation_operations import (
    JOB_STATE_ABANDONED,
    JOB_STATE_FAILED,
    JOB_STATE_PENDING,
    JOB_STATE_STARTED,
    JOB_STATE_SUCCEEDED,
    AutomationJobRecord,
    WorkerHeartbeat,
)
from app.models.capacity_governance import (
    PRESSURE_ELEVATED,
    PRESSURE_NORMAL,
    PRESSURE_OVERLOADED,
    PRESSURE_RECOVERING,
    PRESSURE_UNAVAILABLE,
    WORKER_CAPACITY_BUSY,
    WORKER_CAPACITY_HEALTHY,
    WORKER_CAPACITY_SATURATED,
    WORKER_CAPACITY_STALE,
    WORKER_CAPACITY_UNAVAILABLE,
    AutomationCapacitySnapshot,
)
from app.models.growth_automation import GrowthAutomationEvent, GrowthAutomationRun
from app.automation_operations.worker import HEARTBEAT_STALE_SECONDS

RUN_ACTIVE_STATUSES = ("pending", "evaluating", "waiting", "running")
RUN_FAILED_STATUSES = ("failed",)
RUN_DEAD_STATUSES = ("manual_review", "cancelled")
EVENT_PENDING_STATUS = "pending"
EVENT_DEAD_STATUS = "expired"
RATE_WINDOW_SECONDS = 60


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _safe_ratio(part: int, total: int) -> float:
    return round(part / total, 6) if total > 0 else 0.0


def _count(db: Session, stmt: Select) -> int:
    return int(db.scalar(stmt) or 0)


def _run_counts(db: Session, *, brand_id: uuid.UUID | None = None, since: datetime | None = None) -> dict[str, int]:
    base = select(func.count()).select_from(GrowthAutomationRun)
    if brand_id is not None:
        base = base.where(GrowthAutomationRun.brand_id == brand_id)
    if since is not None:
        base = base.where(GrowthAutomationRun.created_at >= since)

    def c(statuses: tuple[str, ...]) -> int:
        stmt = base.where(GrowthAutomationRun.status.in_(statuses))
        return _count(db, stmt)

    return {
        "pending": c(("pending",)),
        "running": c(("evaluating", "waiting", "running")),
        # M17 领取 pending 时只写租约、不改状态；这部分同样占用执行并发。
        "leased": _count(
            db,
            base.where(
                GrowthAutomationRun.status == "pending",
                GrowthAutomationRun.lease_token.is_not(None),
                GrowthAutomationRun.lease_expires_at >= datetime.now(timezone.utc),
            ),
        ),
        "retrying": _count(
            db,
            base.where(
                GrowthAutomationRun.retry_count > 0,
                GrowthAutomationRun.status.in_(("pending", "evaluating", "waiting", "running")),
            ),
        ),
        "failed": c(RUN_FAILED_STATUSES),
        "dead_letter": c(RUN_DEAD_STATUSES),
        "succeeded": c(("succeeded",)),
    }


def _event_counts(db: Session, *, brand_id: uuid.UUID | None = None, since: datetime | None = None) -> dict[str, int]:
    base = select(func.count()).select_from(GrowthAutomationEvent)
    if brand_id is not None:
        base = base.where(GrowthAutomationEvent.brand_id == brand_id)
    if since is not None:
        base = base.where(GrowthAutomationEvent.created_at >= since)

    def c(statuses: tuple[str, ...]) -> int:
        return _count(db, base.where(GrowthAutomationEvent.status.in_(statuses)))

    return {
        "pending": c((EVENT_PENDING_STATUS,)),
        "running": c(("claimed",)),
        "retrying": _count(
            db,
            base.where(
                GrowthAutomationEvent.retry_count > 0,
                GrowthAutomationEvent.status.in_((EVENT_PENDING_STATUS, "claimed")),
            ),
        ),
        "failed": c(("failed",)),
        "dead_letter": c((EVENT_DEAD_STATUS,)),
        "succeeded": c(("processed", "skipped")),
    }


def _job_counts(db: Session, *, brand_id: uuid.UUID | None = None) -> dict[str, int]:
    base = select(func.count()).select_from(AutomationJobRecord)
    if brand_id is not None:
        base = base.where(AutomationJobRecord.brand_id == brand_id)
    return {
        "pending": _count(db, base.where(AutomationJobRecord.state == JOB_STATE_PENDING)),
        "running": _count(db, base.where(AutomationJobRecord.state == JOB_STATE_STARTED)),
        "succeeded": _count(db, base.where(AutomationJobRecord.state == JOB_STATE_SUCCEEDED)),
        "failed": _count(db, base.where(AutomationJobRecord.state == JOB_STATE_FAILED)),
        "dead_letter": _count(db, base.where(AutomationJobRecord.state == JOB_STATE_ABANDONED)),
        "uncertain": _count(db, base.where(AutomationJobRecord.state == "uncertain")),
    }


def collect_queue_metrics(
    db: Session, *, policy: EffectivePolicy, now: datetime | None = None
) -> dict[str, Any]:
    """队列实时状态、等待/执行时长、入队/消费速率与容量使用率。"""
    now = now or _utcnow()
    window = now - timedelta(seconds=RATE_WINDOW_SECONDS)
    runs = _run_counts(db)
    events = _event_counts(db)
    jobs = _job_counts(db)

    pending = runs["pending"] + events["pending"] + jobs["pending"]
    running = runs["running"] + events["running"] + jobs["running"]
    failed = runs["failed"] + events["failed"] + jobs["failed"]
    dead_letter = runs["dead_letter"] + events["dead_letter"] + jobs["dead_letter"]
    retrying = runs["retrying"] + events["retrying"]

    oldest = db.scalar(
        select(func.min(GrowthAutomationRun.created_at)).where(
            GrowthAutomationRun.status.in_(("pending", "evaluating", "waiting"))
        )
    )
    oldest_event = db.scalar(
        select(func.min(GrowthAutomationEvent.created_at)).where(
            GrowthAutomationEvent.status == EVENT_PENDING_STATUS
        )
    )
    candidates = [value for value in (oldest, oldest_event) if value is not None]
    oldest_wait_seconds = (
        round((now - min(candidates)).total_seconds(), 3) if candidates else 0.0
    )

    avg_execution = db.scalar(
        select(func.avg(func.extract("epoch", GrowthAutomationRun.finished_at - GrowthAutomationRun.started_at))).where(
            GrowthAutomationRun.started_at.is_not(None),
            GrowthAutomationRun.finished_at.is_not(None),
        )
    )
    avg_wait = db.scalar(
        select(func.avg(func.extract("epoch", GrowthAutomationRun.started_at - GrowthAutomationRun.created_at))).where(
            GrowthAutomationRun.started_at.is_not(None),
        )
    )

    enqueue_rate = _run_counts(db, since=window)["pending"] + _event_counts(db, since=window)["pending"]
    consume_rate = _count(
        db,
        select(func.count())
        .select_from(GrowthAutomationRun)
        .where(GrowthAutomationRun.finished_at >= window),
    )

    max_queue_length = int(policy.get("max_queue_length", 500))
    max_concurrency = int(policy.get("max_concurrency", 100))
    queue_usage = _safe_ratio(pending, max_queue_length)
    concurrency_usage = _safe_ratio(running, max_concurrency)

    return {
        "pending": pending,
        "running": running,
        "retrying": retrying,
        "failed": failed,
        "dead_letter": dead_letter,
        "uncertain": jobs["uncertain"],
        "oldest_pending_wait_seconds": oldest_wait_seconds,
        "avg_execution_seconds": round(float(avg_execution or 0.0), 3),
        "avg_wait_seconds": round(float(avg_wait or 0.0), 3),
        "enqueue_rate_per_minute": enqueue_rate,
        "consume_rate_per_minute": consume_rate,
        "max_queue_length": max_queue_length,
        "max_concurrency": max_concurrency,
        "queue_usage": queue_usage,
        "concurrency_usage": concurrency_usage,
        "usage": max(queue_usage, concurrency_usage),
        "by_source": {"runs": runs, "events": events, "job_records": jobs},
    }


def collect_brand_metrics(
    db: Session, *, brand_id: uuid.UUID, policy: EffectivePolicy, now: datetime | None = None
) -> dict[str, Any]:
    now = now or _utcnow()
    window = now - timedelta(seconds=RATE_WINDOW_SECONDS)
    runs = _run_counts(db, brand_id=brand_id)
    events = _event_counts(db, brand_id=brand_id)
    jobs = _job_counts(db, brand_id=brand_id)

    pending = runs["pending"] + events["pending"] + jobs["pending"]
    running = runs["running"] + events["running"] + jobs["running"]
    failed = runs["failed"] + events["failed"] + jobs["failed"]
    succeeded = runs["succeeded"] + events["succeeded"] + jobs["succeeded"]
    total = pending + running + failed + succeeded

    max_concurrency = int(policy.get("max_concurrency", 10))
    max_pending = int(policy.get("max_pending", 50))
    oldest = db.scalar(
        select(func.min(GrowthAutomationRun.created_at)).where(
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.status.in_(("pending", "evaluating", "waiting")),
        )
    )
    throughput = _count(
        db,
        select(func.count())
        .select_from(GrowthAutomationRun)
        .where(
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.finished_at >= window,
        ),
    )

    return {
        "brand_id": str(brand_id),
        "pending": pending,
        "running": running,
        "leased": runs["leased"],
        "retrying": runs["retrying"] + events["retrying"],
        "failed": failed,
        "dead_letter": runs["dead_letter"] + events["dead_letter"],
        "succeeded": succeeded,
        "total": total,
        "max_concurrency": max_concurrency,
        "max_pending": max_pending,
        "concurrency_usage": _safe_ratio(running, max_concurrency),
        "pending_usage": _safe_ratio(pending, max_pending),
        "usage": max(_safe_ratio(running, max_concurrency), _safe_ratio(pending, max_pending)),
        "oldest_pending_wait_seconds": (
            round((now - oldest).total_seconds(), 3) if oldest is not None else 0.0
        ),
        "throughput_per_minute": throughput,
        "enqueue_rate_per_minute": _count(
            db,
            select(func.count())
            .select_from(GrowthAutomationEvent)
            .where(
                GrowthAutomationEvent.brand_id == brand_id,
                GrowthAutomationEvent.created_at >= window,
            ),
        ),
        "failure_ratio": _safe_ratio(failed, total),
        "priority": int(policy.get("priority", 100)),
        "at_capacity": bool(running >= max_concurrency or pending >= max_pending),
    }


def collect_worker_metrics(
    db: Session, *, row: WorkerHeartbeat, now: datetime | None = None
) -> dict[str, Any]:
    now = now or _utcnow()
    from app.automation_operations.worker import evaluate_worker_state

    lifecycle = evaluate_worker_state(
        status=row.status,
        last_heartbeat_at=row.last_heartbeat_at,
        stopped_at=row.stopped_at,
        now=now,
        stale_seconds=HEARTBEAT_STALE_SECONDS,
    )
    maximum = int(row.max_concurrency or 0)
    current = int(row.current_concurrency or 0)
    usage = _safe_ratio(current, maximum) if maximum > 0 else 0.0

    if row.status == "stopped" or maximum <= 0:
        capacity_state = WORKER_CAPACITY_UNAVAILABLE
    elif lifecycle == "stale":
        capacity_state = WORKER_CAPACITY_STALE
    elif usage >= 0.95:
        capacity_state = WORKER_CAPACITY_SATURATED
    elif usage >= 0.7:
        capacity_state = WORKER_CAPACITY_BUSY
    else:
        capacity_state = WORKER_CAPACITY_HEALTHY

    succeeded = int(row.window_succeeded or 0)
    failed = int(row.window_failed or 0)
    attempts = succeeded + failed
    started = row.window_started_at
    window_seconds = max(1.0, (now - started).total_seconds()) if started else RATE_WINDOW_SECONDS

    return {
        "instance_id": row.instance_id,
        "hostname": row.hostname,
        "pid": row.pid,
        "queue_name": row.queue_name,
        "lifecycle_state": lifecycle,
        "capacity_state": capacity_state,
        "status": row.status,
        "max_concurrency": maximum,
        "current_concurrency": current,
        "idle_capacity": max(0, maximum - current) if maximum > 0 else 0,
        "usage": usage,
        "jobs_started": int(row.jobs_started or 0),
        "jobs_succeeded": succeeded,
        "jobs_failed": failed,
        "failure_ratio": _safe_ratio(failed, attempts),
        "throughput_per_minute": round(succeeded * 60.0 / window_seconds, 3),
        "last_job_duration_seconds": round(float(row.last_job_duration_seconds or 0.0), 3),
        "last_heartbeat_at": row.last_heartbeat_at.isoformat() if row.last_heartbeat_at else None,
        "last_error": row.last_error,
        "assignable": capacity_state in (WORKER_CAPACITY_HEALTHY, WORKER_CAPACITY_BUSY),
    }


def collect_workers(db: Session, *, now: datetime | None = None, limit: int = 200) -> list[dict[str, Any]]:
    now = now or _utcnow()
    rows = list(
        db.scalars(
            select(WorkerHeartbeat)
            .order_by(WorkerHeartbeat.instance_id)
            .limit(max(1, min(limit, 500)))
        )
    )
    return [collect_worker_metrics(db, row=row, now=now) for row in rows]


def collect_retry_metrics(db: Session, *, policy: EffectivePolicy) -> dict[str, Any]:
    runs = _run_counts(db)
    events = _event_counts(db)
    active = runs["running"] + runs["pending"] + events["running"] + events["pending"]
    retries = runs["retrying"] + events["retrying"]
    ratio_limit = float(policy.get("max_retry_ratio", 0.3))

    oldest_retry = db.scalar(
        select(func.min(GrowthAutomationRun.created_at)).where(
            GrowthAutomationRun.retry_count > 0,
            GrowthAutomationRun.status.in_(("pending", "evaluating", "waiting", "running")),
        )
    )
    return {
        "retrying": retries,
        "retry_ratio": _safe_ratio(retries, active),
        "retry_ratio_limit": ratio_limit,
        "retry_resources_exhausted": bool(active > 0 and retries / active >= ratio_limit),
        "failed": runs["failed"] + events["failed"],
        "dead_letter": runs["dead_letter"] + events["dead_letter"],
        "oldest_retry_wait_seconds": (
            round((_utcnow() - oldest_retry).total_seconds(), 3) if oldest_retry else 0.0
        ),
        "max_retry_ratio": ratio_limit,
    }


def determine_pressure(
    db: Session,
    *,
    scope: str,
    scope_key: str,
    usage: float,
    policy: EffectivePolicy,
    now: datetime | None = None,
) -> tuple[str, int]:
    """带滞回的压力状态判定，返回 (状态, 连续低于低水位计数)。"""
    now = now or _utcnow()
    low = float(policy.get("low_watermark", 0.4))
    high = float(policy.get("high_watermark", 0.7))
    required = int(policy.get("recover_streak", 3))

    previous = db.scalar(
        select(AutomationCapacitySnapshot)
        .where(
            AutomationCapacitySnapshot.scope == scope,
            AutomationCapacitySnapshot.scope_key == scope_key,
        )
        .order_by(AutomationCapacitySnapshot.captured_at.desc())
        .limit(1)
    )
    prev_state = previous.pressure_state if previous else PRESSURE_NORMAL
    prev_streak = int((previous.metrics or {}).get("below_low_streak", 0)) if previous else 0

    if usage >= 1.0:
        return PRESSURE_OVERLOADED, 0
    if usage <= low:
        streak = prev_streak + 1 if prev_state in (PRESSURE_OVERLOADED, PRESSURE_RECOVERING) else required
        if streak >= required:
            return PRESSURE_NORMAL, streak
        return PRESSURE_RECOVERING, streak
    if prev_state in (PRESSURE_OVERLOADED, PRESSURE_RECOVERING):
        return PRESSURE_RECOVERING, 0
    if usage >= high:
        return PRESSURE_ELEVATED, 0
    return PRESSURE_NORMAL, 0


def record_snapshot(
    db: Session,
    *,
    scope: str,
    scope_key: str,
    metrics: dict[str, Any],
    pressure_state: str,
    below_low_streak: int = 0,
) -> AutomationCapacitySnapshot:
    payload = {**metrics, "below_low_streak": below_low_streak}
    row = AutomationCapacitySnapshot(
        id=uuid.uuid4(),
        scope=scope,
        scope_key=scope_key,
        pressure_state=pressure_state,
        metrics=payload,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def get_trend(
    db: Session, *, scope: str, scope_key: str, limit: int = 60
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(AutomationCapacitySnapshot)
            .where(
                AutomationCapacitySnapshot.scope == scope,
                AutomationCapacitySnapshot.scope_key == scope_key,
            )
            .order_by(AutomationCapacitySnapshot.captured_at.desc())
            .limit(max(1, min(limit, 500)))
        )
    )
    return [
        {
            "captured_at": row.captured_at.isoformat() if row.captured_at else None,
            "pressure_state": row.pressure_state,
            "metrics": dict(row.metrics or {}),
        }
        for row in reversed(rows)
    ]


def unavailable_metrics(reason: str) -> dict[str, Any]:
    return {"state": PRESSURE_UNAVAILABLE, "reason": reason}
