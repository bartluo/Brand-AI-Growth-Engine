"""RBAC 依赖注入 — FastAPI Depends 装饰器（阶段 16.1 统一认证版）。

用法示例（细粒度 permission）：
    @router.post("/content/publish")
    def publish(..., _=Depends(require_permission("content.publish"))): ...

认证身份统一来自 request.state.auth（AuthContext），JWT 与 API Key 走同一套判定。
品牌访问由 BrandAccessMiddleware 全局拦截；本模块负责"是否登录"与"是否有权限码/角色"。
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from app.auth.context import AuthContext
from app.auth.resolver import ResolvedUser
from app.core.config import settings


def get_auth_context(request: Request) -> AuthContext:
    """返回统一认证上下文（任何请求都有，匿名时 auth_type=anonymous）。"""
    ctx = getattr(request.state, "auth", None)
    if ctx is None:
        ctx = AuthContext(auth_type="anonymous")
    return ctx


def _get_request_state(request: Request) -> dict | None:
    return getattr(request.state, "current_user", None)


async def get_current_user(request: Request) -> dict:
    """返回 current_user dict（兼容旧调用）。

    宽松模式（rbac_strict=false）允许匿名：返回 {user_id=None, anonymous=True}。
    严格模式必须有受信身份（JWT 或 API Key）。
    """
    current = getattr(request.state, "current_user", None)
    ctx: AuthContext = get_auth_context(request)
    if current is None:
        err = getattr(request.state, "rbac_auth_error", None)
        if settings.rbac_strict:
            # strict 下 API Key 也视为已认证，但没有 current_user（JWT 专属）
            if ctx.is_authenticated:
                return {
                    "user_id": str(ctx.user_id) if ctx.user_id else None,
                    "role_code": ctx.role_code,
                    "auth_type": ctx.auth_type,
                    "api_key_id": str(ctx.api_key_id) if ctx.api_key_id else None,
                }
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=err or "需要登录（JWT 或 API Key 缺失）",
            )
        return {"user_id": None, "anonymous": True}
    return current


async def get_resolved_user(request: Request) -> ResolvedUser:
    """返回 JWT 用户的 ResolvedUser。纯 API Key / 匿名无法解析为用户 → 401。"""
    ctx = get_auth_context(request)
    if ctx.user_id is None:
        raise HTTPException(status_code=401, detail="需要 JWT 登录用户")
    return ResolvedUser(ctx.user_id)


def require_authenticated():
    """依赖：任何受信身份（JWT 或 API Key）即可。

    strict 模式：匿名 → 401。
    宽松模式（dev，rbac_strict=false）：匿名放行，保留本地/旧测试兼容。
    """
    async def _check(request: Request) -> AuthContext:
        ctx = get_auth_context(request)
        if not ctx.is_authenticated:
            if settings.rbac_strict:
                err = getattr(request.state, "rbac_auth_error", None)
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=err or "需要认证（JWT 或 API Key）",
                )
        return ctx
    _check.guard = ("authenticated",)  # type: ignore[attr-defined]
    return _check


def require_role(*allowed_roles: str):
    """依赖：要求 JWT/API Key 绑定角色在 allowed_roles 中。

    P0-02：平台超级管理员身份只认 users.is_super_admin 权威字段。
    `require_role("super_admin")` 不得因 role_code 字符串（含历史遗留租户角色）而放行。
    其余租户级角色语义保持不变；真实 super_admin 仍可访问所有受角色保护的端点。

    宽松模式匿名请求放行（兼容 dev）；strict 模式匿名 401。
    """
    async def _check(request: Request):
        ctx = get_auth_context(request)
        if not ctx.is_authenticated:
            if settings.rbac_strict:
                raise HTTPException(status_code=401, detail="需要认证")
            return True
        if "super_admin" in allowed_roles:
            if not ctx.is_super_admin:
                raise HTTPException(
                    status_code=403,
                    detail=(
                        f"角色 {ctx.role_code} 无权操作（需要 {allowed_roles} 之一；"
                        "平台超级管理员只认 is_super_admin）"
                    ),
                )
            return True
        if ctx.is_super_admin:
            return True
        if ctx.role_code not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail=f"角色 {ctx.role_code} 无权操作（需要 {allowed_roles} 之一）",
            )
        return True
    _check.guard = ("role", tuple(allowed_roles))  # type: ignore[attr-defined]
    return _check


def require_permission(*required_perms: str):
    """依赖：要求上下文拥有 required_perms 中至少一个权限码。

    JWT 用户的权限来自 Resolver；API Key 的权限来自其作用域白名单 ∩ 角色权限。
    super_admin 自动通过。
    strict 模式：匿名 → 401；已认证但缺权限 → 403。
    宽松模式（dev）：匿名放行以兼容旧测试，已认证身份仍正常校验权限。
    """
    async def _check(request: Request):
        ctx = get_auth_context(request)
        if not ctx.is_authenticated:
            if settings.rbac_strict:
                raise HTTPException(status_code=401, detail="需要认证")
            return True
        if ctx.is_super_admin:
            return True
        if not ctx.has_any_permission(list(required_perms)):
            raise HTTPException(
                status_code=403,
                detail=f"缺少权限: 需要 {required_perms}",
            )
        return True
    _check.guard = ("permission", tuple(required_perms))  # type: ignore[attr-defined]
    return _check


def require_brand_access(brand_id_param: str = "brand_id"):
    async def _check(request: Request, brand_id: uuid.UUID = None) -> bool:
        raise NotImplementedError("由包装函数调用")
    return _check


def _validate_brand_access(user_id: str, brand_id: uuid.UUID, request_label: str = "") -> None:
    """底层校验：如果 user_id 无权访问 brand_id，抛 HTTPException(403)。"""
    resolved = ResolvedUser(user_id)
    resolved.load()
    if not resolved.can_access_brand(brand_id):
        label = f"（{request_label}）" if request_label else ""
        raise HTTPException(
            status_code=403,
            detail=f"无权限访问品牌 {brand_id}{label}",
            headers={"X-RBAC-Error": "RBAC_BRAND_ACCESS_DENIED"},
        )
