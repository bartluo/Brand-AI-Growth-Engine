"""API Key 服务：生成、哈希存储、校验、作用域解析（阶段 16.1）。

统一入口，供 AuthMiddleware 调用。明文 Key 仅创建时返回一次，库存 SHA-256。
静态 .env Key 作为可配置降级，默认收敛（不跨品牌、不给全量权限）。
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.auth.context import AuthContext
from app.core.config import settings
from app.db.session import SessionLocal
from app.models import ApiKey, Brand, Role, RolePermission

_KEY_PREFIX = "bage_"


def generate_plaintext_key() -> str:
    """生成带项目前缀的高强度随机 Key。"""
    return _KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def key_prefix(plaintext: str) -> str:
    """仅保留可安全展示的前缀，不暴露完整 Key。"""
    return plaintext[:12]


def _role_permissions(db, role_code: str) -> set[str]:
    rows = db.execute(
        select(RolePermission.permission_code)
        .join(Role, Role.id == RolePermission.role_id)
        .where(Role.code == role_code)
    ).all()
    return {r[0] for r in rows}


def create_api_key(
    db,
    *,
    name: str,
    org_id: uuid.UUID,
    created_by: uuid.UUID | None,
    role_code: str = "viewer",
    scoped_brand_ids: list[uuid.UUID] | None = None,
    permission_codes: list[str] | None = None,
    expires_at: datetime | None = None,
    description: str = "",
    brand_scope_mode: str = "restricted",
) -> tuple[ApiKey, str]:
    """创建 API Key，返回 (ORM 对象, 仅出现一次的明文 Key)。

    强制安全约束（阶段16.1.1）：
    - role_code 不得为 super_admin
    - 品牌必须归属该 org
    - restricted 模式下空品牌列表 = 拒绝所有品牌（最小权限，不再隐式扩大）
    - organization_all 仅允许显式授权（由路由层校验请求者权限）
    """
    if role_code == "super_admin":
        raise ValueError("API Key 不允许绑定 super_admin 角色")
    if brand_scope_mode not in ("restricted", "organization_all"):
        raise ValueError(f"未知 brand_scope_mode: {brand_scope_mode}")
    if brand_scope_mode == "organization_all" and scoped_brand_ids:
        raise ValueError("organization_all 模式不允许同时指定 scoped_brand_ids")

    scoped = [str(b) for b in (scoped_brand_ids or [])]
    # 校验显式品牌都在该组织内，防止借 Key 跨组织授权
    if scoped:
        org_brands = db.execute(
            select(Brand.id).where(Brand.org_id == org_id)
        ).scalars().all()
        org_brand_set = {str(b) for b in org_brands}
        for b in scoped:
            if b not in org_brand_set:
                raise ValueError(f"品牌 {b} 不属于组织 {org_id}，不可授权给该 Key")

    plaintext = generate_plaintext_key()
    record = ApiKey(
        name=name,
        description=description,
        org_id=org_id,
        key_prefix=key_prefix(plaintext),
        key_hash=hash_key(plaintext),
        scoped_brand_ids=scoped,
        brand_scope_mode=brand_scope_mode,
        permission_codes=list(permission_codes or []),
        role_code=role_code,
        status="active",
        created_by=created_by,
        expires_at=expires_at,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record, plaintext


def _build_context_from_record(db, record: ApiKey) -> AuthContext:
    """把 DB Key 记录解析为统一认证上下文（品牌集合 + 权限交集）。"""
    # 品牌范围（阶段16.1.1 最小权限）：
    # - organization_all → 组织内全部品牌（显式授权）
    # - restricted + 空列表 → 无品牌（拒绝所有品牌访问）
    # - restricted + 列表 → 仅列表品牌
    if record.brand_scope_mode == "organization_all":
        brand_ids = set(
            db.execute(select(Brand.id).where(Brand.org_id == record.org_id)).scalars().all()
        )
    else:
        brand_ids = {uuid.UUID(b) for b in (record.scoped_brand_ids or [])}

    # 权限：白名单 ∩ 绑定角色实际权限，杜绝提权；白名单空则取角色基线
    role_perms = _role_permissions(db, record.role_code)
    if record.permission_codes:
        effective = set(record.permission_codes) & role_perms
    else:
        effective = set(role_perms)

    return AuthContext(
        auth_type="api_key",
        user_id=None,
        api_key_id=record.id,
        org_id=record.org_id,
        role_code=record.role_code,
        brand_ids=brand_ids,
        permission_codes=effective,
        is_super_admin=False,
        is_static_env_key=False,
    )


def authenticate_db_key(plaintext: str) -> AuthContext | None:
    """校验数据库型 API Key，失败/失效返回 None。成功更新 last_used_at。"""
    if not plaintext:
        return None
    digest = hash_key(plaintext)
    with SessionLocal() as db:
        record = db.execute(
            select(ApiKey).where(ApiKey.key_hash == digest)
        ).scalar_one_or_none()
        if record is None or record.status != "active" or record.revoked_at is not None:
            return None
        if record.expires_at is not None:
            now = datetime.now(timezone.utc)
            exp = record.expires_at
            if exp.tzinfo is None:
                from datetime import timezone as tz
                exp = exp.replace(tzinfo=tz.utc)
            if exp < now:
                return None
        ctx = _build_context_from_record(db, record)
        record.last_used_at = datetime.now(timezone.utc)
        db.commit()
        return ctx


def authenticate_static_env_key(plaintext: str) -> AuthContext | None:
    """旧 .env 静态 Key 降级路径。

    默认收敛（env_api_key_full_access=false）：仅认证身份，不授予任何品牌/权限，
    具体品牌资源访问会被 BrandAccess 拒绝；显式开启全量开关时才恢复旧的跨品牌能力
    （生产 validate_production 已禁止开启）。
    """
    valid = settings.valid_api_keys
    if not valid:
        return None
    # 恒定时间比较，防时序侧信道
    matched = any(hmac.compare_digest(plaintext, k) for k in valid)
    if not matched:
        return None

    if settings.env_api_key_full_access:
        # 显式降级全量模式（仅非生产）：组织内/跨品牌只读放行，标记为静态 Key
        with SessionLocal() as db:
            all_brands = set(db.execute(select(Brand.id)).scalars().all())
        return AuthContext(
            auth_type="api_key",
            brand_ids=all_brands,
            permission_codes=set(),  # 不走细粒度权限，仅品牌层放行
            is_static_env_key=True,
        )
    # 默认收敛：认证成立但无任何品牌/权限
    return AuthContext(auth_type="api_key", is_static_env_key=True)


def revoke_api_key(db, key_id: uuid.UUID) -> bool:
    record = db.get(ApiKey, key_id)
    if record is None:
        return False
    record.status = "revoked"
    record.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return True
