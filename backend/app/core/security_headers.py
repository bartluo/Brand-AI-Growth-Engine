"""M14 安全响应头中间件。"""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """给所有响应加安全头。

    参考 OWASP: Content-Security-Policy / X-Frame-Options / X-Content-Type-Options /
    Referrer-Policy / Strict-Transport-Security（生产 HTTPS 生效）。
    """

    SECURITY_HEADERS = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    }

    CSP = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: https:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )

    HSTS = "max-age=31536000; includeSubDomains"

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        for k, v in self.SECURITY_HEADERS.items():
            response.headers[k] = v
        response.headers["Content-Security-Policy"] = self.CSP
        # 只有生产 HTTPS 环境才加 HSTS（开发 localhost 不加）
        host = request.headers.get("host", "")
        is_secure = request.url.scheme == "https" or host.endswith(":443")
        if is_secure and not host.startswith("localhost") and not host.startswith("127.0.0.1"):
            response.headers["Strict-Transport-Security"] = self.HSTS
        return response
