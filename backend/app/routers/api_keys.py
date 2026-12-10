"""阶段 16.1：API Key 管理端点（/api/v1/api-keys）。

安全要求：
- 创建/撤销/列表均需 api_key.manage 权限（org_admin / brand_manager）
- 明文 Key 仅创建响应返回一次；列表只展示 prefix 与元数据
- 组织归属校验：非 super_admin 只能管理自己组织内的 Key
- API Key 本身不得绑定 super_admin 角色
"""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.api_key_service import create_api_key, revoke_api_key
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.context import AuthContext
from app.auth.resolver import TENANT_ROLE_CODES, ResolvedUser, role_rank
from app.db.session import SessionLocal
from app.models import ApiKey, Brand, UserOrgMember

router = APIRouter(prefix="/api/v1/api-keys", tags=["API Key 管理"])


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    org_id: uuid.UUID
    role_code: str = Field(default="viewer", max_length=60)
    scoped_brand_ids: list[uuid.UUID] = Field(default_factory=list)
    # 阶段16.1.1：restricted（默认，仅显式品牌）| organization_all（显式组织级全量授权）
    brand_scope_mode: str = Field(default="restricted", pattern="^(restricted|organization_all)$")
    permission_codes: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None


class ApiKeyOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    org_id: uuid.UUID
    key_prefix: str
    scoped_brand_ids: list[str]
    brand_scope_mode: str
    permission_codes: list[str]
    role_code: str
    status: str
    expires_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime


class ApiKeyCreated(ApiKeyOut):
    # 明文完整 Key —— 仅创建时返回一次，之后无法找回
    api_key: str


def _to_out(k: ApiKey) -> ApiKeyOut:
    return ApiKeyOut(
        id=k.id, name=k.name, description=k.description, org_id=k.org_id,
        key_prefix=k.key_prefix,
        scoped_brand_ids=[str(b) for b in (k.scoped_brand_ids or [])],
        brand_scope_mode=k.brand_scope_mode,
        permission_codes=list(k.permission_codes or []),
        role_code=k.role_code, status=k.status,
        expires_at=k.expires_at, revoked_at=k.revoked_at,
        last_used_at=k.last_used_at, created_at=k.created_at,
    )


def _resolve_requester_org(ctx: AuthContext, requested_org_id: uuid.UUID) -> None:
    """组织归属校验：super_admin 放行；其余只能在自己组织内管理 Key。"""
    if ctx.is_super_admin:
        return
    if ctx.org_id != requested_org_id:
        raise HTTPException(
            status_code=403,
            detail=f"无权管理组织 {requested_org_id} 的 API Key（你不属于该组织）",
        )


# —— P1-03：API Key 创建前的请求者授权范围校验 ——

def _org_admin_membership(db, user_id: uuid.UUID | None, org_id: uuid.UUID) -> bool:
    """目标组织的 org_admin 授权只认 user_org_members 真实关系（多组织逐组织判定）。"""
    if user_id is None:
        return False
    role_code = db.execute(
        select(UserOrgMember.role_code).where(
            UserOrgMember.user_id == user_id, UserOrgMember.org_id == org_id
        )
    ).scalar_one_or_none()
    return role_code in TENANT_ROLE_CODES and role_rank(role_code) >= role_rank("org_admin")


def _accessible_brands_in_org(db, brand_ids: set[uuid.UUID], org_id: uuid.UUID) -> set[uuid.UUID]:
    """请求者授权品牌集合 ∩ 目标组织品牌（用于判断是否存在品牌级管理关系）。"""
    if not brand_ids:
        return set()
    return set(db.execute(
        select(Brand.id).where(Brand.id.in_(list(brand_ids)), Brand.org_id == org_id)
    ).scalars().all())


def _jwt_delegation_ceiling(ctx: AuthContext, body: ApiKeyCreate, db) -> int:
    """P1-10E：JWT 请求者在本次委派目标范围内可授予的最高角色等级。

    只采信目标组织/目标品牌上的真实角色（Resolver 权威优先级），
    不接受 ctx.permission_codes 聚合或无关组织/品牌的最高角色替代。
    """
    if body.brand_scope_mode == "organization_all":
        # 已由 _org_admin_membership 证明目标组织真实 org_admin
        return role_rank("org_admin")
    resolved = ResolvedUser(ctx.user_id)
    resolved.load()
    if body.scoped_brand_ids:
        ranks = []
        for brand_id in body.scoped_brand_ids:
            code = resolved.brand_role(brand_id)
            ranks.append(role_rank(code) if code else 0)
        # 逐个目标品牌取最低权限：不得用品牌 B 的高角色为品牌 A 委派
        return min(ranks) if ranks else 0
    # 空品牌范围：以目标组织内的真实最高租户角色为上限
    ranks: list[int] = []
    org_role = db.execute(
        select(UserOrgMember.role_code).where(
            UserOrgMember.user_id == ctx.user_id,
            UserOrgMember.org_id == body.org_id,
        )
    ).scalar_one_or_none()
    if org_role in TENANT_ROLE_CODES:
        ranks.append(role_rank(org_role))
    org_brand_ids = db.execute(
        select(Brand.id).where(Brand.org_id == body.org_id)
    ).scalars().all()
    for brand_id in org_brand_ids:
        code = resolved.brand_role(brand_id)
        if code:
            ranks.append(role_rank(code))
    return max(ranks) if ranks else 0


