"""RBAC 鉴权中间件链（阶段 16.1 统一认证版）。

两层中间件：
1. AuthMiddleware —— 唯一认证入口，识别 JWT（Bearer）或 API Key（X-API-Key），
   构造统一的 AuthContext 挂到 request.state.auth，并向后兼容写入
   current_user / brand_id / user_id / request_id。
2. BrandAccessMiddleware —— 基于 AuthContext 做品牌访问拦截（rbac_strict=true 时强制）。
   - 三层 brand_id 提取：path UUID / query brand_id / JSON body brand_id
   - 匿名（strict）→ 401；已认证但越权 → 403；super_admin / 授权品牌 → 放行
   - API Key 不再匿名全量放行，必须落在其授权品牌集合内
   - 严格 CORS 预检（OPTIONS + Origin + Access-Control-Request-Method）透传给内层
     CORSMiddleware 短路；普通 OPTIONS 不享受此豁免，仍走强制认证

中间件顺序（main.py 中后 add 先执行）：Auth 最外层先注入身份，BrandAccess 内层读取。
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any

from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.auth.api_key_service import authenticate_db_key, authenticate_static_env_key
from app.auth.context import AuthContext
from app.auth.jwt import decode_token
from app.auth.resolver import ResolvedUser
from app.core.config import settings
from app.db.session import SessionLocal

logger = logging.getLogger("auth.middleware")

_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)

# 品牌路由前缀：仅这些路径下的 UUID 段视为 brand_id（阶段 16.1.1 声明式修复）。
# 其他资源路由（facts/{id}、api-keys/{key_id}、organizations/{org_id} 等）的
# UUID 一律不作为品牌键，由端点级资源归属校验负责。
_BRAND_PATH_PREFIX = "/api/v1/brands/"

# 公共端点（不做认证与品牌权限检查）
_PUBLIC_PREFIXES = (
    "/health", "/ready", "/live", "/metrics", "/openapi.json", "/docs", "/redoc",
    "/api/v1/plans",
    "/api/v1/auth/register",
    "/api/v1/auth/login",
    "/api/v1/auth/refresh",
)


def _is_public(path: str) -> bool:
    return any(path.startswith(p) for p in _PUBLIC_PREFIXES)


def _is_cors_preflight(request: Request) -> bool:
    """严格识别 CORS 预检请求（与 starlette CORSMiddleware 的判定保持一致）。

    必须同时满足：method == OPTIONS、携带 Origin、携带 Access-Control-Request-Method。
    预检按浏览器规范不携带凭证，且会被内层 CORSMiddleware 直接短路、不触达业务路由，
    因此可安全透传给 CORS 处理。普通 OPTIONS（缺 Origin 或 ACRM）不在此列，
    仍按原认证/品牌隔离流程处理，绝不据此放行，避免成为认证绕过入口。
    """
    if request.method != "OPTIONS":
        return False
    headers = request.headers
    return (
        headers.get("origin") is not None
        and headers.get("access-control-request-method") is not None
    )


def _build_jwt_context(payload: dict) -> AuthContext:
    """从 JWT 用户解析最新权限（走 Resolver 查库，保证禁用/移权即时生效）。"""
    user_id = uuid.UUID(payload["sub"])
    resolved = ResolvedUser(user_id)
    resolved.load()
    # P4-M35：用户不存在/非 active 时 Resolver 返回空权限集且未设 is_super_admin，
    # 但 auth_type 仍会标成 jwt。这里 fail-closed：无任何可访问品牌且非超管且无权限时，
    # 若用户非 active 则视为未认证，避免已禁用/已删除用户的未过期 JWT 仍算已认证。
    if (not resolved.is_super_admin and not resolved.accessible_brand_ids
            and not resolved.permission_codes):
        # 进一步确认是否确实是非 active 用户（否则视为无角色用户，仍允许匿名访问公开能力）
        with SessionLocal() as db:
            from app.models import User
            user = db.get(User, user_id)
            if user is None or user.status != "active":
                return AuthContext(auth_type="anonymous")
    # P4-M35：token_version 校验（复用 Resolver 已加载的 user，不额外查库）。
    # 用户吊销/改密后 token_version +1，旧 JWT 的 token_version 落后 → 视为未认证，
    # 使登录态变更在下一次请求立即生效（原 check_token_valid 的 user 查询合并于此）。
    if resolved.token_version and int(payload.get("token_version") or 0) < resolved.token_version:
        return AuthContext(auth_type="anonymous")
    org_id = next(iter(resolved.org_roles), None)
    # RISK-BE-1：role_code 必须取数据库实时主角色，不再采信 JWT 登录快照，
    # 使角色降级在下一次请求立即生效；角色缺失/未知/空集时 primary_role() 返回 None（fail-closed）。
    return AuthContext(
        auth_type="jwt",
        user_id=resolved.user_id,
        api_key_id=None,
        org_id=org_id,
        role_code=resolved.primary_role(),
        brand_ids=set(resolved.accessible_brand_ids),
        permission_codes=set(resolved.permission_codes),
        is_super_admin=resolved.is_super_admin,
    )


class AuthMiddleware(BaseHTTPMiddleware):
    """统一认证入口：JWT 与 API Key 归一为 request.state.auth。"""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        request_id = str(uuid.uuid4())
        ctx = AuthContext(auth_type="anonymous")
        current_user: dict[str, Any] | None = None
        rbac_auth_error: str | None = None
        brand_id: uuid.UUID | None = None

        if not _is_public(path):
            auth_header = request.headers.get("authorization", "")
            api_key = request.headers.get("x-api-key") or request.query_params.get("api_key")

            if auth_header.lower().startswith("bearer "):
                # —— JWT 分支 ——
                token = auth_header[7:].strip()
                try:
                    payload = decode_token(token, expected_type="access")
                    ctx = _build_jwt_context(payload)
                    current_user = {
                        "user_id": payload["sub"],
                        # RISK-BE-1：与 AuthContext.role_code 同源（Resolver 查库主角色），
                        # 不再写 JWT 登录快照，避免向后兼容字段保留陈旧高权限角色。
                        "role_code": ctx.role_code,
                        "brand_ids": [str(b) for b in ctx.brand_ids],
                        "org_id": str(ctx.org_id) if ctx.org_id else None,
                        "is_super_admin": ctx.is_super_admin,
                    }
                    if ctx.brand_ids:
                        brand_id = next(iter(ctx.brand_ids))
                except ValueError as exc:
                    rbac_auth_error = str(exc)
            elif api_key:
                # —— API Key 分支：优先数据库型 Key，再回退静态 env Key ——
                ctx = authenticate_db_key(api_key) or authenticate_static_env_key(api_key)
                if ctx is None:
                    # 无效/撤销/过期 Key：回退为匿名上下文，避免 request.state 携带 None
                    ctx = AuthContext(auth_type="anonymous")
                    rbac_auth_error = "API Key 无效、已撤销或已过期"
                elif ctx.brand_ids:
                    brand_id = next(iter(ctx.brand_ids))

        # 统一上下文 + 向后兼容字段
        request.state.auth = ctx
        request.state.request_id = request_id
        request.state.current_user = current_user
        request.state.rbac_auth_error = rbac_auth_error
        request.state.brand_id = brand_id
        request.state.user_id = str(ctx.user_id) if ctx.user_id else None

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


class BrandAccessMiddleware(BaseHTTPMiddleware):
    """基于 AuthContext 的品牌访问拦截（严格 CORS 预检透传除外）。"""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if _is_public(path):
            return await call_next(request)

        # 严格 CORS 预检：不带凭证、不触达业务，透传给内层 CORSMiddleware 短路处理。
        # 仅对三条件齐备的真实预检放行；普通 OPTIONS 不受影响，继续走品牌强制认证。
        if _is_cors_preflight(request):
            return await call_next(request)

        brand_id = self._extract_from_path(path)
        cached_body: bytes | None = None
        if brand_id is None:
            brand_id = self._extract_from_query(request)
        if brand_id is None and request.method in ("POST", "PUT", "PATCH"):
            brand_id, cached_body = await self._extract_from_body(request)

        # 无 brand_id → 交给端点级依赖做认证/权限控制
        if brand_id is None:
            return await call_next(request)

        ctx: AuthContext = getattr(request.state, "auth", AuthContext())
        rbac_auth_error = getattr(request.state, "rbac_auth_error", None)

        # strict：无任何受信凭证 → 401
        if settings.rbac_strict and not ctx.is_authenticated:
            return JSONResponse(status_code=401, content={
                "detail": rbac_auth_error or "需要 JWT 或 API Key 才能访问此品牌资源",
                "error": "RBAC_AUTH_REQUIRED",
            })

        # 宽松模式保留匿名兼容（开发/旧测试）；已认证身份则一律按作用域校验
        if not ctx.is_authenticated:
            return await call_next(request)

        if ctx.is_super_admin:
            return await call_next(request)

        if not ctx.can_access_brand(brand_id):
            logger.warning(
                "brand_access_denied type=%s id=%s brand=%s path=%s",
                ctx.auth_type, ctx.user_id or ctx.api_key_id, brand_id, path,
            )
            return JSONResponse(status_code=403, content={
                "detail": f"无权限访问品牌 {brand_id}",
                "error": "RBAC_BRAND_ACCESS_DENIED",
            })

        request.state.brand_id = brand_id
        if cached_body is not None:
            request._body = cached_body  # type: ignore[attr-defined]
        return await call_next(request)

    @staticmethod
    def _extract_from_path(path: str) -> uuid.UUID | None:
        """仅从明确声明的品牌路由路径提取 brand_id。

        阶段 16.1.1 修复：不再匹配"路径中第一个 UUID"（会把 fact_id/key_id/org_id
        等资源 UUID 误当品牌键拦截）。只有 /api/v1/brands/{uuid}[/...] 路径下的
        UUID 才是品牌资源。资源详情路由由端点级归属校验负责。
        """
        if not path.startswith(_BRAND_PATH_PREFIX):
            return None
        m = _UUID_RE.search(path)
        if not m:
            return None
        try:
            return uuid.UUID(m.group(0))
        except ValueError:
            return None

    @staticmethod
    def _extract_from_query(request: Request) -> uuid.UUID | None:
        bid = request.query_params.get("brand_id")
        if not bid:
            return None
        try:
            return uuid.UUID(bid)
        except ValueError:
            return None

    @staticmethod
    async def _extract_from_body(request: Request) -> tuple[uuid.UUID | None, bytes | None]:
        try:
            body_bytes = await request.body()
        except Exception:
            return None, None
        if not body_bytes:
            return None, None
        try:
            data = json.loads(body_bytes.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None, body_bytes
        bid = data.get("brand_id") if isinstance(data, dict) else None
        if bid:
            try:
                return uuid.UUID(bid), body_bytes
            except (ValueError, AttributeError):
                pass
        return None, body_bytes
