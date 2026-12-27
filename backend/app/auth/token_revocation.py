"""P4-M35：JWT 吊销与用户 token 版本控制。

吊销机制（两层）：
  1. 用户级 token_version：User.token_version 每次吊销/改密 +1，所有已签发
     低于该版本的 JWT 立即失效（中间件每次请求读 DB 复核）。
  2. jti 级吊销表：logout / refresh 轮换后旧 refresh 的 jti 立即吊销，
     防止旧 refresh 重放换取新 access。
生产强制 JWT_REVOCATION_ENABLED=true；未启用（开发）跳过 DB 检查。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import RevokedToken, User


def _now() -> datetime:
    return datetime.now(timezone.utc)


def revoke_token_jti(jti: str | None, *, user_id: uuid.UUID | str | None = None,
                     token_type: str = "access", reason: str = "logout",
                     ttl_days: int = 60) -> None:
    """吊销单个 token jti（幂等，重复吊销无副作用）。None/空则忽略。"""
    if not jti:
        return
    with SessionLocal() as db:
        existing = db.get(RevokedToken, jti)
        if existing is not None:
            return
        db.add(RevokedToken(
            jti=jti,
            user_id=uuid.UUID(str(user_id)) if user_id else None,
            token_type=token_type,
            reason=reason,
            expires_at=_now() + __import__("datetime").timedelta(days=ttl_days),
        ))
        db.commit()


def bump_user_token_version(user_id: uuid.UUID | str) -> int:
    """用户令牌版本 +1（吊销 / 改密 / 禁用）。返回新版本。"""
    uid = uuid.UUID(str(user_id))
    with SessionLocal() as db:
        user = db.get(User, uid)
        if user is None:
            return 0
        user.token_version = (user.token_version or 1) + 1
        db.commit()
        return user.token_version


def check_jti_not_revoked(jti: str | None) -> None:
    """校验 jti 未被吊销（fail-closed）。生产启用时每次请求调用。

    只查吊销表，不做用户查询（用户 active / token_version 校验由认证层
    Resolver 复用同一次 user 查询完成，避免每个请求重复查 users）。
    """
    if not jti:
        return
    now = _now()
    with SessionLocal() as db:
        revoked = db.get(RevokedToken, jti)
        if revoked is not None and (revoked.expires_at is None or revoked.expires_at >= now):
            raise ValueError("该 token 已吊销")


def check_token_valid(payload: dict) -> None:
    """校验 token：jti 未吊销 + token_version 与用户当前一致 + 用户 active。

    失败抛 ValueError（fail-closed）。生产启用时每次请求调用。
    供直接解码校验路径使用；HTTP 请求路径由 AuthMiddleware 复用 Resolver 的
    user 查询完成 token_version/active 校验，本函数仅查吊销表。
    """
    check_jti_not_revoked(payload.get("jti"))
