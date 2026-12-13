"""P1-10E-R1-H6：Worker Run 生命周期 fencing。

背景：H5 已保证"受保护业务提交 ↔ claim 轮换"共用 AgentRun 行锁，但
orchestrator 在收尾阶段对 AgentRun 自身的写入（status / results /
error_detail / finished_at / started_at / steps）没有重新验证 Worker Claim，
也没有加行锁。旧 Worker 的 claim 被新 Worker 轮换后，仍可能在收尾时覆盖
新 Worker 的状态或执行结果。

本模块是 AgentRun 生命周期的唯一可信写入入口：
  - 每次写入都要求可信 ToolExecutionContext 携带已签发的 WorkerClaimProof；
  - 每次写入都在同一事务内先对 AgentRun 行加 `FOR UPDATE`（与 H5 的
    claim 轮换 / 受保护提交使用同一把锁），再重新验证当前 claim；
  - 校验通过后才允许写入，锁持有到该事务 commit/rollback；
  - 旧 Worker / 失效 claim / 已取消 / 已结束的 run 一律拒绝写入。

状态转换（H6-04）：
  queued   → running      （H6-01 正常开始；仅当前有效 claim）
  running  → running      （接管后由新 claim 重入，旧 claim 会被 claim 校验拒绝）
  running  → succeeded    （H6-02 正常结束）
  running  → partial      （H6-02 正常结束，部分步骤失败）
  running  → failed       （H6-03 异常结束；仅当前有效 claim）
  queued/running → cancelled（取消由外部事务写入，生命周期入口不得复活）
  succeeded/partial/failed/cancelled → 任何状态：拒绝

安全边界：本模块不能防御"同进程任意代码执行"（可读取私有签发令牌），
该边界在 H6 报告中说明。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.auth.tool_context import ToolExecutionContext, trust_level
from app.auth.worker_claim import WorkerClaimProof, validate_worker_claim
from app.db.session import SessionLocal
from app.models import AgentRun

logger = logging.getLogger("auth.run_lifecycle")

# 允许进入 running 的状态（queued 首次开始 / running 由接管 claim 重入）
_BEGIN_STATUSES = frozenset({"queued", "running"})
# 终态：任何生命周期写入都不得使其复活或回退
_TERMINAL_STATUSES = frozenset({"succeeded", "partial", "failed", "cancelled"})
# 正常结束允许写入的目标状态
_COMPLETION_STATUSES = frozenset({"succeeded", "partial"})
_RUNNING = "running"


class RunLifecycleDenied(PermissionError):
    """生命周期写入被拒绝：claim 失效 / 状态不允许 / 上下文不可信。"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _proof_for(context: object) -> WorkerClaimProof:
    """从可信执行上下文取出并复核 Worker Claim 绑定（不查库）。"""
    if not isinstance(context, ToolExecutionContext):
        raise RunLifecycleDenied("生命周期写入缺少可信 ToolExecutionContext")
    if trust_level(context) != "production":
        raise RunLifecycleDenied("生命周期写入只接受服务端签发的生产上下文")
    proof = context.worker_claim
    if not isinstance(proof, WorkerClaimProof):
        raise RunLifecycleDenied("生命周期写入缺少 Worker Claim 证明")
    if context.originating_run_id != proof.run_id:
        raise RunLifecycleDenied("执行上下文与 Worker Claim 的 run 绑定不一致")
    if context.job_id != proof.job_id:
        raise RunLifecycleDenied("执行上下文与 Worker Claim 的 job 绑定不一致")
    if context.fencing_token != proof.claim_token:
        raise RunLifecycleDenied("执行上下文的 fencing token 与 Worker Claim 不一致")
    return proof


