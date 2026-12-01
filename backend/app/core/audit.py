"""API 审计日志中间件 — 每请求一条 audit_logs 记录（阶段 16.1 身份关联版）。

身份统一来自 request.state.auth（AuthContext）：
- JWT 请求记录 user_id + auth_type=jwt
- API Key 请求记录 api_key_id + auth_type=api_key（不伪造 user_id）
- 匿名请求 auth_type=anonymous
不阻塞主流程，审计写入失败只记 logging。绝不记录明文凭证。
"""
from __future__ import annotations

import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.auth.context import AuthContext
from app.db.session import SessionLocal
from app.models import AuditLog

logger = logging.getLogger("middleware.audit")

# 审计中必须脱敏的 query 参数名（小写匹配）
_SENSITIVE_PARAMS = {
    "password", "token", "access_token", "refresh_token",
    "api_key", "secret", "jwt", "authorization",
}


def _sanitize_query(query: str) -> str:
    """剔除 query string 中的敏感参数值。"""
    if not query:
        return ""
    parts = []
    for pair in query.split("&"):
        if "=" in pair:
            k, v = pair.split("=", 1)
            if k.lower() in _SENSITIVE_PARAMS:
                parts.append(f"{k}=***")
                continue
        parts.append(pair)
    return "&".join(parts)


class AuditMiddleware(BaseHTTPMiddleware):
    """每请求一条 AuditLog，身份与请求上下文完整关联。"""

    SKIP_PREFIXES = ("/health", "/ready", "/live", "/metrics", "/openapi.json", "/docs", "/redoc")

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        if any(path.startswith(prefix) for prefix in self.SKIP_PREFIXES):
            return await call_next(request)

        started = time.perf_counter()
        response = await call_next(request)
        duration_ms = int((time.perf_counter() - started) * 1000)

        ctx: AuthContext = getattr(request.state, "auth", AuthContext())
        request_id = getattr(request.state, "request_id", None)
        brand_id = getattr(request.state, "brand_id", None)

        try:
            with SessionLocal() as db:
                db.add(AuditLog(
                    method=request.method,
                    path=path,
                    query=_sanitize_query(str(request.url.query)),
                    status_code=response.status_code,
                    duration_ms=duration_ms,
                    brand_id=brand_id,
                    # JWT 用户才写 user_id；API Key 不伪造用户身份
                    user_id=str(ctx.user_id) if ctx.user_id else None,
                    ip=request.client.host if request.client else None,
                    user_agent=request.headers.get("user-agent", "")[:500],
                    call_source="api",
                    # 阶段 16.1 统一身份字段
                    auth_type=ctx.auth_type,
                    org_id=ctx.org_id,
                    api_key_id=ctx.api_key_id,
                    role_code=ctx.role_code,
                    request_id=request_id,
                ))
                db.commit()
        except Exception as exc:
            logger.warning("audit_log: write failed path=%s err=%s", path, exc)

        return response
