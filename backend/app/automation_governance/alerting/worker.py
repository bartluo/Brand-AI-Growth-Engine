"""P4-M24 治理巡检执行器（ARQ Worker 调用）。

执行流程：
1. 原子领取到期巡检（租约 fencing，见 `schedules.claim_runs`）；
2. 校验品牌访问权限与计划当前状态（暂停 / 配置版本变化则不执行）；
3. 调用 **M23 正式治理扫描服务** `run_scan`（不复制任何冲突检测算法）；
4. 保存扫描结果；
5. 对比上一次有效扫描，生成风险变化事件；
6. 触发通知处理（同事务，幂等）；
7. 生成 SLA 超期提醒（同事务，幂等）；
8. 保存执行状态与历史，释放租约；
9. 投递待发送站内通知。

失败策略：有限重试（RUN_MAX_ATTEMPTS），达到上限 → abandoned（人工处理），
并生成 scan_failed 变化 + 失败通知。扫描失败**不会**被解释成风险消失。
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.automation_governance.alerting import changes as changes_svc
from app.automation_governance.alerting import notifications as notify_svc
from app.automation_governance.alerting import schedules as schedules_svc
from app.automation_governance.alerting import sla as sla_svc
from app.automation_governance.config import now
from app.auth.context import AuthContext
from app.models.automation_governance_alerting import (
    AutomationGovernanceSchedule,
    AutomationGovernanceScheduleRun,
)


def _system_auth(brand_id: uuid.UUID) -> AuthContext:
    return AuthContext(
        user_id=None,
        auth_type="system",
        brand_ids={brand_id},
        permission_codes={"content.view", "content.edit", "content.publish"},
        is_super_admin=False,
    )


def _scan_payload(snapshot: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "window_days": snapshot.get("window_days", 14),
        "timezone_offset_minutes": snapshot.get("timezone_offset_minutes", 480),
    }
    if snapshot.get("thresholds"):
        payload["thresholds"] = dict(snapshot["thresholds"])
    if snapshot.get("scope_rule_ids"):
        payload["rule_ids"] = list(snapshot["scope_rule_ids"])
    return payload


def execute_run(db: Session, run: AutomationGovernanceScheduleRun, *, worker_id: str) -> dict[str, Any]:
    """执行一条已领取的巡检记录。调用方负责 commit。"""
    from app.automation_governance import scans as governance_scans

    schedule = db.get(AutomationGovernanceSchedule, run.schedule_id)
    result: dict[str, Any] = {
        "run_id": str(run.id),
        "status": "running",
        "change_counts": {},
        "notification_counts": {},
    }
    if schedule is None or schedule.status != "active":
        run.status = "cancelled"
        run.error_code = "SCHEDULE_INACTIVE"
        run.error_message = "巡检计划已暂停或删除"
        run.finished_at = now()
        result["status"] = "cancelled"
        return result
    if int(run.config_version or 1) != int(schedule.config_version or 1):
        run.status = "cancelled"
        run.superseded = True
        run.error_code = "CONFIG_SUPERSEDED"
        run.error_message = "巡检配置已变更，旧执行不再执行"
        run.finished_at = now()
        result["status"] = "cancelled"
        return result

    auth = _system_auth(run.brand_id)
    snapshot = dict(run.config_snapshot or {})
    run_id = run.id
    schedule_id = run.schedule_id
    brand_id = run.brand_id
    savepoint = db.begin_nested()
    try:
        scan, created = governance_scans.run_scan(
            db, auth, brand_id, _scan_payload(snapshot), f"governance-worker:{worker_id}"
        )
        savepoint.commit()
    except Exception as exc:  # noqa: BLE001 - 失败必须留痕并重试
        # 只回滚本次扫描内部的写操作（M23 失败扫描记录），保留领取阶段的 attempts / 租约
        savepoint.rollback()
        run = db.get(AutomationGovernanceScheduleRun, run_id)
        schedule = db.get(AutomationGovernanceSchedule, schedule_id)
        run.worker_id = worker_id
        run.started_at = run.started_at or now()
        status = schedules_svc.settle_failure(
            db, run, code="SCAN_FAILED", message=f"{type(exc).__name__}: {exc}"
        )
        change = changes_svc.record_scan_failure(
            db,
            schedule=schedule,
            run_id=run.id,
            brand_id=brand_id,
            error_code="SCAN_FAILED",
            message=f"{type(exc).__name__}: {exc}",
        )
        counts = notify_svc.notify_changes(
            db,
            schedule=schedule,
            run_id=run.id,
            scan=None,
            changes=[change],
            brand_id=brand_id,
        )
        if schedule is not None:
            counts = notify_svc.notify_consecutive_failures(
                db, schedule=schedule, run=run, counts=counts
            )
        notify_svc.deliver_pending(db)
        failure_counts = {"scan_failed": 1} if change is not None else {}
        run.notification_counts = dict(counts)
        run.change_counts = failure_counts
        result.update(
            status=status,
            error_code="SCAN_FAILED",
            change_counts=failure_counts,
            notification_counts=counts,
        )
        return result

    if scan.scan_status != "completed":
        status = schedules_svc.settle_failure(
            db, run, code="SCAN_NOT_COMPLETED", message=scan.failure_reason or "扫描未完成"
        )
        result.update(status=status, error_code="SCAN_NOT_COMPLETED")
        return result

    change_rows = changes_svc.detect_changes(db, schedule=schedule, run_id=run.id, scan=scan)
    change_counts: dict[str, int] = {}
    for row in change_rows:
        change_counts[row.change_type] = change_counts.get(row.change_type, 0) + 1
    notify_counts = notify_svc.notify_changes(
        db, schedule=schedule, run_id=run.id, scan=scan, changes=change_rows
    )
    sla_counts = sla_svc.emit_sla_reminders(db, brand_id=run.brand_id, run_id=run.id)

    run.status = "succeeded"
    run.scan_id = scan.id
    run.scan_created = created
    run.change_counts = change_counts
    run.notification_counts = notify_counts
    run.error_code = None
    run.error_message = None
    run.lease_token = None
    run.lease_expires_at = None
    run.finished_at = now()
    schedule.last_run_at = run.finished_at
    schedule.last_run_status = "succeeded"
    schedule.last_success_run_id = run.id
    schedule.last_success_scan_id = scan.id
    schedule.consecutive_failures = 0
    db.flush()
    notify_svc.deliver_pending(db)
    result.update(
        status="succeeded",
        scan_id=str(scan.id),
        scan_created=created,
        change_counts=change_counts,
        notification_counts=notify_counts,
        sla_counts=sla_counts,
    )
    return result


def run_due_schedules(db: Session, *, worker_id: str = "governance-worker", limit: int = 20) -> dict[str, Any]:
    """调度入口：生成到期执行 → 原子领取 → 逐条执行。"""
    enqueue = schedules_svc.enqueue_due(db)
    db.flush()
    claimed = schedules_svc.claim_runs(db, limit=limit, worker_id=worker_id)
    db.flush()
    executed: list[dict[str, Any]] = []
    for run in claimed:
        executed.append(execute_run(db, run, worker_id=worker_id))
        db.flush()
    return {"enqueue": enqueue, "claimed": len(claimed), "executed": executed}


def recover_stale_runs(db: Session) -> dict[str, int]:
    """Worker 重启恢复：租约过期的执行可被重新领取；超限执行进入人工处理。"""
    current = now()
    rows = db.scalars(
        select(AutomationGovernanceScheduleRun).where(
            AutomationGovernanceScheduleRun.status == "running",
            AutomationGovernanceScheduleRun.lease_expires_at.is_not(None),
            AutomationGovernanceScheduleRun.lease_expires_at <= current,
        )
    ).all()
    abandoned = 0
    for run in rows:
        if int(run.attempts or 0) >= 3:
            schedules_svc.settle_failure(db, run, code="LEASE_EXPIRED", message="Worker 中断且达到重试上限")
            abandoned += 1
        else:
            run.status = "pending"
            run.lease_token = None
            run.lease_expires_at = None
    db.flush()
    return {"recovered": len(rows) - abandoned, "abandoned": abandoned}
