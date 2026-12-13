"""P1-10E-R1-H3：Worker Claim Provenance（Worker 领取证明）。

术语区分（禁止混用）：
  - 排队期望 token：入队时写入 AgentRun.results["fencing_token"] 的 job_id，
    只表示"任务已排队"，不代表任务已被领取；
  - claim_token：Worker 在签名任务校验通过、AgentRun 行锁内原子轮换后写入的
    `f"{job_id}:{uuid4()}"`，只有它代表"任务已被领取"；
  - 上下文 fencing_token：必须等于当前 claim_token；
  - 本证明：把 AgentRun / job_id / claim_token / 主体类型 / 主体 ID / 任务来源 /
    领取时间 / 有效期用专用 HMAC 密钥签名，作为"确实完成过真实领取"的可验证凭据。

安全边界：
  - 签发入口是模块私有的领取回执（WorkerClaimReceipt），不接收裸字符串；
  - 签发前必须重新查库确认 AgentRun 已处于同一 claim 状态，未领取任务、伪造参数都无法签发；
  - 普通 HTTP 请求、普通业务调用方无法凭 run_id / job_id / claim_token 字符串构造有效证明；
  - 证明可被授权服务独立验证：签名 + 有效期 + 数据库当前 claim 三者一致才通过；
  - 本模块无法防御"同进程任意代码执行"（可读取密钥或私有回执），该边界在报告中说明。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.config import settings
from app.db.session import SessionLocal

WORKER_CLAIM_TTL_SECONDS = 1800
# 专用密钥派生上下文：与队列任务签名密钥做用途分离（同一根密钥，不同派生域）。
_CLAIM_KEY_CONTEXT = b"worker-claim-provenance-v1"
_SUBJECT_SOURCES = {"jwt": "user", "api_key": "api_key"}
_ACTIVE_RUN_STATUSES = frozenset({"queued", "running"})
_SEALED = object()
_UNSEALED = object()
_ISSUER_TOKEN = object()


@dataclass(frozen=True, slots=True)
class WorkerClaimProof:
    """不可变的 Worker 领取证明；只有私有领取回执能签发。"""

    run_id: uuid.UUID
    job_id: str
    claim_token: str
    subject_type: str
    subject_id: str
    source: str
    claimed_at: datetime
    expires_at: datetime
    signature: str = field(default="", repr=False)
    _sealed: object = field(default=_UNSEALED, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class WorkerClaimReceipt:
    """原子领取回执：只由 queue 的真实领取路径用私有签发令牌构造。"""

    run_id: uuid.UUID
    job_id: str
    claim_token: str
    subject_type: str
    subject_id: str
    source: str
    claimed_at: datetime
    _issuer: object = field(default=None, repr=False, compare=False)


def _as_uuid(value: object) -> uuid.UUID | None:
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat()


def _signing_key() -> bytes:
    secret = getattr(settings, "queue_job_signing_secret", "") or ""
    if not secret:
        raise PermissionError("Worker Claim 签名密钥未配置，拒绝签发或验证")
    return hmac.new(secret.encode("utf-8"), _CLAIM_KEY_CONTEXT, hashlib.sha256).digest()


def _canonical(proof: WorkerClaimProof) -> str:
    return json.dumps(
        {
            "run_id": str(proof.run_id),
            "job_id": proof.job_id,
            "claim_token": proof.claim_token,
            "subject_type": proof.subject_type,
            "subject_id": proof.subject_id,
            "source": proof.source,
            "claimed_at": _iso(proof.claimed_at),
            "expires_at": _iso(proof.expires_at),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _sign(proof: WorkerClaimProof) -> str:
    return hmac.new(
        _signing_key(), _canonical(proof).encode("utf-8"), hashlib.sha256
    ).hexdigest()


def is_rotated_claim_token(job_id: object, claim_token: object) -> bool:
    """claim_token 必须是领取后轮换的新值，原始 job_id 不得充当 claim_token。"""
    job = str(job_id or "")
    token = str(claim_token or "")
    return bool(job) and token != job and token.startswith(f"{job}:")


def _verify_claim_fields(proof: object) -> None:
    if not isinstance(proof, WorkerClaimProof):
        raise PermissionError("Worker Claim 证明类型非法")
    if getattr(proof, "_sealed", None) is not _SEALED:
        raise PermissionError("Worker Claim 证明未经领取流程签发")
    if proof.subject_type not in _SUBJECT_SOURCES:
        raise PermissionError(f"Worker Claim 主体类型非法: {proof.subject_type}")
    if _SUBJECT_SOURCES[proof.subject_type] != proof.source:
        raise PermissionError("Worker Claim 主体类型与任务来源不一致")
    if not is_rotated_claim_token(proof.job_id, proof.claim_token):
        raise PermissionError("Worker Claim 的 claim_token 不是领取后轮换值")
    signature = proof.signature
    if not isinstance(signature, str) or not signature:
        raise PermissionError("Worker Claim 证明缺少签名")
    if not hmac.compare_digest(signature, _sign(proof)):
        raise PermissionError("Worker Claim 证明签名校验失败")
    expires_at = proof.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        raise PermissionError("Worker Claim 证明已过期")


def _load_state(db, proof: WorkerClaimProof, *, for_update: bool = True,
                require_active: bool = True) -> dict:
    """读取 AgentRun 当前 claim 状态。

    P1-10E-R1-H5：for_update=True 时用列级 `SELECT ... FOR UPDATE`，
    既加行锁又直接读数据库当前值，完全不经过 SQLAlchemy identity map：
      - 不会返回 identity map 中缓存的旧 claim；
      - 也不会刷新/丢弃本事务中尚未 flush 的合法写入（SessionLocal 为 autoflush=False）；
    锁由传入 Session 的事务持有，直到该事务 commit/rollback。

    P1-10E-R1-H6：require_active=False 只跳过"run 仍处于 queued/running"这一
    状态约束，claim 的身份校验（签名/有效期/run/job/主体/claim_token）完全不变。
    仅供 AgentRun 生命周期入口使用：它需要在 claim 有效时给出更精确的
    状态转换拒绝原因（已取消 / 已完成 / 已失败）。默认仍为严格模式。
    """
    from app.models import AgentRun

    stmt = select(
        AgentRun.id, AgentRun.brand_id, AgentRun.status, AgentRun.results
    ).where(AgentRun.id == proof.run_id)
    if for_update:
        stmt = stmt.with_for_update()
    row = db.execute(stmt).one_or_none()
    if row is None:
        raise PermissionError("Worker Claim 绑定的 AgentRun 不存在")
    results = dict(row.results or {})
    if str(results.get("fencing_token") or "") != proof.claim_token:
        raise PermissionError(
            "fencing token 与 AgentRun 绑定不一致：当前 claim 不一致"
            "（Worker Claim 已被轮换、失效或撤销）"
        )
    if str(results.get("claimed_job_id") or "") != proof.job_id:
        raise PermissionError("claimed_job_id 与 Worker Claim 的 job_id 不一致")
    if str(results.get("claim_issued_at") or "") != _iso(proof.claimed_at):
        raise PermissionError("Worker Claim 的领取时间与 AgentRun 记录不一致")
    subject = results.get("claimed_subject") or {}
    if (
        not isinstance(subject, dict)
        or subject.get("auth_type") != proof.subject_type
        or str(subject.get("subject_id") or "") != proof.subject_id
    ):
        raise PermissionError("Worker Claim 的主体与 AgentRun 当前领取不一致")
    if require_active and row.status not in _ACTIVE_RUN_STATUSES:
        raise PermissionError("Worker Claim 绑定的 AgentRun 已结束或状态无效")
    return {
        "run_id": row.id,
        "brand_id": row.brand_id,
        "status": row.status,
        # H5：返回锁定读取到的当前 results，供提交保护在同一事务内复核租约。
        "results": results,
    }


def load_claim_state(proof: object, *, db=None, require_active: bool = True) -> dict:
    """独立验证入口：签名 + 有效期 + 数据库当前 claim 必须同时一致。"""
    _verify_claim_fields(proof)
    if db is not None:
        return _load_state(db, proof, require_active=require_active)  # type: ignore[arg-type]
    with SessionLocal() as session:
        return _load_state(session, proof, require_active=require_active)  # type: ignore[arg-type]


def validate_worker_claim(proof: object, *, db=None, require_active: bool = True) -> dict:
    """授权服务使用的公开验证入口；任何不一致都抛 PermissionError。"""
    return load_claim_state(proof, db=db, require_active=require_active)


def verify_claim_proof(proof: object) -> None:
    """只验证 HMAC、有效期和不可伪造字段；不查询数据库。"""
    _verify_claim_fields(proof)


def assert_claim_current(proof: object, *, db=None) -> dict:
    """执行期轻量校验：HMAC/TTL + 当前数据库 claim，不加行锁。"""
    _verify_claim_fields(proof)
    if db is not None:
        return _load_state(db, proof, for_update=False)  # type: ignore[arg-type]
    with SessionLocal() as session:
        return _load_state(session, proof, for_update=False)  # type: ignore[arg-type]


def new_worker_claim_receipt(*, run_id: object, job_id: object, claim_token: object,
                             subject_type: str, subject_id: object, source: str,
                             claimed_at: datetime, _issuer: object) -> WorkerClaimReceipt:
    """仅供 Worker 领取路径构造回执；签发令牌是模块私有对象。"""
    if _issuer is not _ISSUER_TOKEN:
        raise PermissionError("Worker Claim 回执只能由真实领取路径构造")
    run_uuid = _as_uuid(run_id)
    if run_uuid is None:
        raise PermissionError("Worker Claim 缺少合法 AgentRun ID")
    if subject_type not in _SUBJECT_SOURCES:
        raise PermissionError(f"Worker Claim 主体类型非法: {subject_type}")
    if _SUBJECT_SOURCES[subject_type] != source:
        raise PermissionError("Worker Claim 主体类型与任务来源不一致")
    if not is_rotated_claim_token(job_id, claim_token):
        raise PermissionError("Worker Claim 的 claim_token 必须是领取后轮换值")
    if claimed_at.tzinfo is None:
        claimed_at = claimed_at.replace(tzinfo=timezone.utc)
    return WorkerClaimReceipt(
        run_id=run_uuid,
        job_id=str(job_id),
        claim_token=str(claim_token),
        subject_type=subject_type,
        subject_id=str(subject_id or ""),
        source=source,
        claimed_at=claimed_at,
        _issuer=_ISSUER_TOKEN,
    )


def seal_worker_claim(receipt: object) -> WorkerClaimProof:
    """把真实领取回执签名为证明；签发前重新查库确认回执与数据库状态一致。"""
    if not isinstance(receipt, WorkerClaimReceipt):
        raise PermissionError("Worker Claim 签发缺少合法领取回执")
    if getattr(receipt, "_issuer", None) is not _ISSUER_TOKEN:
        raise PermissionError("Worker Claim 回执签发令牌非法")
    if not receipt.subject_id:
        raise PermissionError("Worker Claim 缺少主体标识")

    draft = WorkerClaimProof(
        run_id=receipt.run_id,
        job_id=receipt.job_id,
        claim_token=receipt.claim_token,
        subject_type=receipt.subject_type,
        subject_id=receipt.subject_id,
        source=receipt.source,
        claimed_at=receipt.claimed_at,
        expires_at=receipt.claimed_at + timedelta(seconds=WORKER_CLAIM_TTL_SECONDS),
    )
    signed = _replace_proof_for_signing(draft, _sign(draft), _SEALED)
    load_claim_state(signed)
    return signed


def _replace_proof_for_signing(proof: WorkerClaimProof, signature: str,
                               sealed: object) -> WorkerClaimProof:
    """私有签发步骤，不是业务可用的证明派生方法。"""
    return WorkerClaimProof(
        run_id=proof.run_id,
        job_id=proof.job_id,
        claim_token=proof.claim_token,
        subject_type=proof.subject_type,
        subject_id=proof.subject_id,
        source=proof.source,
        claimed_at=proof.claimed_at,
        expires_at=proof.expires_at,
        signature=signature,
        _sealed=sealed,
    )
