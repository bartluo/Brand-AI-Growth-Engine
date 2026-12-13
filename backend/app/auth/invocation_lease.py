"""P1-10E-R1-H4：Invocation Lease（工具执行租约）。

解决 authorize_tool() 的 Worker Claim 行锁在 IMPL 执行前释放所产生的
Authorization-to-Execution TOCTOU 窗口。租约不新增数据库表或迁移，复用
AgentRun.results JSONB，在短事务内用行锁原子登记/释放；完整 IMPL 执行期间
不持有数据库行锁。

租约绑定 AgentRun / claim_token / job_id / invocation_id / tool_name / 主体 /
签发时间与有效期。claim 轮换、run 结束、租约过期或主体撤销后，旧 invocation
不得提交受保护的数据库写入（由 Session.before_commit 统一拦截）。

P1-10E-R1-H5（提交原子性收口）：
  - checkpoint_invocation() 在业务 Session 内对 AgentRun 加 `FOR UPDATE`，
    锁持有到该事务 commit/rollback，消除"检查通过后 claim 被轮换仍提交"的窗口；
  - claim 轮换（rotate_claim_transaction）使用同一 AgentRun 行锁；
  - 主体校验（ApiKey/User）同样加行锁，锁顺序固定为 AgentRun → 主体行；
  - 加锁读取统一使用列级 SELECT（不经过 ORM identity map），因此既不会读到
    缓存旧值，也不会刷新/丢弃本事务中尚未 flush 的合法写入；
  - 不再暴露公开的无参暂停入口，提交保护只允许在 claim 轮换事务内暂停。
"""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterator

from sqlalchemy import event, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.auth.tool_context import ToolExecutionContext, trust_level
from app.auth.worker_claim import (
    _ISSUER_TOKEN,
    WorkerClaimProof,
    validate_worker_claim,
)
from app.db.session import SessionLocal
from app.models import AgentRun, ApiKey, User

INVOCATION_TTL_SECONDS = 600
INVOCATION_HISTORY_LIMIT = 32

_ACTIVE_KEY = "active_invocation"
_HISTORY_KEY = "invocation_history"
_ACTIVE_RUN_STATUSES = frozenset({"queued", "running"})
_ACTIVE_INVOCATIONS: ContextVar[tuple["InvocationLease", ...]] = ContextVar(
    "p1_10e_r1_h4_active_invocations", default=()
)


@dataclass(frozen=True, slots=True)
class InvocationLease:
    """一次 call_tool 顶层执行绑定的短期租约。"""

    invocation_id: uuid.UUID
    run_id: uuid.UUID
    claim_token: str
    job_id: str
    tool_name: str
    context: ToolExecutionContext
    issued_at: datetime
    expires_at: datetime


def _as_uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat()


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def current_invocation() -> InvocationLease | None:
    active = _ACTIVE_INVOCATIONS.get()
    return active[-1] if active else None


@contextmanager
def _suspended_commit_guard() -> Iterator[None]:
    """模块私有：仅在 rotate_claim_transaction() 内部临时暂停提交保护。

    P1-10E-R1-H5：不再对外暴露无参 context manager，普通业务代码无法直接
    暂停提交保护；暂停范围严格等于一次 claim 轮换事务，异常/取消均恢复。
    """
    token = _ACTIVE_INVOCATIONS.set(())
    try:
        yield
    finally:
        _ACTIVE_INVOCATIONS.reset(token)


def rotate_claim_transaction(run_id: uuid.UUID | str, mutate, *,
                             _issuer: object) -> dict:
    """可信 Worker claim 轮换事务入口（唯一允许暂停提交保护的位置）。

    设计约束（H5-03）：
      - 必须持有 worker_claim 的私有签发令牌 `_issuer`，普通业务代码无法构造；
      - 事务内先对 AgentRun 行加 `FOR UPDATE`，与受保护提交共用同一把锁，
        保证"提交 ↔ claim 轮换"串行；
      - 回调只接收 results dict（纯数据），拿不到 Session，无法借暂停窗口
        写入其它业务表；
      - 暂停范围 = 本次轮换事务本身，异常/取消由 finally 恢复原上下文。
    """
    if _issuer is not _ISSUER_TOKEN:
        raise PermissionError("claim 轮换事务只能由可信 Worker 领取路径调用")
    resolved = run_id if isinstance(run_id, uuid.UUID) else _as_uuid(run_id)
    if resolved is None:
        raise PermissionError("claim 轮换缺少合法 AgentRun ID")
    with _suspended_commit_guard():
        with SessionLocal() as db:
            run = db.execute(
                select(AgentRun)
                .where(AgentRun.id == resolved)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).scalar_one_or_none()
            if run is None:
                raise PermissionError("AgentRun 不存在，拒绝执行")
            results = dict(run.results or {})
            mutate(results)
            run.results = results
            flag_modified(run, "results")
            db.commit()
            return results