def _locked_run(db: Session, run_id: uuid.UUID) -> AgentRun:
    """锁定 AgentRun 行并读取数据库当前值。

    与 claim 轮换 / 受保护提交使用同一行锁。`populate_existing=True` 只在
    本模块的短事务 Session 内使用：该 Session 不承载其它业务待提交写入，
    因此刷新实体不会丢弃任何合法写入，同时保证拿到的是数据库当前状态。
    """
    run = db.execute(
        select(AgentRun)
        .where(AgentRun.id == run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if run is None:
        raise RunLifecycleDenied("Worker Claim 绑定的 AgentRun 不存在")
    return run


def _apply(context: object, action: Callable[[Session, AgentRun], object], *,
           db: Session | None = None):
    """统一执行：验证 claim → 锁行 → 复核 claim → 执行写入 → 提交。

    db 由调用方提供时（同一事务内组合写入）不提交，锁与写入由调用方
    commit/rollback 收口；任何异常都不会留下部分状态。
    """
    proof = _proof_for(context)
    if db is not None:
        # 先把调用方事务内已发生的写入落到同一事务（不提交），避免随后的
        # 刷新读取丢弃本事务的合法状态推进；回滚仍会整体撤销。
        db.flush()
        run = _locked_run(db, proof.run_id)
        state = validate_worker_claim(proof, db=db, require_active=False)
        if state["run_id"] != run.id or state["brand_id"] != run.brand_id:
            raise RunLifecycleDenied("Worker Claim 与 AgentRun 绑定不一致")
        return action(db, run)

    with SessionLocal() as session:
        run = _locked_run(session, proof.run_id)
        state = validate_worker_claim(proof, db=session, require_active=False)
        if state["run_id"] != run.id or state["brand_id"] != run.brand_id:
            raise RunLifecycleDenied("Worker Claim 与 AgentRun 绑定不一致")
        result = action(session, run)
        session.commit()
        return result


def begin_run(context: object, *, db: Session | None = None) -> dict:
    """H6-01：正常开始执行。只有当前有效 claim 能把 queued 推进到 running。"""
    def _action(_session: Session, run: AgentRun) -> dict:
        if run.status in _TERMINAL_STATUSES:
            raise RunLifecycleDenied(
                f"AgentRun 已处于终态 {run.status}，不得重新进入 running"
            )
        if run.status not in _BEGIN_STATUSES:
            raise RunLifecycleDenied(f"AgentRun 状态 {run.status} 不允许进入 running")
        run.status = _RUNNING
        if run.started_at is None:
            run.started_at = _now()
        return {"run_id": run.id, "status": _RUNNING, "started_at": run.started_at}

    return _apply(context, _action, db=db)


def append_step(context: object, step: dict, *, db: Session | None = None) -> list:
    """受 fencing 保护的执行步骤追加（与 results/status 同属生命周期数据）。"""
    def _action(_session: Session, run: AgentRun) -> list:
        if run.status != _RUNNING:
            raise RunLifecycleDenied(
                f"AgentRun 状态 {run.status} 不允许写入执行步骤"
            )
        steps = list(run.steps or [])
        steps.append(dict(step))
        run.steps = steps
        flag_modified(run, "steps")
        return steps

    return _apply(context, _action, db=db)


def complete_run(context: object, *, results_patch: dict, status: str,
                 db: Session | None = None) -> dict:
    """H6-02：正常结束。只有当前有效 claim 能写入最终结果与终态。"""
    if status not in _COMPLETION_STATUSES:
        raise ValueError(f"非法的完成状态: {status}")

    def _action(_session: Session, run: AgentRun) -> dict:
        if run.status != _RUNNING:
            raise RunLifecycleDenied(
                f"AgentRun 状态 {run.status} 不允许由 Worker 提交完成状态"
            )
        results = dict(run.results or {})
        results.update(results_patch or {})
        run.results = results
        flag_modified(run, "results")
        run.status = status
        run.finished_at = _now()
        return {
            "run_id": run.id, "status": status,
            "finished_at": run.finished_at, "results": results,
        }

    return _apply(context, _action, db=db)


def fail_run(context: object, *, error_detail: str,
             db: Session | None = None) -> bool:
    """H6-03：异常结束。旧/失效 claim 只能记录日志，不得覆盖当前状态。

    返回 True 表示失败状态已写入；False 表示 claim 已失效或 run 已不在
    running（已被接管 / 已取消 / 已结束），调用方只能继续抛出原异常。
    """
    def _action(_session: Session, run: AgentRun) -> bool:
        if run.status != _RUNNING:
            raise RunLifecycleDenied(
                f"AgentRun 状态 {run.status} 不允许写入失败状态"
            )
        run.status = "failed"
        run.error_detail = (error_detail or "")[:500]
        run.finished_at = _now()
        return True

    try:
        _apply(context, _action, db=db)
    except PermissionError as exc:
        logger.warning(
            "拒绝旧/失效 Worker Claim 的异常收尾写入，保留当前 AgentRun 状态: %s", exc
        )
        return False
    return True
