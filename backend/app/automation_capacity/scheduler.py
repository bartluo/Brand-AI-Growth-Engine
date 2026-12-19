"""品牌公平调度与入队容量门控。

公平性通过「按优先级排序的加权轮转 + 品牌配额」实现：高优先级品牌先取，
但每轮遍历所有品牌，低优先级品牌不会被无限饿死。进程重启后调度状态从数据库
(run lease / fencing / snapshot / decision) 恢复，不依赖进程内存。

所有容量决策均持久化到 automation_scheduling_decisions，可审计、可恢复。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.automation_capacity.metrics import (
    collect_brand_metrics,
    collect_queue_metrics,
    collect_retry_metrics,
)
from app.automation_capacity.policies import (
    SCOPE_BRAND,
    SCOPE_GLOBAL,
    get_effective_policy,
)
from app.growth_automation.dispatcher import claim_runs
from app.models.capacity_governance import (
    DECISION_ALLOW,
    DECISION_DELAY,
    DECISION_REJECT,
    EVENT_PROTECTION_APPLIED,
    EVENT_SCHEDULING_DELAY,
    EVENT_SCHEDULING_REJECT,
    PRESSURE_OVERLOADED,
    PRESSURE_UNAVAILABLE,
    AutomationCapacityEvent,
    AutomationCapacitySnapshot,
    AutomationSchedulingDecision,
)
from app.core.exceptions import AppError
from app.models.growth_automation import GrowthAutomationRun


class CapacityExceededError(AppError):
    """队列容量不足且任务不允许延迟（HTTP 503）。"""

    def __init__(self, message: str) -> None:
        super().__init__(code="CAPACITY_INSUFFICIENT", message=message, status_code=503)


@dataclass(frozen=True)
class CapacityDecision:
    decision: str
    reason: str
    policy_version: int
    defer_seconds: int = 0
    metrics: dict[str, Any] | None = None


def _latest_pressure(db: Session, *, scope: str, scope_key: str) -> str | None:
    row = db.scalar(
        select(AutomationCapacitySnapshot)
        .where(
            AutomationCapacitySnapshot.scope == scope,
            AutomationCapacitySnapshot.scope_key == scope_key,
        )
        .order_by(AutomationCapacitySnapshot.captured_at.desc())
        .limit(1)
    )
    return row.pressure_state if row else None


def record_decision(
    db: Session,
    *,
    brand_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    decision: str,
    reason: str,
    policy_version: int = 0,
    commit: bool = False,
) -> AutomationSchedulingDecision:
    row = AutomationSchedulingDecision(
        id=uuid.uuid4(),
        brand_id=brand_id,
        entity_type=entity_type,
        entity_id=entity_id,
        decision=decision,
        reason=reason[:300],
        policy_version=policy_version,
    )
    db.add(row)
    if commit:
        db.commit()
        db.refresh(row)
    return row


def check_enqueue_capacity(
    db: Session,
    *,
    brand_id: uuid.UUID,
    entity_id: uuid.UUID | None = None,
    is_retry: bool = False,
    allow_delay: bool = True,
    reason_prefix: str = "enqueue",
) -> CapacityDecision:
    """新任务入队前的容量检查。不修改任务状态，只给出 allow/delay/reject 决策。"""
    global_policy = get_effective_policy(db, scope=SCOPE_GLOBAL)
    brand_policy = get_effective_policy(db, scope=SCOPE_BRAND, scope_key=str(brand_id))
    queue_metrics = collect_queue_metrics(db, policy=global_policy)
    brand_metrics = collect_brand_metrics(db, brand_id=brand_id, policy=brand_policy)
    retry_metrics = collect_retry_metrics(db, policy=global_policy)

    pressure = _latest_pressure(db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL)
    if pressure in (PRESSURE_OVERLOADED, PRESSURE_UNAVAILABLE):
        reason = f"{reason_prefix}: 全局队列压力为 {pressure}"
        if allow_delay and bool(global_policy.get("allow_delay", True)):
            return CapacityDecision(DECISION_DELAY, reason, global_policy.version,
                                    defer_seconds=60, metrics=queue_metrics)
        return CapacityDecision(DECISION_REJECT, reason, global_policy.version, metrics=queue_metrics)

    max_pending = int(brand_policy.get("max_pending", 50))
    if brand_metrics["pending"] >= max_pending:
        reason = f"{reason_prefix}: 品牌待执行任务 {brand_metrics['pending']} 达到上限 {max_pending}"
        if allow_delay:
            return CapacityDecision(DECISION_DELAY, reason, brand_policy.version,
                                    defer_seconds=30, metrics=brand_metrics)
        return CapacityDecision(DECISION_REJECT, reason, brand_policy.version, metrics=brand_metrics)

    max_rate = int(brand_policy.get("max_enqueue_rate_per_minute", 30))
    enqueued = int(brand_metrics["enqueue_rate_per_minute"])
    if enqueued >= max_rate:
        reason = f"{reason_prefix}: 入队速率 {enqueued}/min 达到品牌上限 {max_rate}/min"
        if allow_delay:
            return CapacityDecision(DECISION_DELAY, reason, brand_policy.version,
                                    defer_seconds=30, metrics=queue_metrics)
        return CapacityDecision(DECISION_REJECT, reason, brand_policy.version, metrics=queue_metrics)

    if is_retry and retry_metrics["retry_resources_exhausted"]:
        reason = (
            f"{reason_prefix}: 重试资源占比 {retry_metrics['retry_ratio']:.3f} "
            f"达到上限 {retry_metrics['retry_ratio_limit']:.3f}"
        )
        if allow_delay:
            return CapacityDecision(DECISION_DELAY, reason, global_policy.version,
                                    defer_seconds=60, metrics=retry_metrics)
        return CapacityDecision(DECISION_REJECT, reason, global_policy.version, metrics=retry_metrics)

    return CapacityDecision(DECISION_ALLOW, f"{reason_prefix}: 容量充足", global_policy.version,
                            metrics=queue_metrics)


def enforce_enqueue_capacity(
    db: Session,
    *,
    brand_id: uuid.UUID,
    entity_id: uuid.UUID,
    entity_type: str = "automation_run",
    is_retry: bool = False,
    allow_delay: bool = True,
) -> CapacityDecision:
    """执行入队容量决策并持久化审计；REJECT 时抛出明确容量不足错误。

    审计写入独立 Session，避免提前提交调用方尚未完成的事务（M17 幂等依赖原子性）。
    """
    from app.db.session import SessionLocal

    decision = check_enqueue_capacity(
        db, brand_id=brand_id, entity_id=entity_id, is_retry=is_retry, allow_delay=allow_delay
    )
    with SessionLocal() as audit:
        if decision.decision == DECISION_REJECT:
            audit.add(
                AutomationSchedulingDecision(
                    id=uuid.uuid4(), brand_id=brand_id, entity_type=entity_type,
                    entity_id=entity_id, decision=DECISION_REJECT,
                    reason=decision.reason[:300], policy_version=decision.policy_version,
                )
            )
            audit.add(
                AutomationCapacityEvent(
                    id=uuid.uuid4(), event_type=EVENT_SCHEDULING_REJECT, brand_id=brand_id,
                    scope=SCOPE_BRAND, scope_key=str(brand_id), reason=decision.reason,
                    details={"entity_type": entity_type, "entity_id": str(entity_id)},
                )
            )
            audit.commit()
            raise CapacityExceededError(decision.reason)

        audit.add(
            AutomationSchedulingDecision(
                id=uuid.uuid4(), brand_id=brand_id, entity_type=entity_type,
                entity_id=entity_id, decision=decision.decision,
                reason=decision.reason[:300], policy_version=decision.policy_version,
            )
        )
        if decision.decision == DECISION_DELAY:
            audit.add(
                AutomationCapacityEvent(
                    id=uuid.uuid4(), event_type=EVENT_SCHEDULING_DELAY, brand_id=brand_id,
                    scope=SCOPE_BRAND, scope_key=str(brand_id), reason=decision.reason,
                    details={
                        "entity_type": entity_type,
                        "entity_id": str(entity_id),
                        "defer_seconds": decision.defer_seconds,
                    },
                )
            )
        audit.commit()
    return decision


def fair_allocate(
    quotas: dict[uuid.UUID, int],
    priorities: dict[uuid.UUID, int],
    limit: int,
) -> dict[uuid.UUID, int]:
    """加权轮转：高优先级先取，但每轮遍历全部品牌，低优先级不被饿死。"""
    result = {brand_id: 0 for brand_id in quotas}
    order = sorted(quotas, key=lambda bid: (-int(priorities.get(bid, 0)), str(bid)))
    remaining = max(0, int(limit))
    while remaining > 0:
        progressed = False
        for brand_id in order:
            if remaining <= 0:
                break
            if result[brand_id] < quotas[brand_id]:
                result[brand_id] += 1
                remaining -= 1
                progressed = True
        if not progressed:
            break
    return result


def governed_claim_runs(
    limit: int = 20, *, claim_fn: Any | None = None
) -> list[uuid.UUID]:
    """带容量治理的公平领取；未超额品牌互不影响，超额品牌被限流而非阻塞全局。"""
    from app.db.session import SessionLocal

    claim = claim_fn or claim_runs
    pressure = None
    with SessionLocal() as db:
        global_policy = get_effective_policy(db, scope=SCOPE_GLOBAL)
        pressure = _latest_pressure(db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL)
        if pressure in (PRESSURE_OVERLOADED, PRESSURE_UNAVAILABLE):
            db.add(
                AutomationCapacityEvent(
                    id=uuid.uuid4(), event_type=EVENT_PROTECTION_APPLIED,
                    scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
                    reason=f"全局压力 {pressure}，暂停新任务领取",
                    details={"limit": limit, "pressure": pressure},
                )
            )
            db.commit()
            return []

        from app.automation_capacity.metrics import collect_workers

        workers = collect_workers(db)
        if workers and not any(w.get("assignable") for w in workers):
            db.add(
                AutomationCapacityEvent(
                    id=uuid.uuid4(), event_type=EVENT_PROTECTION_APPLIED,
                    scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
                    reason="Worker 全部饱和或失联，暂停新任务领取",
                    details={"workers": len(workers), "limit": limit},
                )
            )
            db.commit()
            return []

        # 只考虑当前有可领任务的品牌，避免空品牌干扰轮转
        deadline_brand_ids = db.scalars(
            select(GrowthAutomationRun.brand_id)
            .where(
                GrowthAutomationRun.status.in_(("pending", "running", "waiting")),
                GrowthAutomationRun.status != "manual_review",
            )
            .distinct()
        ).all()
        quotas: dict[uuid.UUID, int] = {}
        priorities: dict[uuid.UUID, int] = {}
        for brand_id in deadline_brand_ids:
            policy = get_effective_policy(db, scope=SCOPE_BRAND, scope_key=str(brand_id))
            metrics = collect_brand_metrics(db, brand_id=brand_id, policy=policy)
            occupied = int(metrics["running"]) + int(metrics.get("leased", 0))
            quota = max(0, int(policy.get("max_concurrency", 10)) - occupied)
            quotas[brand_id] = quota
            priorities[brand_id] = int(policy.get("priority", 100))

    allocations = fair_allocate(quotas, priorities, limit)
    claimed: list[uuid.UUID] = []
    with SessionLocal() as db:
        for brand_id, count in allocations.items():
            if count <= 0:
                continue
            # 事务级 advisory lock 跨进程串行化「统计 running + 领取」，
            # 避免多个 Worker 按同一份旧 running 数量并发超额领取。
            db.execute(
                text("SELECT pg_advisory_xact_lock(:key)"),
                {"key": int.from_bytes(brand_id.bytes[:8], "big", signed=False) & 0x7FFFFFFFFFFFFFFF},
            )
            policy = get_effective_policy(db, scope=SCOPE_BRAND, scope_key=str(brand_id))
            brand_metrics = collect_brand_metrics(db, brand_id=brand_id, policy=policy)
            occupied = (
                int(brand_metrics["running"]) + int(brand_metrics.get("leased", 0))
            )
            available = max(0, int(policy.get("max_concurrency", 10)) - occupied)
            count = min(count, available)
            if count <= 0:
                continue
            ids = claim(limit=count, allowed_brand_ids={brand_id})
            claimed.extend(ids)
            for run_id in ids:
                record_decision(
                    db, brand_id=brand_id, entity_type="automation_run", entity_id=run_id,
                    decision=DECISION_ALLOW,
                    reason=f"公平调度：品牌配额 {count}，优先级 {priorities.get(brand_id, 0)}",
                    policy_version=policy.version,
                )
            db.commit()
    return claimed
