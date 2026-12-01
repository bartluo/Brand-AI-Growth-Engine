"""JWT encode / decode — 基于 PyJWT。

支持 access_token（短过期，默认 60min）+ refresh_token（长过期，默认 30d）。
Token payload 极简：sub=user_id, role_code, brand_ids[], org_id, type=access|refresh。
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from app.core.config import settings

logger = logging.getLogger("auth.jwt")


def create_access_token(user_id: uuid.UUID | str, *, role_code: str = "viewer",
                        brand_ids: list[uuid.UUID | str] | None = None,
                        org_id: uuid.UUID | str | None = None,
                        org_role: str | None = None,
                        is_super_admin: bool = False) -> str:
    """签发 access token（60min 过期）。"""
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": "access",
        "role_code": role_code,
        "brand_ids": [str(b) for b in (brand_ids or [])],
        "org_id": str(org_id) if org_id else None,
        "org_role": org_role,
        "is_super_admin": is_super_admin,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_access_token_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_refresh_token(user_id: uuid.UUID | str) -> str:
    """签发 refresh token（30d 过期）。"""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "type": "refresh",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=settings.jwt_refresh_token_expire_days)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str, *, expected_type: str | None = None) -> dict[str, Any]:
    """解签 JWT，返回 payload dict。

    验证失败（过期/签名错/格式错）抛 ValueError，由上层中间件处理。
    """
    try:
        payload = jwt.decode(token, settings.jwt_secret,
                             algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError:
        raise ValueError("JWT 已过期")
    except jwt.InvalidTokenError as exc:
        raise ValueError(f"JWT 无效: {exc}")

    if expected_type and payload.get("type") != expected_type:
        raise ValueError(f"JWT type 不匹配: 期望 {expected_type}, 实际 {payload.get('type')}")
    return payload
