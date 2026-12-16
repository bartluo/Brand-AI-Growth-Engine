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
    """
    from app.models.growth_execution import GrowthExecutionPlan, GrowthExecutionTask

    raw = rule_snapshot.get("preconditions")
    if raw is None:
        single = rule_snapshot.get("precondition") or {}
        raw = [single] if single else []
    if isinstance(raw, dict):
        raw = [raw]

    detail: dict[str, Any] = {"checked": [], "unsatisfied": []}

    def wait(reason: str, extra: dict[str, Any]) -> tuple[bool, str, dict[str, Any]]:
        detail["unsatisfied"].append(extra)
        return False, reason, detail

    for item in raw:
        if isinstance(item, str):
            ptype, config = item, {}
        elif isinstance(item, dict):
            ptype = item.get("type", "")
            config = dict(item.get("config") or item)
            config.pop("type", None)
        else:
            ptype, config = "", {}
        detail["checked"].append(ptype)

        if ptype in ("dependency_satisfied", "dependencies_completed"):
            unsatisfied = _unsatisfied_dependencies(db, run)
            if unsatisfied:
                return wait(
                    f"等待依赖完成：{len(unsatisfied)} 个依赖运行实例未成功",
                    {"type": ptype, "run_ids": [str(r) for r in unsatisfied]},
                )

        elif ptype == "task_completed":
            task_id = config.get("task_id") or config.get("execution_task_id")
            if task_id:
                task = db.get(GrowthExecutionTask, uuid.UUID(str(task_id)))
                if task is None or task.status != "completed":
                    return wait(
                        f"等待任务完成：{task_id}",
                        {"type": ptype, "task_id": str(task_id)},
                    )

        elif ptype in ("all_tasks_completed", "no_blocked_tasks"):
            plan_id = config.get("execution_plan_id") or run.execution_plan_id
            if not plan_id:
                continue
            plan = db.get(GrowthExecutionPlan, uuid.UUID(str(plan_id)))
            if plan is None:
                return wait(f"执行计划不存在：{plan_id}", {"type": ptype, "plan_id": str(plan_id)})
            tasks = db.scalars(
                select(GrowthExecutionTask).where(
                    GrowthExecutionTask.execution_plan_id == plan.id
                )
            ).all()
            if ptype == "no_blocked_tasks":
                blocked = [str(t.id) for t in tasks if t.status == "blocked"]
                if blocked:
                    return wait(
                        f"存在阻塞任务：{', '.join(blocked)}",
                        {"type": ptype, "task_ids": blocked},
                    )
            else:
                incomplete = [
                    str(t.id) for t in tasks
                    if t.status not in ("completed", "cancelled")
                ]
                if incomplete or not tasks:
                    return wait(
                        f"等待计划内任务完成：{len(incomplete)} 个未完成",
                        {"type": ptype, "task_ids": incomplete},
                    )

        # 未知前置条件类型：保守处理为不满足（防止绕过检查）
        else:
            return wait(f"未知前置条件类型：{ptype}", {"type": ptype, "error": "未知前置条件类型"})

    return True, "", detail


def _unsatisfied_dependencies(
    db: Session, run: GrowthAutomationRun
) -> list[uuid.UUID]:
    deps = db.scalars(
        select(GrowthAutomationDependency).where(
            GrowthAutomationDependency.run_id == run.id
        )
    ).all()
    unsatisfied: list[uuid.UUID] = []
    for dep in deps:
        dep_run = db.get(GrowthAutomationRun, dep.depends_on_run_id)
        if dep_run is None or dep_run.status != "succeeded":
            unsatisfied.append(dep.depends_on_run_id)
    return unsatisfied


# ============================================================
# 领取
# ============================================================

def claim_runs(limit: int = RUN_CLAIM_LIMIT) -> list[uuid.UUID]:
    """领取可执行运行实例（pending + 租约过期 running + 可恢复 waiting）。

    - 跳过 `manual_review`（人工控制状态，自动 Worker 不得抢占）
    - 使用 `FOR UPDATE SKIP LOCKED` 防并发重复领取
    - 领取即提交，写入租约，后续执行在独立事务中进行
    """
    now = _now()
    deadline = _lease_deadline()
    with SessionLocal() as db:
        rows = db.execute(
            select(GrowthAutomationRun)
            .where(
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
            )
            .order_by(GrowthAutomationRun.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).scalars().all()

        claimed: list[uuid.UUID] = []
        for run in rows:
            # 暂停控制必须在领取阶段就生效：已暂停实例不得被领取
            paused, _ = pause_state(db, run)
            if paused:
                continue
            run.lease_token = uuid.uuid4().hex
            run.lease_expires_at = now + timedelta(seconds=RUN_LEASE_SECONDS)
            if run.status == "running":
                # 租约过期回收：回到 evaluating 由执行流程重判
                run.status = "evaluating"
                record_history(
                    db, run, action="lease_recovered", from_status="running",
                    to_status="evaluating", actor=WORKER_ACTOR,
                    note="运行租约过期，回收后重新评估",
                )
            elif run.status == "waiting":
                run.status = "evaluating"
                record_history(
                    db, run, action="recheck", from_status="waiting",
                    to_status="evaluating", actor=WORKER_ACTOR,
                    note="等待中的运行实例重新评估前置条件",
                )
            claimed.append(run.id)
        db.commit()
    return claimed


# ============================================================
# 执行
# ============================================================

def execute_run(db: Session, run_id: uuid.UUID, lease_token: str | None = None) -> dict[str, Any]:
    """执行单个运行实例（一个独立事务内完成评估 + 动作 + 回执 + 状态）。"""
    run = db.get(GrowthAutomationRun, run_id)
    if run is None:
        return {"run_id": str(run_id), "result": "not_found"}
    if lease_token and run.lease_token and run.lease_token != lease_token:
        # 租约已被其他 Worker 接管，放弃本次执行（防并发重复执行）
        return {"run_id": str(run_id), "result": "lease_lost"}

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
        db.commit()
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
        db.commit()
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
        db.commit()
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
        db.commit()
        return {"run_id": str(run_id), "result": "waiting", "reason": exc.reason}
    except actions.ActionError as exc:
        actions.record_failure_receipt(db, run, action_type, params, exc)
        outcome = _handle_action_error(db, run, exc)
        db.commit()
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
        db.commit()
        return {"run_id": str(run_id), "result": "manual_review"}

    transition(
        db, run, "succeeded", action="succeeded", note="动作执行成功",
        payload={"action_type": action_type},
    )
    _release_lease(run)
    db.commit()
    return {"run_id": str(run_id), "result": "succeeded"}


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
    """ARQ 周期任务（阶段二）：领取并执行运行实例。"""
    claimed = claim_runs()
    results: dict[str, int] = {}
    for run_id in claimed:
        try:
            with SessionLocal() as db:
                run = db.get(GrowthAutomationRun, run_id)
                lease = run.lease_token if run is not None else None
                outcome = execute_run(db, run_id, lease)
            key = outcome.get("result", "unknown")
            results[key] = results.get(key, 0) + 1
        except Exception as exc:
            logger.exception("运行实例 %s 执行异常", run_id)
            _mark_run_crash(run_id, str(exc))
            results["crashed"] = results.get("crashed", 0) + 1
    return {"claimed": len(claimed), "results": results}


def _mark_run_crash(run_id: uuid.UUID, message: str) -> None:
    """执行进程崩溃：释放租约，让下一轮可安全恢复（不直接改业务结果）。"""
    with SessionLocal() as db:
        run = db.get(GrowthAutomationRun, run_id)
        if run is None or run.status in state.TERMINAL_STATUSES:
            return
        if run.status in state.MANUAL_STATUSES:
            return
        run.lease_token = None
        run.lease_expires_at = None
        record_history(
            db, run, action="crash", from_status=run.status, to_status=run.status,
            actor=WORKER_ACTOR, note=f"Worker 崩溃：{message[:500]}",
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