@contextmanager
def invocation_scope(lease: InvocationLease | None) -> Iterator[None]:
    previous = _ACTIVE_INVOCATIONS.get()
    token = _ACTIVE_INVOCATIONS.set(previous if lease is None else previous + (lease,))
    try:
        yield
    finally:
        _ACTIVE_INVOCATIONS.reset(token)


def _history_record(record: dict, *, status: str, reason: str | None,
                    finished_at: datetime) -> dict:
    result = dict(record)
    result["status"] = status
    result["finished_at"] = _iso(finished_at)
    if reason:
        result["reason"] = reason
    return result


def _append_history(results: dict, record: dict) -> None:
    history = list(results.get(_HISTORY_KEY) or [])
    history.append(record)
    results[_HISTORY_KEY] = history[-INVOCATION_HISTORY_LIMIT:]


def _retire_active(results: dict, *, status: str, reason: str | None,
                   finished_at: datetime) -> None:
    active = results.get(_ACTIVE_KEY)
    if not isinstance(active, dict):
        return
    _append_history(
        results,
        _history_record(active, status=status, reason=reason, finished_at=finished_at),
    )
    results.pop(_ACTIVE_KEY, None)


def mark_invocation_invalidated(results: dict, *, reason: str,
                                at: datetime | None = None) -> None:
    """Worker 新 claim 轮换时调用：作废旧 invocation，允许新 claim 启动新调用。"""
    _retire_active(
        results, status="invalidated", reason=reason, finished_at=at or _now()
    )


def _lock_principal_row(db: Session, model, row_id: uuid.UUID, columns: tuple):
    """锁定主体行并读取数据库当前值（H5-02）。

    使用列级 `SELECT ... FOR UPDATE`：锁由本 Session 的事务持有到 commit/rollback，
    且完全不经过 SQLAlchemy identity map（既不返回缓存的旧对象，也不刷新/丢弃
    本事务中尚未 flush 的写入 —— SessionLocal 配置为 autoflush=False）。

    锁顺序固定为 AgentRun → ApiKey/User：所有受保护路径都先锁 AgentRun，
    撤销/禁用事务只写主体行本身，不反向获取 AgentRun 锁，因此无环、无死锁。
    """
    return db.execute(
        select(*columns).where(model.id == row_id).with_for_update()
    ).one_or_none()


def _verify_principal(context: ToolExecutionContext, db: Session) -> None:
    if context.auth_type == "api_key":
        key_id = _as_uuid(context.api_key_id or context.actor_id)
        row = (
            _lock_principal_row(
                db, ApiKey, key_id,
                (ApiKey.status, ApiKey.revoked_at, ApiKey.expires_at),
            )
            if key_id is not None else None
        )
        if row is None or getattr(row, "status", "active") != "active":
            raise PermissionError("API Key 已失效")
        now = _now()
        revoked_at = getattr(row, "revoked_at", None)
        expires_at = getattr(row, "expires_at", None)
        if revoked_at is not None or (expires_at is not None and expires_at <= now):
            raise PermissionError("API Key 已撤销或过期")
        return
    if context.auth_type == "jwt":
        user_id = _as_uuid(context.actor_id)
        row = (
            _lock_principal_row(db, User, user_id, (User.status,))
            if user_id is not None else None
        )
        if row is None or getattr(row, "status", "active") != "active":
            raise PermissionError("JWT 主体已失效")
        return
    raise PermissionError(f"未知 auth_type={context.auth_type}")


def _verify_claim_context_binding(context: ToolExecutionContext, proof: WorkerClaimProof) -> None:
    if context.execution_source == "http":
        raise PermissionError("HTTP 上下文不得携带 Worker Claim 证明")
    if context.originating_run_id != proof.run_id:
        raise PermissionError("Worker Claim 与上下文 run 绑定不一致")
    if context.job_id != proof.job_id:
        raise PermissionError("Worker Claim 与上下文 job 绑定不一致")
    if context.fencing_token != proof.claim_token:
        raise PermissionError("fencing token 与 AgentRun 绑定不一致")
    if context.auth_type != proof.subject_type or context.actor_id != proof.subject_id:
        raise PermissionError("Worker Claim 与上下文主体绑定不一致")


