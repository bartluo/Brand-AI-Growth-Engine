"""外层 CORS 错误响应头中间件（Stage 17 Wave 2.2 BUG-2 修复）。

背景：请求方向为 Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → route。
BrandAccessMiddleware 的 401/403 与 RateLimitMiddleware 的 429 在 CORSMiddleware【之外】
直接 JSONResponse 短路，响应未经 CORS 加头；浏览器对带凭证的跨源请求读不到 ACAO，会把
这类本可读取的 401/403/429 退化为 TypeError: Failed to fetch，前端无法据状态码提示。

本中间件置于栈【最外层】，只做一件事：当请求 Origin 命中既有 settings.cors_origins
白名单时，给最终响应补上与内层 CORSMiddleware 一致的 Access-Control-Allow-Origin /
Access-Control-Allow-Credentials / Vary: Origin，使外层短路的错误响应也能被合法前端读取。

安全边界（必须严格保持）：
- 不做任何认证/授权/品牌隔离判定，不改变状态码与响应体，只增补响应头；
- 白名单复用 settings.cors_origins，绝不新增 "*"，绝不扩大允许范围；
- 非白名单 Origin 一律不加头（保持浏览器拦截，等同修复前的 fail-closed 行为）；
- 预检 OPTIONS 仍由内层 CORSMiddleware 短路处理，本中间件不为预检做任何放行。
"""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import settings


class CorsErrorHeadersMiddleware(BaseHTTPMiddleware):
    """给外层中间件短路产生的错误响应补 CORS 头（仅限白名单 Origin）。"""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        origin = request.headers.get("origin")
        # 仅对来自白名单 Origin 的跨源请求补头；同源或非法 Origin 不处理。
        if origin and origin in settings.cors_origins:
            # 内层 CORSMiddleware 已对正常业务响应设置 ACAO；这里用 setdefault 语义避免重复头。
            if "access-control-allow-origin" not in response.headers:
                response.headers["Access-Control-Allow-Origin"] = origin
            if "access-control-allow-credentials" not in response.headers:
                # 与 CORSMiddleware(allow_credentials=True) 保持一致
                response.headers["Access-Control-Allow-Credentials"] = "true"
            # 标记响应随 Origin 变化，避免 CDN/浏览器缓存跨 Origin 复用
            vary = response.headers.get("vary")
            if not vary or "origin" not in vary.lower():
                response.headers["Vary"] = "Origin" if not vary else f"{vary}, Origin"
        return response
