"""P1-10E-R1：可信工具执行上下文。

所有字段只能由服务端工厂从可信身份来源构造，禁止从 payload / job params 反序列化。
普通 AuthContext 的可变字段（role_code / brand_ids / permission_codes / is_super_admin）
仅作为 HTTP 认证阶段的快照，本模块会重新查库生成不可变执行上下文。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.auth.resolver import ResolvedUser
from app.auth.worker_claim import WorkerClaimProof, validate_worker_claim
from app.db.session import SessionLocal
from app.models import ApiKey, Brand, User

# 生产信任标记 + 签发令牌都保持模块私有：业务代码无法通过公开构造参数获得生产信任。
# 只有本模块内的服务端工厂能同时拿到标记与令牌（见 _build_context / context_for_system）。
_PRODUCTION_TRUST = object()
_ISSUER_TOKEN = object()
# 未经过任何工厂的默认值：授权服务一律拒绝。
_UNTRUSTED_TRUST = object()
# 测试信任标记只由 tests/tool_context_factory.py 使用；生产环境无条件拒绝。
TEST_TRUST = object()

HTTP_CONTEXT_TTL_SECONDS = 300
WORKER_CONTEXT_TTL_SECONDS = 1800


@dataclass(frozen=True, slots=True)
class PrincipalSnapshot:
    """服务端重新查库得到的主体快照，不来自任何客户端输入。"""

    auth_type: str
    actor_id: str
    org_id: uuid.UUID | None
    allowed_brand_ids: frozenset[uuid.UUID]
    permission_codes: frozenset[str]
    is_super_admin: bool = False
    api_key_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class ToolExecutionContext:
    """不可变的工具执行上下文。"""

    actor_type: str
    actor_id: str | None
    auth_type: str
    api_key_id: uuid.UUID | None
    org_id: uuid.UUID | None
    allowed_brand_ids: frozenset[uuid.UUID]
    permission_codes: frozenset[str]
    execution_source: str
    originating_run_id: uuid.UUID | None = None
    delegated_by: str | None = None
    authorization_timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc) + timedelta(seconds=HTTP_CONTEXT_TTL_SECONDS))
    fencing_token: str | None = None
    request_id: str | None = None
    job_id: str | None = None
    worker_claim: WorkerClaimProof | None = None
    is_super_admin: bool = False
    # 信任标记与签发令牌没有生产默认值：直接实例化的上下文一律不可信。
    _trust: object = field(default=_UNTRUSTED_TRUST, repr=False, compare=False)
    _issuer: object | None = field(default=None, repr=False, compare=False)

    def is_valid_at(self, now: datetime | None = None) -> bool:
        moment = now or datetime.now(timezone.utc)
        issued = self.authorization_timestamp
        if issued.tzinfo is None:
            issued = issued.replace(tzinfo=timezone.utc)
        expires = self.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return issued <= moment + timedelta(seconds=30) and expires > moment

    def can_access_brand(self, brand_id: uuid.UUID) -> bool:
        return self.is_super_admin or brand_id in self.allowed_brand_ids

    def has_permission(self, code: str) -> bool:
        return code in self.permission_codes


def trust_level(context: object) -> str | None:
    """授权服务唯一信任判据：'production' / 'test' / None。

    生产信任必须同时具备私有标记与私有签发令牌，即必须由本模块的服务端工厂创建；
    直接实例化、错误参数、伪造标记都返回 None。
    """
    if not isinstance(context, ToolExecutionContext):
        return None
    marker = getattr(context, "_trust", None)
    issuer = getattr(context, "_issuer", None)
    if marker is _PRODUCTION_TRUST and issuer is _ISSUER_TOKEN:
        return "production"
    if marker is TEST_TRUST:
        return "test"
    return None


def _as_uuid(value: object) -> uuid.UUID | None:
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def reload_jwt_principal(user_id: uuid.UUID | str) -> PrincipalSnapshot:
    """重新查询用户及其当前组织/品牌/权限，拒绝禁用用户。"""
    uid = _as_uuid(user_id)
    if uid is None:
        raise PermissionError("JWT 主体缺少合法 user_id")
    with SessionLocal() as db:
        user = db.get(User, uid)
        if user is None or getattr(user, "status", "active") != "active":
            raise PermissionError("用户不存在或已禁用")

    resolved = ResolvedUser(uid)
    resolved.load()

    org_id = next(iter(resolved.org_roles), None)
    if org_id is None and not resolved.is_super_admin:
        raise PermissionError("用户没有有效组织归属")

    return PrincipalSnapshot(
        auth_type="jwt",
        actor_id=str(uid),
        org_id=org_id,
        allowed_brand_ids=frozenset(resolved.accessible_brand_ids),
        permission_codes=frozenset(resolved.permission_codes),
        is_super_admin=bool(resolved.is_super_admin),
    )


def reload_api_key_principal(api_key_id: uuid.UUID | str) -> PrincipalSnapshot:
    """重新查询数据库 API Key 的主体状态、组织、品牌作用域和权限码。"""
    key_uuid = _as_uuid(api_key_id)
    if key_uuid is None:
        raise PermissionError("API Key 主体缺少合法 api_key_id")
    with SessionLocal() as db:
        record = db.get(ApiKey, key_uuid)
        if record is None:
            raise PermissionError("API Key 不存在")
        now = datetime.now(timezone.utc)
        if getattr(record, "status", "active") != "active":
            raise PermissionError("API Key 已失效")
        revoked_at = getattr(record, "revoked_at", None)
        expires_at = getattr(record, "expires_at", None)
        if revoked_at is not None or (expires_at is not None and expires_at <= now):
            raise PermissionError("API Key 已撤销或过期")

        org_id = record.org_id
        if record.brand_scope_mode == "organization_all":
            brand_ids = frozenset(
                db.execute(select(Brand.id).where(Brand.org_id == org_id)).scalars().all()
            )
        elif record.brand_scope_mode == "restricted":
            brand_ids = frozenset(
                filter(None, (_as_uuid(b) for b in (record.scoped_brand_ids or [])))
            )
        else:
            raise PermissionError(f"未知 brand_scope_mode={record.brand_scope_mode}")

        from app.auth.api_key_service import _role_permissions

        role_permissions = _role_permissions(db, record.role_code)
        if record.permission_codes:
            permission_codes = frozenset(set(record.permission_codes) & role_permissions)
        else:
            permission_codes = frozenset(role_permissions)

    return PrincipalSnapshot(
        auth_type="api_key",
        actor_id=str(key_uuid),
        org_id=org_id,
        allowed_brand_ids=brand_ids,
        permission_codes=permission_codes,
        is_super_admin=False,
        api_key_id=key_uuid,
    )


def _build_context(snapshot: PrincipalSnapshot, *, actor_type: str,
                   execution_source: str,
                   ttl_seconds: int,
                   originating_run_id: uuid.UUID | str | None = None,
                   delegated_by: str | None = None,
                   fencing_token: str | None = None,
                   request_id: str | None = None,
                   job_id: str | None = None,
                   worker_claim: WorkerClaimProof | None = None) -> ToolExecutionContext:
    issued = datetime.now(timezone.utc)
    return ToolExecutionContext(
        actor_type=actor_type,
        actor_id=snapshot.actor_id,
        auth_type=snapshot.auth_type,
        api_key_id=snapshot.api_key_id,
        org_id=snapshot.org_id,
        allowed_brand_ids=frozenset(snapshot.allowed_brand_ids),
        permission_codes=frozenset(snapshot.permission_codes),
        execution_source=execution_source,
        originating_run_id=_as_uuid(originating_run_id),
        delegated_by=delegated_by,
        authorization_timestamp=issued,
        expires_at=issued + timedelta(seconds=ttl_seconds),
        fencing_token=fencing_token,
        request_id=request_id,
        job_id=job_id,
        worker_claim=worker_claim,
        is_super_admin=snapshot.is_super_admin,
        _trust=_PRODUCTION_TRUST,
        _issuer=_ISSUER_TOKEN,
    )


def context_for_http(auth_context, *, request_id: str | None = None) -> ToolExecutionContext:
    """HTTP 入口工厂：只采信已认证主体 ID，其余权限字段一律重新查库。"""
    auth_type = getattr(auth_context, "auth_type", "anonymous")
    if auth_type == "jwt":
        user_id = getattr(auth_context, "user_id", None)
        if user_id is None:
            raise PermissionError("JWT 缺少 user_id")
        snapshot = reload_jwt_principal(user_id)
        return _build_context(
            snapshot, actor_type="user", execution_source="http",
            ttl_seconds=HTTP_CONTEXT_TTL_SECONDS, request_id=request_id,
        )
    if auth_type == "api_key":
        if getattr(auth_context, "is_static_env_key", False):
            raise PermissionError("静态环境 Key 不支持工具执行上下文")
        api_key_id = getattr(auth_context, "api_key_id", None)
        if api_key_id is None:
            raise PermissionError("API Key 缺少数据库身份")
        snapshot = reload_api_key_principal(api_key_id)
        return _build_context(
            snapshot, actor_type="api_key", execution_source="http",
            ttl_seconds=HTTP_CONTEXT_TTL_SECONDS, request_id=request_id,
        )
    raise PermissionError("anonymous / 未知主体不能创建工具执行上下文")


def context_for_worker(claim: WorkerClaimProof) -> ToolExecutionContext:
    """Worker 委托工厂：只接受真实领取后签发的证明，不接收裸字符串。

    工厂会独立验证证明并重新查库确认当前 claim 有效，再从数据库重建原始主体；
    身份、run_id、job_id、claim_token 一律来自证明，不采信普通调用方字段。
    """
    if not isinstance(claim, WorkerClaimProof):
        raise PermissionError("Worker 上下文必须由已签发的 Worker Claim 证明创建")
    state = validate_worker_claim(claim)
    if claim.subject_type == "jwt":
        snapshot = reload_jwt_principal(claim.subject_id)
        source = "worker_user"
    elif claim.subject_type == "api_key":
        snapshot = reload_api_key_principal(claim.subject_id)
        source = "worker_api_key"
    else:
        raise PermissionError(f"未知 Worker 委托身份 auth_type={claim.subject_type}")
    if snapshot.actor_id != claim.subject_id:
        raise PermissionError("Worker Claim 主体与数据库当前主体不一致")
    return _build_context(
        snapshot,
        actor_type="delegated",
        execution_source=source,
        ttl_seconds=WORKER_CONTEXT_TTL_SECONDS,
        originating_run_id=state["run_id"],
        delegated_by=f"{claim.subject_type}:{snapshot.actor_id}",
        fencing_token=claim.claim_token,
        job_id=claim.job_id,
        worker_claim=claim,
    )


def context_for_system() -> ToolExecutionContext:
    """system 主体工厂：默认无任何品牌/权限，授权服务一律 fail-closed。"""
    issued = datetime.now(timezone.utc)
    return ToolExecutionContext(
        actor_type="system",
        actor_id="system",
        auth_type="system",
        api_key_id=None,
        org_id=None,
        allowed_brand_ids=frozenset(),
        permission_codes=frozenset(),
        execution_source="worker_system",
        authorization_timestamp=issued,
        expires_at=issued + timedelta(seconds=WORKER_CONTEXT_TTL_SECONDS),
        _trust=_PRODUCTION_TRUST,
        _issuer=_ISSUER_TOKEN,
    )


# 普通派生只允许绑定执行位置信息；身份、权限、品牌、组织、信任、有效期、来源、
# fencing token 一律不可通过 derive_context 修改。
_DERIVABLE_FIELDS = frozenset({"originating_run_id", "request_id", "job_id"})

# 受控来源切换白名单：仅覆盖真实调用链（HTTP/Worker 入口 → orchestrator → executor）。
_SOURCE_TRANSITIONS = frozenset({
    ("http", "orchestrator"),
    ("http", "executor"),
    ("worker_user", "orchestrator"),
    ("worker_user", "executor"),
    ("worker_api_key", "orchestrator"),
    ("worker_api_key", "executor"),
    ("orchestrator", "executor"),
})


def derive_context(base: ToolExecutionContext, **changes) -> ToolExecutionContext:
    """从可信上下文派生执行位置信息，字段严格 allowlist，其余字段不可修改。"""
    if trust_level(base) is None:
        raise PermissionError("不可从非可信上下文派生执行上下文")
    forbidden = sorted(set(changes) - _DERIVABLE_FIELDS)
    if forbidden:
        raise PermissionError(
            "禁止派生上下文时覆盖字段: " + ", ".join(forbidden)
        )
    if "originating_run_id" in changes:
        run_id = _as_uuid(changes["originating_run_id"])
        if run_id is None:
            raise PermissionError("originating_run_id 缺失或非法 UUID")
        if base.originating_run_id is not None and base.originating_run_id != run_id:
            raise PermissionError("禁止改绑已存在的 originating_run_id")
        changes["originating_run_id"] = run_id
    if "job_id" in changes:
        if not changes["job_id"]:
            raise PermissionError("job_id 不得派生为空值")
        if base.job_id is not None and base.job_id != changes["job_id"]:
            raise PermissionError("禁止替换已绑定的 job_id")
    # 有效期、授权时间、来源、fencing token 与身份字段原样保留，派生不会延长 TTL。
    return replace(base, **changes)


def bind_execution_source(base: ToolExecutionContext, *,
                          execution_source: str,
                          originating_run_id: uuid.UUID | str | None = None
                          ) -> ToolExecutionContext:
    """受控执行来源绑定：只允许生产上下文按既定调用链切换来源并绑定 run。

    条件：上下文必须由服务端工厂签发、来源切换在白名单内、不得延长有效期、
    不得修改身份/权限/品牌/组织/fencing token。
    """
    if trust_level(base) != "production":
        raise PermissionError("只有服务端工厂签发的生产上下文才能绑定执行来源")
    if (base.execution_source, execution_source) not in _SOURCE_TRANSITIONS:
        raise PermissionError(
            f"非法的执行来源切换 {base.execution_source} -> {execution_source}"
        )
    changes: dict[str, object] = {"execution_source": execution_source}
    if originating_run_id is not None:
        run_id = _as_uuid(originating_run_id)
        if run_id is None:
            raise PermissionError("originating_run_id 缺失或非法 UUID")
        if base.originating_run_id is not None and base.originating_run_id != run_id:
            raise PermissionError("禁止改绑已存在的 originating_run_id")
        changes["originating_run_id"] = run_id
    return replace(base, **changes)
