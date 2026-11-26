"""API Key 鉴权中间件与多品牌隔离校验。"""
from __future__ import annotations

import hmac

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.core.config import settings

# 无需鉴权的路径：健康检查、文档、OpenAPI
PUBLIC_PATHS = {"/health", "/ready", "/docs", "/redoc", "/openapi.json"}


class APIKeyMiddleware(BaseHTTPMiddleware):
    """对所有 /api/v1 业务接口强制 X-API-Key 校验（可通过开关关闭）。"""

    async def dispatch(self, request: Request, call_next):
        if not settings.require_api_key:
            return await call_next(request)

        path = request.url.path
        if path in PUBLIC_PATHS or not path.startswith("/api/v1"):
            return await call_next(request)

        provided = request.headers.get("X-API-Key", "")
        if not provided:
            return JSONResponse(status_code=401, content={
                "code": "UNAUTHORIZED", "message": "缺少 X-API-Key 请求头"})

        # 恒定时间比较，防止时序侧信道
        for valid in settings.valid_api_keys:
            if hmac.compare_digest(provided, valid):
                return await call_next(request)
        return JSONResponse(status_code=401, content={
            "code": "INVALID_API_KEY", "message": "API Key 无效"})
