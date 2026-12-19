"""P4-M26 运维链路检索与入队不确定核对。

只做只读检索 + 受控的人工确认（确认已入队 / 确认放弃），
绝不自动重投、绝不自动重放已成功的业务动作。
品牌隔离由路由层 `resolve_brand` 保证；查询一律附加 `brand_id` 过滤。
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.automation_operations import job_records
from app.models import GrowthAutomationEvent, GrowthAutomationRun
from app.models.automation_operations import (
    JOB_STATE_UNCERTAIN,
    AutomationJobRecord,
    AutomationTraceContext,
)

MAX_LIMIT = 200


def job_row(record: AutomationJobRecord) -> dict[str, Any]:
    return {
        "record_id": str(record.id),
        "brand_id": str(record.brand_id),
        "trace_id": record.trace_id,
        "correlation_id": record.correlation_id,
        "causation_id": record.causation_id,
        "outbox_event_id": str(record.outbox_event_id) if record.outbox_event_id else None,
        "business_entity_type": record.business_entity_type,
        "business_entity_id": str(record.business_entity_id),
        "idempotency_key": record.idempotency_key,
        "job_name": record.job_name,
        "arq_job_id": record.arq_job_id,
        "state": record.state,
        "attempt_no": record.attempt_no,
        "job_try": record.job_try,
        "replaces_job_record_id": (
            str(record.replaces_job_record_id) if record.replaces_job_record_id else None
        ),
        "worker_instance_id": record.worker_instance_id,
        "last_error": record.last_error,
        "uncertain": record.state == JOB_STATE_UNCERTAIN,
        "enqueued_at": record.enqueued_at,
        "started_at": record.started_at,
        "finished_at": record.finished_at,
        "created_at": record.created_at,
    }


def _event_row(event: GrowthAutomationEvent) -> dict[str, Any]:
    return {
        "event_id": str(event.id),
        "brand_id": str(event.brand_id),
        "event_type": event.event_type,
        "object_type": event.object_type,
        "object_id": str(event.object_id),
        "dedup_key": event.dedup_key,
        "status": event.status,
        "retry_count": event.retry_count,
        "occurred_at": event.occurred_at,
        "processed_at": event.processed_at,
        "trace_id": getattr(event, "trace_id", None),
        "historical_unlinked": getattr(event, "trace_id", None) is None,
    }


def search_links(
    db: Session,
    *,
    brand_id: uuid.UUID,
    trace_id: str | None = None,
    arq_job_id: str | None = None,
    outbox_event_id: uuid.UUID | None = None,
    business_entity_id: uuid.UUID | None = None,
    worker_instance_id: str | None = None,
    uncertain_only: bool = False,
    limit: int = 50,
) -> dict[str, Any]:
    """按真实持久化字段检索链路节点（不使用模糊时间/标题匹配）。"""
    limit = max(1, min(int(limit), MAX_LIMIT))

    job_q = select(AutomationJobRecord).where(AutomationJobRecord.brand_id == brand_id)
    if trace_id:
        job_q = job_q.where(AutomationJobRecord.trace_id == trace_id)
    if arq_job_id:
        job_q = job_q.where(AutomationJobRecord.arq_job_id == arq_job_id)
    if outbox_event_id:
        job_q = job_q.where(AutomationJobRecord.outbox_event_id == outbox_event_id)
    if business_entity_id:
        job_q = job_q.where(AutomationJobRecord.business_entity_id == business_entity_id)
    if worker_instance_id:
        job_q = job_q.where(
            AutomationJobRecord.worker_instance_id == worker_instance_id
        )
    if uncertain_only:
        job_q = job_q.where(AutomationJobRecord.state == JOB_STATE_UNCERTAIN)
    jobs = list(
        db.execute(
            job_q.order_by(AutomationJobRecord.created_at.desc()).limit(limit)
        ).scalars()
    )

    ev_q = select(GrowthAutomationEvent).where(GrowthAutomationEvent.brand_id == brand_id)
    if trace_id:
        ev_q = ev_q.where(GrowthAutomationEvent.trace_id == trace_id)
    if outbox_event_id:
        ev_q = ev_q.where(GrowthAutomationEvent.id == outbox_event_id)
    if business_entity_id:
        ev_q = ev_q.where(GrowthAutomationEvent.object_id == business_entity_id)
    events = list(
        db.execute(
            ev_q.order_by(GrowthAutomationEvent.occurred_at.desc()).limit(limit)
        ).scalars()
    )

    run_q = select(GrowthAutomationRun).where(GrowthAutomationRun.brand_id == brand_id)
    if trace_id:
        run_q = run_q.where(GrowthAutomationRun.trace_id == trace_id)
    if worker_instance_id:
        run_q = run_q.where(GrowthAutomationRun.worker_instance_id == worker_instance_id)
    if outbox_event_id:
        run_q = run_q.where(GrowthAutomationRun.event_id == outbox_event_id)
    runs = list(
        db.execute(run_q.order_by(GrowthAutomationRun.created_at.desc()).limit(limit)).scalars()
    )

    ctx_q = select(AutomationTraceContext).where(AutomationTraceContext.brand_id == brand_id)
    if trace_id:
        ctx_q = ctx_q.where(AutomationTraceContext.trace_id == trace_id)
    if business_entity_id:
        ctx_q = ctx_q.where(AutomationTraceContext.business_entity_id == business_entity_id)
    contexts = list(
        db.execute(
            ctx_q.order_by(AutomationTraceContext.created_at.desc()).limit(limit)
        ).scalars()
    )

    workers = sorted(
        {r.worker_instance_id for r in jobs if r.worker_instance_id}
        | {r.worker_instance_id for r in runs if r.worker_instance_id}
    )

    uncertain = [r for r in jobs if r.state == JOB_STATE_UNCERTAIN]

    return {
        "filters": {
            "trace_id": trace_id,
            "arq_job_id": arq_job_id,
            "outbox_event_id": str(outbox_event_id) if outbox_event_id else None,
            "business_entity_id": str(business_entity_id) if business_entity_id else None,
            "worker_instance_id": worker_instance_id,
            "uncertain_only": uncertain_only,
        },
        "job_records": [job_row(r) for r in jobs],
        "events": [_event_row(e) for e in events],
        "runs": [
            {
                "run_id": str(r.id),
                "brand_id": str(r.brand_id),
                "status": r.status,
                "trace_id": r.trace_id,
                "worker_instance_id": r.worker_instance_id,
                "fencing_token": int(r.fencing_token or 0),
                "retry_count": r.retry_count,
                "failure_class": r.failure_class,
                "created_at": r.created_at,
            }
            for r in runs
        ],
        "contexts": [
            {
                "trace_id": c.trace_id,
                "brand_id": str(c.brand_id),
                "correlation_id": c.correlation_id,
                "causation_id": c.causation_id,
                "outbox_event_id": str(c.outbox_event_id) if c.outbox_event_id else None,
                "business_entity_type": c.business_entity_type,
                "business_entity_id": str(c.business_entity_id) if c.business_entity_id else None,
                "root_kind": c.root_kind,
                "root_reason": c.root_reason,
                "created_at": c.created_at,
            }
            for c in contexts
        ],
        "workers": workers,
        "uncertain_records": [job_row(r) for r in uncertain],
        "counts": {
            "job_records": len(jobs),
            "events": len(events),
            "runs": len(runs),
            "contexts": len(contexts),
            "uncertain": len(uncertain),
        },
    }


def get_job_record(
    db: Session, *, brand_id: uuid.UUID, record_id: uuid.UUID
) -> AutomationJobRecord | None:
    row = db.get(AutomationJobRecord, record_id)
    if row is None or row.brand_id != brand_id:
        return None
    return row


def reconcile(
    db: Session, *, brand_id: uuid.UUID, record_id: uuid.UUID, arq_job_id: str | None
) -> dict[str, Any]:
    """核对不确定入队记录：只接受可验证 ARQ Job ID 精确匹配。"""
    row = get_job_record(db, brand_id=brand_id, record_id=record_id)
    if row is None:
        raise job_records.JobRecordError("入队记录不存在或不属于该品牌")
    return job_records.reconcile_job(db, row, arq_job_id=arq_job_id)


def confirm(
    db: Session,
    *,
    brand_id: uuid.UUID,
    record_id: uuid.UUID,
    action: str,
    reason: str,
    actor: str,
) -> dict[str, Any]:
    """人工确认不确定入队记录（确认已入队 / 确认放弃），不自动重投。"""
    row = get_job_record(db, brand_id=brand_id, record_id=record_id)
    if row is None:
        raise job_records.JobRecordError("入队记录不存在或不属于该品牌")
    return job_records.confirm_manually(db, row, action=action, reason=reason, actor=actor)


__all__ = [
    "MAX_LIMIT",
    "confirm",
    "get_job_record",
    "job_row",
    "reconcile",
    "search_links",
]
