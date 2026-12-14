"""Google OAuth 只读授权流程（Search Console / GA4）。

安全约束：
- `client_secret` 只从服务端环境变量读取，任何接口都不返回它；
- `state` 由服务端生成随机值，数据库只保存 SHA-256 哈希 + 过期时间，且一次性消费；
- authorization code 换 token、以及 refresh token 换 access token 都只在服务端发生；
- 未配置 OAuth 客户端时抛 AnalyzeConfigError，由上层返回"未配置"，绝不伪造已连接状态。
"""
from __future__ import annotations

import hashlib
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from app.analytics.errors import AnalyticsApiError, AnalyzeConfigError, CredentialsExpiredError
from app.analytics.google_api import post_json
from app.core.config import settings
from app.models.analytics import PROVIDER_GA4, PROVIDER_GSC

SCOPES = {
    PROVIDER_GSC: ["https://www.googleapis.com/auth/webmasters.readonly"],
    PROVIDER_GA4: ["https://www.googleapis.com/auth/analytics.readonly"],
}

# OAuth state 有效期（一次性票据）
STATE_TTL_SECONDS = 600
# access token 提前 60 秒视为过期，避免边界过期
TOKEN_SKEW_SECONDS = 60


def ensure_oauth_configured() -> None:
    if not settings.google_oauth_configured:
        raise AnalyzeConfigError(
            "Google OAuth 未配置（缺少 client_id / client_secret / redirect_uri），生产授权未验证"
        )


def generate_state() -> str:
    """生成不可预测的 OAuth state（明文只回传浏览器一次）。"""
    return secrets.token_urlsafe(32)


def hash_state(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def state_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(seconds=STATE_TTL_SECONDS)


def build_authorize_url(provider: str, state: str) -> str:
    """构造 Google 授权 URL（不包含任何密钥）。"""
    ensure_oauth_configured()
    scopes = SCOPES.get(provider)
    if scopes is None:
        raise AnalyzeConfigError(f"未知的 provider: {provider}")
    params = {
        "client_id": settings.google_oauth_client_id,
        "redirect_uri": settings.google_oauth_redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        # 强制重新授权时才返回 refresh_token；首次授权必然返回
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{settings.google_oauth_authorize_endpoint}?{urlencode(params)}"


def exchange_code(code: str) -> dict:
    """用 authorization code 换 token，返回可加密落库的凭证字典。"""
    ensure_oauth_configured()
    payload = {
        "code": code,
        "client_id": settings.google_oauth_client_id,
        "client_secret": settings.google_oauth_client_secret,
        "redirect_uri": settings.google_oauth_redirect_uri,
        "grant_type": "authorization_code",
    }
    body = post_json(
        settings.google_oauth_token_endpoint,
        payload,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    access_token = str(body.get("access_token") or "")
    if not access_token:
        raise AnalyticsApiError(
            "OAuth 换取 token 失败：响应缺少 access_token",
            code="OAUTH_EXCHANGE_FAILED", retryable=False,
        )
    refresh_token = str(body.get("refresh_token") or "")
    if not refresh_token:
        raise AnalyticsApiError(
            "OAuth 未返回 refresh_token，无法进行长期只读同步，请重新授权",
            code="OAUTH_NO_REFRESH_TOKEN", retryable=False,
        )
    return credentials_from_token_payload(body)


def credentials_from_token_payload(body: dict) -> dict:
    expires_in = body.get("expires_in")
    try:
        expires_at = int(time.time()) + int(expires_in) if expires_in is not None else None
    except (TypeError, ValueError):
        expires_at = None
    return {
        "access_token": str(body.get("access_token") or ""),
        "refresh_token": str(body.get("refresh_token") or ""),
        "token_type": str(body.get("token_type") or "Bearer"),
        "scope": str(body.get("scope") or ""),
        "expires_at": expires_at,
    }


def refresh_access_token(credentials: dict) -> dict:
    """用 refresh_token 换新的 access_token，保留原 refresh_token。"""
    ensure_oauth_configured()
    refresh_token = str(credentials.get("refresh_token") or "")
    if not refresh_token:
        raise CredentialsExpiredError("连接缺少 refresh_token，需要重新授权")
    payload = {
        "client_id": settings.google_oauth_client_id,
        "client_secret": settings.google_oauth_client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    body = post_json(
        settings.google_oauth_token_endpoint,
        payload,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    if not body.get("access_token"):
        raise CredentialsExpiredError("刷新 access_token 失败，需要重新授权")
    refreshed = credentials_from_token_payload(body)
    refreshed["refresh_token"] = refresh_token
    if not refreshed.get("scope"):
        refreshed["scope"] = str(credentials.get("scope") or "")
    return refreshed


def access_token_is_fresh(credentials: dict) -> bool:
    expires_at = credentials.get("expires_at")
    if not isinstance(expires_at, (int, float)):
        return False
    return float(expires_at) - TOKEN_SKEW_SECONDS > time.time()


def auth_headers(access_token: str) -> dict:
    return {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