def activate_invocation(context: ToolExecutionContext, *, tool: str,
                        invocation_id: uuid.UUID | str | None = None,
                        brand_id: uuid.UUID | None = None) -> InvocationLease | None:
    """授权通过后短事务登记 invocation；非 Worker 可信上下文不需要租约。"""
    proof = context.worker_claim
    if proof is None:
        return None
    if trust_level(context) != "production":
        return None

    existing = current_invocation()
    if existing is not None:
        if existing.context is not context or existing.run_id != proof.run_id:
            raise PermissionError("嵌套工具调用不得切换 invocation 身份")
        return existing

    resolved_id = invocation_id if isinstance(invocation_id, uuid.UUID) else _as_uuid(invocation_id)
    if invocation_id is not None and resolved_id is None:
        raise PermissionError("invocation_id 非法，拒绝执行")
    resolved_id = resolved_id or uuid.uuid4()
    if not context.is_valid_at():
        raise PermissionError("执行上下文已过期或时间异常")

    _verify_claim_context_binding(context, proof)
    issued = _now()
    expires = issued + timedelta(seconds=INVOCATION_TTL_SECONDS)

    with SessionLocal() as db:
        state = validate_worker_claim(proof, db=db)
        if state["run_id"] != proof.run_id:
            raise PermissionError("Worker Claim 绑定的 run 不一致")
        run = db.get(AgentRun, proof.run_id)
        if run is None:
            raise PermissionError("绑定的 AgentRun 不存在")
        if brand_id is not None and run.brand_id != brand_id:
            raise PermissionError("invocation 目标品牌与 AgentRun 不一致")
        if run.status not in _ACTIVE_RUN_STATUSES:
            raise PermissionError("AgentRun 已结束或状态无效")
        _verify_principal(context, db)

        results = dict(run.results or {})
        active = results.get(_ACTIVE_KEY)
        if isinstance(active, dict) and active.get("status") == "running":
            active_expiry = _parse_iso(active.get("expires_at"))
            if active_expiry is None or active_expiry > issued:
                raise PermissionError("同一 AgentRun 已有执行中的 invocation")
            _retire_active(
                results, status="expired", reason="lease_expired", finished_at=issued
            )

        for record in results.get(_HISTORY_KEY) or []:
            if isinstance(record, dict) and str(record.get("invocation_id")) == str(resolved_id):
                raise PermissionError("invocation 已结束，禁止重放")

        results[_ACTIVE_KEY] = {
            "invocation_id": str(resolved_id),
            "run_id": str(proof.run_id),
            "claim_token": proof.claim_token,
            "job_id": proof.job_id,
            "tool_name": tool,
            "actor_type": context.actor_type,
            "actor_id": context.actor_id or "",
            "auth_type": context.auth_type,
            "api_key_id": str(context.api_key_id or ""),
            "issued_at": _iso(issued),
            "expires_at": _iso(expires),
            "status": "running",
        }
        run.results = results
        flag_modified(run, "results")
        db.commit()

    return InvocationLease(
        invocation_id=resolved_id,
        run_id=proof.run_id,
        claim_token=proof.claim_token,
        job_id=proof.job_id,
        tool_name=tool,
        context=context,
        issued_at=issued,
        expires_at=expires,
    )


def checkpoint_invocation(lease: InvocationLease | None = None,
                          *, db: Session | None = None) -> None:
    """受保护提交前重新验证租约、claim、run 状态与主体状态。"""
    lease = lease or current_invocation()
    if lease is None:
        return
    now = _now()
    if not lease.context.is_valid_at(now):
        raise PermissionError("执行上下文已过期或时间异常")
    if lease.expires_at <= now:
        raise PermissionError("invocation 租约已过期")

    def _check(session: Session) -> None:
        # 1) AgentRun 行锁：与 claim 轮换使用同一把锁，且由本 Session 的事务持有，
        #    直到真正 commit/rollback；列级加锁读取直接读数据库当前 claim，
        #    不复用 identity map 中可能缓存的旧状态。
        state = validate_worker_claim(lease.context.worker_claim, db=session)
        # 2) 主体行锁（锁顺序：AgentRun → ApiKey/User）。
        _verify_principal(lease.context, session)
        # 3) 在同一已加锁事务内复核 invocation 租约记录。
        results = dict(state.get("results") or {})
        active = results.get(_ACTIVE_KEY)
        if not isinstance(active, dict):
            raise PermissionError("invocation 租约已释放")
        if str(active.get("invocation_id")) != str(lease.invocation_id):
            raise PermissionError("invocation 租约已被替换")
        if active.get("status") != "running":
            raise PermissionError("invocation 租约已失效")
        expiry = _parse_iso(active.get("expires_at"))
        if expiry is None or expiry <= now:
            raise PermissionError("invocation 租约已过期")
        if str(active.get("claim_token")) != lease.claim_token:
            raise PermissionError("invocation claim 已轮换")

    if db is not None:
        _check(db)
        return
    with SessionLocal() as session:
        _check(session)


def release_invocation(lease: InvocationLease | None, *, outcome: str) -> None:
    """正常结束/异常结束后释放租约；崩溃残留由 activate_invocation 按 TTL 回收。"""
    if lease is None:
        return
    finished = _now()
    with SessionLocal() as db:
        run = db.execute(
            select(AgentRun)
            .where(AgentRun.id == lease.run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if run is None:
            return
        results = dict(run.results or {})
        active = results.get(_ACTIVE_KEY)
        if isinstance(active, dict) and str(active.get("invocation_id")) == str(lease.invocation_id):
            _retire_active(
                results,
                status="completed" if outcome == "completed" else "failed",
                reason=None,
                finished_at=finished,
            )
            run.results = results
            flag_modified(run, "results")
            db.commit()


@event.listens_for(Session, "before_commit")
def _guard_protected_writes(session: Session) -> None:
    current = current_invocation()
    if current is None:
        return
    checkpoint_invocation(current, db=session)
