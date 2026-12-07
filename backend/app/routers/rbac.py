"""M15 RBAC：组织 / 团队 / 成员 / 角色管理端点。

权限设计：
- org_admin 可以管理自己 Org 下所有 Team 和成员
- brand_manager 可以管理 Brand 级直接授权
- 公共只读端点（GET /orgs）不拦截

所有写操作（POST/PUT/DELETE）由 require_permission 装饰器细粒度控制。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth.context import AuthContext
from app.auth.dependencies import (
    get_auth_context, get_current_user, require_authenticated, require_permission, require_role,
)
from app.auth.resolver import ResolvedUser
from app.auth.resource_guard import assert_brand_access
from app.db.session import SessionLocal
from app.models import (
    Organization, Team, TeamMember, User, UserOrgMember,
    UserBrandPermission, Brand, Role, Permission, RolePermission,
)

router = APIRouter(prefix="/api/v1/rbac", tags=["rbac"])


def _assert_org_access(ctx: AuthContext, org_id: uuid.UUID, action: str) -> None:
    """组织归属校验：super_admin 放行；其余要求 ctx.org_id 匹配目标 org。

    宽松模式（rbac_strict=false）匿名放行，保持 dev/旧测试兼容；
    已认证身份一律按组织边界校验。
    """
    if ctx.is_super_admin:
        return
    if not ctx.is_authenticated:
        from app.core.config import settings
        if not settings.rbac_strict:
            return
        raise HTTPException(status_code=401, detail="需要认证")
    if ctx.org_id != org_id:
        raise HTTPException(
            status_code=403,
            detail=f"无权{action}组织 {org_id}（不属于你的组织）",
        )


# P0-02：租户级授权接口（org / team / brand）允许写入的角色白名单。
# super_admin 是平台级身份，只能由 users.is_super_admin 决定，绝不能通过这些接口授予。
TENANT_ROLE_CODES = frozenset(
    {"org_admin", "brand_manager", "content_editor", "analyst", "viewer"}
)


def _validate_tenant_role(db, role_code: str) -> None:
    """租户级角色写入校验：平台级角色 → 403；未知角色 → 400（fail-closed）。"""
    if role_code == "super_admin":
        raise HTTPException(
            status_code=403,
            detail="super_admin 是平台级角色，不能通过租户授权接口授予",
        )
    if role_code not in TENANT_ROLE_CODES:
        raise HTTPException(status_code=400, detail=f"未知角色: {role_code}")
    if db.query(Role).filter(Role.code == role_code).first() is None:
        raise HTTPException(status_code=400, detail=f"角色不存在: {role_code}")


def _validate_non_org_role(db, role_code: str, scope: str) -> None:
    """P1-10A：品牌/团队级授权不得授予组织级角色 org_admin。

    org_admin 会带来 org.view / org.edit 等组织范围权限，但品牌级或团队级授权
    不会创建 UserOrgMember 关系，导致 AuthContext.org_id 为空，形成组织枚举
    与组织级操作边界缺口（U4）。
    """
    _validate_tenant_role(db, role_code)
    if role_code == "org_admin":
        raise HTTPException(
            status_code=422,
            detail=f"org_admin 是组织级角色，不能在{scope}级授权中授予",
        )


# —— Request Models ——

class OrgCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(default=None, max_length=100)
    description: str | None = None


class TeamCreate(BaseModel):
    org_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None


class TeamMemberAdd(BaseModel):
    team_id: uuid.UUID
    user_id: uuid.UUID
    role_code: str = Field(min_length=1, max_length=60)


class UserOrgRoleAdd(BaseModel):
    org_id: uuid.UUID
    user_id: uuid.UUID
    role_code: str = Field(min_length=1, max_length=60)


class UserBrandAccessAdd(BaseModel):
    brand_id: uuid.UUID
    user_id: uuid.UUID
    role_code: str = Field(min_length=1, max_length=60)


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    email: str = Field(max_length=255)
    password: str = Field(min_length=6, max_length=128)
    full_name: str | None = None
    is_super_admin: bool = False


# —— Organizations ——

@router.get("/organizations", dependencies=[Depends(require_permission("org.view"))])
def list_orgs(ctx: AuthContext = Depends(get_auth_context)) -> list[dict]:
    # P1-10A：非 super_admin 且无组织归属时必须 fail-closed，
    # 不得因查询条件为空而回退为全量组织列表。
    if not ctx.is_super_admin and ctx.org_id is None:
        raise HTTPException(status_code=403, detail="当前身份缺少组织归属，拒绝访问组织列表")
    with SessionLocal() as db:
        stmt = db.query(Organization)
        if not ctx.is_super_admin:
            # 阶段16.1.1 F-03：组织列表按当前用户组织过滤，防止跨组织枚举
            stmt = stmt.where(Organization.id == ctx.org_id)
        rows = db.execute(stmt.order_by(Organization.created_at.desc())).scalars().all()
    return [_org_to_dict(o) for o in rows]


@router.post("/organizations", dependencies=[Depends(require_permission("org.edit"))])
def create_org(body: OrgCreate, current=Depends(get_current_user)) -> dict:
    with SessionLocal() as db:
        slug = (body.slug or body.name).lower().replace(" ", "-")
        existing = db.execute(
            db.query(Organization).where(Organization.slug == slug)
        ).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail=f"组织 slug 已存在: {slug}")
        org = Organization(name=body.name, slug=slug, status="active")
        db.add(org)
        db.commit()
        db.refresh(org)
    return _org_to_dict(org)


@router.get("/organizations/{org_id}", dependencies=[Depends(require_permission("org.view"))])
def get_org(org_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    _assert_org_access(ctx, org_id, "查看")
    with SessionLocal() as db:
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=404, detail="组织不存在")
    return _org_to_dict(org)


@router.get("/organizations/{org_id}/teams", dependencies=[Depends(require_permission("team.view"))])
def list_org_teams(org_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context)) -> list[dict]:
    _assert_org_access(ctx, org_id, "查看团队")
    with SessionLocal() as db:
        teams = db.execute(
            db.query(Team).where(Team.org_id == org_id).order_by(Team.created_at.desc())
        ).scalars().all()
    return [{"id": str(t.id), "name": t.name, "description": t.description} for t in teams]


@router.get("/organizations/{org_id}/members", dependencies=[Depends(require_permission("org.view"))])
def list_org_members(org_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context)) -> list[dict]:
    _assert_org_access(ctx, org_id, "查看成员")
    with SessionLocal() as db:
        members = db.execute(
            db.query(UserOrgMember).where(UserOrgMember.org_id == org_id)
        ).scalars().all()
        result = []
        for m in members:
            user = db.get(User, m.user_id)
            if user:
                result.append({
                    "user_id": str(user.id),
                    "username": user.username,
                    "email": user.email,
                    "role_code": m.role_code,
                    "joined_at": m.joined_at.isoformat() if m.joined_at else None,
                })
    return result


@router.post("/organizations/{org_id}/members", dependencies=[Depends(require_permission("org.manage_users"))])
def add_org_member(org_id: uuid.UUID, body: UserOrgRoleAdd,
                   ctx: AuthContext = Depends(get_auth_context)) -> dict:
    _assert_org_access(ctx, org_id, "管理成员")
    with SessionLocal() as db:
        # 验证 org / user 存在
        org = db.get(Organization, org_id)
        user = db.get(User, body.user_id)
        if org is None or user is None:
            raise HTTPException(status_code=404, detail="组织或用户不存在")
        # 验证 role_code 在租户角色白名单内（拒绝 super_admin / 未知角色）
        _validate_tenant_role(db, body.role_code)
        existing = db.execute(
            db.query(UserOrgMember).where(
                UserOrgMember.org_id == org_id, UserOrgMember.user_id == body.user_id
            )
        ).scalar_one_or_none()
        if existing:
            existing.role_code = body.role_code
        else:
            db.add(UserOrgMember(org_id=org_id, user_id=body.user_id, role_code=body.role_code))
        db.commit()
    return {"status": "ok", "action": "set", "role_code": body.role_code}


# —— Teams ——

@router.post("/teams", dependencies=[Depends(require_permission("team.edit"))])
def create_team(body: TeamCreate, current_user: dict = Depends(get_current_user)) -> dict:
    with SessionLocal() as db:
        org = db.get(Organization, body.org_id)
        if org is None:
            raise HTTPException(status_code=404, detail="组织不存在")

        # org scope 检查：非 super_admin 只能在自己所属 org 内创建 team
        if not current_user.get("is_super_admin"):
            from app.auth.resolver import ResolvedUser as _RU
            resolved = _RU(current_user["user_id"])
            resolved.load()
            org_role = resolved.org_roles.get(body.org_id)
            if org_role != "org_admin":
                raise HTTPException(
                    status_code=403,
                    detail=f"无权在组织 {body.org_id} 创建 Team（你不是该组织的 org_admin）",
                )

        team = Team(org_id=body.org_id, name=body.name, description=body.description or "")
        db.add(team)
        db.commit()
        db.refresh(team)
    return {"id": str(team.id), "org_id": str(team.org_id), "name": team.name}


@router.get("/teams/{team_id}/members", dependencies=[Depends(require_permission("team.view"))])
def list_team_members(team_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context)) -> list[dict]:
    with SessionLocal() as db:
        team = db.get(Team, team_id)
        if team is None:
            raise HTTPException(status_code=404, detail="团队不存在")
        _assert_org_access(ctx, team.org_id, "查看团队成员")
        members = db.execute(
            db.query(TeamMember).where(TeamMember.team_id == team_id)
        ).scalars().all()
        result = []
        for m in members:
            user = db.get(User, m.user_id)
            if user:
                result.append({
                    "user_id": str(user.id),
                    "username": user.username,
                    "email": user.email,
                    "role_code": m.role_code,
                })
    return result


@router.post("/teams/members", dependencies=[Depends(require_permission("team.edit"))])
def add_team_member(body: TeamMemberAdd, ctx: AuthContext = Depends(get_auth_context)) -> dict:
    with SessionLocal() as db:
        team = db.get(Team, body.team_id)
        user = db.get(User, body.user_id)
        if team is None or user is None:
            raise HTTPException(status_code=404, detail="团队或用户不存在")
        _assert_org_access(ctx, team.org_id, "管理团队成员")
        # P0-02：团队角色写入同样受租户角色白名单约束
        # P1-10A：团队级授权不得授予组织级角色 org_admin
        _validate_non_org_role(db, body.role_code, "团队")
        existing = db.execute(
            db.query(TeamMember).where(
                TeamMember.team_id == body.team_id, TeamMember.user_id == body.user_id
            )
        ).scalar_one_or_none()
        if existing:
            existing.role_code = body.role_code
        else:
            db.add(TeamMember(team_id=body.team_id, user_id=body.user_id, role_code=body.role_code))
        db.commit()
    return {"status": "ok", "action": "set", "role_code": body.role_code}


@router.delete("/teams/{team_id}/members/{user_id}", dependencies=[Depends(require_permission("team.edit"))])
def remove_team_member(team_id: uuid.UUID, user_id: uuid.UUID,
                       ctx: AuthContext = Depends(get_auth_context)) -> dict:
    with SessionLocal() as db:
        team = db.get(Team, team_id)
        if team is None:
            raise HTTPException(status_code=404, detail="团队不存在")
        _assert_org_access(ctx, team.org_id, "移除团队成员")
        m = db.execute(
            db.query(TeamMember).where(
                TeamMember.team_id == team_id, TeamMember.user_id == user_id
            )
        ).scalar_one_or_none()
        if m:
            db.delete(m)
            db.commit()
    return {"status": "ok"}


# —— Brand 直接授权（绕过 Team）——

@router.post("/brands/{brand_id}/members", dependencies=[Depends(require_permission("brand.manage_members"))])
def grant_brand_access(brand_id: uuid.UUID, body: UserBrandAccessAdd,
                       current=Depends(get_current_user),
                       ctx: AuthContext = Depends(get_auth_context)) -> dict:
    with SessionLocal() as db:
        brand = db.get(Brand, brand_id)
        if brand is None:
            raise HTTPException(status_code=404, detail="用户或品牌不存在")
        # 阶段16.1.1 F-04：品牌归属校验
        _assert_org_access(ctx, brand.org_id, "管理品牌成员")
        # P1-07：body 不得替代路径品牌；不一致直接拒绝，避免中间件采信 body.brand_id。
        if body.brand_id != brand_id:
            raise HTTPException(status_code=422, detail="body.brand_id 与路径 brand_id 不一致")
        # P1-07：以路径真实 brand_id 做资源级授权，先于用户查询与任何写入。
        assert_brand_access(ctx, brand_id, "POST /rbac/brands/{brand_id}/members")
        user = db.get(User, body.user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="用户或品牌不存在")
        # P1-10A：品牌级授权不得授予组织级角色 org_admin
        _validate_non_org_role(db, body.role_code, "品牌")
        existing = db.execute(
            db.query(UserBrandPermission).where(
                UserBrandPermission.user_id == body.user_id,
                UserBrandPermission.brand_id == brand_id,
            )
        ).scalar_one_or_none()
        if existing:
            existing.role_code = body.role_code
        else:
            grant_by = None
            if current.get("user_id"):
                try:
                    grant_by = uuid.UUID(current["user_id"])
                except ValueError:
                    pass
            db.add(UserBrandPermission(
                user_id=body.user_id, brand_id=brand_id,
                role_code=body.role_code, granted_by=grant_by,
            ))
        db.commit()
    return {"status": "ok", "role_code": body.role_code}


@router.delete("/brands/{brand_id}/members/{user_id}", dependencies=[Depends(require_permission("brand.manage_members"))])
def revoke_brand_access(brand_id: uuid.UUID, user_id: uuid.UUID,
                        ctx: AuthContext = Depends(get_auth_context)) -> dict:
    with SessionLocal() as db:
        brand = db.get(Brand, brand_id)
        if brand is None:
            raise HTTPException(status_code=404, detail="品牌不存在")
        _assert_org_access(ctx, brand.org_id, "移除品牌成员")
        # P1-07：以路径真实 brand_id 做资源级授权，先于 ACL 查询与删除。
        assert_brand_access(ctx, brand_id, "DELETE /rbac/brands/{brand_id}/members/{user_id}")
        m = db.execute(
            db.query(UserBrandPermission).where(
                UserBrandPermission.brand_id == brand_id,
                UserBrandPermission.user_id == user_id,
            )
        ).scalar_one_or_none()
        if m:
            db.delete(m)
            db.commit()
    return {"status": "ok"}


# —— Roles / Permissions 公开查询 ——

@router.get("/roles", dependencies=[Depends(require_authenticated())])
def list_roles() -> list[dict]:
    with SessionLocal() as db:
        roles = db.execute(db.query(Role).order_by(Role.is_system.desc(), Role.created_at)).scalars().all()
        result = []
        for r in roles:
            perms = db.execute(
                db.query(RolePermission.permission_code).where(RolePermission.role_id == r.id)
            ).all()
            result.append({
                "id": str(r.id), "code": r.code, "name": r.name,
                "description": r.description, "is_system": r.is_system,
                "permissions": [p[0] for p in perms],
            })
    return result


@router.get("/permissions", dependencies=[Depends(require_authenticated())])
def list_permissions() -> list[dict]:
    with SessionLocal() as db:
        rows = db.execute(db.query(Permission).order_by(Permission.category, Permission.code)).scalars().all()
    return [{"code": p.code, "name": p.name, "category": p.category, "description": p.description} for p in rows]


# —— Super Admin 用户创建（仅 super_admin 能调）——

@router.post("/users", dependencies=[Depends(require_role("super_admin"))])
def create_user(body: UserCreate) -> dict:
    from app.auth.password import hash_password
    with SessionLocal() as db:
        existing = db.execute(
            db.query(User).where((User.username == body.username) | (User.email == body.email))
        ).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail="username 或 email 已存在")
        user = User(
            username=body.username, email=body.email,
            hashed_password=hash_password(body.password),
            full_name=body.full_name,
            status="active", is_super_admin=body.is_super_admin,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return {"id": str(user.id), "username": user.username, "email": user.email,
            "is_super_admin": user.is_super_admin}


# —— Helpers ——

def _org_to_dict(o: Organization) -> dict:
    return {
        "id": str(o.id),
        "name": o.name,
        "slug": o.slug,
        "status": o.status,
        "created_at": o.created_at.isoformat() if o.created_at else None,
    }
