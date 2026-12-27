"""P4-M35：可信系统身份（P0-A.2 SignedSystemTaskCredential 的最小实现）。

设计对齐 P0A2_SYSTEM_IDENTITY_DESIGN：
  - Ed25519 非对称签名（弃用 HMAC-SHA256）；
  - 签发方持私钥（KMS/Secret 注入），Worker 只持公钥独立验签；
  - 21 个签名字段 + signature，RFC 8785 JCS 规范化、UTC ISO8601、时钟偏差 ±30s、最大 30 分钟；
  - nonce 单次消费（Redis SETNX + DB 兜底 fail-closed）；
  - 每个 logical_task_id（=jti）单调递增 fencing_version，条件 UPDATE 原子领取 + 5 分钟租约；
  - 8 状态状态机（PENDING/CLAIMED/EXECUTING/SUCCEEDED/FAILED/RETRYABLE/CANCELLED/EXPIRED）；
  - scope 默认拒绝：None/空一律拒绝，all_orgs/all_brands 须显式授权；
  - Worker 执行前验签 + 主体状态 + nonce + fencing + 实体归属 + 授权版本全部一致才执行。

安全边界：
  - 私钥只能由签发方持有，绝不进入 Worker / Router / 业务模块；
  - 身份主体不可由客户端任意字符串决定：签发方是唯一入口，身份来自数据库记录；
  - 系统任务必须可追溯：所有签发/领取/完成写入 system_task_executions 审计。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import SystemIdentity, SystemIdentityKey, SystemTaskExecution

# 状态机终态（不可回退）
TERMINAL_STATES = frozenset({"SUCCEEDED", "FAILED", "CANCELLED", "EXPIRED"})
ACTIVE_STATES = frozenset({"PENDING", "CLAIMED", "EXECUTING", "RETRYABLE"})
MAX_CREDENTIAL_TTL_SECONDS = 1800  # 30 分钟
CLOCK_SKEW_SECONDS = 30
LEASE_SECONDS = 300  # 5 分钟租约

# 签发字段清单（21 个，P0-A.2 §3.5）
SIGNED_FIELDS = (
    "jti", "issuer", "issuer_identity_version", "authorization_version", "key_id",
    "issued_at", "not_before", "expires_at", "nonce", "task_type",
    "entity_type", "entity_id", "operation_scope", "organization_scope",
    "brand_scope", "expected_entity_brand_id", "arq_job_id",
    "correlation_id", "request_id", "audience", "schema_version",
)

_PRIVATE_KEY_ENV = "SYSTEM_IDENTITY_PRIVATE_KEY"
_DEFAULT_AUDIENCE = "bage-workers"
_DEFAULT_SCHEMA = "bage.system-identity/v1"
_ISSUER_TOKEN = object()


class SystemIdentityError(PermissionError):
    """系统身份校验失败（fail-closed）。"""


@dataclass(frozen=True, slots=True)
class SystemCredential:
    """不可变的已签发系统任务凭证（验证后由 Worker 使用）。"""

    jti: str
    issuer: str
    issuer_identity_version: int
    authorization_version: int
    key_id: str
    issued_at: datetime
    not_before: datetime
    expires_at: datetime
    nonce: str
    task_type: str
    entity_type: str
    entity_id: str
    operation_scope: list[str]
    organization_scope: list[str]
    brand_scope: list[str]
    expected_entity_brand_id: uuid.UUID | None
    arq_job_id: str | None
    correlation_id: str
    request_id: str
    audience: str
    schema_version: str
    signature: str = field(default="", repr=False)
    _sealed: object = field(default=None, repr=False, compare=False)


def _iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))  # noqa: FURB162 - 显式兼容 Z 后缀


def _canonical(cred: dict[str, Any]) -> str:
    """RFC 8785 JCS 风格的规范化：排序键、紧凑分隔、固定时间格式。"""
    return json.dumps(
        {k: cred.get(k) for k in SIGNED_FIELDS},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )


# ============================================================
# 密钥管理（签发方侧）
# ============================================================

def generate_signing_keypair() -> tuple[str, str]:
    """生成 Ed25519 密钥对。返回 (base64 私钥, base64 公钥)。"""
    private = Ed25519PrivateKey.generate()
    priv_b64 = base64.b64encode(
        private.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    ).decode("ascii")
    pub_b64 = base64.b64encode(
        private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    ).decode("ascii")
    return priv_b64, pub_b64


def _load_private_key() -> Ed25519PrivateKey:
    priv_b64 = os.getenv(_PRIVATE_KEY_ENV) or getattr(settings, "system_identity_private_key", "")
    if not priv_b64:
        raise SystemIdentityError("系统身份签发私钥未配置，拒绝签发")
    raw = base64.b64decode(priv_b64)
    return Ed25519PrivateKey.from_private_bytes(raw)


def _sign(cred: dict[str, Any]) -> str:
    private = _load_private_key()
    signature = private.sign(_canonical(cred).encode("utf-8"))
    return base64.b64encode(signature).decode("ascii")


# ============================================================
# 签发（唯一入口：数据库身份记录 + 私钥）
# ============================================================

def _scope_from_identity(identity: SystemIdentity) -> tuple[list[str], list[str], list[str]]:
    """从身份记录派生 scope（默认拒绝：None/空 → 空列表 → 校验失败）。"""
    ops = list(identity.allowed_operations or [])
    org_scope: list[str] = []  # 当前仅支持受限品牌集；all_orgs 需显式授权（见设计）
    brand_scope = list(identity.scoped_brand_ids or [])
    return ops, org_scope, brand_scope


def issue_credential(
    *,
    subject: str,
    task_type: str,
    entity_type: str,
    entity_id: str,
    expected_entity_brand_id: uuid.UUID | None,
    operation_scope: list[str],
    organization_scope: list[str] | None = None,
    brand_scope: list[str] | None = None,
    arq_job_id: str | None = None,
    correlation_id: str = "",
    request_id: str = "",
    audience: str | None = None,
    ttl_seconds: int = 300,
    nonce: str | None = None,
) -> tuple[str, SystemCredential]:
    """签发系统任务凭证。

    必须先存在 active 且未撤销的 SystemIdentity 记录（身份不可由任意字符串决定），
    并用该记录当前 identity_version / authorization_version 与授权 scope 签发。
    私钥来自 Secret 环境变量，绝不落库、绝不进 Worker。
    """
    if subject not in ("", None):
        with SessionLocal() as db:
            identity = db.query(SystemIdentity).filter(
                SystemIdentity.subject == subject,
                SystemIdentity.status == "active",
            ).first()
            if identity is None or identity.revoked_at is not None:
                raise SystemIdentityError(f"系统身份 {subject} 不存在或已撤销，拒绝签发")
            if identity.expires_at is not None and identity.expires_at < datetime.now(timezone.utc):
                raise SystemIdentityError(f"系统身份 {subject} 已过期，拒绝签发")
            identity_version = identity.identity_version
            authorization_version = identity.authorization_version
            # 权威 scope 来自身份记录，不信任调用方显式传入的权限
            db_ops, _db_org_scope, db_brand_scope = _scope_from_identity(identity)
            if not db_ops:
                raise SystemIdentityError(f"系统身份 {subject} 无操作权限，拒绝签发")
            requested_ops = set(operation_scope or [])
            if not requested_ops or not requested_ops.issubset(set(db_ops)):
                raise SystemIdentityError("请求操作不在身份授权范围内，拒绝签发")
            # R1-02：expected_entity_brand_id 必须属于身份允许的 brand_scope（若指定）。
            # brand_scope 权威来自身份记录，不信任调用方；调用方不得越过身份品牌范围。
            if expected_entity_brand_id is not None:
                scope_brand_ids = {
                    uuid.UUID(str(b)) for b in db_brand_scope
                }
                if not scope_brand_ids:
                    raise SystemIdentityError(
                        f"系统身份 {subject} 无品牌范围授权，拒绝签发该品牌任务"
                    )
                if expected_entity_brand_id not in scope_brand_ids:
                    raise SystemIdentityError(
                        f"系统身份 {subject} 无权访问品牌 {expected_entity_brand_id}，拒绝签发"
                    )
            # R1-02：organization_scope 不得由调用方任意扩大——权威组织范围来自身份记录，
            # 仅允许调用方声明为身份范围的子集（当前身份仅支持受限品牌集，组织范围恒为空）。
            requested_org_scope = set(organization_scope or [])
            if requested_org_scope and not requested_org_scope.issubset(set(_db_org_scope)):
                raise SystemIdentityError("请求组织范围超出身份授权范围，拒绝签发")
    else:
        raise SystemIdentityError("缺少系统身份 subject，拒绝签发")

    now = datetime.now(timezone.utc)
    jti = str(uuid.uuid4())
    nonce_val = nonce or str(uuid.uuid4())
    cred_dict: dict[str, Any] = {
        "jti": jti,
        "issuer": subject,
        "issuer_identity_version": identity_version,
        "authorization_version": authorization_version,
        "key_id": f"{subject}:v{identity_version}",
        "issued_at": _iso(now),
        "not_before": _iso(now - timedelta(seconds=CLOCK_SKEW_SECONDS)),
        "expires_at": _iso(now + timedelta(seconds=min(ttl_seconds, MAX_CREDENTIAL_TTL_SECONDS))),
        "nonce": nonce_val,
        "task_type": task_type,
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "operation_scope": sorted(requested_ops),
        "organization_scope": sorted(organization_scope or []),
        "brand_scope": sorted(db_brand_scope),
        "expected_entity_brand_id": str(expected_entity_brand_id) if expected_entity_brand_id else None,
        "arq_job_id": arq_job_id,
        "correlation_id": correlation_id,
        "request_id": request_id,
        "audience": audience or _DEFAULT_AUDIENCE,
        "schema_version": _DEFAULT_SCHEMA,
    }
    signature = _sign(cred_dict)
    cred = _credential_from_dict(cred_dict, signature)
    # 签发即写入初始执行审计记录（PENDING），使 nonce/fencing/领取链可追踪。
    # 失败必须 fail-closed：签发记录写入失败则拒绝签发。
    try:
        with SessionLocal() as db:
            _record_execution(db, cred, state="PENDING")
            db.commit()
    except Exception as exc:
        raise SystemIdentityError(f"系统任务签发记录写入失败: {exc}") from exc
    return jti, cred


def _credential_from_dict(cred: dict[str, Any], signature: str) -> SystemCredential:
    return SystemCredential(
        jti=cred["jti"],
        issuer=cred["issuer"],
        issuer_identity_version=int(cred["issuer_identity_version"]),
        authorization_version=int(cred["authorization_version"]),
        key_id=cred["key_id"],
        issued_at=_parse_iso(cred["issued_at"]),
        not_before=_parse_iso(cred["not_before"]),
        expires_at=_parse_iso(cred["expires_at"]),
        nonce=cred["nonce"],
        task_type=cred["task_type"],
        entity_type=cred["entity_type"],
        entity_id=cred["entity_id"],
        operation_scope=list(cred["operation_scope"] or []),
        organization_scope=list(cred["organization_scope"] or []),
        brand_scope=list(cred["brand_scope"] or []),
        expected_entity_brand_id=(
            uuid.UUID(str(cred["expected_entity_brand_id"]))
            if cred.get("expected_entity_brand_id") else None
        ),
        arq_job_id=cred.get("arq_job_id"),
        correlation_id=cred.get("correlation_id") or "",
        request_id=cred.get("request_id") or "",
        audience=cred.get("audience") or _DEFAULT_AUDIENCE,
        schema_version=cred.get("schema_version") or _DEFAULT_SCHEMA,
        signature=signature,
        _sealed=_ISSUER_TOKEN,
    )


# ============================================================
# 验证（Worker 侧，只持公钥）
# ============================================================

def _load_public_key(kid: str) -> Ed25519PublicKey:
    """从数据库加载该 kid 的未撤销公钥（独立验签，不信任私钥）。"""
    with SessionLocal() as db:
        record = db.get(SystemIdentityKey, kid)
        if record is None or record.status != "active" or record.revoked_at is not None:
            raise SystemIdentityError(f"系统身份公钥 {kid} 不存在或已撤销，拒绝验签")
        raw = base64.b64decode(record.public_key)
    return Ed25519PublicKey.from_public_bytes(raw)


def verify_credential(cred: SystemCredential | None) -> SystemCredential:
    """验证系统任务凭证（签名 + 时间窗 + 字段 + 主体状态 + scope），返回已验证凭证。

    fail-closed：任何一项不满足都抛 SystemIdentityError，不降级。
    """
    if cred is None or not isinstance(cred, SystemCredential):
        raise SystemIdentityError("缺少系统任务凭证，拒绝执行")
    if getattr(cred, "_sealed", None) is not _ISSUER_TOKEN:
        raise SystemIdentityError("系统任务凭证来源非法，拒绝执行")

    now = datetime.now(timezone.utc)
    # 时钟偏差窗口
    if cred.not_before - timedelta(seconds=CLOCK_SKEW_SECONDS) > now:
        raise SystemIdentityError("系统任务凭证尚未生效")
    if cred.expires_at + timedelta(seconds=CLOCK_SKEW_SECONDS) < now:
        raise SystemIdentityError("系统任务凭证已过期")
    if cred.audience != _DEFAULT_AUDIENCE:
        raise SystemIdentityError("系统任务凭证 audience 不匹配")
    if cred.schema_version != _DEFAULT_SCHEMA:
        raise SystemIdentityError("系统任务凭证 schema 版本不匹配")

    # 签名验证（用数据库公钥独立验签）
    # 规范化必须与签发侧完全一致：使用字符串形式的 credential_to_dict，
    # 避免 datetime/uuid 对象经 json.dumps 产生与签发时不一致的序列化。
    public_key = _load_public_key(cred.key_id)
    try:
        public_key.verify(
            base64.b64decode(cred.signature),
            _canonical(credential_to_dict(cred)).encode("utf-8"),
        )
    except (InvalidSignature, Exception) as exc:
        raise SystemIdentityError("系统任务凭证签名校验失败") from exc

    # scope 默认拒绝：空一律拒绝
    if not cred.operation_scope:
        raise SystemIdentityError("系统任务凭证无操作权限，拒绝执行")

    # R1-02：凭证声明的 expected_entity_brand_id 必须属于凭证 brand_scope，
    # 且 brand_scope 必须非空（默认拒绝，不信任空范围放行）。调用方无法在
    # 签发时越过身份记录 scope（issue_credential 已校验），此处复核防凭证伪造/篡改。
    if not cred.brand_scope:
        raise SystemIdentityError("系统任务凭证无品牌范围授权，拒绝执行")
    if cred.expected_entity_brand_id is not None:
        scope_brand_ids = {uuid.UUID(str(b)) for b in cred.brand_scope}
        if cred.expected_entity_brand_id not in scope_brand_ids:
            raise SystemIdentityError(
                f"系统任务凭证品牌 {cred.expected_entity_brand_id} 不在品牌范围内，拒绝执行"
            )

    # 主体状态复核（数据库权威）
    with SessionLocal() as db:
        identity = db.query(SystemIdentity).filter(
            SystemIdentity.subject == cred.issuer,
            SystemIdentity.status == "active",
        ).first()
        if identity is None or identity.revoked_at is not None:
            raise SystemIdentityError(f"系统身份 {cred.issuer} 已撤销或不存在，拒绝执行")
        if identity.identity_version != cred.issuer_identity_version:
            raise SystemIdentityError("系统身份版本已轮换，拒绝执行")
        if identity.authorization_version != cred.authorization_version:
            raise SystemIdentityError("系统身份授权版本已轮换，拒绝执行")
        if identity.expires_at is not None and identity.expires_at < now:
            raise SystemIdentityError("系统身份已过期，拒绝执行")
    return cred


def consume_nonce(cred: SystemCredential, *, redis_client=None) -> None:
    """nonce 单次消费（跨 Worker 实例防重放，fail-closed）。

    原子性来源（任一可用即保证单次执行，不做非原子降级）：
      1. Redis SETNX（fast path）：同一 jti 凭证只允许一个执行者抢占；失败即已被消费。
      2. 数据库原子领取（claim_task 的 with_for_update + 状态机）：Redis 不可用时，
         由 claim_task 提供等价的原子消费保障——同一凭证只有一个 Worker 能成功
         领取并递增 fencing_version，其余 Worker 被"租约有效/已领取"拒绝。
    若 Redis 与数据库均不可用，claim_task 会抛异常（fail-closed 拒绝执行）。

    注意：不在此处做"仅查终态"的非原子检查——那不能证明活跃任务不会重复消费。
    nonce 单次执行的硬保证由 claim_task 的数据库行锁原子领取承担。
    """
    nonce_hash = hashlib.sha256(f"{cred.jti}:{cred.nonce}".encode()).hexdigest()
    if redis_client is not None:
        try:
            if not redis_client.set(f"sys:nonce:{nonce_hash}", "1", nx=True, ex=MAX_CREDENTIAL_TTL_SECONDS * 2):
                raise SystemIdentityError("系统任务 nonce 已被消费（疑似重放），拒绝执行")
            return
        except SystemIdentityError:
            raise
        except Exception:
            # Redis 不可用：不降级放行，交由 claim_task 的数据库原子领取保障单次执行。
            # 若数据库同样不可用，claim_task 抛异常（fail-closed 拒绝）。
            return
    # 无 Redis：交给 claim_task 的数据库原子领取（with_for_update）保证单次执行。
    return


def _record_execution(db, cred: SystemCredential, *, state: str = "PENDING") -> SystemTaskExecution:
    """写入/更新系统任务执行审计记录（失败必须 fail-closed，P0-A.2 R6）。"""
    record = db.query(SystemTaskExecution).filter(
        SystemTaskExecution.jti == cred.jti
    ).first()
    if record is None:
        identity_id = db.query(SystemIdentity.id).filter(
            SystemIdentity.subject == cred.issuer
        ).scalar()
        if identity_id is None:
            raise SystemIdentityError("系统身份记录不存在，拒绝写入执行审计")
        record = SystemTaskExecution(
            jti=cred.jti,
            nonce_hash=hashlib.sha256(f"{cred.jti}:{cred.nonce}".encode()).hexdigest(),
            identity_id=identity_id,
            subject=cred.issuer,
            kid=cred.key_id,
            task_type=cred.task_type,
            entity_type=cred.entity_type,
            entity_id=cred.entity_id,
            brand_id=cred.expected_entity_brand_id,
            operation_scope=cred.operation_scope,
            brand_scope=cred.brand_scope,
            audience=cred.audience,
            identity_version=cred.issuer_identity_version,
            authorization_version=cred.authorization_version,
            arq_job_id=cred.arq_job_id,
            correlation_id=cred.correlation_id,
            request_id=cred.request_id,
            state=state,
            fencing_version=0,
            issued_at=cred.issued_at,
            not_before=cred.not_before,
            expires_at=cred.expires_at,
        )
        db.add(record)
    else:
        record.state = state
    db.flush()
    return record


def claim_task(cred: SystemCredential, *, worker_instance_id: str = "") -> int:
    """原子领取系统任务：条件 UPDATE 递增 fencing_version 并设置租约。

    返回领取后的 fencing_version；失败（已领取/终态/旧凭证）抛 SystemIdentityError。
    """
    with SessionLocal() as db:
        record = db.query(SystemTaskExecution).filter(
            SystemTaskExecution.jti == cred.jti
        ).with_for_update().first()
        if record is None:
            raise SystemIdentityError("系统任务执行记录不存在，拒绝领取")
        if record.state in TERMINAL_STATES:
            raise SystemIdentityError("系统任务已结束，拒绝领取")
        now = datetime.now(timezone.utc)
        if record.lease_expires_at is not None and record.lease_expires_at > now and record.state == "CLAIMED":
            raise SystemIdentityError("系统任务已被其他 Worker 领取（租约有效），拒绝重复领取")
        record.state = "CLAIMED"
        record.fencing_version += 1
        record.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
        record.claimed_at = now
        _record_execution(db, cred, state="CLAIMED")
        db.commit()
        return record.fencing_version


def assert_fencing_current(cred: SystemCredential, fencing_version: int) -> None:
    """下游写入校验：旧 Worker（fencing_version 偏小）必须被拒绝。"""
    with SessionLocal() as db:
        record = db.query(SystemTaskExecution).filter(
            SystemTaskExecution.jti == cred.jti
        ).first()
        if record is None:
            raise SystemIdentityError("系统任务执行记录不存在，拒绝提交")
        if record.fencing_version != fencing_version:
            raise SystemIdentityError(
                f"fencing 版本不匹配：当前 {record.fencing_version}，执行者持有 {fencing_version}，拒绝提交"
            )
        now = datetime.now(timezone.utc)
        if record.lease_expires_at is None or record.lease_expires_at < now:
            raise SystemIdentityError("系统任务租约已过期，拒绝提交")


def complete_task(cred: SystemCredential, *, success: bool, error: str = "", fencing_version: int = 0) -> None:
    """任务终态写入（成功/失败）。终态不可回退。"""
    with SessionLocal() as db:
        record = db.query(SystemTaskExecution).filter(
            SystemTaskExecution.jti == cred.jti
        ).with_for_update().first()
        if record is None:
            raise SystemIdentityError("系统任务执行记录不存在，拒绝完成")
        if record.state in TERMINAL_STATES:
            return  # 幂等：已终态不重复写
        if success and record.fencing_version != fencing_version:
            raise SystemIdentityError("fencing 版本不匹配，拒绝提交成功状态")
        record.state = "SUCCEEDED" if success else "FAILED"
        record.completed_at = datetime.now(timezone.utc)
        record.last_error = error[:500] if error else None
        db.commit()


def recover_expired_leases() -> int:
    """恢复过期租约：CLAIMED 且租约过期 → RETRYABLE（终态之外可重新领取）。"""
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        rows = db.query(SystemTaskExecution).filter(
            SystemTaskExecution.state == "CLAIMED",
            SystemTaskExecution.lease_expires_at < now,
        ).all()
        for row in rows:
            row.state = "RETRYABLE"
            row.lease_expires_at = None
        db.commit()
        return len(rows)


# ============================================================
# 凭证跨进程序列化（入队 → Worker 通过 ARQ JSON 传递）
# ============================================================

def credential_to_dict(cred: SystemCredential) -> dict[str, Any]:
    """把已签发凭证转为 JSON 可序列化字典（用于 ARQ 任务参数）。

    只包含 21 个签名字段 + signature；不包含任何私钥材料。
    """
    return {
        "jti": cred.jti,
        "issuer": cred.issuer,
        "issuer_identity_version": int(cred.issuer_identity_version),
        "authorization_version": int(cred.authorization_version),
        "key_id": cred.key_id,
        "issued_at": _iso(cred.issued_at),
        "not_before": _iso(cred.not_before),
        "expires_at": _iso(cred.expires_at),
        "nonce": cred.nonce,
        "task_type": cred.task_type,
        "entity_type": cred.entity_type,
        "entity_id": cred.entity_id,
        "operation_scope": list(cred.operation_scope),
        "organization_scope": list(cred.organization_scope),
        "brand_scope": list(cred.brand_scope),
        "expected_entity_brand_id": (
            str(cred.expected_entity_brand_id) if cred.expected_entity_brand_id else None
        ),
        "arq_job_id": cred.arq_job_id,
        "correlation_id": cred.correlation_id,
        "request_id": cred.request_id,
        "audience": cred.audience,
        "schema_version": cred.schema_version,
        "signature": cred.signature,
    }


def credential_from_dict(data: dict | None) -> SystemCredential | None:
    """从 ARQ 任务参数字典重建凭证（供 verify_credential 独立验签）。

    缺失/空返回 None（调用方按现有信任链回退）；结构非法抛 SystemIdentityError。
    """
    if not data or not isinstance(data, dict):
        return None
    required = {"jti", "issuer", "key_id", "signature", "task_type", "audience", "schema_version"}
    if not required.issubset(data.keys()):
        raise SystemIdentityError("系统任务凭证字段不完整")
    return _credential_from_dict(dict(data), str(data.get("signature", "")))
