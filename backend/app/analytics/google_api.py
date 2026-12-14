"""Google 只读 API 的 HTTP 适配层。

这是测试唯一需要打桩的外部边界：单元测试与受控 mock 都替换 `post_json` / `get_json`，
不发起真实网络请求。生产环境必须由真实 OAuth 凭证驱动，未配置时上层会标记 NOT_VERIFIED。
"""
from __future__ import annotations

import logging

import httpx

from app.analytics.errors import (
    AnalyticsApiError,
    CredentialsExpiredError,
    ProviderTimeoutError,
    QuotaExceededError,
    RateLimitedError,
)
from app.core.config import settings

logger = logging.getLogger("analytics.google_api")

_QUOTA_REASONS = frozenset({"quotaExceeded", "dailyLimitExceeded", "usageLimits"})
_RATE_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded", "RESOURCE_EXHAUSTED"})


def _error_reason(body: object) -> str:
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    if isinstance(error, dict):
        errors = error.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            return str(errors[0].get("reason") or "")
        return str(error.get("status") or error.get("code") or "")
    return ""


def _error_message(body: object) -> str:
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or "")[:300]
    return ""


def _raise_for_status(status: int, body: object, headers: dict) -> None:
    reason = _error_reason(body)
    message = _error_message(body) or f"Google API 返回 {status}"
    if status == 401:
        raise CredentialsExpiredError()
    if status == 403 and reason in _QUOTA_REASONS:
        raise QuotaExceededError()
    if status in (403, 429) and (status == 429 or reason in _RATE_REASONS):
        retry_after = headers.get("retry-after")
        try:
            wait = float(retry_after) if retry_after else None
        except (TypeError, ValueError):
            wait = None
        # 配额耗尽不可通过重试恢复；限流可以
        if reason in _QUOTA_REASONS:
            raise QuotaExceededError()
        raise RateLimitedError(retry_after_seconds=wait)
    if status == 403:
        raise AnalyticsApiError(
            "没有访问该 Google 资源的权限（可能是属性权限不足或服务未启用）",
            code="FORBIDDEN", retryable=False, status_code=403,
        )
    if status == 400:
        raise AnalyticsApiError(
            "Google API 拒绝了请求参数", code="INVALID_REQUEST", retryable=False, status_code=400,
        )
    if status == 404:
        raise AnalyticsApiError(
            "Google 属性不存在或不可访问", code="PROPERTY_NOT_FOUND", retryable=False, status_code=404,
        )
    if status >= 500:
        raise AnalyticsApiError(
            "Google API 服务端错误", code="PROVIDER_5XX", retryable=True, status_code=status,
        )
    raise AnalyticsApiError(message, code="PROVIDER_ERROR", retryable=False, status_code=status)


def _timeout() -> httpx.Timeout:
    total = settings.analytics_http_timeout_seconds
    return httpx.Timeout(total, connect=min(10.0, total))


def _request(method: str, url: str, *, headers: dict, json_body: dict | None = None) -> dict:
    try:
        with httpx.Client(timeout=_timeout()) as client:
            resp = client.request(method, url, headers=headers, json=json_body)
    except httpx.TimeoutException as exc:
        raise ProviderTimeoutError() from exc
    except httpx.HTTPError as exc:
        raise AnalyticsApiError(
            "无法连接 Google API", code="NETWORK_ERROR", retryable=True, status_code=0
        ) from exc
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code >= 400:
        _raise_for_status(resp.status_code, body, {k.lower(): v for k, v in resp.headers.items()})
    if not isinstance(body, dict):
        raise AnalyticsApiError(
            "Google API 返回结构非法", code="INVALID_RESPONSE", retryable=False
        )
    return body


def post_json(url: str, payload: dict, headers: dict) -> dict:
    return _request("POST", url, headers=headers, json_body=payload)


def get_json(url: str, headers: dict) -> dict:
    return _request("GET", url, headers=headers)
