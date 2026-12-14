"""M14 限流中间件 — 基于 brand_id 的滑动窗口限流。

Redis 不可用时自动降级为进程内存限流（单进程有效，多 worker 需 Redis）。
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("middleware.rate_limit")

# 默认：每 brand 60 req/min
DEFAULT_WINDOW_SECONDS = 60
DEFAULT_MAX_REQUESTS = 60


class InMemoryRateLimiter:
    """进程内滑动窗口（单 worker 场景够用）。"""

    def __init__(self, window_seconds: int = DEFAULT_WINDOW_SECONDS, max_requests: int = DEFAULT_MAX_REQUESTS):
        self.window = window_seconds
        self.max = max_requests
        self._requests: dict[str, deque[float]] = defaultdict(deque)

    def is_allowed(self, key: str) -> tuple[bool, dict]:
        now = time.time()
        q = self._requests[key]
        # 清掉过期请求
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.max:
            return False, {"limit": self.max, "remaining": 0, "reset": int(self.window - (now - q[0]))}
        q.append(now)
        remaining = max(0, self.max - len(q))
        return True, {"limit": self.max, "remaining": remaining, "reset": self.window}


class RateLimitMiddleware(BaseHTTPMiddleware):
    """每 brand_id 限流；API Key 中间件之前已注入 request.state.brand_id。"""

    SKIP_PREFIXES = (
        "/health", "/ready", "/live", "/metrics", "/openapi.json", "/docs",
        # P4-M14：公开采集入口按"属性 + 客户端"独立限流（app/tracking/privacy.py），
        # 不走按 brand_id 的全局限流，避免所有匿名站点共享同一计数桶。
        "/api/v1/tracking/events",
        "/api/v1/tracking/sdk.js",
    )
    _instance: "RateLimitMiddleware | None" = None  # 模块级引用，测试用

    def __init__(self, app, window_seconds: int = DEFAULT_WINDOW_SECONDS,
                 max_requests: int = DEFAULT_MAX_REQUESTS):
        super().__init__(app)
        self.limiter = InMemoryRateLimiter(window_seconds, max_requests)
        RateLimitMiddleware._instance = self

    def reset(self) -> None:
        """清空限流计数（测试用）。"""
        self.limiter._requests.clear()

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if any(path.startswith(prefix) for prefix in self.SKIP_PREFIXES):
            return await call_next(request)

        brand_id = getattr(request.state, "brand_id", None) or "anonymous"
        key = f"brand:{brand_id}:{path.split('/')[1]}"

        allowed, info = self.limiter.is_allowed(key)
        if not allowed:
            logger.warning("rate_limit:blocked key=%s info=%s", key, info)
            return JSONResponse(
                status_code=429,
                content={"detail": "请求过于频繁，请稍后重试", "rate_limit": info},
                headers={
                    "X-RateLimit-Limit": str(info["limit"]),
                    "X-RateLimit-Remaining": "0",
                    "Retry-After": str(info["reset"]),
                },
            )
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(info["limit"])
        response.headers["X-RateLimit-Remaining"] = str(info["remaining"])
        return response
