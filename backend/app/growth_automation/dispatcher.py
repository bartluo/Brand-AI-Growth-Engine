"""P4-M17-R1 运行实例执行调度器（阶段二：真正执行自动化）。

两阶段分离：
    阶段一 `outbox.dispatch_due_automation_events` → 事件匹配 → 创建运行实例（pending）
    阶段二 `dispatch_due_automation_runs` → 领取运行实例 → 前置条件 → 动作执行 → 回执 → 历史

执行流程（每个运行实例一个独立事务）：
    pending → evaluating → （暂停 / 前置条件不满足 → waiting）
                         → running → 动作执行 → succeeded / failed
    failed → （可重试且未达上限 → pending + retry_count+1；否则 manual_review）

可靠性要点：
- `FOR UPDATE SKIP LOCKED` 领取，租约 `lease_token` + `lease_expires_at` 防并发重复执行；
- 租约过期的 `running` 实例可被安全回收（业务侧按幂等键恢复，不重复创建任务）；
- 全局 / 品牌 / 规则三级暂停在任何动作执行前检查；
- 状态流转统一走 `state.assert_transition`，非法流转拒绝并记录；
- `manual_review` 永不被自动 Worker 领取。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.growth_automation import actions, state
from app.models import (
    GrowthAutomationDependency,
    GrowthAutomationPause,
    GrowthAutomationRun,
    GrowthAutomationRunHistory,
    GrowthAutomationRule,
)

logger = logging.getLogger("growth_automation.dispatcher")

# 运行实例领取租约：超过该时长仍 running 视为 Worker 崩溃，可被回收
RUN_LEASE_SECONDS = 300
# 领取批量上限
RUN_CLAIM_LIMIT = 20
# 自动执行默认最大尝试次数（retry_count 达到即转 manual_review）
DEFAULT_MAX_ATTEMPTS = 3
WORKER_ACTOR = "worker"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lease_deadline() -> datetime:
    return _now() - timedelta(seconds=RUN_LEASE_SECONDS)


# ============================================================
# 历史与状态流转
# ============================================================

def record_history(
    db: Session,
    run: GrowthAutomationRun,
    *,
    action: str,
    from_status: str | None,
    to_status: str | None,
    actor: str,
    note: str = "",
    payload: dict[str, Any] | None = None,
) -> None:
    """追加式历史（不更新旧记录）。"""
    db.add(
        GrowthAutomationRunHistory(
            run_id=run.id,
            brand_id=run.brand_id,
            action=action,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            note=note,
            payload=payload or {},
        )
    )


def transition(
    db: Session,
    run: GrowthAutomationRun,
    to_status: str,
    *,
    action: str,
    actor: str = WORKER_ACTOR,
    note: str = "",
    payload: dict[str, Any] | None = None,
) -> None:
    """校验并执行状态流转，同时写追加式历史。非法流转直接抛 `InvalidTransition`。"""
    from_status = run.status
    state.assert_transition(from_status, to_status)
    run.status = to_status
    record_history(
        db,
        run,
        action=action,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        note=note,
        payload=payload,
    )


# ============================================================
# 暂停检查（全局 / 品牌 / 规则）
# ============================================================

def pause_state(db: Session, run: GrowthAutomationRun) -> tuple[bool, str]:
    """返回 (是否暂停, 暂停原因)。判定规则与 API 一致：`resumed_at is null` 即活跃暂停。"""
    active = GrowthAutomationPause.resumed_at.is_(None)

    global_pause = db.scalar(
        select(GrowthAutomationPause).where(
            GrowthAutomationPause.scope == "global", active
        )
    )
    if global_pause is not None:
        return True, f"全局暂停：{global_pause.reason or '无原因'}"

    brand_pause = db.scalar(
        select(GrowthAutomationPause).where(
            GrowthAutomationPause.scope == "brand",
            GrowthAutomationPause.scope_id == run.brand_id,
            active,
        )
    )
    if brand_pause is not None:
        return True, f"品牌暂停：{brand_pause.reason or '无原因'}"

    rule_pause = db.scalar(
        select(GrowthAutomationPause).where(
            GrowthAutomationPause.scope == "rule",
            GrowthAutomationPause.scope_id == run.rule_id,
            active,
        )
    )
    if rule_pause is not None:
        return True, f"规则暂停：{rule_pause.reason or '无原因'}"

    return False, ""


# ============================================================
# 前置条件（结构化）
# ============================================================

def check_preconditions(
    db: Session, run: GrowthAutomationRun, rule_snapshot: dict[str, Any]
) -> tuple[bool, str, dict[str, Any]]:
    """执行结构化前置条件检查，返回 (是否满足, 等待原因, 明细)。

    类型与 `schemas.ALLOWED_PRECONDITION_TYPES` 一致：
    - `dependency_satisfied`：所有依赖运行实例均 succeeded
    - `task_completed`：指定 M16 任务已完成
    - `all_tasks_completed`：指定 M16 计划下全部任务已完成
    - `no_blocked_tasks`：指定 M16 计划下无阻塞任务

    配置来自运行实例**固化**的 rule_snapshot，绝不重新读取当前规则。

    P4-M18：实现统一委托 `rulespec.evaluate_preconditions`，仿真与真实执行共用同一
    前置条件判定，避免两套口径。
    """
    from app.growth_automation import rulespec

    return rulespec.evaluate_preconditions(
        db,
        rule_snapshot,
        dependency_run_ids=_dependency_run_ids(db, run),
        fallback_plan_id=run.execution_plan_id,
    )


def _dependency_run_ids(db: Session, run: GrowthAutomationRun) -> list[uuid.UUID]:
    """运行实例声明的依赖运行实例 ID 列表。"""
    deps = db.scalars(
        select(GrowthAutomationDependency).where(
            GrowthAutomationDependency.run_id == run.id
        )
    ).all()
    return [dep.depends_on_run_id for dep in deps]


def _unsatisfied_dependencies(
    db: Session, run: GrowthAutomationRun
) -> list[uuid.UUID]:
    unsatisfied: list[uuid.UUID] = []
    for dep_id in _dependency_run_ids(db, run):
        dep_run = db.get(GrowthAutomationRun, dep_id)
        if dep_run is None or dep_run.status != "succeeded":
            unsatisfied.append(dep_id)
    return unsatisfied


# ============================================================
# 领取
# ============================================================

def claim_runs(
    limit: int = RUN_CLAIM_LIMIT,
    *,
    allowed_brand_ids: set[uuid.UUID] | None = None,
) -> list[uuid.UUID]:
    """领取可执行运行实例（pending + 租约过期 running + 可恢复 waiting）。

    - 跳过 `manual_review`（人工控制状态，自动 Worker 不得抢占）
    - 使用 `FOR UPDATE SKIP LOCKED` 防并发重复领取
    - 领取即提交，写入租约，后续执行在独立事务中进行
    """
    now = _now()
    deadline = _lease_deadline()
    with SessionLocal() as db:
        claim_stmt = select(GrowthAutomationRun).where(
                (
                    (
                        (GrowthAutomationRun.status == "pending")
                        & (
                            GrowthAutomationRun.lease_expires_at.is_(None)
                            | (GrowthAutomationRun.lease_expires_at < deadline)
                        )
                    )
                    | (
                        (GrowthAutomationRun.status == "running")
                        & (GrowthAutomationRun.lease_expires_at < deadline)
                    )
                    | (
                        (GrowthAutomationRun.status == "waiting")
                        & (
                            GrowthAutomationRun.lease_expires_at.is_(None)
                            | (GrowthAutomationRun.lease_expires_at < deadline)
                        )
                    )
                )
                & (GrowthAutomationRun.status != "manual_review")
                & (
                    GrowthAutomationRun.eligible_at.is_(None)
                    | (GrowthAutomationRun.eligible_at <= now)
                )
        )
        if allowed_brand_ids is not None:
            claim_stmt = claim_stmt.where(GrowthAutomationRun.brand_id.in_(allowed_brand_ids))
        rows = db.execute(
            claim_stmt
            .order_by(GrowthAutomationRun.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).scalars().all()

        claimed: list[uuid.UUID] = []
        worker_id = _current_worker_instance()
        for run in rows:
            # 暂停控制必须在领取阶段就生效：已暂停实例不得被领取
            paused, _ = pause_state(db, run)
            if paused:
                continue
            run.lease_token = uuid.uuid4().hex
            run.lease_expires_at = now + timedelta(seconds=RUN_LEASE_SECONDS)
            # P4-M26 Fencing：每次领取单调递增，旧 Worker 的过期执行权自动失效
            run.fencing_token = int(run.fencing_token or 0) + 1
            run.worker_instance_id = worker_id
            if run.status == "running":
                # 租约过期回收：回到 evaluating 由执行流程重判
                run.status = "evaluating"
                record_history(
                    db, run, action="lease_recovered", from_status="running",
                    to_status="evaluating", actor=WORKER_ACTOR,
                    note="运行租约过期，回收后重新评估",
                    payload={"fencing_token": run.fencing_token, "worker": worker_id},
                )
            elif run.status == "waiting":
                run.status = "evaluating"
                record_history(
                    db, run, action="recheck", from_status="waiting",
                    to_status="evaluating", actor=WORKER_ACTOR,
                    note="等待中的运行实例重新评估前置条件",
                    payload={"fencing_token": run.fencing_token, "worker": worker_id},
                )
            claimed.append(run.id)
        db.commit()
    return claimed


def _current_worker_instance() -> str | None:
    """当前 Worker 实例标识（未登记的进程返回 None，不伪造）。"""
    from app.automation_operations.worker import current_instance_id

    return current_instance_id()


def verify_fencing(
    db: Session,
    run_id: uuid.UUID,
    lease_token: str | None,
    fencing_token: int | None,
    *,
    allow_released: bool = False,
) -> bool:
    """校验当前执行权：fencing token 必须与库内一致，且租约未被其它 Worker 接管。

    - `allow_released=False`：要求租约仍由本次执行持有（续期 / 执行中写入）；
    - `allow_released=True`：允许本次执行已释放租约（完成 / 失败 / 释放均校验执行权）。

    fencing token 不匹配说明执行权已被其它 Worker 递增，旧 Worker 一律放弃。
    """
    run = db.get(GrowthAutomationRun, run_id)
    if run is None or fencing_token is None:
        return False
    if int(run.fencing_token or 0) != int(fencing_token):
        return False
    if allow_released:
        return True
    if lease_token is None or not run.lease_token:
        return False
    return run.lease_token == lease_token


def verify_fencing_locked(
    db: Session,
    run_id: uuid.UUID,
    fencing_token: int | None,
    *,
    allow_released: bool = False,
) -> bool:
    """在行锁内读取数据库当前值校验执行权（必须在提交前、同一事务内调用）。

    PostgreSQL 的 READ COMMITTED 会让同一语句读到最新已提交行，因此锁定读取
    得到的是其它 Worker 已提交的 fencing token —— 旧 Worker 无法用过期结果覆盖。
    """
    if fencing_token is None:
        return True
    row = db.execute(
        select(GrowthAutomationRun.fencing_token, GrowthAutomationRun.lease_token)
        .where(GrowthAutomationRun.id == run_id)
        .with_for_update()
    ).first()
    if row is None:
        return False
    current_token, current_lease = row[0], row[1]
    if int(current_token or 0) != int(fencing_token):
        return False
    if allow_released:
        return True
    return bool(current_lease)


# ============================================================
# 执行
# ============================================================

def execute_run(
    db: Session,
    run_id: uuid.UUID,
    lease_token: str | None = None,
    fencing_token: int | None = None,
) -> dict[str, Any]:
    """执行单个运行实例（一个独立事务内完成评估 + 动作 + 回执 + 状态）。

    P4-M26：传入 `fencing_token` 时，所有写入路径在提交前都会重新校验执行权；
    旧 Worker 的过期结果一律回滚（返回 `lease_lost`），绝不覆盖新 Worker 的结果。
    """
    run = db.get(GrowthAutomationRun, run_id)
    if run is None:
        return {"run_id": str(run_id), "result": "not_found"}
    if lease_token and run.lease_token and run.lease_token != lease_token:
        # 租约已被其他 Worker 接管，放弃本次执行（防并发重复执行）
        return {"run_id": str(run_id), "result": "lease_lost"}
    if fencing_token is not None and int(run.fencing_token or 0) != int(fencing_token):
        return {"run_id": str(run_id), "result": "lease_lost", "reason": "fencing_token_stale"}

    def commit() -> bool:
        return _commit_with_fencing(db, run_id, lease_token, fencing_token)

    def lost() -> dict[str, Any]:
        return {"run_id": str(run_id), "result": "lease_lost", "reason": "fencing_token_stale"}

    # 人工控制状态：自动 Worker 不得抢占
    if run.status in state.MANUAL_STATUSES:
        return {"run_id": str(run_id), "result": "manual_review"}

    if run.status == "pending":
        transition(db, run, "evaluating", action="evaluate", note="Worker 领取并开始评估")

    if run.status not in ("evaluating", "waiting"):
        return {"run_id": str(run_id), "result": f"skipped:{run.status}"}

    if run.status == "waiting":
        transition(db, run, "evaluating", action="recheck", note="前置条件重新评估")

    # 暂停：全局 / 品牌 / 规则，任何动作执行前检查
    paused, pause_reason = pause_state(db, run)
    if paused:
        transition(
            db, run, "waiting", action="paused", note=pause_reason,
            payload={"pause_reason": pause_reason},
        )
        run.precondition_result = {"paused": True, "reason": pause_reason}
        _release_lease(run)
        if not commit():
            return lost()
        return {"run_id": str(run_id), "result": "paused", "reason": pause_reason}

    # 前置条件（读取固化的 rule_snapshot，不重新读取当前规则）
    snapshot = dict(run.rule_snapshot or {})
    satisfied, reason, detail = check_preconditions(db, run, snapshot)
    if not satisfied:
        run.precondition_result = {"satisfied": False, "reason": reason, **detail}
        transition(
            db, run, "waiting", action="waiting", note=reason,
            payload={"reason": reason},
        )
        _release_lease(run)
        if not commit():
            return lost()
        return {"run_id": str(run_id), "result": "waiting", "reason": reason}
    run.precondition_result = {"satisfied": True, **detail}

    action_type = (snapshot.get("actions") or [{}])[0].get("type") if snapshot.get("actions") else None
    action_type = action_type or snapshot.get("action_type")
    params = dict((snapshot.get("actions") or [{}])[0].get("params") or {})
    if not params:
        params = dict(snapshot.get("action_params") or {})

    if not action_type:
        transition(
            db, run, "running", action="execute", note="规则快照未定义有效动作，进入失败处理",
        )
        _fail(db, run, "MISSING_ACTION", "规则快照未定义动作", "validation", retryable=False)
        if not commit():
            return lost()
        return {"run_id": str(run_id), "result": "failed", "reason": "MISSING_ACTION"}

    transition(
        db, run, "running", action="execute", note=f"执行动作 {action_type}",
        payload={"action_type": action_type, "retry_count": run.retry_count},
    )
    run.started_at = run.started_at or _now()

    try:
        result = actions.execute_action(db, run, action_type, params)
    except actions.PreconditionNotSatisfied as exc:
        run.precondition_result = {
            "satisfied": False, "reason": exc.reason, **exc.detail,
        }
        transition(
            db, run, "waiting", action="waiting", note=exc.reason,
            payload={"reason": exc.reason, **exc.detail},
        )
        _release_lease(run)
        if not commit():
            return lost()
        return {"run_id": str(run_id), "result": "waiting", "reason": exc.reason}
    except actions.ActionError as exc:
        actions.record_failure_receipt(db, run, action_type, params, exc)
        outcome = _handle_action_error(db, run, exc)
        if not commit():
            return lost()
        return {"run_id": str(run_id), "result": outcome, "reason": exc.message}
    except state.InvalidTransition as exc:
        db.rollback()
        logger.warning("运行实例 %s 状态流转非法：%s", run_id, exc)
        return {"run_id": str(run_id), "result": "invalid_transition", "reason": str(exc)}

    # 成功：业务写入 + 成功回执 + 状态 + 历史在同一事务提交
    run.actual_action = actions._json_safe(
        {**(run.actual_action or {}), **(result if isinstance(result, dict) else {})}
    )
    run.failure_reason = None
    run.failure_class = None
    run.finished_at = _now()
    if result.get("request_manual_review"):
        run.manual_review_reason = str(result.get("reason") or "转人工处理")
        transition(
            db, run, "failed", action="route_to_manual", note=run.manual_review_reason,
        )
        transition(db, run, "manual_review", action="manual_review", note=run.manual_review_reason)
        _release_lease(run)
        if not commit():
            return lost()
        return {"run_id": str(run_id), "result": "manual_review"}

    transition(
        db, run, "succeeded", action="succeeded", note="动作执行成功",
        payload={"action_type": action_type},
    )
    _release_lease(run)
    if not commit():
        return lost()
    return {"run_id": str(run_id), "result": "succeeded"}


def _commit_with_fencing(
    db: Session,
    run_id: uuid.UUID,
    lease_token: str | None,
    fencing_token: int | None,
) -> bool:
    """提交前校验执行权：不一致则回滚并返回 False（旧 Worker 不得提交过期结果）。

    校验在**同一事务内、提交前**执行，且锁定读取数据库当前 fencing token：
    若其它 Worker 已接管（token 已递增），旧 Worker 的写入整体回滚。
    未传 `fencing_token`（M26 之前的调用方式）保持原行为：直接提交。
    """
    if fencing_token is None:
        db.commit()
        return True
    if not verify_fencing_locked(db, run_id, fencing_token, allow_released=True):
        db.rollback()
        logger.warning("运行实例 %s 执行权已失效（fencing），放弃本次写入", run_id)
        return False
    db.commit()
    return True


def _release_lease(run: GrowthAutomationRun) -> None:
    run.lease_token = None
    run.lease_expires_at = None


def _max_attempts(run: GrowthAutomationRun) -> int:
    snapshot = run.rule_snapshot or {}
    # 真实快照字段为 max_retries（含首次尝试），兼容 max_attempts 写法
    return int(snapshot.get("max_retries") or snapshot.get("max_attempts") or DEFAULT_MAX_ATTEMPTS)


def _handle_action_error(
    db: Session, run: GrowthAutomationRun, exc: actions.ActionError
) -> str:
    """按失败分类与最大尝试次数决定：重试 / failed / manual_review。"""
    max_attempts = _max_attempts(run)
    run.failure_reason = exc.message[:2000]
    run.failure_class = exc.failure_class

    if exc.failure_class in state.NON_RETRYABLE_CLASSES:
        transition(
            db, run, "failed", action="failed", note=exc.message,
            payload={"code": exc.code, "failure_class": exc.failure_class, "retryable": False},
        )
        run.finished_at = _now()
        _release_lease(run)
        return "failed"

    if run.retry_count + 1 >= max_attempts:
        run.failure_class = "exhausted"
        transition(
            db, run, "failed", action="failed", note=f"重试已达上限：{exc.message}",
            payload={"code": exc.code, "attempts": run.retry_count + 1, "max_attempts": max_attempts},
        )
        run.manual_review_reason = f"重试次数已达上限（{max_attempts}）：{exc.message}"
        transition(
            db, run, "manual_review", action="manual_review",
            note=run.manual_review_reason,
        )
        run.finished_at = _now()
        _release_lease(run)
        return "manual_review"

    run.retry_count += 1
    transition(
        db, run, "failed", action="failed", note=exc.message,
        payload={"code": exc.code, "attempt": run.retry_count, "retryable": True},
    )
    transition(
        db, run, "pending", action="retry", note=f"第 {run.retry_count} 次重试排队",
        payload={"retry_count": run.retry_count},
    )
    _release_lease(run)
    return "retry"


def _fail(
    db: Session,
    run: GrowthAutomationRun,
    code: str,
    message: str,
    failure_class: str,
    retryable: bool = False,
) -> None:
    run.failure_reason = message
    run.failure_class = failure_class
    run.finished_at = _now()
    transition(
        db, run, "failed", action="failed", note=message,
        payload={"code": code, "retryable": retryable},
    )
    _release_lease(run)


# ============================================================
# ARQ Worker 周期任务
# ============================================================

async def dispatch_due_automation_runs(ctx: dict) -> dict:
    """ARQ 周期任务（阶段二）：领取并执行运行实例。

    P4-M26：执行时携带领取阶段的 `lease_token` 与 `fencing_token`，
    租约被其它 Worker 接管后旧执行权自动失效（见 `_commit_with_fencing`）。
    """
    from app.automation_capacity.scheduler import governed_claim_runs

    claimed = governed_claim_runs(claim_fn=claim_runs)
    results: dict[str, int] = {}
    for run_id in claimed:
        fencing: int | None = None
        try:
            with SessionLocal() as db:
                run = db.get(GrowthAutomationRun, run_id)
                lease = run.lease_token if run is not None else None
                fencing = int(run.fencing_token or 0) if run is not None else None
                outcome = execute_run(db, run_id, lease, fencing)
            key = outcome.get("result", "unknown")
            results[key] = results.get(key, 0) + 1
        except Exception as exc:
            logger.exception("运行实例 %s 执行异常", run_id)
            _mark_run_crash(run_id, str(exc), fencing)
            results["crashed"] = results.get("crashed", 0) + 1
    return {"claimed": len(claimed), "results": results}


def _mark_run_crash(
    run_id: uuid.UUID, message: str, fencing_token: int | None = None
) -> None:
    """执行进程崩溃：释放租约，让下一轮可安全恢复（不直接改业务结果）。

    P4-M26：传入 `fencing_token` 时先校验执行权 —— 租约已被其它 Worker 接管则不再释放，
    避免崩溃 Worker 破坏新执行者的租约（并发恢复不得出现两个有效执行者）。
    """
    with SessionLocal() as db:
        run = db.get(GrowthAutomationRun, run_id)
        if run is None or run.status in state.TERMINAL_STATUSES:
            return
        if run.status in state.MANUAL_STATUSES:
            return
        if fencing_token is not None and int(run.fencing_token or 0) != int(fencing_token):
            logger.info("运行实例 %s 执行权已被接管，跳过崩溃释放", run_id)
            return
        run.lease_token = None
        run.lease_expires_at = None
        record_history(
            db, run, action="crash", from_status=run.status, to_status=run.status,
            actor=WORKER_ACTOR, note=f"Worker 崩溃：{message[:500]}",
            payload={"fencing_token": int(run.fencing_token or 0)},
        )
        db.commit()


# ============================================================
# 人工接管
# ============================================================

def manual_retry(
    db: Session, run_id: uuid.UUID, actor: str, reason: str
) -> dict[str, Any]:
    """人工授权重试：仅 `failed` / `manual_review` 可回到 pending，保留完整历史。"""
    run = db.get(GrowthAutomationRun, run_id)
    if run is None:
        raise actions.ActionError("RUN_NOT_FOUND", "运行实例不存在", retryable=False)
    if run.status not in ("failed", "manual_review"):
        raise actions.ActionError(
            "RUN_NOT_RETRYABLE",
            f"运行实例状态 {run.status} 不允许人工重试（仅 failed / manual_review）",
            retryable=False, failure_class="validation",
        )
    transition(
        db, run, "pending", action="manual_retry", actor=actor,
        note=reason, payload={"reason": reason},
    )
    run.retry_count = 0
    run.failure_reason = None
    run.failure_class = None
    run.manual_review_by = None
    run.manual_review_at = None
    run.manual_review_reason = None
    run.finished_at = None
    _release_lease(run)
    db.commit()
    return {"run_id": str(run_id), "status": run.status}
