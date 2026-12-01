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
from app.db.session import SessionLocal
from app.models import ApiKey, Brand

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


@router.post("", response_model=ApiKeyCreated, status_code=201,
            dependencies=[Depends(require_permission("api_key.manage"))])
def create_key(body: ApiKeyCreate, ctx: AuthContext = Depends(get_auth_context)) -> ApiKeyCreated:
    if body.role_code == "super_admin":
        raise HTTPException(status_code=400, detail="API Key 不允许绑定 super_admin 角色")

    # 阶段16.1.1 F-02：organization_all（组织级全量授权）仅限 super_admin 或目标组织的 org_admin
    if body.brand_scope_mode == "organization_all":
        if not ctx.is_super_admin:
            if ctx.org_id != body.org_id:
                raise HTTPException(status_code=403, detail="无权为其他组织创建全量授权 Key")
            if ctx.role_code != "org_admin":
                raise HTTPException(status_code=403, detail="仅组织管理员可创建全量授权 Key")

    with SessionLocal() as db:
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
