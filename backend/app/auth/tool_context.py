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
from app.db.session import SessionLocal
from app.models import ApiKey, Brand, User

# 生产与测试使用不同的信任标记；测试标记只由 tests/tool_context_factory.py 使用。
_PRODUCTION_TRUST = object()
PRODUCTION_TRUST = _PRODUCTION_TRUST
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
    is_super_admin: bool = False
    _trust: object = field(default=_PRODUCTION_TRUST, repr=False, compare=False)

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

    def with_run_binding(self, *, run_id: uuid.UUID | str,
                         fencing_token: str | None = None,
                         job_id: str | None = None,
                         request_id: str | None = None) -> "ToolExecutionContext":
        """派生同主体的 run/job 绑定上下文，保留原始身份与信任标记。"""
        return replace(
            self,
            originating_run_id=uuid.UUID(str(run_id)),
            fencing_token=fencing_token,
            job_id=job_id,
            request_id=request_id or self.request_id,
        )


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
                   job_id: str | None = None) -> ToolExecutionContext:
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
        is_super_admin=snapshot.is_super_admin,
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


def context_for_worker(auth_type: str, principal_id: uuid.UUID | str, *,
                       originating_run_id: uuid.UUID | str | None = None,
                       fencing_token: str | None = None,
                       job_id: str | None = None) -> ToolExecutionContext:
    """Worker 委托工厂：从数据库重建原始主体，不采信排队时的权限快照。"""
    if auth_type == "jwt":
        snapshot = reload_jwt_principal(principal_id)
        source = "worker_user"
    elif auth_type == "api_key":
        snapshot = reload_api_key_principal(principal_id)
        source = "worker_api_key"
    else:
        raise PermissionError(f"未知 Worker 委托身份 auth_type={auth_type}")
    return _build_context(
        snapshot,
        actor_type="delegated",
        execution_source=source,
        ttl_seconds=WORKER_CONTEXT_TTL_SECONDS,
        originating_run_id=originating_run_id,
        delegated_by=f"{auth_type}:{snapshot.actor_id}",
        fencing_token=fencing_token,
        job_id=job_id,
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
    )


def derive_context(base: ToolExecutionContext, **changes) -> ToolExecutionContext:
    """从已可信上下文派生子执行上下文，禁止修改信任标记和身份核心字段。"""
    forbidden = {
        "actor_type", "actor_id", "auth_type", "api_key_id", "org_id",
        "allowed_brand_ids", "permission_codes", "is_super_admin", "_trust",
    }
    if forbidden.intersection(changes):
        raise PermissionError("禁止派生上下文时覆盖可信身份字段")
    return replace(base, **changes)
