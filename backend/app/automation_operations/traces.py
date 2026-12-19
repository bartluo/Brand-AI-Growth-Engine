"""P4-M25 执行链路追踪。

关联只依赖数据库中的**强引用**字段（外键 / 唯一键 / 幂等键），
禁止用标题、创建人、相近时间等启发式猜测；缺失即标记 `linked=False`。

追踪起点支持：outbox event ID、ARQ job ID（通过 Worker 心跳 `last_activity` 记录）、
GrowthAutomationRun ID、GrowthExecutionTask ID、GovernanceScheduleRun ID。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GrowthAutomationEvent, GrowthAutomationRun
from app.models.automation_governance_alerting import AutomationGovernanceScheduleRun
from app.models.automation_operations import AutomationRecoveryAction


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
        "worker_id": run.lease_token,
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
    }


def _unlinked(reason: str) -> dict[str, Any]:
    return {"linked": False, "reason": reason}


def build_trace(
    db: Session, *, trace_id: str, brand_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """按 trace_id 构建链路。trace_id 为任一实体 ID（uuid）。"""
    try:
        uid = uuid.UUID(trace_id)
    except (ValueError, AttributeError):
        raise ValueError("trace_id 必须是 UUID")

    links: dict[str, Any] = {}
    events: list[dict[str, Any]] = []
    events_objects: list[GrowthAutomationEvent] = []
    runs: list[GrowthAutomationRun] = []
    gov_runs: list[AutomationGovernanceScheduleRun] = []
    root_kind = None

    event = db.get(GrowthAutomationEvent, uid)
    if event is not None and (brand_id is None or event.brand_id == brand_id):
        root_kind = "outbox_event"
        events.append(_event_node(event))
        events_objects.append(event)
        runs = db.execute(
            select(GrowthAutomationRun).where(GrowthAutomationRun.event_id == event.id)
        ).scalars().all()
    else:
        run = db.get(GrowthAutomationRun, uid)
        if run is not None and (brand_id is None or run.brand_id == brand_id):
            root_kind = "automation_run"
            runs = [run]
            if run.event_id is not None:
                ev = db.get(GrowthAutomationEvent, run.event_id)
                if ev is not None:
                    events.append(_event_node(ev))
                    events_objects.append(ev)
        else:
            gov = db.get(AutomationGovernanceScheduleRun, uid)
            if gov is not None and (brand_id is None or gov.brand_id == brand_id):
                root_kind = "governance_run"
                gov_runs = [gov]
            else:
                # 可能是 execution_task id：通过 runs.execution_task_id 反向查找
                runs = db.execute(
                    select(GrowthAutomationRun).where(GrowthAutomationRun.execution_task_id == uid)
                ).scalars().all()
                if brand_id is not None:
                    runs = [r for r in runs if r.brand_id == brand_id]
                if runs:
                    root_kind = "execution_task"

    if root_kind is None:
        return {
            "trace_id": trace_id,
            "root_kind": None,
            "linked": False,
            "unlinked_reason": "未找到与该 trace_id 关联的执行记录（不通过标题/创建人/时间猜测关联）",
            "nodes": [],
        }

    nodes: list[dict[str, Any]] = []
    for ev in events:
        nodes.append(ev)
    for run in runs:
        nodes.append(_run_node(run))
    for gov in gov_runs:
        nodes.append(_governance_node(gov))

    # 业务实体关联（来自 Outbox 事件的强引用字段）
    business_entity = None
    if events:
        business_entity = {
            "object_type": events[0]["object_type"],
            "object_id": events[0]["object_id"],
            "source": "outbox_event.object_type/object_id",
        }
    links["business_entity"] = business_entity or _unlinked("未关联到业务实体（无 Outbox 事件引用）")

    # Worker 关联：M17 运行租约 token 不等于 worker 实例 ID，故仅记录可确定的部分
    worker_id = None
    for run in runs:
        if run.lease_token:
            worker_id = run.lease_token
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

    # ARQ job ID：现有模型未持久化 ARQ job id，如实标记未关联
    links["arq_job_id"] = _unlinked("现有执行模型未持久化 ARQ job id")
    links["idempotent_key"] = (
        runs[0].idempotent_key if runs else _unlinked("该链路无自动化运行实例")
    )
    links["execution_task_id"] = (
        str(runs[0].execution_task_id) if runs and runs[0].execution_task_id else _unlinked(
            "运行未关联 M16 执行任务"
        )
    )

    # 恢复动作审计
    entity_ids = [run.id for run in runs] + [gov.id for gov in gov_runs]
    entity_ids += [event.id for event in events_objects]
    recovery = db.execute(
        select(AutomationRecoveryAction)
        .where(AutomationRecoveryAction.entity_id.in_(entity_ids))
        .order_by(AutomationRecoveryAction.created_at.asc())
    ).scalars().all()
    recovery_actions = [
        {
            "id": str(r.id),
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

    final_status = None
    if runs:
        final_status = runs[0].status
    elif gov_runs:
        final_status = gov_runs[0].status
    elif events:
        final_status = events[0]["status"]

    attempts = None
    if runs:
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
        started_at = events[0]["occurred_at"]
        finished_at = events[0]["processed_at"]

    return {
        "trace_id": trace_id,
        "root_kind": root_kind,
        "linked": True,
        "nodes": nodes,
        "links": links,
        "attempts": attempts,
        "started_at": started_at,
        "finished_at": finished_at,
        "final_status": final_status,
        "recovery_actions": recovery_actions,
    }
