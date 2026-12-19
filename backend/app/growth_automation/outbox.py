"""P4-M17 Transactional Outbox 事件机制。

核心设计：
- 业务事务内同事务写入 `growth_automation_events` 行（status=pending）；
- ARQ Worker 周期扫描领取（`with_for_update(skip_locked=True)` + 租约超时回收）；
- 事件去重：相同 `dedup_key` 的事件按唯一索引拒绝重复投递；
- 事件不随任何业务事务失败而丢失（同事务保证），业务回滚则事件一并回滚。

R1 修复：事件领取改为“领取即提交 + 租约超时回收”，避免长事务持有行锁；
`publish_event_safely` 用于业务事务内的接入点——重复事件视为已投递，不中断业务。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models import GrowthAutomationEvent

if TYPE_CHECKING:  # pragma: no cover - 仅类型提示
    from app.automation_operations.trace_context import TraceContext

logger = logging.getLogger("growth_automation.outbox")

# 事件领取租约：超过该时长仍处于 claimed 视为 Worker 崩溃，可被重新领取
EVENT_CLAIM_LEASE_SECONDS = 300
# 事件最大投递尝试次数（含首次），超过即 failed，不再无限重试
EVENT_MAX_ATTEMPTS = 3


class OutboxError(Exception):
    pass


def publish_event(
    db: Session,
    *,
    event_type: str,
    brand_id: uuid.UUID,
    object_type: str,
    object_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
    dedup_key: str | None = None,
) -> GrowthAutomationEvent:
    """在业务事务内写入 Outbox 事件行。

    调用方必须在事务提交前调用此函数，事件随业务事务一同提交；
    业务事务回滚时事件自动回滚（同一个 Session / 同一个事务）。
    重复事件（相同 dedup_key）抛出 OutboxError。
    """
    row = GrowthAutomationEvent(
        event_type=event_type,
        brand_id=brand_id,
        object_type=object_type,
        object_id=object_id,
        payload=dict(payload or {}),
        dedup_key=dedup_key,
        status="pending",
    )
    db.add(row)
    try:
        db.flush()
    except Exception as exc:
        # 唯一键冲突（重复事件）
        if "uq_growth_automation_events_dedup" in str(exc):
            logger.warning(
                "重复事件被拒绝: %s/%s/%s/%s dedup_key=%s",
                event_type, brand_id, object_type, object_id, dedup_key,
            )
            raise OutboxError(f"重复事件已存在: {dedup_key}") from exc
        raise
    return row


def publish_event_safely(
    db: Session,
    *,
    event_type: str,
    brand_id: uuid.UUID,
    object_type: str,
    object_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
    dedup_key: str | None = None,
) -> GrowthAutomationEvent | None:
    """业务模块接入点专用：重复事件视为已投递（返回 None），不中断业务事务。

    内部使用 SAVEPOINT：唯一键冲突只回滚该 savepoint，业务事务保持可用，
    因此可以在任意业务写入之后、`db.commit()` 之前直接调用。
    """
    try:
        with db.begin_nested():
            return publish_event(
                db,
                event_type=event_type,
                brand_id=brand_id,
                object_type=object_type,
                object_id=object_id,
                payload=payload,
                dedup_key=dedup_key,
            )
    except OutboxError:
        logger.info("事件已投递过，跳过重复写入: %s dedup_key=%s", event_type, dedup_key)
        return None


def _json_safe(value: Any) -> Any:
    """把 payload 中的 UUID/datetime 归一为可 JSON 序列化值。"""
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def emit_business_event(
    db: Session,
    *,
    event_type: str,
    brand_id: uuid.UUID,
    object_type: str,
    object_id: uuid.UUID,
    dedup_key: str,
    payload: dict[str, Any] | None = None,
    trace_context: "TraceContext | None" = None,
) -> GrowthAutomationEvent | None:
    """业务模块统一事件接入点。

    在业务写入之后、唯一 ``db.commit()`` 之前调用；事件与业务同事务提交/回滚。
    payload 中的 UUID/datetime 自动转字符串；相同 dedup_key 视为已投递（返回 None），
    不中断业务。禁止把自由文本 note/结果摘要/敏感字段放进 payload。

    P4-M26：业务事件产生时建立追踪上下文（未显式传入则新建根上下文），
    同事务写入事件行与上下文根；事件被去重时沿用已存在事件的 trace_id。
    """
    from app.automation_operations import trace_context as tc

    existing = db.execute(
        select(GrowthAutomationEvent.id, GrowthAutomationEvent.trace_id).where(
            GrowthAutomationEvent.event_type == event_type,
            GrowthAutomationEvent.brand_id == uuid.UUID(str(brand_id)),
            GrowthAutomationEvent.object_type == object_type,
            GrowthAutomationEvent.object_id == uuid.UUID(str(object_id)),
            GrowthAutomationEvent.dedup_key == dedup_key,
        )
    ).first()
    if existing is not None:
        logger.info("事件已投递过，跳过重复写入: %s dedup_key=%s", event_type, dedup_key)
        return None

    context = trace_context or tc.new_root_context(
        business_entity_type=object_type,
        business_entity_id=object_id,
        idempotency_key=dedup_key,
    )
    context = context.derive(
        business_entity_type=object_type,
        business_entity_id=str(object_id),
        idempotency_key=dedup_key,
    )

    try:
        with db.begin_nested():
            row = publish_event(
                db,
                event_type=event_type,
                brand_id=uuid.UUID(str(brand_id)),
                object_type=object_type,
                object_id=uuid.UUID(str(object_id)),
                payload=_json_safe(payload or {}),
                dedup_key=dedup_key,
            )
            row.trace_id = context.trace_id
            row.correlation_id = context.correlation_id
            row.causation_id = context.causation_id
            context = context.derive(outbox_event_id=str(row.id))
            tc.persist_context(
                db,
                context,
                brand_id=uuid.UUID(str(brand_id)),
                root_kind=tc.ROOT_KIND_BUSINESS_EVENT,
            )
            db.flush()
            return row
    except OutboxError:
        logger.info("事件已投递过，跳过重复写入: %s dedup_key=%s", event_type, dedup_key)
        return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def dispatch_due_automation_events(ctx: dict) -> dict:
    """ARQ Worker 周期任务（阶段一）：领取 pending 事件 → 规则匹配 → 创建运行实例。

    本阶段只负责“产生运行实例”，实际动作由 `dispatcher.dispatch_due_automation_runs` 执行。
    """
    from app.growth_automation import matching

    claimed = _claim_events(limit=50)
    processed = 0
    skipped = 0
    for event_id in claimed:
        try:
            with SessionLocal() as proc_db:
                event = proc_db.get(GrowthAutomationEvent, event_id)
                if event is None or event.status != "claimed":
                    skipped += 1
                    continue
                result = matching.process_event(proc_db, event)
                event.status = "processed" if result.get("matched_rules") else "skipped"
                event.processed_at = _now()
                event.last_error = None
                proc_db.commit()
            processed += 1
        except Exception as exc:
            logger.exception("事件 %s 处理异常", event_id)
            _mark_event_failure(event_id, str(exc))
    return {"claimed": len(claimed), "processed": processed, "skipped": skipped}


def _claim_events(limit: int) -> list[uuid.UUID]:
    """领取待投递事件（pending + 租约过期的 claimed），返回事件 ID 列表。"""
    from app.automation_operations.worker import current_instance_id

    now = _now()
    lease_deadline = now - timedelta(seconds=EVENT_CLAIM_LEASE_SECONDS)
    claimed_by = current_instance_id() or "worker"
    with SessionLocal() as db:
        rows = db.execute(
            select(GrowthAutomationEvent)
            .where(
                (GrowthAutomationEvent.status == "pending")
                | (
                    (GrowthAutomationEvent.status == "claimed")
                    & (GrowthAutomationEvent.claimed_at < lease_deadline)
                )
            )
            .order_by(GrowthAutomationEvent.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).scalars().all()
        ids: list[uuid.UUID] = []
        for row in rows:
            row.status = "claimed"
            row.claimed_by = claimed_by
            row.claimed_at = now
            ids.append(row.id)
        db.commit()
    return ids


def _mark_event_failure(event_id: uuid.UUID, message: str) -> None:
    with SessionLocal() as fail_db:
        row = fail_db.get(GrowthAutomationEvent, event_id)
        if row is None:
            return
        row.last_error = message[:500]
        row.retry_count += 1
        if row.retry_count < EVENT_MAX_ATTEMPTS:
            row.status = "pending"
            row.claimed_by = None
            row.claimed_at = None
        else:
            row.status = "failed"
        fail_db.commit()
