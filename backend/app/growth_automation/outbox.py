"""P4-M17 Transactional Outbox 事件机制。

核心设计：
- 业务事务内同事务写入 `growth_automation_events` 行（status=pending）；
- ARQ Worker 周期扫描领取（`with_for_update(skip_locked=True)` + claim token）；
- 事件去重：相同 `dedup_key` 的事件按唯一索引拒绝重复投递；
- 事件不随任何业务事务失败而丢失（同事务保证）。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models import GrowthAutomationEvent

logger = logging.getLogger("growth_automation.outbox")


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

    调用方必须在事务提交前调用此函数，事件随业务事务一同提交。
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
            logger.warning("重复事件被拒绝: %s/%s/%s/%s dedup_key=%s", event_type, brand_id, object_type, object_id, dedup_key)
            raise OutboxError(f"重复事件已存在: {dedup_key}") from exc
        raise
    return row


# ============================================================
# Worker 扫描器
# ============================================================

async def dispatch_due_automation_events(ctx: dict) -> dict:
    """ARQ Worker 周期扫描：领取 pending 事件并执行规则匹配 + 创建运行实例。"""
    from app.models import GrowthAutomationEvent
    from app.growth_automation import matching

    current = datetime.now(timezone.utc)
    claims: list[uuid.UUID] = []
    db = SessionLocal()
    try:
        rows = db.execute(
            select(GrowthAutomationEvent)
            .where(GrowthAutomationEvent.status == "pending")
            .order_by(GrowthAutomationEvent.created_at)
            .limit(50)
            .with_for_update(skip_locked=True)
        ).scalars().all()
        for row in rows:
            row.status = "claimed"
            row.claimed_by = "worker"
            row.claimed_at = current
            claims.append(row.id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    processed = 0
    for event_id in claims:
        try:
            with SessionLocal() as proc_db:
                event = proc_db.get(GrowthAutomationEvent, event_id)
                if event is None or event.status != "claimed":
                    continue
                matching.process_event(proc_db, event)
                event.status = "processed"
                event.processed_at = datetime.now(timezone.utc)
                proc_db.commit()
            processed += 1
        except Exception as exc:
            logger.exception("事件 %s 处理异常", event_id)
            with SessionLocal() as fail_db:
                row = fail_db.get(GrowthAutomationEvent, event_id)
                if row is not None:
                    row.last_error = str(exc)[:500]
                    row.retry_count += 1
                    if row.retry_count < 3:
                        row.status = "pending"  # 允许重试
                    else:
                        row.status = "failed"
                    fail_db.commit()
    return {"claimed": len(claims), "processed": processed}
