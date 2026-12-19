"""P4-M25 安全重试与人工恢复。

设计原则：
- **不重写** M17 / M24 的执行逻辑，只复用其既有安全入口
  （M17 `dispatcher.manual_retry`、M24 `queries.retry_run`），并在外层补齐
  M25 要求的额外校验与审计。
- 每次恢复动作写一条独立 `AutomationRecoveryAction` 审计（操作人/原因/结果）。
- 禁止在运维侧绕过 M18 仿真、M23 治理状态机、M24 巡检暂停。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.automation_operations.health import (
    _automation_run_failure,
    _classify_automation_run,
    _governance_run_failure,
)
from app.models import GrowthAutomationEvent, GrowthAutomationRun
from app.models.automation_governance_alerting import (
    AutomationGovernanceSchedule,
    AutomationGovernanceScheduleRun,
)
from app.models.automation_operations import (
    RECOVERY_ACTION_IGNORE,
    RECOVERY_ACTION_MARK_FAILED,
    RECOVERY_ACTION_MARK_RECOVERED,
    RECOVERY_ACTION_RETRY,
    RECOVERY_IGNORED,
    RECOVERY_PERMANENTLY_FAILED,
    RECOVERY_RECOVERED,
    RECOVERY_RETRYING,
    AutomationRecoveryAction,
)

ACTION_RETRY = RECOVERY_ACTION_RETRY
ACTION_MARK_RECOVERED = RECOVERY_ACTION_MARK_RECOVERED
ACTION_MARK_PERMANENTLY_FAILED = RECOVERY_ACTION_MARK_FAILED
ACTION_IGNORE = RECOVERY_ACTION_IGNORE
RECOVERY_STATUS_RETRYING = RECOVERY_RETRYING
RECOVERY_STATUS_RECOVERED = RECOVERY_RECOVERED
RECOVERY_STATUS_PERMANENTLY_FAILED = RECOVERY_PERMANENTLY_FAILED
RECOVERY_STATUS_IGNORED = RECOVERY_IGNORED
RECOVERY_RESULT_SUCCEEDED = "succeeded"
RECOVERY_RESULT_FAILED = "failed"
RECOVERY_RESULT_REJECTED = "rejected"

logger = logging.getLogger("automation_operations.recovery")


class RecoveryError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


def _raise(status_code: int, code: str, message: str) -> None:
    raise RecoveryError(status_code, code, message)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _resolve_failure(
    db: Session, failure_id: uuid.UUID, entity_type: str | None
) -> tuple[str, Any]:
    """按 failure_id 定位失败实体。未给 entity_type 时按 UUID 在各表中查找（唯一）。"""
    order = ["automation_run", "governance_run"]
    if entity_type in order:
        order = [entity_type]
    for kind in order:
        if kind == "automation_run":
            row = db.get(GrowthAutomationRun, failure_id)
        else:
            row = db.get(AutomationGovernanceScheduleRun, failure_id)
        if row is not None:
            return kind, row
    _raise(404, "FAILURE_NOT_FOUND", "失败任务不存在")


def _check_brand(row: Any, brand_id: uuid.UUID | None) -> None:
    if brand_id is not None and str(row.brand_id) != str(brand_id):
        _raise(404, "FAILURE_NOT_FOUND", "失败任务不存在")


def _record(
    db: Session,
    *,
    brand_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    action: str,
    status_before: str,
    status_after: str,
    result: str,
    reason: str,
    operator: str,
    trace_id: uuid.UUID | None,
    detail: dict[str, Any] | None = None,
) -> AutomationRecoveryAction:
    row = AutomationRecoveryAction(
        brand_id=brand_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        status_before=status_before,
        status_after=status_after,
        result=result,
        reason=reason,
        operator_user_id=operator,
        trace_id=trace_id,
        detail=detail or {},
    )
    db.add(row)
    db.flush()
    return row


def _lease_active(lease_expires_at: datetime | None, status: str) -> bool:
    if status != "running" or lease_expires_at is None:
        return False
    exp = _utc(lease_expires_at)
    return exp is not None and exp > _now()


# ============================================================
# 重试
# ============================================================
def retry_failure(
    db: Session,
    *,
    failure_id: uuid.UUID,
    entity_type: str | None,
    brand_id: uuid.UUID | None,
    actor: str,
    reason: str,
    trace_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """安全重试。所有校验在服务端执行，失败写入审计并抛出。"""
    if not reason or not reason.strip():
        _raise(400, "REASON_REQUIRED", "必须填写重试原因")

    kind, row = _resolve_failure(db, failure_id, entity_type)
    _check_brand(row, brand_id)

    if kind == "automation_run":
        return _retry_automation_run(
            db, row, brand_id=brand_id, actor=actor, reason=reason, trace_id=trace_id
        )
    return _retry_governance_run(
        db, row, brand_id=brand_id, actor=actor, reason=reason, trace_id=trace_id
    )


def _retry_automation_run(
    db: Session,
    run: GrowthAutomationRun,
    *,
    brand_id: uuid.UUID | None,
    actor: str,
    reason: str,
    trace_id: uuid.UUID | None,
) -> dict[str, Any]:
    from app.growth_automation import actions as actions_svc
    from app.growth_automation import dispatcher

    before = run.status
    cls = _classify_automation_run(run)

    # 1) 已成功 → 禁止重复执行（防止重复创建 M16 任务 / 重复产生 M17 动作）
    if before == "succeeded":
        _reject(db, run, "automation_run", ACTION_RETRY, before, actor, reason,
                "ALREADY_SUCCEEDED", "运行已成功，禁止重复执行")
    # 2) 进行中 → 禁止重复领取
    if before in ("pending", "evaluating", "waiting", "running"):
        _reject(db, run, "automation_run", ACTION_RETRY, before, actor, reason,
                "RUN_IN_PROGRESS", "运行仍在执行中，禁止重复领取")
    # 3) 租约仍有效 → 执行中
    if _lease_active(run.lease_expires_at, before):
        _reject(db, run, "automation_run", ACTION_RETRY, before, actor, reason,
                "LEASE_ACTIVE", "运行租约仍有效，禁止抢占")
    # 4) 不可重试分类
    if not cls["retryable"]:
        _reject(db, run, "automation_run", ACTION_RETRY, before, actor, reason,
                "RUN_NOT_RETRYABLE", cls["reason"])
    # 5) 已达重试上限且仍需人工确认
    if before == "manual_review" and int(run.retry_count or 0) > 0:
        _reject(db, run, "automation_run", ACTION_RETRY, before, actor, reason,
                "MANUAL_CONFIRM_REQUIRED", "已达重试上限，需人工确认执行结果后再重试")
    # 6) 幂等键冲突：同一 idempotent_key 已有成功运行
    if run.idempotent_key:
        existing = db.execute(
            select(GrowthAutomationRun.id).where(
                GrowthAutomationRun.idempotent_key == run.idempotent_key,
                GrowthAutomationRun.status == "succeeded",
                GrowthAutomationRun.id != run.id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            _reject(db, run, "automation_run", ACTION_RETRY, before, actor, reason,
                    "IDEMPOTENT_KEY_CONFLICT", "同一幂等键已有成功运行，禁止重复执行")
    # 7) 业务实体是否仍允许执行（使用运行固化的规则快照，不重新读取当前规则）
    try:
        satisfied, wait_reason, _detail = dispatcher.check_preconditions(
            db, run, run.rule_snapshot or {}
        )
    except Exception as exc:  # noqa: BLE001
        _reject(db, run, "automation_run", ACTION_RETRY, before, actor, reason,
                "PRECONDITION_FAILED", f"业务前置条件校验异常：{exc}")
    if not satisfied:
        _reject(db, run, "automation_run", ACTION_RETRY, before, actor, reason,
                "PRECONDITION_FAILED", f"业务前置条件不再满足：{wait_reason}")

    audit = _record(
        db, brand_id=run.brand_id, entity_type="automation_run", entity_id=run.id,
        action=ACTION_RETRY, status_before=before, status_after=RECOVERY_STATUS_RETRYING,
        result=RECOVERY_RESULT_SUCCEEDED, reason=reason, operator=actor, trace_id=trace_id,
        detail={"classification": cls["kind"]},
    )
    try:
        dispatcher.manual_retry(db, run.id, actor=actor, reason=reason)
    except actions_svc.ActionError as exc:
        audit.result = RECOVERY_RESULT_FAILED
        audit.detail = {**(audit.detail or {}), "error": str(exc)}
        db.commit()
        _raise(409, "RUN_NOT_RETRYABLE", str(exc))
    db.refresh(run)
    audit.status_after = run.status
    db.commit()
    return {
        "recovery_id": str(audit.id),
        "entity_type": "automation_run",
        "entity_id": str(run.id),
        "status_before": before,
        "status_after": run.status,
        "result": RECOVERY_RESULT_SUCCEEDED,
    }


def _retry_governance_run(
    db: Session,
    run: AutomationGovernanceScheduleRun,
    *,
    brand_id: uuid.UUID | None,
    actor: str,
    reason: str,
    trace_id: uuid.UUID | None,
) -> dict[str, Any]:
    from app.automation_governance.alerting import queries as queries_svc

    before = run.status
    if before == "succeeded":
        _reject(db, run, "governance_run", ACTION_RETRY, before, actor, reason,
                "ALREADY_SUCCEEDED", "巡检执行已成功，禁止重复执行")
    if before in ("pending", "running"):
        _reject(db, run, "governance_run", ACTION_RETRY, before, actor, reason,
                "RUN_IN_PROGRESS", "巡检执行仍在进行中，禁止重复领取")
    if _lease_active(run.lease_expires_at, before):
        _reject(db, run, "governance_run", ACTION_RETRY, before, actor, reason,
                "LEASE_ACTIVE", "巡检执行租约仍有效，禁止抢占")
    if before not in ("failed", "abandoned"):
        _reject(db, run, "governance_run", ACTION_RETRY, before, actor, reason,
                "RUN_NOT_RETRYABLE", f"状态 {before} 不允许重试")
    # M24 巡检暂停状态：暂停的计划不得被运维侧强制触发
    schedule = db.get(AutomationGovernanceSchedule, run.schedule_id)
    if schedule is None:
        _raise(404, "GOVERNANCE_SCHEDULE_NOT_FOUND", "巡检计划不存在")
    if schedule.status != "active":
        _reject(db, run, "governance_run", ACTION_RETRY, before, actor, reason,
                "SCHEDULE_PAUSED", "巡检计划已暂停，不得绕过 M24 控制强制执行")

    audit = _record(
        db, brand_id=run.brand_id, entity_type="governance_run", entity_id=run.id,
        action=ACTION_RETRY, status_before=before, status_after=RECOVERY_STATUS_RETRYING,
        result=RECOVERY_RESULT_SUCCEEDED, reason=reason, operator=actor, trace_id=trace_id,
        detail={"schedule_id": str(run.schedule_id)},
    )
    try:
        result = queries_svc.retry_run(db, _AuthStub(brand_id), run.id, actor=actor)
    except Exception as exc:  # noqa: BLE001
        from app.growth_execution.service import ApiException

        audit.result = RECOVERY_RESULT_FAILED
        audit.detail = {**(audit.detail or {}), "error": str(exc)}
        db.commit()
        if isinstance(exc, ApiException):
            raise
        _raise(409, "GOVERNANCE_RETRY_FAILED", str(exc))
    new_run = result.get("run") or {}
    audit.status_after = str(new_run.get("status") or RECOVERY_STATUS_RETRYING)
    db.commit()
    return {
        "recovery_id": str(audit.id),
        "entity_type": "governance_run",
        "entity_id": str(run.id),
        "new_run_id": new_run.get("id"),
        "status_before": before,
        "status_after": audit.status_after,
        "result": RECOVERY_RESULT_SUCCEEDED,
    }


class _AuthStub:
    """M24 `retry_run` 需要 auth 对象做品牌隔离；M25 路由已校验，故传最小桩。"""

    def __init__(self, brand_id: uuid.UUID | None) -> None:
        self.brand_id = brand_id
        self.allowed_brand_ids = None if brand_id is None else {brand_id}

    def can_access_brand(self, brand_id: Any) -> bool:
        return True


def _reject(
    db: Session,
    row: Any,
    entity_type: str,
    action: str,
    before: str,
    actor: str,
    reason: str,
    code: str,
    message: str,
) -> None:
    _record(
        db, brand_id=row.brand_id, entity_type=entity_type, entity_id=row.id,
        action=action, status_before=before, status_after=before,
        result=RECOVERY_RESULT_REJECTED, reason=reason, operator=actor,
        trace_id=None, detail={"code": code, "message": message},
    )
    db.commit()
    _raise(409, code, message)


# ============================================================
# 其他恢复动作
# ============================================================


def resolve_failure(
    db: Session,
    *,
    failure_id: uuid.UUID,
    entity_type: str | None,
    brand_id: uuid.UUID | None,
    action: str,
    actor: str,
    reason: str,
    trace_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """人工处理：标记已恢复 / 永久失败 / 忽略。仅写审计，不改写业务执行历史。"""
    if action not in (ACTION_MARK_RECOVERED, ACTION_MARK_PERMANENTLY_FAILED, ACTION_IGNORE):
        _raise(400, "INVALID_ACTION", f"不支持的动作 {action}")
    if not reason or not reason.strip():
        _raise(400, "REASON_REQUIRED", "必须填写处理原因")
    kind, row = _resolve_failure(db, failure_id, entity_type)
    _check_brand(row, brand_id)
    before = row.status
    mapping = {
        ACTION_MARK_RECOVERED: RECOVERY_STATUS_RECOVERED,
        ACTION_MARK_PERMANENTLY_FAILED: RECOVERY_STATUS_PERMANENTLY_FAILED,
        ACTION_IGNORE: RECOVERY_STATUS_IGNORED,
    }
    if action == ACTION_MARK_RECOVERED and before not in ("failed", "manual_review", "abandoned"):
        _reject(db, row, kind, action, before, actor, reason,
                "RUN_NOT_RESOLVABLE", f"状态 {before} 不能标记为已恢复")
    audit = _record(
        db, brand_id=row.brand_id, entity_type=kind, entity_id=row.id, action=action,
        status_before=before, status_after=mapping[action], result=RECOVERY_RESULT_SUCCEEDED,
        reason=reason, operator=actor, trace_id=trace_id,
    )
    db.commit()
    return {
        "recovery_id": str(audit.id),
        "entity_type": kind,
        "entity_id": str(row.id),
        "status_before": before,
        "recovery_state": mapping[action],
        "result": RECOVERY_RESULT_SUCCEEDED,
    }


def recovery_history(
    db: Session, *, brand_id: uuid.UUID | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    stmt = select(AutomationRecoveryAction).order_by(AutomationRecoveryAction.created_at.desc())
    if brand_id is not None:
        stmt = stmt.where(AutomationRecoveryAction.brand_id == brand_id)
    rows = db.execute(stmt.limit(limit)).scalars().all()
    return [
        {
            "id": str(r.id),
            "brand_id": str(r.brand_id),
            "entity_type": r.entity_type,
            "entity_id": str(r.entity_id),
            "action": r.action,
            "status_before": r.status_before,
            "status_after": r.status_after,
            "result": r.result,
            "reason": r.reason,
            "operator_user_id": r.operator_user_id,
            "trace_id": str(r.trace_id) if r.trace_id else None,
            "detail": r.detail,
            "created_at": _utc(r.created_at),
        }
        for r in rows
    ]


def recovery_state_for(
    db: Session, entity_type: str, entity_id: uuid.UUID
) -> dict[str, Any] | None:
    row = db.execute(
        select(AutomationRecoveryAction)
        .where(
            AutomationRecoveryAction.entity_type == entity_type,
            AutomationRecoveryAction.entity_id == entity_id,
        )
        .order_by(AutomationRecoveryAction.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    return {
        "recovery_state": row.status_after,
        "action": row.action,
        "result": row.result,
        "operator_user_id": row.operator_user_id,
        "created_at": _utc(row.created_at),
    }
