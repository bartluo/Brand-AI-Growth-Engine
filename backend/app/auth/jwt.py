"""JWT encode / decode — 基于 PyJWT（P4-M35 加固版）。

支持 access_token（短过期，默认 60min）+ refresh_token（长过期，默认 30d）。
Token payload 含 jti（唯一标识）+ token_version（用户吊销版本），并带 iss/aud：
  - jti + token_version：生产启用 JWT_REVOCATION_ENABLED=true 时，吊销立即生效；
  - iss / aud：固定签发方与受众，防止跨服务误用 token；
  - refresh 轮换：每次 refresh 旧 refresh 的 jti 立即吊销，防重放。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from app.core.config import settings

logger = logging.getLogger("auth.jwt")

# 固定签发方与受众（生产强制；开发默认兼容）
ISSUER = "bage-auth"
ACCESS_AUDIENCE = "bage-api"
REFRESH_AUDIENCE = "bage-refresh"


def create_access_token(user_id: uuid.UUID | str, *, role_code: str = "viewer",
                        brand_ids: list[uuid.UUID | str] | None = None,
                        org_id: uuid.UUID | str | None = None,
                        org_role: str | None = None,
                        is_super_admin: bool = False,
                        token_version: int = 1) -> str:
    """签发 access token（60min 过期）。"""
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iss": ISSUER,
        "aud": ACCESS_AUDIENCE,
        "token_version": token_version,
        "role_code": role_code,
        "brand_ids": [str(b) for b in (brand_ids or [])],
        "org_id": str(org_id) if org_id else None,
        "org_role": org_role,
        "is_super_admin": is_super_admin,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_access_token_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_refresh_token(user_id: uuid.UUID | str, *, token_version: int = 1) -> str:
    """签发 refresh token（30d 过期）。"""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "type": "refresh",
        "jti": str(uuid.uuid4()),
        "iss": ISSUER,
        "aud": REFRESH_AUDIENCE,
        "token_version": token_version,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=settings.jwt_refresh_token_expire_days)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str, *, expected_type: str | None = None) -> dict[str, Any]:
    """解签 JWT，返回 payload dict。

    验证失败（过期/签名错/格式错）抛 ValueError，由上层中间件处理。
    生产启用吊销时校验 iss / aud / jti / token_version（含吊销表）。
    """
    try:
        # 用 options 关闭 PyJWT 对 aud/iss 的“要求 claim 存在”式校验（存量 token 可能无 aud/iss），
        # 改为下方仅当 payload 声明了 aud/iss 时才比对（生产新签发 token 均带 iss/aud，强制生效）。
        payload = jwt.decode(
            token, settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"verify_aud": False, "verify_iss": False},
        )
    except jwt.ExpiredSignatureError:
        raise ValueError("JWT 已过期")
    except jwt.InvalidTokenError as exc:
        raise ValueError(f"JWT 无效: {exc}")

    if settings.jwt_revocation_enabled:
        # R1（P1）：生产环境必须强制 iss/aud 存在且正确，不得无期限接受缺少
        # iss/aud 的旧 token；开发环境仅当声明时才比对（兼容存量无 iss/aud token）。
        iss = payload.get("iss")
        if settings.is_production:
            if iss is None:
                raise ValueError("JWT 无效: 缺少 iss")
            if iss != ISSUER:
                raise ValueError("JWT 无效: Invalid issuer")
        elif iss is not None and iss != ISSUER:
            raise ValueError("JWT 无效: Invalid issuer")
        expected_aud = (
            ACCESS_AUDIENCE if expected_type == "access"
            else REFRESH_AUDIENCE if expected_type == "refresh"
            else None
        )
        if expected_aud:
            aud = payload.get("aud")
            if settings.is_production:
                if aud is None:
                    raise ValueError("JWT 无效: 缺少 aud")
                if aud != expected_aud:
                    raise ValueError("JWT 无效: Invalid audience")
            elif aud is not None and aud != expected_aud:
                raise ValueError("JWT 无效: Invalid audience")

    if expected_type and payload.get("type") != expected_type:
        raise ValueError(f"JWT type 不匹配: 期望 {expected_type}, 实际 {payload.get('type')}")

    if settings.jwt_revocation_enabled:
        # R1：生产环境 jti 必须存在（吊销表锚点），缺失即拒绝（fail-closed）。
        if settings.is_production and not payload.get("jti"):
            raise ValueError("JWT 无效: 缺少 jti")
        from app.auth.token_revocation import check_token_valid
        try:
            check_token_valid(payload)
        except ValueError as exc:
            raise ValueError(str(exc))
    return payload
