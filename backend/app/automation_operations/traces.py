"""P4-M25 / P4-M26 执行链路追踪。

关联只依赖数据库中的**强引用**字段（外键 / 唯一键 / 幂等键 / trace_id），
禁止用标题、创建人、相近时间等启发式猜测；缺失即标记 `linked=False`。

追踪起点：
- M26 `trace_id`（业务事件建立的 32 位十六进制上下文）；
- M25 兼容：outbox event ID / GrowthAutomationRun ID / GrowthExecutionTask ID /
  GovernanceScheduleRun ID（UUID）。

M26 追加节点：ARQ Job 入队记录、Worker 领取/执行记录、M16 执行任务、M24 巡检运行、
每次重试与恢复动作；`verifiable` 明确表达链路是否可验证，历史缺追踪字段时标记
“历史链路不完整”而不伪造补齐。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GrowthAutomationEvent, GrowthAutomationRun
from app.models.automation_governance_alerting import AutomationGovernanceScheduleRun
from app.models.automation_operations import (
    JOB_STATE_UNCERTAIN,
    JOB_TERMINAL_STATES,
    AutomationJobRecord,
    AutomationRecoveryAction,
    AutomationTraceContext,
)

# M16 执行任务（存在时才展示）
_EXECUTION_TASK_MODEL = None


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _run_node(run: GrowthAutomationRun) -> dict[str, Any]:
    return {
        "kind": "automation_run",
        "id": str(run.id),
        "brand_id": str(run.brand_id),
        "status": run.status,
        "planned_action": run.planned_action,
        "actual_action": run.actual_action,
        "idempotent_key": run.idempotent_key,
        "retry_count": run.retry_count,
        "attempts": int(run.retry_count or 0) + 1,
        "started_at": _utc(run.started_at),
        "finished_at": _utc(run.finished_at),
        "failure_reason": run.failure_reason,
        "failure_class": run.failure_class,
        "worker_id": run.worker_instance_id or run.lease_token,
        "worker_instance_id": run.worker_instance_id,
        "lease_token": run.lease_token,
        "fencing_token": int(run.fencing_token or 0),
        "trace_id": run.trace_id,
        "event_id": str(run.event_id) if run.event_id else None,
        "execution_task_id": str(run.execution_task_id) if run.execution_task_id else None,
        "manual_review_reason": run.manual_review_reason,
    }


def _event_node(event: GrowthAutomationEvent) -> dict[str, Any]:
    return {
        "kind": "outbox_event",
        "id": str(event.id),
        "brand_id": str(event.brand_id),
        "event_type": event.event_type,
        "object_type": event.object_type,
        "object_id": str(event.object_id),
        "dedup_key": event.dedup_key,
        "status": event.status,
        "retry_count": event.retry_count,
        "occurred_at": _utc(event.occurred_at),
        "processed_at": _utc(event.processed_at),
        "claimed_by": event.claimed_by,
        "last_error": event.last_error,
        "trace_id": getattr(event, "trace_id", None),
        "correlation_id": getattr(event, "correlation_id", None),
        "causation_id": getattr(event, "causation_id", None),
    }


def _governance_node(run: AutomationGovernanceScheduleRun) -> dict[str, Any]:
    return {
        "kind": "governance_run",
        "id": str(run.id),
        "brand_id": str(run.brand_id),
        "status": run.status,
        "attempts": run.attempts,
        "schedule_id": str(run.schedule_id),
        "scan_id": str(run.scan_id) if run.scan_id else None,
        "worker_id": run.worker_id,
        "started_at": _utc(run.started_at),
        "finished_at": _utc(run.finished_at),
        "error_code": run.error_code,
        "error_message": run.error_message,
        "trace_id": getattr(run, "trace_id", None),
        "trigger": run.trigger,
    }


def _job_node(record: AutomationJobRecord) -> dict[str, Any]:
    return {
        "kind": "arq_job",
        "id": str(record.id),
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
        "enqueue_token": record.enqueue_token,
        "state": record.state,
        "attempt_no": record.attempt_no,
        "job_try": record.job_try,
        "replaces_job_record_id": (
            str(record.replaces_job_record_id) if record.replaces_job_record_id else None
        ),
        "worker_instance_id": record.worker_instance_id,
        "last_error": record.last_error,
        "enqueued_at": _utc(record.enqueued_at),
        "started_at": _utc(record.started_at),
        "finished_at": _utc(record.finished_at),
        "created_at": _utc(record.created_at),
        "uncertain": record.state == JOB_STATE_UNCERTAIN,
        "terminal": record.state in JOB_TERMINAL_STATES,
    }


def _execution_task_node(task: Any) -> dict[str, Any]:
    return {
        "kind": "execution_task",
        "id": str(task.id),
        "brand_id": str(getattr(task, "brand_id", "") or ""),
        "status": getattr(task, "status", None),
        "task_type": getattr(task, "task_type", None),
        "created_at": _utc(getattr(task, "created_at", None)),
        "started_at": _utc(getattr(task, "started_at", None)),
        "finished_at": _utc(getattr(task, "finished_at", None)),
    }


def _unlinked(reason: str) -> dict[str, Any]:
    return {"linked": False, "reason": reason}


def _resolve_root(
    db: Session, trace_id: str, brand_id: uuid.UUID | None
) -> tuple[str | None, AutomationTraceContext | None, uuid.UUID | None]:
    """判定 trace_id 的根类型：M26 上下文 / M25 UUID 实体 ID。"""
    ctx = db.execute(
        select(AutomationTraceContext).where(AutomationTraceContext.trace_id == trace_id)
    ).scalar_one_or_none()
    if ctx is not None:
        if brand_id is not None and ctx.brand_id != brand_id:
            return None, None, None
        return "trace_context", ctx, ctx.outbox_event_id

    try:
        uid = uuid.UUID(trace_id)
    except (ValueError, AttributeError):
        # M26 trace_id 为 32 位十六进制上下文标识；既非 UUID 也非十六进制则视为非法
        if not _looks_like_trace_hex(trace_id):
            raise ValueError("trace_id 必须是 UUID 或 32 位十六进制追踪标识")
        return "trace_hex", None, None
    return "uuid", None, uid


def _looks_like_trace_hex(trace_id: str) -> bool:
    return (
        isinstance(trace_id, str)
        and len(trace_id) == 32
        and all(ch in "0123456789abcdef" for ch in trace_id.lower())
    )


def build_trace(
    db: Session, *, trace_id: str, brand_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """按 trace_id 构建链路（只使用真实持久化记录）。"""
    root_kind, ctx, uid = _resolve_root(db, trace_id, brand_id)
    if root_kind is None:
        return {
            "trace_id": trace_id,
            "root_kind": None,
            "linked": False,
            "verifiable": False,
            "unlinked_reason": "未找到与该 trace_id 关联的执行记录（不通过标题/创建人/时间猜测关联）",
            "nodes": [],
        }
    if root_kind == "trace_hex" and ctx is None:
        return {
            "trace_id": trace_id,
            "root_kind": "trace_context",
            "linked": False,
            "verifiable": False,
            "unlinked_reason": "未登记该 trace_id 的追踪上下文（不通过标题/创建人/时间猜测关联）",
            "nodes": [],
        }

    events: list[GrowthAutomationEvent] = []
    runs: list[GrowthAutomationRun] = []
    gov_runs: list[AutomationGovernanceScheduleRun] = []
    job_records: list[AutomationJobRecord] = []
    execution_tasks: list[Any] = []
    root_id: uuid.UUID | None = None

    if root_kind == "trace_context" and ctx is not None:
        root_id = ctx.outbox_event_id
        event = db.get(GrowthAutomationEvent, ctx.outbox_event_id) if ctx.outbox_event_id else None
        if event is not None and (brand_id is None or event.brand_id == brand_id):
            events.append(event)
            runs = list(
                db.execute(
                    select(GrowthAutomationRun).where(GrowthAutomationRun.event_id == event.id)
                ).scalars()
            )
        job_records = list(
            db.execute(
                select(AutomationJobRecord)
                .where(AutomationJobRecord.trace_id == trace_id)
                .order_by(AutomationJobRecord.created_at.asc())
            ).scalars()
        )
        gov_runs = list(
            db.execute(
                select(AutomationGovernanceScheduleRun).where(
                    AutomationGovernanceScheduleRun.trace_id == trace_id
                )
            ).scalars()
        )
        if brand_id is not None:
            job_records = [r for r in job_records if r.brand_id == brand_id]
            gov_runs = [r for r in gov_runs if r.brand_id == brand_id]
    else:
        assert uid is not None
        event = db.get(GrowthAutomationEvent, uid)
        if event is not None and (brand_id is None or event.brand_id == brand_id):
            root_kind = "outbox_event"
            events.append(event)
            runs = list(
                db.execute(
                    select(GrowthAutomationRun).where(GrowthAutomationRun.event_id == event.id)
                ).scalars()
            )
        else:
            run = db.get(GrowthAutomationRun, uid)
            if run is not None and (brand_id is None or run.brand_id == brand_id):
                root_kind = "automation_run"
                runs = [run]
                if run.event_id is not None:
                    ev = db.get(GrowthAutomationEvent, run.event_id)
                    if ev is not None:
                        events.append(ev)
            else:
                gov = db.get(AutomationGovernanceScheduleRun, uid)
                if gov is not None and (brand_id is None or gov.brand_id == brand_id):
                    root_kind = "governance_run"
                    gov_runs = [gov]
                else:
                    runs = list(
                        db.execute(
                            select(GrowthAutomationRun).where(
                                GrowthAutomationRun.execution_task_id == uid
                            )
                        ).scalars()
                    )
                    if brand_id is not None:
                        runs = [r for r in runs if r.brand_id == brand_id]
                    if runs:
                        root_kind = "execution_task"

    if not events and not runs and not gov_runs and not job_records:
        return {
            "trace_id": trace_id,
            "root_kind": None,
            "linked": False,
            "verifiable": False,
            "unlinked_reason": "未找到与该 trace_id 关联的执行记录（不通过标题/创建人/时间猜测关联）",
            "nodes": [],
        }

    # M16 执行任务：仅当运行实例真实引用时展示
    task_ids = {run.execution_task_id for run in runs if run.execution_task_id}
    if task_ids:
        from app.models import GrowthExecutionTask

        for task_id in task_ids:
            task = db.get(GrowthExecutionTask, task_id)
            if task is not None and (brand_id is None or task.brand_id == brand_id):
                execution_tasks.append(task)

    nodes: list[dict[str, Any]] = []
    for ev in events:
        nodes.append(_event_node(ev))
    for rec in job_records:
        nodes.append(_job_node(rec))
    for run in runs:
        nodes.append(_run_node(run))
    for task in execution_tasks:
        nodes.append(_execution_task_node(task))
    for gov in gov_runs:
        nodes.append(_governance_node(gov))

    # 业务实体关联：只来自事件 / 上下文的强引用字段
    business_entity = None
    if events:
        business_entity = {
            "object_type": events[0].object_type,
            "object_id": str(events[0].object_id),
            "source": "outbox_event.object_type/object_id",
        }
    elif ctx is not None and ctx.business_entity_type:
        business_entity = {
            "object_type": ctx.business_entity_type,
            "object_id": ctx.business_entity_id,
            "source": "automation_trace_contexts.business_entity_type/id",
        }
    links: dict[str, Any] = {
        "business_entity": business_entity or _unlinked("未关联到业务实体（无 Outbox 事件引用）")
    }

    # Worker：优先 M26 持久化实例标识；租约 token 仅作补充
    worker_id = None
    for rec in job_records:
        if rec.worker_instance_id:
            worker_id = rec.worker_instance_id
            break
    if worker_id is None:
        for run in runs:
            if run.worker_instance_id:
                worker_id = run.worker_instance_id
                break
    if worker_id is None:
        for gov in gov_runs:
            if gov.worker_id:
                worker_id = gov.worker_id
                break
    links["worker_id"] = worker_id or None
    links["worker_linked"] = worker_id is not None
    if worker_id is None:
        links["worker_reason"] = "执行记录未持久化 Worker 实例标识"

    # ARQ Job ID：仅来自 automation_job_records 真实持久化
    if job_records:
        current = job_records[-1]
        links["arq_job_id"] = {
            "linked": current.arq_job_id is not None,
            "job_id": current.arq_job_id,
            "record_id": str(current.id),
            "state": current.state,
            "attempt_no": current.attempt_no,
            "uncertain": current.state == JOB_STATE_UNCERTAIN,
            "history": [
                {
                    "record_id": str(r.id),
                    "arq_job_id": r.arq_job_id,
                    "state": r.state,
                    "attempt_no": r.attempt_no,
                    "worker_instance_id": r.worker_instance_id,
                    "created_at": _utc(r.created_at),
                }
                for r in job_records
            ],
        }
    else:
        links["arq_job_id"] = _unlinked(
            "该链路未持久化 ARQ Job 入队记录（历史数据或非队列执行）"
        )

    links["idempotent_key"] = (
        runs[0].idempotent_key if runs else _unlinked("该链路无自动化运行实例")
    )
    links["execution_task_id"] = (
        str(runs[0].execution_task_id)
        if runs and runs[0].execution_task_id
        else _unlinked("运行未关联 M16 执行任务")
    )
    links["governance_run_id"] = (
        str(gov_runs[0].id) if gov_runs else _unlinked("该链路无 M24 巡检运行")
    )

    # 恢复动作审计
    entity_ids = [run.id for run in runs] + [gov.id for gov in gov_runs]
    entity_ids += [event.id for event in events]
    entity_ids += [rec.id for rec in job_records]
    recovery = (
        db.execute(
            select(AutomationRecoveryAction)
            .where(AutomationRecoveryAction.entity_id.in_(entity_ids))
            .order_by(AutomationRecoveryAction.created_at.asc())
        ).scalars().all()
        if entity_ids
        else []
    )
    recovery_actions = [
        {
            "id": str(r.id),
            "entity_type": r.entity_type,
            "entity_id": str(r.entity_id),
            "action": r.action,
            "status_before": r.status_before,
            "status_after": r.status_after,
            "result": r.result,
            "reason": r.reason,
            "operator_user_id": r.operator_user_id,
            "created_at": _utc(r.created_at),
        }
        for r in recovery
    ]

    # 失败节点摘要（只汇总真实字段）
    failures = [
        {
            "kind": node["kind"],
            "id": node["id"],
            "reason": node.get("failure_reason")
            or node.get("last_error")
            or node.get("error_message"),
        }
        for node in nodes
        if (node.get("failure_reason") or node.get("last_error") or node.get("error_message"))
    ]

    # 未关联节点（明确标记，不伪造）
    unlinked_nodes: list[dict[str, Any]] = []
    for node in nodes:
        if node["kind"] == "outbox_event" and not node.get("trace_id"):
            unlinked_nodes.append(
                {
                    "kind": "outbox_event",
                    "id": node["id"],
                    "reason": "历史事件未记录 trace_id（历史链路不完整）",
                }
            )
        if node["kind"] == "automation_run" and not node.get("trace_id"):
            unlinked_nodes.append(
                {
                    "kind": "automation_run",
                    "id": node["id"],
                    "reason": "历史运行实例未记录 trace_id（历史链路不完整）",
                }
            )
        if node["kind"] == "governance_run" and not node.get("trace_id"):
            unlinked_nodes.append(
                {
                    "kind": "governance_run",
                    "id": node["id"],
                    "reason": "历史巡检运行未记录 trace_id（历史链路不完整）",
                }
            )
    if not job_records and runs:
        unlinked_nodes.append(
            {
                "kind": "arq_job",
                "id": None,
                "reason": "该链路无 ARQ Job 持久化记录（非队列执行或历史数据）",
            }
        )

    uncertain = any(rec.state == JOB_STATE_UNCERTAIN for rec in job_records)
    historical_incomplete = any(
        (n["kind"] == "outbox_event" and not n.get("trace_id"))
        or (n["kind"] == "automation_run" and not n.get("trace_id"))
        for n in nodes
    )
    verifiable = bool(job_records or runs or gov_runs) and not historical_incomplete

    # 重试时间线：按入队记录 attempt_no + 运行 retry_count 归并
    timeline = sorted(
        [
            {
                "at": rec.created_at,
                "kind": "arq_job",
                "attempt_no": rec.attempt_no,
                "state": rec.state,
                "arq_job_id": rec.arq_job_id,
                "worker_instance_id": rec.worker_instance_id,
            }
            for rec in job_records
        ],
        key=lambda x: x["at"] or datetime.min.replace(tzinfo=timezone.utc),
    )

    final_status = None
    if job_records and job_records[-1].state in JOB_TERMINAL_STATES:
        final_status = job_records[-1].state
    elif runs:
        final_status = runs[0].status
    elif gov_runs:
        final_status = gov_runs[0].status
    elif events:
        final_status = events[0].status

    attempts = None
    if job_records:
        attempts = max(rec.attempt_no for rec in job_records)
    elif runs:
        attempts = int(runs[0].retry_count or 0) + 1
    elif gov_runs:
        attempts = gov_runs[0].attempts

    started_at = None
    finished_at = None
    if runs:
        started_at = runs[0].started_at
        finished_at = runs[0].finished_at
    elif gov_runs:
        started_at = gov_runs[0].started_at
        finished_at = gov_runs[0].finished_at
    elif events:
        started_at = events[0].occurred_at
        finished_at = events[0].processed_at

    result = {
        "trace_id": trace_id,
        "root_kind": root_kind,
        "root_id": str(root_id) if root_id else None,
        "linked": True,
        "verifiable": verifiable,
        "historical_incomplete": historical_incomplete,
        "uncertain": uncertain,
        "nodes": nodes,
        "links": links,
        "attempts": attempts,
        "started_at": _utc(started_at) if started_at else None,
        "finished_at": _utc(finished_at) if finished_at else None,
        "final_status": final_status,
        "failures": failures,
        "unlinked_nodes": unlinked_nodes,
        "retry_timeline": timeline,
        "recovery_actions": recovery_actions,
    }
    return result


__all__ = ["build_trace"]
