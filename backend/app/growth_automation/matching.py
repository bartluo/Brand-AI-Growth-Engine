"""P4-M17 事件匹配与规则触发。

核心逻辑：
- 匹配品牌下 active 状态的规则（按优先级排序）；
- 检查生效时间范围与结构化过滤条件（禁止任意代码）；
- 创建运行实例（幂等键 = event_id + rule_id + rule_version）；
- 事件去重由 Outbox 唯一索引保证。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    GrowthAutomationEvent,
    GrowthAutomationRun,
    GrowthAutomationRunHistory,
    GrowthAutomationRule,
)

logger = logging.getLogger("growth_automation.matching")


def process_event(db: Session, event: GrowthAutomationEvent) -> dict[str, Any]:
    """处理单个 Outbox 事件：规则匹配 + 创建运行实例。

    调用方必须在同一事务中调用（由 Outbox 扫描器保证）。
    """
    from app.growth_automation.schemas import _rule_in_effective_window, _conditions_match, _rule_snapshot

    rules = match_rules(db, event.brand_id, event.event_type)

    matched: list[uuid.UUID] = []
    for rule in rules:
        if not _rule_in_effective_window(rule):
            continue
        if not _conditions_match(rule.trigger_conditions or {}, event.payload or {}, event):
            continue

        # 创建运行实例（幂等键 = event_id + rule_id + rule_version）
        idempotent_key = f"{event.id}:{rule.id}:{rule.current_version}"
        _ensure_run(db, rule, event, idempotent_key)
        matched.append(rule.id)

    return {"matched_rules": [str(r) for r in matched]}


def match_rules(
    db: Session, brand_id: uuid.UUID, event_type: str
) -> list[GrowthAutomationRule]:
    """匹配品牌下 active 状态的规则（按优先级排序）。"""
    stmt = (
        select(GrowthAutomationRule)
        .where(
            GrowthAutomationRule.brand_id == brand_id,
            GrowthAutomationRule.status == "active",
            GrowthAutomationRule.trigger_event_type == event_type,
        )
        .order_by(GrowthAutomationRule.priority.asc())
    )
    return list(db.scalars(stmt).all())


def _ensure_run(
    db: Session,
    rule: GrowthAutomationRule,
    event: GrowthAutomationEvent,
    idempotent_key: str,
) -> GrowthAutomationRun:
    """创建运行实例，如果已存在（幂等键冲突）则返回已有实例。"""
    from app.growth_automation.schemas import _rule_snapshot

    existing = db.scalar(
        select(GrowthAutomationRun).where(
            GrowthAutomationRun.idempotent_key == idempotent_key
        )
    )
    if existing is not None:
        return existing

    run = GrowthAutomationRun(
        rule_id=rule.id,
        rule_version=rule.current_version,
        rule_snapshot=_rule_snapshot(rule),
        event_id=event.id,
        brand_id=rule.brand_id,
        status="pending",
        planned_action=dict(rule.action_params or {}),
        idempotent_key=idempotent_key,
        retry_count=0,
        # P4-M26：运行实例承接事件建立的 trace_id（历史事件为 NULL → 保持 NULL）
        trace_id=getattr(event, "trace_id", None),
    )
    db.add(run)
    db.flush()
    db.add(
        GrowthAutomationRunHistory(
            run_id=run.id,
            brand_id=rule.brand_id,
            action="created",
            from_status=None,
            to_status="pending",
            actor="system",
            note="事件触发创建运行实例",
            payload={
                "event_id": str(event.id),
                "rule_version": rule.current_version,
                "trace_id": getattr(event, "trace_id", None),
            },
        )
    )
    return run
