"""P4-M30 自动巡检调度、租约并发控制与失败恢复。

- 同一品牌 + 时间槽位由数据库唯一约束保证幂等，重复入队不产生第二条任务；
- 领取使用 FOR UPDATE SKIP LOCKED + 租约 + fencing token，多 Worker 并发安全；
- 巡检失败只写巡检运行记录，绝不写实验健康结论；租约过期可恢复重试；
- 手动巡检受权限与品牌隔离校验，不提供任何实验生命周期管理捷径。
"""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.automation_governance.alerting import notifications as m24_notifications
from app.growth_experiment_monitoring.anomalies import (
    MonitoringError,
    _actor,
    reconcile_anomalies,
)
from app.growth_experiment_monitoring.health import evaluate_health
from app.growth_experiment_monitoring.policy import resolve_active_policy
from app.growth_experiment_monitoring.rules import (
    DEFAULT_WINDOW_MINUTES,
    MONITORING_RULE_VERSION,
)
from app.models import Brand, GrowthExperiment, GrowthExperimentInspectionRun

logger = logging.getLogger(__name__)

INSPECTION_LEASE_SECONDS = 900
DEFAULT_SLOT_MINUTES = 15
INSPECTABLE_EXPERIMENT_STATUSES = ("running", "paused")
# 调用方未传 Idempotency-Key 时的服务端幂等窗口（秒）与调用者范围
MANUAL_IDEMPOTENCY_WINDOW_SECONDS = 60
MANUAL_IDEMPOTENCY_KEY_MAX_LENGTH = 120
SUCCESSFUL_INSPECTION_STATUSES = ("succeeded", "succeeded_with_anomalies", "insufficient_data")
IN_PROGRESS_INSPECTION_STATUSES = ("pending", "running")


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _truncate_slot(now: datetime, slot_minutes: int) -> datetime:
    minute = (now.minute // slot_minutes) * slot_minutes
    return now.replace(minute=minute, second=0, microsecond=0)


def serialize_run(row: GrowthExperimentInspectionRun) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "experiment_id": str(row.experiment_id) if row.experiment_id else None,
        "slot_at": row.slot_at.isoformat(),
        "idempotency_key": row.idempotency_key,
        "trigger": row.trigger,
        "status": row.status,
        "attempts": row.attempts,
        "max_attempts": row.max_attempts,
        "worker_id": row.worker_id,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "error_code": row.error_code,
        "error_message": row.error_message,
        "result_summary": row.result_summary,
        "requested_by": row.requested_by,
        "rule_version": row.rule_version,
        "strategy_id": row.strategy_id,
        "strategy_version": row.strategy_version,
        "policy_version_id": str(row.policy_version_id) if row.policy_version_id else None,
        "policy_source": row.policy_source,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def enqueue_due_inspections(
    db: Session,
    *,
    now: datetime | None = None,
    slot_minutes: int = DEFAULT_SLOT_MINUTES,
    limit: int = 100,
) -> int:
    """为有运行中实验的活跃品牌创建到期巡检槽位（幂等）。"""
    now = _as_utc(now) or datetime.now(UTC)
    slot_at = _truncate_slot(now, slot_minutes)
    brand_ids = list(
        db.scalars(
            select(GrowthExperiment.brand_id)
            .join(Brand, Brand.id == GrowthExperiment.brand_id)
            .where(
                Brand.status == "active",
                GrowthExperiment.status.in_(INSPECTABLE_EXPERIMENT_STATUSES),
            )
            .distinct()
        ).all()
    )[:limit]
    created = 0
    for brand_id in brand_ids:
        key = f"scheduled:{brand_id}:{slot_at.isoformat()}"
        exists = db.scalar(
            select(GrowthExperimentInspectionRun.id).where(
                GrowthExperimentInspectionRun.brand_id == brand_id,
                GrowthExperimentInspectionRun.idempotency_key == key,
            )
        )
        if exists is not None:
            continue
        run = GrowthExperimentInspectionRun(
            brand_id=brand_id,
            slot_at=slot_at,
            idempotency_key=key,
            trigger="scheduled",
            status="pending",
            requested_by="system",
            rule_version=MONITORING_RULE_VERSION,
        )
        try:
            with db.begin_nested():
                db.add(run)
                db.flush()
            created += 1
        except IntegrityError:
            # SAVEPOINT 已自动回滚，仅跳过重复入队，不回滚外层事务
            pass
    return created


def recover_stale_inspection_runs(
    db: Session,
    *,
    now: datetime | None = None,
    worker_id: str = "experiment-monitor-recovery",
) -> int:
    """回收租约过期的巡检任务；超过最大重试次数则标记为失败。"""
    now = _as_utc(now) or datetime.now(UTC)
    stale = list(
        db.scalars(
            select(GrowthExperimentInspectionRun)
            .where(
                GrowthExperimentInspectionRun.status == "running",
                GrowthExperimentInspectionRun.lease_expires_at <= now,
            )
            .with_for_update(skip_locked=True)
            .limit(100)
        ).all()
    )
    for run in stale:
        if run.attempts >= run.max_attempts:
            run.status = "failed"
            run.error_code = "LEASE_EXPIRED"
            run.error_message = "巡检租约过期且已达最大重试次数"
            run.finished_at = now
            run.lease_token = None
            run.lease_expires_at = None
            run.worker_id = worker_id
        else:
            run.status = "pending"
            run.lease_token = None
            run.lease_expires_at = None
            run.worker_id = None
    db.commit()
    return len(stale)


def claim_runs(
    db: Session,
    *,
    now: datetime | None = None,
    worker_id: str = "experiment-monitor",
    limit: int = 10,
    run_ids: list[uuid.UUID] | None = None,
) -> list[uuid.UUID]:
    """领取到期巡检任务（短事务提交租约，避免多 Worker 重复执行）。"""
    now = _as_utc(now) or datetime.now(UTC)
    stmt = (
        select(GrowthExperimentInspectionRun)
        .where(
            GrowthExperimentInspectionRun.attempts < GrowthExperimentInspectionRun.max_attempts,
            (GrowthExperimentInspectionRun.status == "pending")
            | (
                (GrowthExperimentInspectionRun.status == "running")
                & (GrowthExperimentInspectionRun.lease_expires_at <= now)
            ),
        )
        .order_by(GrowthExperimentInspectionRun.slot_at, GrowthExperimentInspectionRun.created_at)
        .with_for_update(skip_locked=True)
        .limit(limit)
    )
    if run_ids is not None:
        stmt = stmt.where(GrowthExperimentInspectionRun.id.in_(run_ids))
    rows = list(db.scalars(stmt).all())
    ids: list[uuid.UUID] = []
    # 仅在首次领取（未固定策略）时按品牌解析并固定策略版本；
    # 租约过期后的重领/恢复重试必须沿用首次固定的策略，绝不重新解析 active 策略。
    resolved_by_brand: dict[uuid.UUID, Any] = {}
    for row in rows:
        is_unpinned = (
            row.attempts == 0
            and row.policy_source is None
            and row.policy_version_id is None
            and row.strategy_id is None
            and row.strategy_version is None
        )
        if is_unpinned:
            resolved = resolved_by_brand.get(row.brand_id)
            if resolved is None:
                resolved = resolve_active_policy(db, row.brand_id)
                resolved_by_brand[row.brand_id] = resolved
            row.strategy_id = resolved.strategy_id
            row.strategy_version = resolved.strategy_version
            row.policy_version_id = resolved.policy_version_id
            row.policy_source = resolved.source
        row.status = "running"
        row.attempts += 1
        row.lease_token = uuid.uuid4().hex
        row.lease_expires_at = now + timedelta(seconds=INSPECTION_LEASE_SECONDS)
        row.worker_id = worker_id
        row.started_at = now
        row.finished_at = None
        row.error_code = None
        row.error_message = None
        ids.append(row.id)
    db.commit()
    return ids


def _load_pinned_policy(
    db: Session, run: GrowthExperimentInspectionRun
) -> tuple[dict[str, Any], str]:
    """读取首次领取时固定的策略配置；已固定版本不可读时显式失败，禁止降级伪装。"""
    from app.growth_experiment_monitoring.policy_rules import DEFAULT_CONFIG
    from app.models import GrowthExperimentMonitoringPolicyVersion

    if run.policy_version_id is not None:
        version_row = db.scalar(
            select(GrowthExperimentMonitoringPolicyVersion).where(
                GrowthExperimentMonitoringPolicyVersion.id == run.policy_version_id,
                GrowthExperimentMonitoringPolicyVersion.brand_id == run.brand_id,
            )
        )
        if version_row is None:
            raise MonitoringError(
                "PINNED_POLICY_VERSION_MISSING",
                "巡检固定的策略版本不可用，禁止静默回退到默认策略",
                409,
            )
        if run.strategy_id != version_row.strategy_id or run.strategy_version != version_row.version:
            raise MonitoringError(
                "PINNED_POLICY_MISMATCH",
                "巡检固定的策略标识与版本记录不一致",
                409,
            )
        return version_row.config, "active"

    if (
        run.policy_source not in (None, "fallback_default")
        or run.strategy_id is not None
        or run.strategy_version is not None
    ):
        raise MonitoringError(
            "PINNED_POLICY_VERSION_MISSING",
            "巡检固定策略缺少版本引用，禁止静默回退到默认策略",
            409,
        )
    run.strategy_id = None
    run.strategy_version = None
    run.policy_version_id = None
    run.policy_source = "fallback_default"
    return DEFAULT_CONFIG, "fallback_default"


def settle_failure(
    db: Session,
    run_id: uuid.UUID,
    *,
    error_code: str,
    error_message: str,
    worker_id: str,
    now: datetime | None = None,
) -> None:
    """巡检执行失败留痕，不写任何实验健康结论。"""
    now = _as_utc(now) or datetime.now(UTC)
    run = db.get(GrowthExperimentInspectionRun, run_id)
    if run is None or run.status == "succeeded":
        return
    run.status = "failed"
    run.error_code = error_code[:60]
    run.error_message = error_message[:1000]
    run.finished_at = now
    run.worker_id = worker_id
    run.lease_token = None
    run.lease_expires_at = None
    db.commit()


def execute_run(
    db: Session,
    run_id: uuid.UUID,
    *,
    worker_id: str = "experiment-monitor",
    now: datetime | None = None,
    window_minutes: int = DEFAULT_WINDOW_MINUTES,
) -> dict[str, Any]:
    """执行一次巡检：评估健康 → 去重记录异常 → 恢复验证 → 投递通知。"""
    now = _as_utc(now) or datetime.now(UTC)
    run = db.scalar(
        select(GrowthExperimentInspectionRun)
        .where(GrowthExperimentInspectionRun.id == run_id)
        .with_for_update()
    )
    if run is None:
        raise MonitoringError("INSPECTION_NOT_FOUND", "巡检任务不存在", 404)
    if run.status != "running" or worker_id not in (None, run.worker_id):
        raise MonitoringError("INSPECTION_LEASE_INVALID", "巡检任务租约已失效或被其他 Worker 领取", 409)

    actor = run.requested_by or "system"
    try:
        # 固定领取时解析的策略版本；无有效策略时回退经确认的 M30 默认配置并标记 fallback
        policy_config, policy_source = _load_pinned_policy(db, run)
        run.policy_source = policy_source
        if run.experiment_id is not None:
            experiments = list(
                db.scalars(
                    select(GrowthExperiment).where(
                        GrowthExperiment.id == run.experiment_id,
                        GrowthExperiment.brand_id == run.brand_id,
                    )
                ).all()
            )
        else:
            experiments = list(
                db.scalars(
                    select(GrowthExperiment).where(
                        GrowthExperiment.brand_id == run.brand_id,
                        GrowthExperiment.status.in_(INSPECTABLE_EXPERIMENT_STATUSES),
                    )
                ).all()
            )
        health_statuses: dict[str, str] = {}
        anomaly_totals = {"created": 0, "updated": 0, "reopened": 0, "recovered": 0, "notifications": 0}
        for experiment in experiments:
            evaluation = evaluate_health(
                db,
                experiment,
                now=now,
                window_minutes=window_minutes,
                inspection_run_id=run.id,
                actor=actor,
                persist=True,
                policy_config=policy_config,
                strategy_id=run.strategy_id,
                strategy_version=run.strategy_version,
            )
            health_statuses[str(experiment.id)] = evaluation["status"]
            result = reconcile_anomalies(
                db,
                evaluation,
                now=now,
                actor=actor,
                check_id=uuid.UUID(evaluation["persisted_check_id"]),
                experiment_name=experiment.name,
            )
            for key in anomaly_totals:
                anomaly_totals[key] += result[key]

        if any(v in ("unavailable", "insufficient_data") for v in health_statuses.values()) and not any(
            anomaly_totals[k] > 0 for k in ("created", "updated", "reopened")
        ):
            run.status = "insufficient_data"
        elif any(anomaly_totals[k] > 0 for k in ("created", "updated", "reopened")):
            run.status = "succeeded_with_anomalies"
        else:
            run.status = "succeeded"
        run.finished_at = now
        run.lease_token = None
        run.lease_expires_at = None
        run.result_summary = {
            "brand_id": str(run.brand_id),
            "inspected_experiments": len(experiments),
            "health_statuses": health_statuses,
            "anomalies": anomaly_totals,
            "rule_version": MONITORING_RULE_VERSION,
            "policy": {
                "strategy_id": run.strategy_id,
                "strategy_version": run.strategy_version,
                "policy_version_id": str(run.policy_version_id) if run.policy_version_id else None,
                "source": policy_source,
            },
        }
        # 复用 M24 投递站内通知；失败不阻断巡检结论
        try:
            m24_notifications.deliver_pending(db)
        except Exception:
            logger.exception("M30 巡检通知投递失败: %s", run.id)
        db.commit()
        return serialize_run(run)
    except Exception as exc:
        db.rollback()
        settle_failure(
            db,
            run_id,
            error_code=exc.code if isinstance(exc, MonitoringError) else "INSPECTION_EXECUTION_FAILED",
            error_message=str(exc),
            worker_id=worker_id,
            now=now,
        )
        raise


def run_due_inspections(
    db: Session,
    *,
    worker_id: str = "experiment-monitor",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Worker 周期入口：创建到期槽位 → 领取 → 逐条执行（单条失败隔离）。"""
    now = _as_utc(now) or datetime.now(UTC)
    enqueued = enqueue_due_inspections(db, now=now)
    ids = claim_runs(db, now=now, worker_id=worker_id)
    executed = 0
    failed = 0
    for run_id in ids:
        try:
            execute_run(db, run_id, worker_id=worker_id, now=now)
            executed += 1
        except Exception:
            logger.exception("M30 巡检任务执行失败: %s", run_id)
            failed += 1
    return {"status": "completed", "enqueued": enqueued, "claimed": len(ids), "executed": executed, "failed": failed}


def _manual_idempotency_key(
    raw_key: str | None,
    *,
    brand_id: uuid.UUID,
    experiment_id: uuid.UUID | None,
    actor: str,
    now: datetime,
) -> tuple[str, datetime]:
    """把调用方幂等键或服务端时间窗口映射为数据库唯一键。"""
    cleaned = (raw_key or "").strip()
    if cleaned:
        if len(cleaned) > MANUAL_IDEMPOTENCY_KEY_MAX_LENGTH or any(c in cleaned for c in ("\x00", "\n", "\r")):
            raise MonitoringError("INVALID_IDEMPOTENCY_KEY", "幂等键格式无效", 400)
        return f"manual:client:{cleaned}", now
    window = int(now.timestamp()) // MANUAL_IDEMPOTENCY_WINDOW_SECONDS
    slot_at = datetime.fromtimestamp(window * MANUAL_IDEMPOTENCY_WINDOW_SECONDS, tz=UTC)
    return f"manual:auto:{actor}:{brand_id}:{experiment_id or 'all'}:{window}", slot_at


def _replay_result(run: GrowthExperimentInspectionRun, *, in_progress: bool = False) -> dict[str, Any]:
    result = serialize_run(run)
    result["idempotent_replay"] = True
    if in_progress:
        result["in_progress"] = True
    return result


def _claim_and_execute_manual(
    db: Session,
    run: GrowthExperimentInspectionRun,
    *,
    now: datetime,
    replay: bool = False,
) -> dict[str, Any]:
    """通过既有租约领取并执行巡检；领取失败时返回处理中状态而非重复建单。"""
    claimed = claim_runs(db, now=now, worker_id="manual-inspection", limit=1, run_ids=[run.id])
    if run.id not in claimed:
        current = db.get(GrowthExperimentInspectionRun, run.id)
        if current is not None and current.status in IN_PROGRESS_INSPECTION_STATUSES:
            return _replay_result(current, in_progress=True)
        raise MonitoringError("INSPECTION_CLAIM_FAILED", "巡检任务领取失败，请重试", 409)
    result = execute_run(db, run.id, worker_id="manual-inspection", now=now)
    result["idempotent_replay"] = replay
    return result


def _reuse_existing_manual(
    db: Session,
    run: GrowthExperimentInspectionRun,
    *,
    brand_id: uuid.UUID,
    experiment_id: uuid.UUID | None,
    now: datetime,
) -> dict[str, Any]:
    """复用既有巡检记录：校验作用域、遵守租约与重试上限，绝不新建第二条记录。"""
    if run.brand_id != brand_id or run.experiment_id != experiment_id:
        raise MonitoringError("IDEMPOTENCY_KEY_CONFLICT", "幂等键已被其他品牌或实验使用", 409)
    if run.status in IN_PROGRESS_INSPECTION_STATUSES:
        return _replay_result(run, in_progress=True)
    if run.status == "failed":
        lease_expires = _as_utc(run.lease_expires_at)
        lease_expired = lease_expires is None or lease_expires <= now
        if run.attempts < run.max_attempts and lease_expired:
            run.status = "pending"
            run.lease_token = None
            run.lease_expires_at = None
            run.worker_id = None
            db.commit()
            return _claim_and_execute_manual(db, run, now=now, replay=True)
    return _replay_result(run)


def manual_inspection(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    experiment_id: uuid.UUID | None = None,
    now: datetime | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """授权范围内手动触发一次巡检（只做监控，不改变实验状态）。

    幂等键优先来自调用方 Header `Idempotency-Key`（或请求体），否则按
    `调用者 + 品牌 + 实验 + 60 秒窗口` 生成服务端幂等键；数据库唯一约束
    `(brand_id, idempotency_key)` 与事务内咨询锁共同防护并发重复请求。
    """
    now = _as_utc(now) or datetime.now(UTC)
    if not auth.can_access_brand(brand_id):
        raise MonitoringError("BRAND_FORBIDDEN", "无权访问该品牌", 403)
    brand = db.get(Brand, brand_id)
    if brand is None:
        raise MonitoringError("BRAND_NOT_FOUND", "品牌不存在", 404)
    if experiment_id is not None:
        experiment = db.get(GrowthExperiment, experiment_id)
        if experiment is None or experiment.brand_id != brand_id:
            raise MonitoringError("CROSS_BRAND_EXPERIMENT", "实验不存在或不属于该品牌", 404)

    key, slot_at = _manual_idempotency_key(
        idempotency_key,
        brand_id=brand_id,
        experiment_id=experiment_id,
        actor=_actor(auth),
        now=now,
    )
    # 跨品牌/跨实验的同一调用方幂等键串行校验，避免唯一约束按品牌分桶导致键被不同品牌复用
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))
    existing = db.scalar(
        select(GrowthExperimentInspectionRun).where(
            GrowthExperimentInspectionRun.idempotency_key == key
        )
    )
    if existing is not None:
        return _reuse_existing_manual(
            db, existing, brand_id=brand_id, experiment_id=experiment_id, now=now
        )

    run = GrowthExperimentInspectionRun(
        brand_id=brand_id,
        experiment_id=experiment_id,
        slot_at=slot_at,
        idempotency_key=key,
        trigger="manual",
        status="pending",
        requested_by=_actor(auth),
        rule_version=MONITORING_RULE_VERSION,
    )
    try:
        with db.begin_nested():
            db.add(run)
            db.flush()
    except IntegrityError:
        # SAVEPOINT 已自动回滚，重查并发写入的既有记录
        existing = db.scalar(
            select(GrowthExperimentInspectionRun).where(
                GrowthExperimentInspectionRun.idempotency_key == key
            )
        )
        if existing is not None:
            return _reuse_existing_manual(
                db, existing, brand_id=brand_id, experiment_id=experiment_id, now=now
            )
        raise MonitoringError("INSPECTION_CLAIM_FAILED", "巡检任务幂等冲突，请重试", 409)
    return _claim_and_execute_manual(db, run, now=now)


def last_inspection_at(
    db: Session,
    brand_id: uuid.UUID,
    experiment_id: uuid.UUID,
) -> datetime | None:
    """最近一次巡检时间严格按品牌 + 实验隔离，品牌级巡检不冒充实验级。"""
    value = db.scalar(
        select(func.max(GrowthExperimentInspectionRun.finished_at)).where(
            GrowthExperimentInspectionRun.brand_id == brand_id,
            GrowthExperimentInspectionRun.experiment_id == experiment_id,
            GrowthExperimentInspectionRun.status.in_(SUCCESSFUL_INSPECTION_STATUSES),
        )
    )
    return _as_utc(value)
