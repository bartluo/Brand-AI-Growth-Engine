"""P4-M26 ARQ Job ID 持久化与入队一致性。

覆盖事实：Redis 与 PostgreSQL 之间**没有分布式事务**，因此：

1. 入队前先在业务库登记 `pending` 记录（携带签名内 `enqueue_token`，作为可核对凭据）；
2. 入队成功 → 写回真实 ARQ Job ID（唯一）→ `enqueued`；
3. 入队异常且无法判定是否成功 → `enqueue_uncertain`，**禁止盲目重投**，
   只能通过 `reconcile_job` 用可验证信息（ARQ Job ID 精确匹配）核对；
4. 核对仍无法确认 → `requires_manual_confirmation=True`，进入人工确认流程；
5. Worker 执行期按 ARQ Job ID 反查记录并回写 `started/succeeded/failed`。

禁止的假设：
- 不假设 Redis 中存在 Job 就代表业务动作已成功（业务成功以业务回执为准）；
- 不假设数据库存在记录就代表 ARQ Job 已执行（以 `started_at` 等真实回写为准）。

安全边界：本模块只写追踪/审计字段，不改动规则、预算、发布状态，不重放已成功的业务动作。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.automation_operations import (
    JOB_STATE_ABANDONED,
    JOB_STATE_ENQUEUE_FAILED,
    JOB_STATE_ENQUEUED,
    JOB_STATE_FAILED,
    JOB_STATE_PENDING,
    JOB_STATE_STARTED,
    JOB_STATE_SUCCEEDED,
    JOB_STATE_UNCERTAIN,
    JOB_TERMINAL_STATES,
    AutomationJobRecord,
)

logger = logging.getLogger("automation_operations.job_records")


class JobRecordError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def register_enqueue(
    db: Session,
    *,
    brand_id: uuid.UUID,
    trace_id: str,
    job_name: str,
    enqueue_token: str,
    business_entity_type: str,
    business_entity_id: uuid.UUID | str,
    outbox_event_id: uuid.UUID | str | None = None,
    correlation_id: str | None = None,
    causation_id: str | None = None,
    idempotency_key: str | None = None,
    replaces_job_record_id: uuid.UUID | None = None,
) -> AutomationJobRecord:
    """入队前登记记录（与业务事务同事务提交）。

    同一 `enqueue_token` 已登记则直接返回原记录（重复登记不制造重复 Job）。
    `attempt_no` 由被替代记录推导：重试 Job 与旧 Job 各自独立，绝不合并为一次执行。
    """
    existing = db.execute(
        select(AutomationJobRecord).where(AutomationJobRecord.enqueue_token == enqueue_token)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    attempt_no = 1
    if replaces_job_record_id is not None:
        previous = db.get(AutomationJobRecord, replaces_job_record_id)
        if previous is not None:
            # UNCERTAIN 属"结果不确定"，禁止盲目再入队：必须先 reconcile 或人工确认
            # 转为终态（ENQUEUED / ABANDONED）后才能创建新 Job。
            if previous.state not in JOB_TERMINAL_STATES and previous.state != JOB_STATE_ENQUEUE_FAILED:
                raise JobRecordError(
                    "上一次入队记录尚未进入终态或结果不确定，禁止创建重试 Job"
                )
            attempt_no = previous.attempt_no + 1

    row = AutomationJobRecord(
        brand_id=brand_id,
        trace_id=trace_id,
        correlation_id=correlation_id,
        causation_id=causation_id,
        outbox_event_id=(
            uuid.UUID(str(outbox_event_id)) if outbox_event_id is not None else None
        ),
        business_entity_type=business_entity_type,
        business_entity_id=uuid.UUID(str(business_entity_id)),
        idempotency_key=idempotency_key,
        job_name=job_name,
        enqueue_token=enqueue_token,
        state=JOB_STATE_PENDING,
        attempt_no=attempt_no,
        replaces_job_record_id=replaces_job_record_id,
    )
    db.add(row)
    db.flush()
    return row


def mark_enqueued(record_id: uuid.UUID, arq_job_id: str, *, session_factory=None) -> None:
    """入队成功后写回真实 ARQ Job ID（独立短事务，入队后立即持久化）。"""
    _write(
        record_id,
        state=JOB_STATE_ENQUEUED,
        arq_job_id=str(arq_job_id),
        enqueued_at=_now(),
        session_factory=session_factory,
    )


def mark_enqueue_failed(record_id: uuid.UUID, message: str, *, session_factory=None) -> None:
    """入队明确失败（Redis 拒绝/连接拒绝且未产生 Job）。"""
    _write(
        record_id,
        state=JOB_STATE_ENQUEUE_FAILED,
        last_error=str(message)[:500],
        session_factory=session_factory,
    )


def mark_enqueue_uncertain(record_id: uuid.UUID, message: str, *, session_factory=None) -> None:
    """入队结果不确定：保留证据，等待核对或人工确认，禁止盲目重投。"""
    _write(
        record_id,
        state=JOB_STATE_UNCERTAIN,
        last_error=str(message)[:500],
        session_factory=session_factory,
    )


def mark_started(
    arq_job_id: str,
    *,
    worker_instance_id: str | None,
    job_try: int = 1,
    session_factory=None,
) -> AutomationJobRecord | None:
    """Worker 开始执行：按 ARQ Job ID 反查并记录执行权归属。"""
    return _write_by_arq_job(
        arq_job_id,
        state=JOB_STATE_STARTED,
        worker_instance_id=worker_instance_id,
        job_try=job_try,
        started_at=_now(),
        session_factory=session_factory,
    )


def mark_finished(
    arq_job_id: str,
    *,
    succeeded: bool,
    message: str | None = None,
    worker_instance_id: str | None = None,
    session_factory=None,
) -> AutomationJobRecord | None:
    """Worker 执行结束：写回最终状态。已终态记录不被覆盖。"""
    return _write_by_arq_job(
        arq_job_id,
        state=JOB_STATE_SUCCEEDED if succeeded else JOB_STATE_FAILED,
        last_error=None if succeeded else (str(message or "")[:500] or "执行失败"),
        worker_instance_id=worker_instance_id,
        finished_at=_now(),
        session_factory=session_factory,
        only_from=(JOB_STATE_STARTED, JOB_STATE_ENQUEUED, JOB_STATE_PENDING),
    )


def get_by_arq_job_id(db: Session, arq_job_id: str) -> AutomationJobRecord | None:
    if not arq_job_id:
        return None
    return db.execute(
        select(AutomationJobRecord).where(AutomationJobRecord.arq_job_id == str(arq_job_id))
    ).scalar_one_or_none()


def get_by_token(db: Session, enqueue_token: str) -> AutomationJobRecord | None:
    if not enqueue_token:
        return None
    return db.execute(
        select(AutomationJobRecord).where(AutomationJobRecord.enqueue_token == enqueue_token)
    ).scalar_one_or_none()


def reconcile_job(
    db: Session,
    record: AutomationJobRecord,
    *,
    arq_job_id: str | None,
) -> dict[str, Any]:
    """核对入队结果不确定的记录。

    只接受**可验证信息**：ARQ Job ID 精确匹配。核对成功 → `enqueued`；
    核对不到 → 保持 `enqueue_uncertain` 并要求人工确认（绝不自动重投）。
    """
    if record.state != JOB_STATE_UNCERTAIN:
        return {
            "record_id": str(record.id),
            "state": record.state,
            "reconciled": False,
            "requires_manual_confirmation": False,
            "reason": "记录不在“入队结果不确定”状态，无需核对",
        }

    if not arq_job_id:
        return {
            "record_id": str(record.id),
            "state": record.state,
            "reconciled": False,
            "requires_manual_confirmation": True,
            "reason": "未提供可验证的 ARQ Job ID，无法确认入队结果，需人工确认",
        }

    matched = get_by_arq_job_id(db, arq_job_id)
    if matched is not None and matched.id != record.id:
        return {
            "record_id": str(record.id),
            "state": record.state,
            "reconciled": False,
            "requires_manual_confirmation": True,
            "reason": "该 ARQ Job ID 已归属其它入队记录，不能合并为一次执行",
        }
    if matched is not None:
        return {
            "record_id": str(record.id),
            "state": matched.state,
            "reconciled": True,
            "requires_manual_confirmation": False,
            "reason": "ARQ Job ID 与本记录一致，入队结果已确认",
        }

    record.arq_job_id = str(arq_job_id)
    record.state = JOB_STATE_ENQUEUED
    record.enqueued_at = _now()
    record.last_error = None
    db.commit()
    return {
        "record_id": str(record.id),
        "state": record.state,
        "reconciled": True,
        "requires_manual_confirmation": False,
        "reason": "已通过可验证 ARQ Job ID 确认入队结果",
    }


def confirm_manually(
    db: Session,
    record: AutomationJobRecord,
    *,
    action: str,
    reason: str,
    actor: str,
) -> dict[str, Any]:
    """人工确认不确定记录：仅允许“确认已入队”或“确认放弃”，不自动重投。"""
    if record.state != JOB_STATE_UNCERTAIN:
        raise JobRecordError("只有“入队结果不确定”的记录需要人工确认")
    if action not in ("confirm_enqueued", "abandon"):
        raise JobRecordError(f"不支持的人工确认动作: {action}")

    before = record.state
    if action == "confirm_enqueued":
        record.state = JOB_STATE_ENQUEUED
        record.enqueued_at = _now()
    else:
        record.state = JOB_STATE_ABANDONED
    record.last_error = f"[{actor}] {reason}"[:500]
    db.commit()
    return {
        "record_id": str(record.id),
        "action": action,
        "state_before": before,
        "state_after": record.state,
        "actor": actor,
        "reason": reason,
    }


# ============================================================
# 内部：独立短事务写入
# ============================================================

def _write(
    record_id: uuid.UUID,
    *,
    session_factory=None,
    **fields: Any,
) -> AutomationJobRecord | None:
    factory = session_factory or _default_factory()
    with factory() as db:
        row = db.get(AutomationJobRecord, record_id)
        if row is None:
            return None
        _apply(row, **fields)
        db.commit()
        db.refresh(row)
        return row


def _write_by_arq_job(
    arq_job_id: str,
    *,
    only_from: tuple[str, ...] | None = None,
    session_factory=None,
    **fields: Any,
) -> AutomationJobRecord | None:
    factory = session_factory or _default_factory()
    with factory() as db:
        row = get_by_arq_job_id(db, arq_job_id)
        if row is None:
            logger.info("ARQ Job %s 无对应入队记录（可能为未登记的历史任务）", arq_job_id)
            return None
        if only_from is not None and row.state not in only_from:
            # 已终态：不覆盖（防止迟到的重复回调改写最终结果）
            return row
        _apply(row, **fields)
        db.commit()
        db.refresh(row)
        return row


def _apply(row: AutomationJobRecord, **fields: Any) -> None:
    for key, value in fields.items():
        setattr(row, key, value)


def _default_factory():
    from app.db.session import SessionLocal

    return SessionLocal


__all__ = [
    "JobRecordError",
    "confirm_manually",
    "get_by_arq_job_id",
    "get_by_token",
    "mark_enqueue_failed",
    "mark_enqueue_uncertain",
    "mark_enqueued",
    "mark_finished",
    "mark_started",
    "reconcile_job",
    "register_enqueue",
]
