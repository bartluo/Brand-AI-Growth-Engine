"""P4-M24 治理巡检计划与执行记录服务。

约束：
- 一个品牌可以有多条巡检计划，但**相同配置不得重复创建**（配置指纹唯一约束）；
- 同一计划同一调度槽位只生成一条执行记录（`uq_automation_governance_run_slot`）；
- 暂停后不再生成新的到期执行；已生成的执行被取消（cancelled），不产生扫描；
- 修改配置后 config_version +1，旧执行结果标记 superseded，不覆盖新配置；
- Worker 用租约（lease_token + lease_expires_at）fencing 原子领取，防重复执行；
- 执行历史追加式保留。
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.automation_governance.config import (
    DEFAULT_WINDOW_DAYS,
    MAX_SCAN_WINDOW_DAYS,
    _raise,
    aware,
    merge_thresholds,
    now,
    resolve_brand,
)
from app.models.automation_governance_alerting import (
    DEFAULT_SLA_HOURS,
    MAX_PENDING_BACKLOG,
    MIN_BRAND_INTERVAL_MINUTES,
    RUN_MAX_ATTEMPTS,
    SCHEDULE_FREQUENCIES,
    SCHEDULE_FREQUENCY_LABELS,
    SCHEDULE_STATUSES,
    SLA_MAX_HOURS,
    SLA_MIN_HOURS,
    SUPERSEDED_STATUSES,
    AutomationGovernanceSchedule,
    AutomationGovernanceScheduleRun,
)


def frequency_interval_minutes(frequency: Any) -> int:
    if frequency not in SCHEDULE_FREQUENCIES:
        _raise(
            422,
            "INVALID_FREQUENCY",
            "巡检频率仅支持：" + "、".join(SCHEDULE_FREQUENCIES),
        )
    return SCHEDULE_FREQUENCIES[frequency]


def normalize_sla_policy(raw: Any) -> dict[str, int | None]:
    """品牌 SLA 策略：系统默认 + 品牌覆盖，必须在合理范围内。"""
    policy: dict[str, int | None] = dict(DEFAULT_SLA_HOURS)
    if raw is None:
        return policy
    if not isinstance(raw, dict):
        _raise(422, "INVALID_SLA_POLICY", "sla_policy 必须为对象")
    for level, value in raw.items():
        if level not in DEFAULT_SLA_HOURS:
            _raise(422, "UNKNOWN_SLA_LEVEL", f"未知风险等级：{level}")
        if level == "informational":
            if value is not None:
                _raise(422, "INVALID_SLA_HOURS", "informational 等级不设置处理时限")
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            _raise(422, "INVALID_SLA_HOURS", f"{level} 处理时限必须为整数小时")
        low, high = SLA_MIN_HOURS[level], SLA_MAX_HOURS[level]
        if value < low or value > high:
            _raise(
                422,
                "INVALID_SLA_HOURS",
                f"{level} 处理时限必须在 {low} ~ {high} 小时之间",
            )
        policy[level] = value
    return policy


def _normalize_rule_ids(raw: Any) -> list[str]:
    from app.automation_governance.config import as_uuid

    if raw is None:
        return []
    if not isinstance(raw, list):
        _raise(422, "INVALID_RULE_IDS", "rule_ids 必须为数组")
    parsed: list[str] = []
    for item in raw:
        rid = as_uuid(item)
        if rid is None:
            _raise(422, "INVALID_RULE_ID", "rule_ids 包含非法 UUID")
        parsed.append(str(rid))
    return sorted(set(parsed))


def _config_fingerprint(
    *, frequency: str, window_days: int, offset: int, scope: str, rule_ids: list[str],
    thresholds: dict[str, Any], sla_policy: dict[str, Any],
) -> str:
    import json

    raw = json.dumps(
        {
            "frequency": frequency,
            "window_days": window_days,
            "offset": offset,
            "scope": scope,
            "rule_ids": rule_ids,
            "thresholds": thresholds,
            "sla_policy": sla_policy,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]


def _snapshot(schedule: AutomationGovernanceSchedule) -> dict[str, Any]:
    return {
        "name": schedule.name,
        "frequency": schedule.frequency,
        "interval_minutes": schedule.interval_minutes,
        "timezone_offset_minutes": schedule.timezone_offset_minutes,
        "window_days": schedule.window_days,
        "scan_scope": schedule.scan_scope,
        "scope_rule_ids": list(schedule.scope_rule_ids or []),
        "thresholds": dict(schedule.thresholds or {}),
        "sla_policy": dict(schedule.sla_policy or {}),
        "config_version": schedule.config_version,
    }


def load_schedule(
    db: Session, auth: Any, schedule_id: uuid.UUID
) -> AutomationGovernanceSchedule:
    row = db.get(AutomationGovernanceSchedule, schedule_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        _raise(404, "GOVERNANCE_SCHEDULE_NOT_FOUND", "治理巡检计划不存在")
    return row


def create_schedule(
    db: Session, auth: Any, brand_id: uuid.UUID, payload: dict[str, Any], actor: str
) -> tuple[AutomationGovernanceSchedule, bool]:
    resolve_brand(auth, brand_id)
    frequency = payload.get("frequency", "daily")
    interval = frequency_interval_minutes(frequency)
    if interval < MIN_BRAND_INTERVAL_MINUTES:
        _raise(422, "FREQUENCY_TOO_HIGH", f"巡检间隔不得低于 {MIN_BRAND_INTERVAL_MINUTES} 分钟")
    window_days = payload.get("window_days", DEFAULT_WINDOW_DAYS)
    if (
        isinstance(window_days, bool)
        or not isinstance(window_days, int)
        or window_days < 1
        or window_days > MAX_SCAN_WINDOW_DAYS
    ):
        _raise(422, "INVALID_WINDOW_DAYS", f"治理回看天数必须在 1 ~ {MAX_SCAN_WINDOW_DAYS} 之间")
    offset = payload.get("timezone_offset_minutes", 480)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < -720 or offset > 840:
        _raise(422, "INVALID_TIMEZONE_OFFSET", "时区偏移超出允许范围（-720 ~ 840 分钟）")
    rule_ids = _normalize_rule_ids(payload.get("rule_ids"))
    thresholds_raw = payload.get("thresholds") or {}
    if not isinstance(thresholds_raw, dict):
        _raise(422, "INVALID_THRESHOLDS", "thresholds 必须为对象")
    thresholds = merge_thresholds(thresholds_raw)
    # 只保存与系统默认不同的阈值覆盖，避免计划配置被默认值漂移影响
    from app.automation_governance.config import GOVERNANCE_THRESHOLDS

    thresholds = {k: v for k, v in thresholds.items() if GOVERNANCE_THRESHOLDS.get(k) != v}
    sla_policy = normalize_sla_policy(payload.get("sla_policy"))
    name = payload.get("name") or f"治理巡检（{SCHEDULE_FREQUENCY_LABELS[frequency]}）"
    if not isinstance(name, str) or len(name) > 200:
        _raise(422, "INVALID_SCHEDULE_NAME", "巡检计划名称过长")

    fp = _config_fingerprint(
        frequency=frequency,
        window_days=window_days,
        offset=offset,
        scope="rules" if rule_ids else "brand",
        rule_ids=rule_ids,
        thresholds=thresholds,
        sla_policy=sla_policy,
    )
    existing = db.scalar(
        select(AutomationGovernanceSchedule).where(
            AutomationGovernanceSchedule.brand_id == brand_id,
            AutomationGovernanceSchedule.config_fingerprint == fp,
        )
    )
    if existing is not None:
        return existing, False

    row = AutomationGovernanceSchedule(
        brand_id=brand_id,
        name=name,
        frequency=frequency,
        interval_minutes=interval,
        timezone_offset_minutes=offset,
        window_days=window_days,
        scan_scope="rules" if rule_ids else "brand",
        scope_rule_ids=rule_ids,
        thresholds=thresholds,
        sla_policy=sla_policy,
        status="active",
        config_fingerprint=fp,
        config_version=1,
        next_run_at=now() + timedelta(minutes=interval),
        created_by=actor,
        updated_by=actor,
    )
    db.add(row)
    try:
        # savepoint 隔离并发重复：失败只丢弃本次插入，不回滚调用方事务
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        again = db.scalar(
            select(AutomationGovernanceSchedule).where(
                AutomationGovernanceSchedule.brand_id == brand_id,
                AutomationGovernanceSchedule.config_fingerprint == fp,
            )
        )
        if again is None:
            raise
        return again, False
    return row, True


def update_schedule(
    db: Session, auth: Any, schedule_id: uuid.UUID, payload: dict[str, Any], actor: str
) -> AutomationGovernanceSchedule:
    row = load_schedule(db, auth, schedule_id)
    frequency = payload.get("frequency", row.frequency)
    interval = frequency_interval_minutes(frequency)
    window_days = payload.get("window_days", row.window_days)
    if (
        isinstance(window_days, bool)
        or not isinstance(window_days, int)
        or window_days < 1
        or window_days > MAX_SCAN_WINDOW_DAYS
    ):
        _raise(422, "INVALID_WINDOW_DAYS", f"治理回看天数必须在 1 ~ {MAX_SCAN_WINDOW_DAYS} 之间")
    offset = payload.get("timezone_offset_minutes", row.timezone_offset_minutes)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < -720 or offset > 840:
        _raise(422, "INVALID_TIMEZONE_OFFSET", "时区偏移超出允许范围（-720 ~ 840 分钟）")
    rule_ids = (
        _normalize_rule_ids(payload["rule_ids"])
        if "rule_ids" in payload
        else sorted(row.scope_rule_ids or [])
    )
    thresholds_raw = payload.get("thresholds")
    if thresholds_raw is None:
        thresholds = dict(row.thresholds or {})
    else:
        if not isinstance(thresholds_raw, dict):
            _raise(422, "INVALID_THRESHOLDS", "thresholds 必须为对象")
        from app.automation_governance.config import GOVERNANCE_THRESHOLDS

        merged = merge_thresholds(thresholds_raw)
        thresholds = {k: v for k, v in merged.items() if GOVERNANCE_THRESHOLDS.get(k) != v}
    sla_policy = (
        normalize_sla_policy(payload["sla_policy"])
        if payload.get("sla_policy") is not None
        else dict(row.sla_policy or DEFAULT_SLA_HOURS)
    )
    name = payload.get("name", row.name)
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        _raise(422, "INVALID_SCHEDULE_NAME", "巡检计划名称非法")

    fp = _config_fingerprint(
        frequency=frequency,
        window_days=window_days,
        offset=offset,
        scope="rules" if rule_ids else "brand",
        rule_ids=rule_ids,
        thresholds=thresholds,
        sla_policy=sla_policy,
    )
    changed = fp != row.config_fingerprint
    if changed:
        dup = db.scalar(
            select(AutomationGovernanceSchedule).where(
                AutomationGovernanceSchedule.brand_id == row.brand_id,
                AutomationGovernanceSchedule.config_fingerprint == fp,
                AutomationGovernanceSchedule.id != row.id,
            )
        )
        if dup is not None:
            _raise(409, "DUPLICATE_SCHEDULE", "同品牌下已存在相同配置的巡检计划")

    row.name = name
    row.frequency = frequency
    row.interval_minutes = interval
    row.timezone_offset_minutes = offset
    row.window_days = window_days
    row.scan_scope = "rules" if rule_ids else "brand"
    row.scope_rule_ids = rule_ids
    row.thresholds = thresholds
    row.sla_policy = sla_policy
    row.updated_by = actor
    if changed:
        row.config_fingerprint = fp
        row.config_version = int(row.config_version or 1) + 1
        row.next_run_at = now() + timedelta(minutes=interval)
        # 旧配置下尚未完成的执行不得覆盖新配置
        stale_runs = db.scalars(
            select(AutomationGovernanceScheduleRun).where(
                AutomationGovernanceScheduleRun.schedule_id == row.id,
                AutomationGovernanceScheduleRun.status.in_(SUPERSEDED_STATUSES),
            )
        ).all()
        for stale in stale_runs:
            stale.status = "cancelled"
            stale.superseded = True
            stale.error_code = "CONFIG_SUPERSEDED"
            stale.error_message = "巡检配置已变更，旧执行不再执行以避免覆盖新配置"
            stale.finished_at = now()
    db.flush()
    return row


def pause_schedule(
    db: Session, auth: Any, schedule_id: uuid.UUID, actor: str
) -> AutomationGovernanceSchedule:
    row = load_schedule(db, auth, schedule_id)
    if row.status == "paused":
        return row
    row.status = "paused"
    row.updated_by = actor
    # 暂停后不得继续触发新的巡检：取消尚未开始的执行
    pending = db.scalars(
        select(AutomationGovernanceScheduleRun).where(
            AutomationGovernanceScheduleRun.schedule_id == row.id,
            AutomationGovernanceScheduleRun.status == "pending",
        )
    ).all()
    for run in pending:
        run.status = "cancelled"
        run.error_code = "SCHEDULE_PAUSED"
        run.error_message = "巡检计划已暂停"
        run.finished_at = now()
    db.flush()
    return row


def resume_schedule(
    db: Session, auth: Any, schedule_id: uuid.UUID, actor: str
) -> AutomationGovernanceSchedule:
    row = load_schedule(db, auth, schedule_id)
    if row.status == "active":
        return row
    row.status = "active"
    row.updated_by = actor
    row.next_run_at = now() + timedelta(minutes=int(row.interval_minutes or 1440))
    db.flush()
    return row


def create_run(
    db: Session,
    schedule: AutomationGovernanceSchedule,
    *,
    trigger: str,
    requested_by: str,
    scheduled_for: datetime | None = None,
) -> tuple[AutomationGovernanceScheduleRun | None, bool]:
    """生成一条执行记录（调度槽位唯一，重复调度幂等）。"""
    slot = (scheduled_for or now()).replace(microsecond=0)
    existing = db.scalar(
        select(AutomationGovernanceScheduleRun).where(
            AutomationGovernanceScheduleRun.schedule_id == schedule.id,
            AutomationGovernanceScheduleRun.scheduled_for == slot,
        )
    )
    if existing is not None:
        return existing, False
    if trigger == "manual":
        pending = int(
            db.scalar(
                select(func.count())
                .select_from(AutomationGovernanceScheduleRun)
                .where(
                    AutomationGovernanceScheduleRun.schedule_id == schedule.id,
                    AutomationGovernanceScheduleRun.status.in_(("pending", "running")),
                )
            )
            or 0
        )
        if pending:
            _raise(409, "SCHEDULE_RUN_IN_PROGRESS", "该巡检计划已有待执行或执行中的巡检")
    # P4-M26：巡检运行建立独立根上下文（一个巡检触发一条可追踪链路）
    from app.automation_operations import trace_context as _tc

    _ctx = _tc.new_root_context(
        business_entity_type="governance_schedule_run",
        business_entity_id=uuid.uuid4(),
    )
    run = AutomationGovernanceScheduleRun(
        schedule_id=schedule.id,
        brand_id=schedule.brand_id,
        config_version=int(schedule.config_version or 1),
        config_snapshot=_snapshot(schedule),
        scheduled_for=slot,
        trigger=trigger,
        status="pending",
        requested_by=requested_by,
        trace_id=_ctx.trace_id,
    )
    db.add(run)
    try:
        with db.begin_nested():
            db.flush()
            _tc.persist_context(
                db,
                _ctx.derive(
                    business_entity_type="governance_schedule_run",
                    business_entity_id=str(run.id),
                ),
                brand_id=schedule.brand_id,
                root_kind=_tc.ROOT_KIND_MANUAL,
                root_reason=f"governance schedule run ({trigger})",
            )
    except IntegrityError:
        again = db.scalar(
            select(AutomationGovernanceScheduleRun).where(
                AutomationGovernanceScheduleRun.schedule_id == schedule.id,
                AutomationGovernanceScheduleRun.scheduled_for == slot,
            )
        )
        if again is None:
            raise
        return again, False
    return run, True


def enqueue_due(db: Session) -> dict[str, int]:
    """为到期计划生成执行记录（不执行扫描；由 Worker 领取执行）。

    只处理 active 计划；计划暂停后不再生成新执行。
    """
    current = now()
    schedules = db.scalars(
        select(AutomationGovernanceSchedule)
        .where(
            AutomationGovernanceSchedule.status == "active",
            AutomationGovernanceSchedule.next_run_at <= current,
        )
        .order_by(AutomationGovernanceSchedule.next_run_at.asc())
        .with_for_update(skip_locked=True)
        .limit(200)
    ).all()
    enqueued = 0
    skipped = 0
    for schedule in schedules:
        pending = int(
            db.scalar(
                select(func.count())
                .select_from(AutomationGovernanceScheduleRun)
                .where(
                    AutomationGovernanceScheduleRun.schedule_id == schedule.id,
                    AutomationGovernanceScheduleRun.status.in_(("pending", "running")),
                )
            )
            or 0
        )
        interval = timedelta(minutes=int(schedule.interval_minutes or 1440))
        slot = aware(schedule.next_run_at) or current
        if pending >= MAX_PENDING_BACKLOG:
            # 积压说明 Worker 异常，推进下次执行时间但不生成新执行，避免雪崩
            schedule.next_run_at = current + interval
            skipped += 1
            continue
        _, created = create_run(
            db, schedule, trigger="scheduled", requested_by="system", scheduled_for=slot
        )
        enqueued += 1 if created else 0
        schedule.next_run_at = max(current, slot) + interval
    db.flush()
    return {"enqueued": enqueued, "skipped_backlog": skipped, "scanned_schedules": len(schedules)}


def claim_runs(
    db: Session, *, limit: int = 20, worker_id: str = "governance-worker"
) -> list[AutomationGovernanceScheduleRun]:
    """原子领取待执行巡检（含未达上限的失败重试与租约过期的 running 恢复执行）。"""
    current = now()
    rows = db.scalars(
        select(AutomationGovernanceScheduleRun)
        .where(
            or_(
                AutomationGovernanceScheduleRun.status.in_(("pending", "failed")),
                (AutomationGovernanceScheduleRun.status == "running")
                & (
                    AutomationGovernanceScheduleRun.lease_expires_at.is_(None)
                    | (AutomationGovernanceScheduleRun.lease_expires_at <= current)
                ),
            ),
            AutomationGovernanceScheduleRun.attempts < RUN_MAX_ATTEMPTS,
        )
        .order_by(AutomationGovernanceScheduleRun.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(limit)
    ).all()
    claimed: list[AutomationGovernanceScheduleRun] = []
    for row in rows:
        schedule = db.get(AutomationGovernanceSchedule, row.schedule_id)
        if schedule is None or schedule.status != "active":
            row.status = "cancelled"
            row.error_code = "SCHEDULE_INACTIVE"
            row.error_message = "巡检计划已暂停或删除"
            row.finished_at = current
            continue
        if int(row.config_version or 1) != int(schedule.config_version or 1):
            row.status = "cancelled"
            row.superseded = True
            row.error_code = "CONFIG_SUPERSEDED"
            row.error_message = "巡检配置已变更，旧执行不再执行"
            row.finished_at = current
            continue
        row.status = "running"
        row.attempts = int(row.attempts or 0) + 1
        row.lease_token = uuid.uuid4().hex
        row.lease_expires_at = current + timedelta(seconds=900)
        row.worker_id = worker_id
        row.started_at = row.started_at or current
        claimed.append(row)
    db.flush()
    return claimed


def settle_failure(
    db: Session, run: AutomationGovernanceScheduleRun, *, code: str, message: str
) -> str:
    """记录执行失败：未达上限 → failed（可重试）；达到上限 → abandoned（人工处理）。"""
    schedule = db.get(AutomationGovernanceSchedule, run.schedule_id)
    run.error_code = code
    run.error_message = message[:2000]
    run.lease_token = None
    run.lease_expires_at = None
    if int(run.attempts or 0) >= RUN_MAX_ATTEMPTS:
        run.status = "abandoned"
        run.finished_at = now()
    else:
        run.status = "failed"
    if schedule is not None:
        schedule.last_run_at = now()
        schedule.last_run_status = run.status
        schedule.consecutive_failures = int(schedule.consecutive_failures or 0) + 1
    db.flush()
    return run.status
