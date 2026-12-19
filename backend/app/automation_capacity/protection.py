"""容量自动保护与恢复编排。

自动动作被严格限定为控制面行为：暂停新任务领取、限制超额品牌、降低低优先级
调度频率、隔离重试任务、恢复后重新参与调度。不会删除任务、不会把未执行任务
标为成功、不会绕过 M17/M18/M23/M24 与 M26 安全边界。

状态切换带滞回条件，避免过载/恢复频繁抖动；每次动作均记录审计事件。
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.automation_capacity.metrics import (
    collect_brand_metrics,
    collect_queue_metrics,
    determine_pressure,
    record_snapshot,
)
from app.automation_capacity.policies import (
    SCOPE_BRAND,
    SCOPE_GLOBAL,
    get_effective_policy,
)
from app.models.capacity_governance import (
    EVENT_OVERLOAD_DETECTED,
    EVENT_PROTECTION_APPLIED,
    EVENT_RECOVERED,
    PRESSURE_NORMAL,
    PRESSURE_OVERLOADED,
    PRESSURE_RECOVERING,
    AutomationCapacityEvent,
    AutomationCapacitySnapshot,
)

PROTECTION_ACTIONS = (
    "pause_new_claim",
    "limit_brand_claim",
    "defer_low_priority",
    "isolate_retries",
)


def _latest_state(db: Session, *, scope: str, scope_key: str) -> str | None:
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


def _add_event(
    db: Session,
    *,
    event_type: str,
    scope: str,
    scope_key: str,
    reason: str,
    details: dict[str, Any],
    brand_id: uuid.UUID | None = None,
) -> None:
    db.add(
        AutomationCapacityEvent(
            id=uuid.uuid4(),
            event_type=event_type,
            brand_id=brand_id,
            scope=scope,
            scope_key=scope_key,
            reason=reason[:500],
            details=details,
        )
    )


def capture_snapshot(
    db: Session, *, scope: str, scope_key: str
) -> tuple[str, dict[str, Any], int]:
    """采集真实运行数据快照并判定压力状态，返回 (状态, 指标, 滞回计数)。"""
    if scope == SCOPE_GLOBAL:
        policy = get_effective_policy(db, scope=SCOPE_GLOBAL)
        metrics = collect_queue_metrics(db, policy=policy)
    elif scope == SCOPE_BRAND:
        policy = get_effective_policy(db, scope=SCOPE_BRAND, scope_key=scope_key)
        metrics = collect_brand_metrics(db, brand_id=uuid.UUID(scope_key), policy=policy)
    else:
        # 队列/Worker 维度复用全局策略的阈值，指标由调用方补充
        policy = get_effective_policy(db, scope=SCOPE_GLOBAL)
        metrics = collect_queue_metrics(db, policy=policy)

    state, streak = determine_pressure(
        db, scope=scope, scope_key=scope_key,
        usage=float(metrics.get("usage", 0.0)), policy=policy,
    )
    record_snapshot(
        db, scope=scope, scope_key=scope_key, metrics=metrics,
        pressure_state=state, below_low_streak=streak,
    )
    return state, metrics, streak


def auto_protect(
    db: Session, *, scope: str, scope_key: str
) -> dict[str, Any]:
    """比较前后压力状态，记录保护/恢复审计；不直接修改任何业务任务。"""
    previous = _latest_state(db, scope=scope, scope_key=scope_key)
    state, metrics, streak = capture_snapshot(db, scope=scope, scope_key=scope_key)
    brand_id = uuid.UUID(scope_key) if scope == SCOPE_BRAND and scope_key else None
    changed = previous != state
    details = {
        "previous_state": previous,
        "state": state,
        "usage": metrics.get("usage"),
        "below_low_streak": streak,
        "actions": list(PROTECTION_ACTIONS),
        "recovery_condition": "usage <= low_watermark 连续 recover_streak 次快照",
    }

    if changed and state == PRESSURE_OVERLOADED:
        _add_event(db, event_type=EVENT_OVERLOAD_DETECTED, scope=scope, scope_key=scope_key,
                   reason=f"容量进入过载状态（usage={metrics.get('usage')}）",
                   details=details, brand_id=brand_id)
        _add_event(db, event_type=EVENT_PROTECTION_APPLIED, scope=scope, scope_key=scope_key,
                   reason="过载保护：暂停新任务领取、限制超额品牌、隔离重试",
                   details=details, brand_id=brand_id)
    elif changed and previous == PRESSURE_OVERLOADED and state in (PRESSURE_RECOVERING, PRESSURE_NORMAL):
        _add_event(db, event_type=EVENT_RECOVERED, scope=scope, scope_key=scope_key,
                   reason=f"容量恢复至 {state}（连续低水位 {streak} 次）",
                   details=details, brand_id=brand_id)

    db.commit()
    return {
        "scope": scope,
        "scope_key": scope_key,
        "previous_state": previous,
        "state": state,
        "changed": changed,
        "metrics": metrics,
        "below_low_streak": streak,
    }


def protection_events(
    db: Session, *, brand_id: uuid.UUID | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    stmt = select(AutomationCapacityEvent).order_by(AutomationCapacityEvent.created_at.desc())
    if brand_id is not None:
        stmt = stmt.where(AutomationCapacityEvent.brand_id == brand_id)
    rows = list(db.scalars(stmt.limit(max(1, min(limit, 500)))))
    return [
        {
            "id": str(row.id),
            "event_type": row.event_type,
            "brand_id": str(row.brand_id) if row.brand_id else None,
            "scope": row.scope,
            "scope_key": row.scope_key,
            "reason": row.reason,
            "details": dict(row.details or {}),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


def capacity_tick(db: Session) -> dict[str, Any]:
    """周期任务：采集全局与各品牌快照并应用保护，供 cron/测试直接调用。"""
    global_result = auto_protect(db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL)
    from app.models.growth_automation import GrowthAutomationRun

    brand_ids = list(db.scalars(select(GrowthAutomationRun.brand_id).distinct()))
    brand_results = [
        auto_protect(db, scope=SCOPE_BRAND, scope_key=str(brand_id))
        for brand_id in brand_ids
    ]
    return {"global": global_result, "brands": brand_results}
