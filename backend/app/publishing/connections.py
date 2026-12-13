"""P4-M07-WP1：WordPress 站点连接管理与凭证安全存储。

凭证只以服务端密文落库（见 app.security.credential_crypto）；
API 层只能看到 `credential_configured` 与指纹，任何接口都不回显凭证明文。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.adapters.publishing.wordpress import (
    WordPressError,
    validate_site_url_literal,
)
from app.core.exceptions import ConflictError, NotFoundError
from app.models import PublishingConnection
from app.security.credential_crypto import (
    CredentialCryptoError,
    credential_fingerprint,
    encrypt_secret,
)

logger = logging.getLogger("publishing.connections")

PUBLISH_MODES = frozenset({"draft", "publish"})


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_mode(mode: str) -> str:
    if mode not in PUBLISH_MODES:
        raise ValueError("发布模式仅支持 draft 或 publish")
    return mode


def _normalized_url(site_url: str) -> str:
    try:
        return validate_site_url_literal(site_url)
    except WordPressError as exc:
        raise ValueError(f"站点地址不合规：{exc.message}") from exc


def create_connection(
    db,
    *,
    brand_id: uuid.UUID,
    name: str,
    site_url: str,
    username: str,
    application_password: str,
    default_publish_mode: str = "draft",
    created_by: str | None = None,
) -> PublishingConnection:
    mode = _validate_mode(default_publish_mode)
    normalized = _normalized_url(site_url)
    duplicate = db.execute(
        select(PublishingConnection).where(
            PublishingConnection.brand_id == brand_id,
            PublishingConnection.site_url == normalized,
        )
    ).scalars().first()
    if duplicate is not None:
        raise ConflictError("该品牌下已存在同一站点地址的连接")
    try:
        ciphertext = encrypt_secret(application_password)
    except CredentialCryptoError as exc:
        raise ValueError(f"凭证加密失败：{exc}") from exc
    connection = PublishingConnection(
        brand_id=brand_id,
        platform="wordpress",
        name=name.strip(),
        site_url=normalized,
        username=username.strip(),
        credential_ciphertext=ciphertext,
        credential_fingerprint=credential_fingerprint(application_password),
        credential_updated_at=_now(),
        default_publish_mode=mode,
        created_by=created_by,
    )
    db.add(connection)
    try:
        db.commit()
    except IntegrityError as exc:  # 并发重复创建：唯一约束兜底
        db.rollback()
        raise ConflictError("该品牌下已存在同一站点地址的连接") from exc
    db.refresh(connection)
    logger.info("新增发布站点: brand=%s connection=%s", brand_id, connection.id)
    return connection


def update_connection(db, connection: PublishingConnection, **changes) -> PublishingConnection:
    if "site_url" in changes and changes["site_url"]:
        normalized = _normalized_url(changes["site_url"])
        clash = db.execute(
            select(PublishingConnection).where(
                PublishingConnection.brand_id == connection.brand_id,
                PublishingConnection.site_url == normalized,
                PublishingConnection.id != connection.id,
            )
        ).scalars().first()
        if clash is not None:
            raise ConflictError("该品牌下已存在同一站点地址的连接")
        connection.site_url = normalized
    if "default_publish_mode" in changes and changes["default_publish_mode"]:
        connection.default_publish_mode = _validate_mode(changes["default_publish_mode"])
    for field in ("name", "username", "status"):
        if changes.get(field) is not None:
            setattr(connection, field, str(changes[field]).strip())
    password = changes.get("application_password")
    if password:
        try:
            connection.credential_ciphertext = encrypt_secret(password)
        except CredentialCryptoError as exc:
            raise ValueError(f"凭证加密失败：{exc}") from exc
        connection.credential_fingerprint = credential_fingerprint(password)
        connection.credential_updated_at = _now()
        # 凭证变更后连接状态需要重新验证
        connection.last_test_status = "unknown"
        connection.last_test_error = None
    db.commit()
    db.refresh(connection)
    return connection


def delete_connection(db, connection: PublishingConnection) -> None:
    """删除站点连接；历史发布记录通过外键 SET NULL 保留。"""
    db.delete(connection)
    db.commit()
    logger.info("删除发布站点: connection=%s", connection.id)


def get_connection_for_brand(db, connection_id: uuid.UUID,
                             brand_id: uuid.UUID) -> PublishingConnection:
    connection = db.get(PublishingConnection, connection_id)
    if connection is None or connection.brand_id != brand_id:
        raise NotFoundError("发布站点", str(connection_id))
    return connection


async def test_connection(db, connection: PublishingConnection) -> dict:
    """测试连接（不发布任何内容），结果写回连接状态。"""
    from app.publishing.service import _decrypt_credential, build_client  # 局部导入避免循环

    connection.last_test_at = _now()
    try:
        credential = _decrypt_credential(connection)
        client = build_client(connection.site_url, connection.username, credential)
        async with client:
            result = await client.test_connection()
        connection.last_test_status = "ok"
        connection.last_test_error = None
        db.commit()
        return {"ok": True, "status": "ok", "message": "连接成功",
                "site_user": result.get("user_name") or None}
    except Exception as exc:  # 统一收敛为连接状态，不向调用方泄露细节栈
        code = getattr(exc, "code", None)
        message = getattr(exc, "message", None) or str(exc)
        connection.last_test_status = "failed"
        connection.last_test_error = f"{code.value if code else 'error'}: {message}"[:500]
        db.commit()
        return {"ok": False, "status": "failed",
                "message": message[:300], "site_user": None}
