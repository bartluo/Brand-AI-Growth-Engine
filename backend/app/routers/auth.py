"""Auth 端点：register / login / refresh / me。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.dependencies import get_resolved_user, require_authenticated
from app.auth.jwt import create_access_token, create_refresh_token, decode_token
from app.auth.password import hash_password, verify_password
from app.auth.resolver import ResolvedUser
from app.db.session import SessionLocal
from app.models import Organization, Team, TeamMember, User, UserBrandPermission

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    email: str = Field(max_length=255)
    password: str = Field(min_length=6, max_length=128)
    full_name: str | None = None
    # 首次注册自动创建 Organization + 自己作为 org_admin（若 org_slug 已存在则加入）
    org_name: str | None = Field(default=None, description="组织名")
    org_slug: str | None = Field(default=None, description="组织 slug（自动从 org_name 生成）")


class LoginRequest(BaseModel):
    username: str | None = None
    email: str | None = None
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


def _org_slug(org_name: str, org_slug: str | None) -> str:
    return (org_slug or org_name).lower().replace(" ", "-")


@router.post("/register")
def register(body: RegisterRequest) -> TokenResponse:
    with SessionLocal() as db:
        # 检查 username / email 不重复
        existing = db.execute(
            select(User).where((User.username == body.username) | (User.email == body.email))
        ).scalar_one_or_none()
        if existing:
            raise HTTPException(status_code=409, detail="username 或 email 已被注册")

        # P0-01：公开注册只能创建新组织，不得加入已有组织。
        # 未经验证的组织名/slug 不能作为组织授权凭证；slug 冲突必须在任何写入前 fail-closed。
        if body.org_name:
            slug = _org_slug(body.org_name, body.org_slug)
            if db.execute(
                select(Organization).where(Organization.slug == slug)
            ).scalar_one_or_none() is not None:
                raise HTTPException(
                    status_code=409,
                    detail=f"组织标识 {slug} 已存在，公开注册不能加入已有组织",
                )

        # 创建 User
        user = User(
            username=body.username,
            email=body.email,
            hashed_password=hash_password(body.password),
            full_name=body.full_name,
            status="active",
        )
        db.add(user)
        db.flush()

        # 创建 Organization（仅新组织）
        org = None
        if body.org_name:
            org = Organization(name=body.org_name, slug=slug, status="active")
            db.add(org)
            db.flush()

            # 加 org_member，角色 org_admin
            from app.models import UserOrgMember
            db.add(UserOrgMember(org_id=org.id, user_id=user.id, role_code="org_admin"))

        # 创建默认 Team（如果有 Org）
        if org is not None:
            default_team = db.execute(
                select(Team).where(Team.org_id == org.id, Team.name == "默认团队")
            ).scalar_one_or_none()
            if default_team is None:
                default_team = Team(org_id=org.id, name="默认团队", description="")
                db.add(default_team)
                db.flush()
            db.add(TeamMember(team_id=default_team.id, user_id=user.id, role_code="org_admin"))

        db.commit()
        db.refresh(user)

        user_id = user.id
    # 签发 token（在会话外只使用已提取的 user_id，避免 detached 实例属性访问）
    return _issue_tokens(user_id)


@router.post("/login")
def login(body: LoginRequest) -> TokenResponse:
    with SessionLocal() as db:
        if body.username:
            user = db.execute(
                select(User).where(User.username == body.username)
            ).scalar_one_or_none()
        elif body.email:
            user = db.execute(
                select(User).where(User.email == body.email)
            ).scalar_one_or_none()
        else:
            raise HTTPException(status_code=400, detail="需要 username 或 email")

        if user is None:
            raise HTTPException(status_code=401, detail="账号或密码错误")
        if user.status != "active":
            raise HTTPException(status_code=403, detail="账号已禁用")
        if not verify_password(body.password, user.hashed_password):
            raise HTTPException(status_code=401, detail="账号或密码错误")

        # 更新 last_login_at
        user.last_login_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(user)

        user_id = user.id
    return _issue_tokens(user_id)


@router.post("/refresh")
def refresh(body: dict) -> TokenResponse:
    refresh_token = body.get("refresh_token")
    if not refresh_token:
        raise HTTPException(status_code=400, detail="需要 refresh_token")
    try:
        payload = decode_token(refresh_token, expected_type="refresh")
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    user_id = payload["sub"]
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or user.status != "active":
            raise HTTPException(status_code=401, detail="用户不存在或已禁用")

        user_id_ref = user.id
    return _issue_tokens(user_id_ref)


@router.get("/me", dependencies=[Depends(require_authenticated())])
def me(resolved: ResolvedUser = Depends(get_resolved_user)) -> dict[str, Any]:
    """当前登录用户信息 + 权限快照。"""
    resolved.load()
    with SessionLocal() as db:
        user = db.get(User, resolved.user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="用户不存在")
    return {
        "user": {
            "id": str(user.id),
            "username": user.username,
            "email": user.email,
            "full_name": user.full_name,
            "is_super_admin": user.is_super_admin,
            "status": user.status,
        },
        "roles": list(set(resolved.roles)),
        "accessible_brands_count": len(resolved.accessible_brand_ids),
        "total_permissions": len(resolved.permission_codes),
        "brand_roles": {str(bid): role for bid, role in resolved.brand_roles.items()},
        "org_roles": {str(oid): role for oid, role in resolved.org_roles.items()},
    }


def _issue_tokens(user_id: uuid.UUID) -> TokenResponse:
    resolved = ResolvedUser(user_id)
    resolved.load()

    # 主要角色：最高优先级的 role
    if resolved.is_super_admin:
        main_role = "super_admin"
    elif resolved.brand_roles:
        main_role = max(resolved.brand_roles.values(), key=lambda r: (
            6 if r == "super_admin" else 5 if r == "org_admin" else
            4 if r == "brand_manager" else 3 if r == "content_editor" else
            2 if r == "analyst" else 1
        ))
    elif resolved.org_roles:
        main_role = max(resolved.org_roles.values(), key=lambda r: (
            6 if r == "super_admin" else 5 if r == "org_admin" else 1
        ))
    else:
        main_role = "viewer"

    access = create_access_token(
        user_id=user_id, role_code=main_role,
        brand_ids=list(resolved.accessible_brand_ids),
        is_super_admin=resolved.is_super_admin,
    )
    refresh = create_refresh_token(user_id)

    from app.core.config import settings
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
    )