def _assert_delegation_role_allowed(ctx: AuthContext, body: ApiKeyCreate, db) -> None:
    """P1-10E：新 Key 角色不得高于请求者在目标授权范围内的真实角色。"""
    if ctx.is_super_admin:
        return
    if ctx.auth_type == "api_key":
        ceiling = role_rank(ctx.role_code or "")
    else:
        ceiling = _jwt_delegation_ceiling(ctx, body, db)
    if role_rank(body.role_code) > ceiling:
        raise HTTPException(
            status_code=403,
            detail=(
                f"新 Key 角色 {body.role_code} 高于请求者在本次授权范围内的实际角色，"
                "禁止向上委派"
            ),
        )


def _authorize_key_creation(ctx: AuthContext, body: ApiKeyCreate, db) -> None:
    """确认请求者能否代表目标组织授权（路由层职责）。

    服务层只负责 Key 自身配置合法（品牌属于 org）；组织/品牌授权资格必须在此
    基于请求者的真实身份与数据库关系判定，不能依赖请求体 org_id 自证。
    """
    if not ctx.is_authenticated:
        raise HTTPException(status_code=401, detail="需要认证后才能创建 API Key")
    if ctx.is_super_admin:
        return

    requested = set(body.scoped_brand_ids or [])

    if ctx.auth_type == "api_key":
        # API Key 只能在其自身组织与品牌作用域内再委派，且不得创建组织级全量授权
        if ctx.org_id != body.org_id:
            raise HTTPException(status_code=403, detail="无权为其他组织创建 API Key")
        if body.brand_scope_mode == "organization_all":
            raise HTTPException(status_code=403, detail="API Key 不能创建组织级全量授权 Key")
        if any(not ctx.can_access_brand(b) for b in requested):
            raise HTTPException(status_code=403, detail="请求者无权授权所提交的品牌")
        _assert_delegation_role_allowed(ctx, body, db)
        return

    # JWT：以目标组织的真实成员关系为准（多组织用户不使用单一 ctx.org_id）
    is_org_admin = _org_admin_membership(db, ctx.user_id, body.org_id)
    managed_brands = _accessible_brands_in_org(db, ctx.brand_ids, body.org_id)
    if not is_org_admin and not managed_brands:
        raise HTTPException(
            status_code=403,
            detail=f"无权管理组织 {body.org_id} 的 API Key（你不属于该组织或未获品牌授权）",
        )

    if body.brand_scope_mode == "organization_all":
        if not is_org_admin:
            raise HTTPException(status_code=403, detail="仅组织管理员可创建全量授权 Key")
        _assert_delegation_role_allowed(ctx, body, db)
        return

    if any(not ctx.can_access_brand(b) for b in requested):
        raise HTTPException(status_code=403, detail="请求者无权授权所提交的品牌")
    _assert_delegation_role_allowed(ctx, body, db)


@router.post("", response_model=ApiKeyCreated, status_code=201,
            dependencies=[Depends(require_permission("api_key.manage"))])
def create_key(body: ApiKeyCreate, ctx: AuthContext = Depends(get_auth_context)) -> ApiKeyCreated:
    if body.role_code == "super_admin":
        raise HTTPException(status_code=400, detail="API Key 不允许绑定 super_admin 角色")

    with SessionLocal() as db:
        # P1-03：先确认请求者授权范围（组织归属 + 品牌子集），再创建 Key
        _authorize_key_creation(ctx, body, db)

        # 校验角色存在
        from app.models import Role
        role = db.execute(select(Role).where(Role.code == body.role_code)).scalar_one_or_none()
        if role is None:
            raise HTTPException(status_code=400, detail=f"未知角色: {body.role_code}")

        # 校验权限码存在（防止拼错码导致永远拒绝）
        if body.permission_codes:
            from app.models import Permission
            valid = {p[0] for p in db.execute(select(Permission.code)).all()}
            bad = [c for c in body.permission_codes if c not in valid]
            if bad:
                raise HTTPException(status_code=400, detail=f"未知权限码: {bad}")

        try:
            record, plaintext = create_api_key(
                db,
                name=body.name,
                org_id=body.org_id,
                created_by=ctx.user_id,
                role_code=body.role_code,
                scoped_brand_ids=body.scoped_brand_ids,
                brand_scope_mode=body.brand_scope_mode,
                permission_codes=body.permission_codes,
                expires_at=body.expires_at,
                description=body.description,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        out = _to_out(record)
        return ApiKeyCreated(**out.model_dump(), api_key=plaintext)


@router.get("", response_model=list[ApiKeyOut],
            dependencies=[Depends(require_permission("api_key.manage"))])
def list_keys(ctx: AuthContext = Depends(get_auth_context)) -> list[ApiKeyOut]:
    with SessionLocal() as db:
        stmt = select(ApiKey).order_by(ApiKey.created_at.desc())
        if not ctx.is_super_admin:
            if ctx.org_id is None:
                return []
            stmt = stmt.where(ApiKey.org_id == ctx.org_id)
        rows = db.execute(stmt).scalars().all()
        return [_to_out(k) for k in rows]


@router.post("/{key_id}/revoke", response_model=ApiKeyOut,
             dependencies=[Depends(require_permission("api_key.manage"))])
def revoke_key(key_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context)) -> ApiKeyOut:
    with SessionLocal() as db:
        record = db.get(ApiKey, key_id)
        if record is None:
            raise HTTPException(status_code=404, detail="API Key 不存在")
        _resolve_requester_org(ctx, record.org_id)
        revoke_api_key(db, key_id)
        db.refresh(record)
        return _to_out(record)
