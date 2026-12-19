"""P4-M25 基础设施健康观测：队列、Outbox、失败/死信与健康概览。

口径原则（与负责人要求一致）：
- ARQ 队列任务、Outbox 事件、M17 运行实例、M16 执行任务、M24 巡检执行是不同实体，
  分别统计，不做"任务总量"相加。
- 无法可靠取得的数据返回 `status="unavailable"` 并给出原因，绝不返回虚构的 0。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.automation_operations.worker import worker_summary
from app.growth_automation.outbox import EVENT_CLAIM_LEASE_SECONDS, EVENT_MAX_ATTEMPTS
from app.growth_automation.state import NON_RETRYABLE_CLASSES
from app.models import (
    GrowthAutomationEvent,
    GrowthAutomationRun,
)
from app.models.automation_governance_alerting import (
    AutomationGovernanceSchedule,
    AutomationGovernanceScheduleRun,
)

logger = logging.getLogger("automation_operations.health")

# M17 运行租约（与 dispatcher.RUN_LEASE_SECONDS 保持一致）
RUN_LEASE_SECONDS = 300
# M24 巡检执行租约（与 alerting.worker 保持一致）
GOVERNANCE_RUN_LEASE_SECONDS = 300
# 超过该时长仍处于 running 视为超时任务（秒）
STALE_RUNNING_SECONDS = 900
# 健康等级
HEALTHY = "healthy"
DEGRADED = "degraded"
CRITICAL = "critical"
UNAVAILABLE = "unavailable"


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _now(db: Session) -> datetime:
    return _utc(db.execute(select(func.now())).scalar_one())  # type: ignore[return-value]


def _unavailable(reason: str) -> dict[str, Any]:
    return {"status": UNAVAILABLE, "reason": reason}


# ============================================================
# ARQ 队列
# ============================================================


def _redis_client():
    import redis

    from app.core.config import settings

    return redis.from_url(settings.redis_url)


def _queue_key(queue_name: str) -> str:
    return f"arq:queue:{queue_name}" if queue_name else "arq:queue"


def collect_queue_health(db: Session, queue_name: str = "") -> dict[str, Any]:
    """ARQ 队列健康。Redis 不可用时返回 unavailable（不伪造 0）。"""
    try:
        client = _redis_client()
        client.ping()
    except Exception as exc:  # noqa: BLE001
        return _unavailable(f"Redis 不可用：{exc.__class__.__name__}")

    now = _now(db)
    try:
        raw = client.lrange(_queue_key(queue_name), 0, -1)
    except Exception as exc:  # noqa: BLE001
        return _unavailable(f"队列读取失败：{exc.__class__.__name__}")
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001
            pass

    import json

    waiting = 0
    by_type: dict[str, int] = {}
    oldest_enqueued: datetime | None = None
    age_buckets = {"lt_1m": 0, "1m_5m": 0, "5m_30m": 0, "gt_30m": 0}
    for item in raw:
        waiting += 1
        try:
            payload = json.loads(item)
        except Exception:  # noqa: BLE001
            continue
        fn_name = payload.get("function") or payload.get("f") or "unknown"
        by_type[fn_name] = by_type.get(fn_name, 0) + 1
        enqueued = payload.get("enqueue_time")
        if enqueued is not None:
            try:
                ts = datetime.fromtimestamp(int(enqueued), tz=timezone.utc)
            except Exception:  # noqa: BLE001
                ts = None
            if ts is not None:
                if oldest_enqueued is None or ts < oldest_enqueued:
                    oldest_enqueued = ts
                age = (now - ts).total_seconds()
                if age < 60:
                    age_buckets["lt_1m"] += 1
                elif age < 300:
                    age_buckets["1m_5m"] += 1
                elif age < 1800:
                    age_buckets["5m_30m"] += 1
                else:
                    age_buckets["gt_30m"] += 1

    return {
        "status": "ok",
        "queue": _queue_key(queue_name),
        "waiting": waiting,
        "by_function": by_type,
        "oldest_enqueued_at": oldest_enqueued,
        "oldest_wait_seconds": int((now - oldest_enqueued).total_seconds()) if oldest_enqueued else None,
        "wait_distribution": age_buckets,
        "note": "仅统计 ARQ 队列等待中的任务；执行中/完成/失败数由 Worker 心跳计数提供，不与 Outbox 或业务实体相加。",
    }


# ============================================================
# Outbox
# ============================================================


def collect_outbox_health(db: Session) -> dict[str, Any]:
    """Outbox 投递监控（复用既有 `growth_automation_events`）。"""
    now = _now(db)
    rows = db.execute(
        select(
            GrowthAutomationEvent.status,
            GrowthAutomationEvent.event_type,
            GrowthAutomationEvent.retry_count,
            GrowthAutomationEvent.occurred_at,
            GrowthAutomationEvent.claimed_at,
            GrowthAutomationEvent.processed_at,
            GrowthAutomationEvent.last_error,
        )
    ).all()
    by_status: dict[str, int] = {}
    by_type: dict[str, dict[str, int]] = {}
    retry_hist = {"0": 0, "1": 0, "2": 0, "3+": 0}
    max_wait = 0
    over_limit = 0
    for status, etype, retry_count, occurred, claimed, processed, _err in rows:
        by_status[status] = by_status.get(status, 0) + 1
        t = by_type.setdefault(etype, {})
        t[status] = t.get(status, 0) + 1
        rc = int(retry_count or 0)
        if rc <= 0:
            retry_hist["0"] += 1
        elif rc == 1:
            retry_hist["1"] += 1
        elif rc == 2:
            retry_hist["2"] += 1
        else:
            retry_hist["3+"] += 1
        if status == "failed" and rc >= EVENT_MAX_ATTEMPTS:
            over_limit += 1
        if status in ("pending", "claimed"):
            ref = _utc(claimed) if status == "claimed" and claimed else _utc(occurred)
            if ref is not None:
                wait = int((now - ref).total_seconds())
                if wait > max_wait:
                    max_wait = wait
    return {
        "status": "ok",
        "total": len(rows),
        "pending": by_status.get("pending", 0),
        "claimed": by_status.get("claimed", 0),
        "delivered": by_status.get("processed", 0),
        "skipped": by_status.get("skipped", 0),
        "failed": by_status.get("failed", 0),
        "max_wait_seconds": max_wait,
        "retry_distribution": retry_hist,
        "over_retry_limit": over_limit,
        "by_event_type": by_type,
        "claim_lease_seconds": EVENT_CLAIM_LEASE_SECONDS,
        "max_attempts": EVENT_MAX_ATTEMPTS,
    }


def collect_outbox_failures(db: Session, *, limit: int = 50) -> list[dict[str, Any]]:
    """最近投递失败记录（可定位业务实体）。"""
    rows = db.execute(
        select(GrowthAutomationEvent)
        .where(GrowthAutomationEvent.status == "failed")
        .order_by(GrowthAutomationEvent.updated_at.desc())
        .limit(limit)
    ).scalars().all()
    return [
        {
            "event_id": str(r.id),
            "brand_id": str(r.brand_id),
            "event_type": r.event_type,
            "object_type": r.object_type,
            "object_id": str(r.object_id),
            "dedup_key": r.dedup_key,
            "retry_count": r.retry_count,
            "last_error": r.last_error,
            "occurred_at": _utc(r.occurred_at),
            "updated_at": _utc(r.updated_at),
        }
        for r in rows
    ]


# ============================================================
# 失败任务与死信
# ============================================================


def _classify_automation_run(run: GrowthAutomationRun) -> dict[str, Any]:
    """M17 运行失败的可重试性判断（复用既有状态机与失败分类）。"""
    status = run.status
    if status == "succeeded":
        return {"kind": "already_succeeded", "retryable": False,
                "reason": "运行已成功，禁止重复执行（避免重复产生 M16 任务 / M17 动作）"}
    if status in ("pending", "evaluating", "waiting", "running"):
        return {"kind": "in_progress", "retryable": False,
                "reason": "运行仍在进行中，禁止重复领取"}
    if status not in ("failed", "manual_review", "cancelled"):
        return {"kind": "unknown", "retryable": False, "reason": f"未知状态 {status}"}
    if status == "cancelled":
        return {"kind": "cancelled", "retryable": False,
                "reason": "运行已取消，需业务侧重新发起"}
    if run.failure_class in NON_RETRYABLE_CLASSES:
        return {"kind": "not_retryable", "retryable": False,
                "reason": f"失败分类 {run.failure_class} 不可自动重试，需人工确认"}
    if run.lease_token and run.lease_expires_at:
        lease_exp = _utc(run.lease_expires_at)
        if lease_exp is not None and lease_exp > _utc(run.updated_at) and run.status == "running":
            return {"kind": "lease_active", "retryable": False,
                    "reason": "租约仍有效，执行中"}
    if status == "manual_review":
        return {"kind": "manual_review", "retryable": True,
                "reason": "已达重试上限或需人工确认，需显式授权重试"}
    return {"kind": "retryable", "retryable": True, "reason": "失败且可安全重试"}


def _automation_run_failure(db: Session, run: GrowthAutomationRun) -> dict[str, Any]:
    cls = _classify_automation_run(run)
    return {
        "failure_id": str(run.id),
        "entity_type": "automation_run",
        "entity_id": str(run.id),
        "brand_id": str(run.brand_id),
        "task_type": f"automation_run:{run.planned_action.get('action_type', 'unknown')}"
        if run.planned_action else "automation_run",
        "status": run.status,
        "retry_count": run.retry_count,
        "failure_class": run.failure_class,
        "error_summary": (run.failure_reason or "")[:500],
        "last_error_at": _utc(run.updated_at),
        "finished_at": _utc(run.finished_at),
        "retryable": cls["retryable"],
        "classification": cls["kind"],
        "classification_reason": cls["reason"],
        "related": {
            "event_id": str(run.event_id) if run.event_id else None,
            "execution_plan_id": str(run.execution_plan_id) if run.execution_plan_id else None,
            "execution_task_id": str(run.execution_task_id) if run.execution_task_id else None,
            "idempotent_key": run.idempotent_key,
        },
        "recovery_state": None,
    }


def _governance_run_failure(db: Session, run: AutomationGovernanceScheduleRun) -> dict[str, Any]:
    if run.status == "succeeded":
        kind, retryable, reason = "already_succeeded", False, "巡检执行已成功，禁止重复执行"
    elif run.status in ("pending", "running"):
        kind, retryable, reason = "in_progress", False, "巡检执行仍在进行中，禁止重复领取"
    elif run.status == "failed":
        kind, retryable, reason = "retryable", True, "巡检执行失败，可安全重新排队"
    elif run.status == "abandoned":
        kind, retryable, reason = "manual_review", True, "已达重试上限，需显式授权重试"
    else:
        kind, retryable, reason = "unknown", False, f"状态 {run.status} 不可恢复"
    return {
        "failure_id": str(run.id),
        "entity_type": "governance_run",
        "entity_id": str(run.id),
        "brand_id": str(run.brand_id),
        "task_type": "governance_run",
        "status": run.status,
        "retry_count": run.attempts,
        "failure_class": run.error_code,
        "error_summary": (run.error_message or "")[:500],
        "last_error_at": _utc(run.finished_at or run.created_at),
        "finished_at": _utc(run.finished_at),
        "retryable": retryable,
        "classification": kind,
        "classification_reason": reason,
        "related": {
            "schedule_id": str(run.schedule_id),
            "scan_id": str(run.scan_id) if run.scan_id else None,
            "worker_id": run.worker_id,
        },
        "recovery_state": None,
    }


FAILURE_RUN_STATUSES = ("failed", "manual_review")
DEAD_LETTER_RUN_STATUSES = ("manual_review",)
GOVERNANCE_FAILURE_STATUSES = ("failed", "abandoned")
GOVERNANCE_DEAD_LETTER_STATUSES = ("abandoned",)


def list_failures(db: Session, *, limit: int = 100, include_dead: bool = True) -> list[dict[str, Any]]:
    """统一失败任务列表（M17 运行 + M24 巡检执行 + Outbox 投递失败）。"""
    items: list[dict[str, Any]] = []
    run_statuses = FAILURE_RUN_STATUSES + (DEAD_LETTER_RUN_STATUSES if include_dead else ())
    for run in db.execute(
        select(GrowthAutomationRun)
        .where(GrowthAutomationRun.status.in_(tuple(set(run_statuses))))
        .order_by(GrowthAutomationRun.updated_at.desc())
        .limit(limit)
    ).scalars().all():
        items.append(_automation_run_failure(db, run))
    gov_statuses = GOVERNANCE_FAILURE_STATUSES + (
        GOVERNANCE_DEAD_LETTER_STATUSES if include_dead else ()
    )
    for run in db.execute(
        select(AutomationGovernanceScheduleRun)
        .where(AutomationGovernanceScheduleRun.status.in_(tuple(set(gov_statuses))))
        .order_by(AutomationGovernanceScheduleRun.created_at.desc())
        .limit(limit)
    ).scalars().all():
        items.append(_governance_run_failure(db, run))
    items.sort(key=lambda x: x["last_error_at"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return items[:limit]


def list_dead_letters(db: Session, *, limit: int = 100) -> list[dict[str, Any]]:
    """死信：需要人工介入、自动重试无法解决的失败。"""
    items: list[dict[str, Any]] = []
    for run in db.execute(
        select(GrowthAutomationRun)
        .where(GrowthAutomationRun.status.in_(DEAD_LETTER_RUN_STATUSES))
        .order_by(GrowthAutomationRun.updated_at.desc())
        .limit(limit)
    ).scalars().all():
        items.append(_automation_run_failure(db, run))
    for run in db.execute(
        select(AutomationGovernanceScheduleRun)
        .where(AutomationGovernanceScheduleRun.status.in_(GOVERNANCE_DEAD_LETTER_STATUSES))
        .order_by(AutomationGovernanceScheduleRun.created_at.desc())
        .limit(limit)
    ).scalars().all():
        items.append(_governance_run_failure(db, run))
    items.sort(key=lambda x: x["last_error_at"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return items[:limit]


# ============================================================
# 超时与租约
# ============================================================


def collect_stale_runs(db: Session) -> dict[str, Any]:
    now = _now(db)
    stale_threshold = now - timedelta(seconds=STALE_RUNNING_SECONDS)

    automation_stale = db.execute(
        select(func.count()).select_from(GrowthAutomationRun).where(
            GrowthAutomationRun.status == "running",
            GrowthAutomationRun.started_at.is_not(None),
            GrowthAutomationRun.started_at < stale_threshold,
        )
    ).scalar_one()
    automation_lease_expired = db.execute(
        select(func.count()).select_from(GrowthAutomationRun).where(
            GrowthAutomationRun.status == "running",
            GrowthAutomationRun.lease_expires_at.is_not(None),
            GrowthAutomationRun.lease_expires_at < now,
        )
    ).scalar_one()

    governance_stale = db.execute(
        select(func.count()).select_from(AutomationGovernanceScheduleRun).where(
            AutomationGovernanceScheduleRun.status == "running",
            AutomationGovernanceScheduleRun.started_at.is_not(None),
            AutomationGovernanceScheduleRun.started_at < stale_threshold,
        )
    ).scalar_one()
    governance_lease_expired = db.execute(
        select(func.count()).select_from(AutomationGovernanceScheduleRun).where(
            AutomationGovernanceScheduleRun.status == "running",
            AutomationGovernanceScheduleRun.lease_expires_at.is_not(None),
            AutomationGovernanceScheduleRun.lease_expires_at < now,
        )
    ).scalar_one()

    outbox_lease_expired = db.execute(
        select(func.count()).select_from(GrowthAutomationEvent).where(
            GrowthAutomationEvent.status == "claimed",
            GrowthAutomationEvent.claimed_at.is_not(None),
            GrowthAutomationEvent.claimed_at
            < now - timedelta(seconds=EVENT_CLAIM_LEASE_SECONDS),
        )
    ).scalar_one()

    return {
        "stale_running_threshold_seconds": STALE_RUNNING_SECONDS,
        "automation_runs": {
            "stale_running": int(automation_stale),
            "lease_expired": int(automation_lease_expired),
            "lease_seconds": RUN_LEASE_SECONDS,
        },
        "governance_runs": {
            "stale_running": int(governance_stale),
            "lease_expired": int(governance_lease_expired),
            "lease_seconds": GOVERNANCE_RUN_LEASE_SECONDS,
        },
        "outbox_events": {
            "lease_expired": int(outbox_lease_expired),
            "lease_seconds": EVENT_CLAIM_LEASE_SECONDS,
        },
        "total_stale_running": int(automation_stale + governance_stale),
        "total_lease_expired": int(
            automation_lease_expired + governance_lease_expired + outbox_lease_expired
        ),
    }


# ============================================================
# 健康概览
# ============================================================


def _level(conditions: list[tuple[str, bool]], *, unavailable: list[str]) -> tuple[str, list[str]]:
    """依据证据判定健康等级：数据不可用 → unavailable，不显示为 healthy。"""
    if unavailable:
        return UNAVAILABLE, unavailable
    evidence: list[str] = []
    critical = False
    degraded = False
    for name, hit in conditions:
        if hit:
            evidence.append(name)
    if any(hit for name, hit in conditions if name.startswith("critical:")):
        critical = True
    degraded = bool(evidence)
    if critical:
        return CRITICAL, evidence
    if degraded:
        return DEGRADED, evidence
    return HEALTHY, []


def health_overview(db: Session) -> dict[str, Any]:
    now = _now(db)
    unavailable: list[str] = []
    degraded_reasons: list[str] = []
    critical_reasons: list[str] = []

    # Worker
    try:
        workers = worker_summary(db)
    except Exception as exc:  # noqa: BLE001
        workers = None
        unavailable.append(f"worker_heartbeat: {exc.__class__.__name__}")

    # 队列
    queue = collect_queue_health(db)
    if queue.get("status") == "unavailable":
        unavailable.append(f"queue: {queue.get('reason')}")

    # Outbox
    outbox = collect_outbox_health(db)

    # 失败 / 死信
    failures = list_failures(db, limit=200, include_dead=True)
    dead_letters = list_dead_letters(db, limit=200)

    # 超时 / 租约
    stale = collect_stale_runs(db)

    # 最近故障/恢复事件
    recent_failures = sorted(
        (f for f in failures if f["last_error_at"] is not None),
        key=lambda x: x["last_error_at"],
        reverse=True,
    )[:10]
    from app.models.automation_operations import AutomationRecoveryAction

    recovery_rows = db.execute(
        select(AutomationRecoveryAction).order_by(AutomationRecoveryAction.created_at.desc()).limit(10)
    ).scalars().all()
    recent_recoveries = [
        {
            "id": str(r.id),
            "entity_type": r.entity_type,
            "entity_id": str(r.entity_id),
            "action": r.action,
            "status_after": r.status_after,
            "result": r.result,
            "created_at": _utc(r.created_at),
        }
        for r in recovery_rows
    ]

    # 判定
    if workers is not None:
        if workers["running"] == 0 and workers["total"] > 0:
            critical_reasons.append("无在线 Worker（全部失联或已停止）")
        elif workers["running"] == 0 and workers["total"] == 0:
            degraded_reasons.append("尚无 Worker 心跳记录")
        if workers["stale"] > 0:
            degraded_reasons.append(f"{workers['stale']} 个 Worker 疑似失联")
    if queue.get("status") == "ok":
        if queue["waiting"] >= 100 or (queue.get("oldest_wait_seconds") or 0) >= 1800:
            critical_reasons.append("队列积压超过阈值")
        elif queue["waiting"] > 0:
            degraded_reasons.append(f"队列等待 {queue['waiting']} 个任务")
    if outbox["failed"] > 0 or outbox["over_retry_limit"] > 0:
        critical_reasons.append("Outbox 存在投递失败或超过重试上限的事件")
    elif outbox["pending"] > 0 and outbox["max_wait_seconds"] >= 1800:
        degraded_reasons.append("Outbox 积压超过 30 分钟")
    if stale["total_stale_running"] > 0:
        degraded_reasons.append(f"{stale['total_stale_running']} 个任务超时未完成")
    if stale["total_lease_expired"] > 0:
        degraded_reasons.append(f"{stale['total_lease_expired']} 个租约已过期")
    if len(dead_letters) > 0:
        degraded_reasons.append(f"死信 {len(dead_letters)} 条待人工处理")

    if unavailable:
        level = UNAVAILABLE
    elif critical_reasons:
        level = CRITICAL
    elif degraded_reasons:
        level = DEGRADED
    else:
        level = HEALTHY

    return {
        "level": level,
        "checked_at": now,
        "evidence": {
            "critical": critical_reasons,
            "degraded": degraded_reasons,
            "unavailable": unavailable,
        },
        "workers": workers,
        "queue": queue,
        "outbox": outbox,
        "failures": {
            "total": len(failures),
            "dead_letters": len(dead_letters),
        },
        "timeouts": stale,
        "recent_failures": recent_failures,
        "recent_recoveries": recent_recoveries,
        "data_collection": {
            "worker": workers is not None,
            "queue": queue.get("status") == "ok",
            "outbox": True,
            "failures": True,
        },
    }
