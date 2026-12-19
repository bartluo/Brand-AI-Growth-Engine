"""容量统计与压力状态机。

所有指标来自持久化真实数据（runs / events / job_records / worker_heartbeats /
snapshots），不使用进程内存或前端静态值。压力状态带滞回（hysteresis），通过
连续低于低水位的快照数避免频繁启停抖动。
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.automation_capacity.policies import EffectivePolicy
from app.models.automation_operations import (
    JOB_STATE_ABANDONED,
    JOB_STATE_ENQUEUE_FAILED,
    JOB_STATE_ENQUEUED,
    JOB_STATE_FAILED,
    JOB_STATE_PENDING,
    JOB_STATE_STARTED,
    JOB_STATE_SUCCEEDED,
    JOB_STATE_UNCERTAIN,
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
RATE_AVAILABLE = "available"
RATE_INCOMPLETE = "incomplete"
RATE_UNAVAILABLE = "unavailable"
CONFIRMED_ENQUEUE_STATES = (
    JOB_STATE_ENQUEUED,
    JOB_STATE_STARTED,
    JOB_STATE_SUCCEEDED,
    JOB_STATE_FAILED,
    JOB_STATE_ABANDONED,
)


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
        "pending": _count(
            db, base.where(AutomationJobRecord.state.in_((JOB_STATE_PENDING, JOB_STATE_ENQUEUED)))
        ),
        "running": _count(db, base.where(AutomationJobRecord.state == JOB_STATE_STARTED)),
        "succeeded": _count(db, base.where(AutomationJobRecord.state == JOB_STATE_SUCCEEDED)),
        "failed": _count(db, base.where(AutomationJobRecord.state == JOB_STATE_FAILED)),
        "dead_letter": _count(db, base.where(AutomationJobRecord.state == JOB_STATE_ABANDONED)),
        "uncertain": _count(db, base.where(AutomationJobRecord.state == JOB_STATE_UNCERTAIN)),
    }


@dataclass(frozen=True)
class _TaskRecord:
    """三类持久化记录归一化后的任务视图；只用于容量指标归并。"""

    source: str
    record_id: uuid.UUID
    brand_id: uuid.UUID
    created_at: datetime
    identity_keys: tuple[tuple[str, uuid.UUID, uuid.UUID | str], ...]
    chain_nodes: tuple[tuple[str, uuid.UUID, uuid.UUID], ...]
    pending: bool
    running: bool
    retrying: bool
    failed: bool
    dead_letter: bool
    uncertain: bool
    succeeded: bool
    enqueued_at: datetime | None
    first_enqueue: bool
    retry_enqueue: bool
    consumption_at: datetime | None
    consumption_source: str | None
    started_at: datetime | None
    finished_at: datetime | None


class _UnionFind:
    def __init__(self) -> None:
        self._parent: dict[tuple[Any, ...], tuple[Any, ...]] = {}

    def add(self, node: tuple[Any, ...]) -> None:
        self._parent.setdefault(node, node)

    def find(self, node: tuple[Any, ...]) -> tuple[Any, ...]:
        self.add(node)
        root = node
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[node] != node:
            parent = self._parent[node]
            self._parent[node] = root
            node = parent
        return root

    def union(self, left: tuple[Any, ...], right: tuple[Any, ...]) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            self._parent[right_root] = left_root


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _per_minute(count: int) -> int:
    return count if RATE_WINDOW_SECONDS == 60 else round(count * 60.0 / RATE_WINDOW_SECONDS, 6)


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def _run_record(row: GrowthAutomationRun, *, now: datetime) -> _TaskRecord:
    status = row.status
    pending = status == "pending"
    lease_active = bool(
        pending
        and row.lease_token
        and row.lease_expires_at
        and (_as_utc(row.lease_expires_at) or now) > now
    )
    active = status in RUN_ACTIVE_STATUSES
    identity_keys: list[tuple[str, uuid.UUID, uuid.UUID | str]] = []
    if row.trace_id:
        identity_keys.append(("trace", row.brand_id, row.trace_id))
    if row.event_id:
        identity_keys.append(("event", row.brand_id, row.event_id))
    started_at = _as_utc(row.started_at)
    finished_at = _as_utc(row.finished_at)
    return _TaskRecord(
        source="runs",
        record_id=row.id,
        brand_id=row.brand_id,
        created_at=_as_utc(row.created_at) or now,
        identity_keys=tuple(identity_keys),
        chain_nodes=(),
        pending=pending and not lease_active,
        running=(active and not pending) or lease_active,
        retrying=(row.retry_count or 0) > 0 and active,
        failed=status in RUN_FAILED_STATUSES,
        dead_letter=status in RUN_DEAD_STATUSES,
        uncertain=status in ("needs_correlation", "needs_confirmation"),
        succeeded=status == "succeeded",
        enqueued_at=None,
        first_enqueue=False,
        retry_enqueue=False,
        consumption_at=finished_at,
        consumption_source="runs" if finished_at is not None else None,
        started_at=started_at,
        finished_at=finished_at,
    )


def _event_record(row: GrowthAutomationEvent, *, now: datetime) -> _TaskRecord:
    status = row.status
    identity_keys: list[tuple[str, uuid.UUID, uuid.UUID | str]] = [("event", row.brand_id, row.id)]
    if row.trace_id:
        identity_keys.append(("trace", row.brand_id, row.trace_id))
    processed_at = _as_utc(row.processed_at)
    return _TaskRecord(
        source="events",
        record_id=row.id,
        brand_id=row.brand_id,
        created_at=_as_utc(row.created_at) or now,
        identity_keys=tuple(identity_keys),
        chain_nodes=(),
        pending=status == EVENT_PENDING_STATUS,
        running=status == "claimed",
        retrying=(row.retry_count or 0) > 0 and status in (EVENT_PENDING_STATUS, "claimed"),
        failed=status == "failed",
        dead_letter=status == EVENT_DEAD_STATUS,
        uncertain=status == "needs_correlation",
        succeeded=status in ("processed", "skipped"),
        enqueued_at=None,
        first_enqueue=False,
        retry_enqueue=False,
        consumption_at=processed_at,
        consumption_source="events" if processed_at is not None else None,
        started_at=_as_utc(row.claimed_at),
        finished_at=processed_at,
    )


def _job_record(row: AutomationJobRecord, *, now: datetime) -> _TaskRecord:
    state = row.state
    enqueued_at = _as_utc(row.enqueued_at)
    started_at = _as_utc(row.started_at)
    finished_at = _as_utc(row.finished_at)
    confirmed_enqueue = enqueued_at is not None and state in CONFIRMED_ENQUEUE_STATES
    attempt_no = row.attempt_no or 1
    active = state in (JOB_STATE_PENDING, JOB_STATE_ENQUEUED, JOB_STATE_STARTED)
    identity_keys: list[tuple[str, uuid.UUID, uuid.UUID | str]] = []
    if row.trace_id:
        identity_keys.append(("trace", row.brand_id, row.trace_id))
    if row.outbox_event_id:
        identity_keys.append(("event", row.brand_id, row.outbox_event_id))
    chain_nodes: tuple[tuple[str, uuid.UUID, uuid.UUID], ...] = (
        (("job", row.brand_id, row.replaces_job_record_id),)
        if row.replaces_job_record_id
        else ()
    )
    consumption_at = started_at or finished_at
    return _TaskRecord(
        source="job_records",
        record_id=row.id,
        brand_id=row.brand_id,
        created_at=_as_utc(row.created_at) or now,
        identity_keys=tuple(identity_keys),
        chain_nodes=chain_nodes,
        pending=state in (JOB_STATE_PENDING, JOB_STATE_ENQUEUED),
        running=state == JOB_STATE_STARTED,
        retrying=active and attempt_no > 1,
        failed=state in (JOB_STATE_FAILED, JOB_STATE_ENQUEUE_FAILED),
        dead_letter=state == JOB_STATE_ABANDONED,
        uncertain=state == JOB_STATE_UNCERTAIN,
        succeeded=state == JOB_STATE_SUCCEEDED,
        enqueued_at=enqueued_at if confirmed_enqueue else None,
        first_enqueue=confirmed_enqueue and attempt_no <= 1,
        retry_enqueue=confirmed_enqueue and attempt_no > 1,
        consumption_at=consumption_at if state in (JOB_STATE_STARTED, JOB_STATE_SUCCEEDED, JOB_STATE_FAILED) else None,
        consumption_source="job_records" if consumption_at is not None else None,
        started_at=started_at,
        finished_at=finished_at,
    )


def _build_components(
    db: Session, *, now: datetime, brand_id: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    """按显式业务关联关系归并同一条执行链路，不做标题/时间猜测。"""

    run_clause = [] if brand_id is None else [GrowthAutomationRun.brand_id == brand_id]
    event_clause = [] if brand_id is None else [GrowthAutomationEvent.brand_id == brand_id]
    job_clause = [] if brand_id is None else [AutomationJobRecord.brand_id == brand_id]

    records: list[_TaskRecord] = [
        _run_record(row, now=now)
        for row in db.scalars(select(GrowthAutomationRun).where(*run_clause)).all()
    ]
    records.extend(
        _event_record(row, now=now)
        for row in db.scalars(select(GrowthAutomationEvent).where(*event_clause)).all()
    )
    records.extend(
        _job_record(row, now=now)
        for row in db.scalars(select(AutomationJobRecord).where(*job_clause)).all()
    )

    union = _UnionFind()
    record_nodes: dict[tuple[Any, ...], list[_TaskRecord]] = defaultdict(list)
    for record in records:
        node = ("record", record.source, record.record_id)
        record_nodes[node].append(record)
        for key in record.identity_keys:
            union.union(node, key)
        for chain_node in record.chain_nodes:
            union.union(node, chain_node)

    grouped: dict[tuple[Any, ...], list[_TaskRecord]] = defaultdict(list)
    for node, node_records in record_nodes.items():
        grouped[union.find(node)].extend(node_records)

    components: list[dict[str, Any]] = []
    for component_records in grouped.values():
        running = any(record.running for record in component_records)
        retrying = any(record.retrying for record in component_records)
        pending = any(record.pending for record in component_records)
        uncertain = any(record.uncertain for record in component_records)
        dead_letter = any(record.dead_letter for record in component_records)
        failed = any(record.failed for record in component_records)
        succeeded = any(record.succeeded for record in component_records)

        if running:
            state = "running"
        elif retrying:
            state = "retrying"
        elif pending and not uncertain:
            state = "pending"
        elif uncertain:
            state = "uncertain"
        elif dead_letter:
            state = "dead_letter"
        elif failed:
            state = "failed"
        elif succeeded:
            state = "succeeded"
        else:
            state = "pending"

        oldest = min(record.created_at for record in component_records)
        execution_times = [
            (record.finished_at - record.started_at).total_seconds()
            for record in component_records
            if record.started_at is not None and record.finished_at is not None
        ]
        consumption_records = [
            record for record in component_records if record.consumption_at is not None
        ]
        consumption_record = min(
            consumption_records,
            key=lambda record: record.consumption_at or now,
            default=None,
        )
        components.append(
            {
                "brand_id": component_records[0].brand_id,
                "sources": sorted({record.source for record in component_records}),
                "linked": len(component_records) > 1,
                "state": state,
                "wait_seconds": max(0.0, (now - oldest).total_seconds()),
                "execution_seconds": _mean(execution_times),
                "enqueued_at": min(
                    (record.enqueued_at for record in component_records if record.enqueued_at is not None),
                    default=None,
                ),
                "first_enqueue": any(record.first_enqueue for record in component_records),
                "retry_enqueue": any(record.retry_enqueue for record in component_records),
                "consumption_at": consumption_record.consumption_at if consumption_record else None,
                "consumption_source": consumption_record.consumption_source if consumption_record else None,
            }
        )
    return components


def _build_by_source(
    db: Session, components: list[dict[str, Any]], *, brand_id: uuid.UUID | None
) -> dict[str, Any]:
    by_source: dict[str, Any] = {
        "runs": _run_counts(db, brand_id=brand_id),
        "events": _event_counts(db, brand_id=brand_id),
        "job_records": _job_counts(db, brand_id=brand_id),
    }
    linked = {"runs": 0, "events": 0, "job_records": 0}
    unlinked = {"runs": 0, "events": 0, "job_records": 0}
    for component in components:
        target = linked if component["linked"] else unlinked
        for source in component["sources"]:
            target[source] += 1
    by_source["linked"] = linked
    by_source["unlinked"] = unlinked
    return by_source


def _job_source_healthy(db: Session) -> bool:
    return (
        db.scalar(
            select(AutomationJobRecord.id)
            .where(AutomationJobRecord.enqueued_at.is_not(None))
            .limit(1)
        )
        is not None
    )


def _enqueue_rate_metrics(
    db: Session, *, now: datetime, brand_id: uuid.UUID | None = None
) -> dict[str, Any]:
    window = now - timedelta(seconds=RATE_WINDOW_SECONDS)
    clauses = [] if brand_id is None else [AutomationJobRecord.brand_id == brand_id]
    confirmed = db.scalars(
        select(AutomationJobRecord).where(
            AutomationJobRecord.enqueued_at >= window,
            AutomationJobRecord.state.in_(CONFIRMED_ENQUEUE_STATES),
            *clauses,
        )
    ).all()
    first_count = sum(1 for row in confirmed if (row.attempt_no or 1) <= 1)
    retry_count = len(confirmed) - first_count
    uncertain_count = _count(
        db,
        select(func.count())
        .select_from(AutomationJobRecord)
        .where(
            AutomationJobRecord.state == JOB_STATE_UNCERTAIN,
            AutomationJobRecord.created_at >= window,
            *clauses,
        ),
    )
    unconfirmed_count = _count(
        db,
        select(func.count())
        .select_from(AutomationJobRecord)
        .where(
            AutomationJobRecord.state.in_(
                (JOB_STATE_PENDING, JOB_STATE_UNCERTAIN, JOB_STATE_ENQUEUE_FAILED)
            ),
            AutomationJobRecord.created_at >= window,
            *clauses,
        ),
    )
    business_created = _run_counts(db, brand_id=brand_id, since=window)["pending"] + _event_counts(
        db, brand_id=brand_id, since=window
    )["pending"]

    source_healthy = _job_source_healthy(db)
    if source_healthy:
        status = RATE_AVAILABLE
        reason = None
    elif unconfirmed_count or business_created:
        status = RATE_INCOMPLETE
        reason = "窗口内存在未确认入队记录或业务创建记录，但缺少持久化入队记录"
    else:
        status = RATE_UNAVAILABLE
        reason = "没有可用的持久化入队记录数据源"

    return {
        "enqueue_rate_per_minute": _per_minute(len(confirmed)),
        "first_enqueue_rate_per_minute": _per_minute(first_count),
        "retry_enqueue_rate_per_minute": _per_minute(retry_count),
        "uncertain_enqueue_count": uncertain_count,
        "enqueue_window_seconds": RATE_WINDOW_SECONDS,
        "enqueue_window_field": "automation_job_records.enqueued_at",
        "enqueue_rate_window_field": "automation_job_records.enqueued_at",
        "enqueue_rate_window_seconds": RATE_WINDOW_SECONDS,
        "enqueue_rate_status": status,
        "enqueue_rate_reason": reason,
        "enqueue_data_available": status == RATE_AVAILABLE,
    }


def _consume_rate_metrics(
    db: Session, components: list[dict[str, Any]], *, now: datetime
) -> dict[str, Any]:
    window = now - timedelta(seconds=RATE_WINDOW_SECONDS)
    consumed = [
        component
        for component in components
        if component["consumption_at"] is not None
        and _as_utc(component["consumption_at"]) >= window
    ]
    by_source: dict[str, int] = defaultdict(int)
    for component in consumed:
        by_source[component["consumption_source"] or "unknown"] += 1

    source_healthy = (
        db.scalar(
            select(AutomationJobRecord.id)
            .where(
                (AutomationJobRecord.started_at.is_not(None))
                | (AutomationJobRecord.finished_at.is_not(None))
            )
            .limit(1)
        )
        is not None
    )
    if source_healthy:
        status = RATE_AVAILABLE
        reason = None
    elif consumed:
        status = RATE_INCOMPLETE
        reason = "仅有 Run/Event 消费记录，缺少可核对的 JobRecord 消费事件"
    else:
        status = RATE_UNAVAILABLE
        reason = "没有可用的持久化消费事件数据源"

    return {
        "consume_rate_per_minute": _per_minute(len(consumed)),
        "consume_rate_components": len(consumed),
        "consume_rate_by_source": dict(by_source),
        "consume_window_seconds": RATE_WINDOW_SECONDS,
        "consume_window_field": "coalesce(automation_job_records.started_at, automation_job_records.finished_at, growth_automation_runs.finished_at, growth_automation_events.processed_at)",
        "consume_rate_window_field": "coalesce(automation_job_records.started_at, automation_job_records.finished_at, growth_automation_runs.finished_at, growth_automation_events.processed_at)",
        "consume_rate_window_seconds": RATE_WINDOW_SECONDS,
        "consume_rate_status": status,
        "consume_rate_reason": reason,
        "consume_data_available": status == RATE_AVAILABLE,
    }


def collect_queue_metrics(
    db: Session, *, policy: EffectivePolicy, now: datetime | None = None
) -> dict[str, Any]:
    """队列实时状态、等待/执行时长、入队/消费速率与容量使用率。

    同一业务执行链路只计入一个 canonical 任务；by_source 保留原始分源数据用于排障。
    """
    now = now or _utcnow()
    components = _build_components(db, now=now)
    state_counts: dict[str, int] = defaultdict(int)
    for component in components:
        state_counts[component["state"]] += 1

    pending = state_counts["pending"]
    running = state_counts["running"]
    retrying = state_counts["retrying"]
    failed = state_counts["failed"]
    dead_letter = state_counts["dead_letter"]
    uncertain = state_counts["uncertain"]
    active_total = pending + running + retrying
    queue_total = active_total + uncertain + dead_letter + failed

    wait_seconds = [
        component["wait_seconds"]
        for component in components
        if component["state"] in ("pending", "retrying")
    ]
    oldest_wait_seconds = round(max(wait_seconds), 3) if wait_seconds else 0.0
    execution_values = [
        component["execution_seconds"]
        for component in components
        if component["execution_seconds"] is not None
    ]
    avg_execution_seconds = _mean(execution_values) or 0.0
    avg_wait = db.scalar(
        select(func.avg(func.extract("epoch", GrowthAutomationRun.started_at - GrowthAutomationRun.created_at))).where(
            GrowthAutomationRun.started_at.is_not(None),
        )
    )

    enqueue = _enqueue_rate_metrics(db, now=now)
    consume = _consume_rate_metrics(db, components, now=now)

    max_queue_length = int(policy.get("max_queue_length", 500))
    max_concurrency = int(policy.get("max_concurrency", 100))
    queue_usage = _safe_ratio(active_total, max_queue_length)
    concurrency_usage = _safe_ratio(running, max_concurrency)
    linked_tasks = sum(1 for component in components if component["linked"])

    return {
        "pending": pending,
        "running": running,
        "retrying": retrying,
        "failed": failed,
        "dead_letter": dead_letter,
        "uncertain": uncertain,
        "active_total": active_total,
        "queue_total": queue_total,
        "task_total": len(components),
        "linked_tasks": linked_tasks,
        "unlinked_tasks": len(components) - linked_tasks,
        "oldest_pending_wait_seconds": oldest_wait_seconds,
        "avg_execution_seconds": round(float(avg_execution_seconds), 3),
        "avg_wait_seconds": round(float(avg_wait or 0.0), 3),
        "max_queue_length": max_queue_length,
        "max_concurrency": max_concurrency,
        "queue_usage": queue_usage,
        "concurrency_usage": concurrency_usage,
        "usage": max(queue_usage, concurrency_usage),
        "by_source": _build_by_source(db, components, brand_id=None),
        "data_quality": {
            "enqueue": enqueue["enqueue_rate_status"],
            "consume": consume["consume_rate_status"],
        },
        **enqueue,
        **consume,
    }


def collect_brand_metrics(
    db: Session, *, brand_id: uuid.UUID, policy: EffectivePolicy, now: datetime | None = None
) -> dict[str, Any]:
    now = now or _utcnow()
    components = _build_components(db, now=now, brand_id=brand_id)
    runs = _run_counts(db, brand_id=brand_id)
    state_counts: dict[str, int] = defaultdict(int)
    for component in components:
        state_counts[component["state"]] += 1

    pending = state_counts["pending"]
    running = state_counts["running"]
    retrying = state_counts["retrying"]
    failed = state_counts["failed"]
    dead_letter = state_counts["dead_letter"]
    succeeded = state_counts["succeeded"]
    uncertain = state_counts["uncertain"]
    active_total = pending + running + retrying
    queue_total = active_total + uncertain + dead_letter + failed
    total = pending + running + failed + succeeded

    max_concurrency = int(policy.get("max_concurrency", 10))
    max_pending = int(policy.get("max_pending", 50))
    wait_seconds = [
        component["wait_seconds"]
        for component in components
        if component["state"] in ("pending", "retrying")
    ]
    oldest_wait_seconds = round(max(wait_seconds), 3) if wait_seconds else 0.0
    enqueue = _enqueue_rate_metrics(db, now=now, brand_id=brand_id)
    consume = _consume_rate_metrics(db, components, now=now)
    linked_tasks = sum(1 for component in components if component["linked"])

    return {
        "brand_id": str(brand_id),
        "pending": pending,
        "running": running,
        "leased": runs["leased"],
        "retrying": retrying,
        "failed": failed,
        "dead_letter": dead_letter,
        "uncertain": uncertain,
        "succeeded": succeeded,
        "total": total,
        "active_total": active_total,
        "queue_total": queue_total,
        "task_total": len(components),
        "linked_tasks": linked_tasks,
        "unlinked_tasks": len(components) - linked_tasks,
        "max_concurrency": max_concurrency,
        "max_pending": max_pending,
        "concurrency_usage": _safe_ratio(running, max_concurrency),
        "pending_usage": _safe_ratio(pending, max_pending),
        "usage": max(_safe_ratio(running, max_concurrency), _safe_ratio(pending, max_pending)),
        "oldest_pending_wait_seconds": oldest_wait_seconds,
        "throughput_per_minute": consume["consume_rate_per_minute"],
        "failure_ratio": _safe_ratio(failed, total),
        "priority": int(policy.get("priority", 100)),
        "at_capacity": bool(running >= max_concurrency or pending >= max_pending),
        "by_source": _build_by_source(db, components, brand_id=brand_id),
        "data_quality": {
            "enqueue": enqueue["enqueue_rate_status"],
            "consume": consume["consume_rate_status"],
        },
        **enqueue,
        **consume,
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
    now = _utcnow()
    components = _build_components(db, now=now)
    state_counts: dict[str, int] = defaultdict(int)
    for component in components:
        state_counts[component["state"]] += 1

    retries = state_counts["retrying"]
    active = state_counts["pending"] + state_counts["running"] + retries
    ratio_limit = float(policy.get("max_retry_ratio", 0.3))
    oldest_retry_wait = [
        component["wait_seconds"]
        for component in components
        if component["state"] == "retrying"
    ]
    enqueue = _enqueue_rate_metrics(db, now=now)
    return {
        "retrying": retries,
        "retry_ratio": _safe_ratio(retries, active),
        "retry_ratio_limit": ratio_limit,
        "retry_resources_exhausted": bool(active > 0 and retries / active >= ratio_limit),
        "failed": state_counts["failed"],
        "dead_letter": state_counts["dead_letter"],
        "oldest_retry_wait_seconds": round(max(oldest_retry_wait), 3) if oldest_retry_wait else 0.0,
        "max_retry_ratio": ratio_limit,
        "retry_enqueue_rate_per_minute": enqueue["retry_enqueue_rate_per_minute"],
        "enqueue_rate_status": enqueue["enqueue_rate_status"],
        "enqueue_rate_reason": enqueue["enqueue_rate_reason"],
        "by_source": _build_by_source(db, components, brand_id=None),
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
