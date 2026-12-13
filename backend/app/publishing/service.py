"""P4-M07-WP1：内容发布业务服务。

职责边界：
- 审批闸门（服务端强制）：只有 `approved` 且审批版本快照一致的内容才可发布；
- 幂等：同一内容版本 × 站点 × 模式只有一个发布记录，重复触发复用同一条记录；
- 结果不确定：网络超时/5xx 标记 `unknown`，绝不自动重复创建文章；
- 真实外部通信全部交给 `app.adapters.publishing.wordpress`，本模块不感知 HTTP 细节。
"""
from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.adapters.publishing.wordpress import (
    PublishErrorCode,
    WordPressClient,
    WordPressError,
    WordPressPost,
    build_slug,
    plain_text,
    to_html,
)
from app.db.session import SessionLocal
from app.models import ContentAsset, ContentVersion, PublishingConnection, PublishingRecord
from app.security.credential_crypto import CredentialCryptoError, decrypt_secret

logger = logging.getLogger("publishing.service")

STATUS_PENDING = "pending"
STATUS_PUBLISHING = "publishing"
STATUS_PUBLISHED = "published"
STATUS_DRAFT_CREATED = "draft_created"
STATUS_UNKNOWN = "unknown"
STATUS_FAILED = "failed"

FINAL_OK_STATUSES = frozenset({STATUS_PUBLISHED, STATUS_DRAFT_CREATED})
# 不可自动重试的错误：权限/凭证/配置/内容校验/SSRF
NON_RETRYABLE_CODES = frozenset({
    PublishErrorCode.CONFIG.value,
    PublishErrorCode.AUTH_FAILED.value,
    PublishErrorCode.FORBIDDEN.value,
    PublishErrorCode.SSRF_BLOCKED.value,
    PublishErrorCode.NOT_FOUND.value,
    PublishErrorCode.INVALID_RESPONSE.value,
})
# 业务侧错误码
ERR_CONTENT_NOT_APPROVED = "content_not_approved"
ERR_CONTENT_MISSING = "content_missing"
ERR_CONNECTION_MISSING = "connection_missing"
ERR_CONNECTION_DISABLED = "connection_disabled"
ERR_CROSS_BRAND = "cross_brand"
ERR_CREDENTIAL = "credential_unavailable"
ERR_INTERNAL = "internal_error"

STALE_PUBLISHING_SECONDS = 900


class PublishDenied(PermissionError):
    """审批闸门或归属校验拒绝发布。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------- 审批闸门 ----------
def publish_blockers(db, asset: ContentAsset) -> list[str]:
    """返回阻止发布的原因列表；空列表表示通过审批闸门。"""
    blockers: list[str] = []
    if asset.status != "approved":
        blockers.append(f"内容状态为 {asset.status}，未通过审批")
    version = db.execute(
        select(ContentVersion)
        .where(ContentVersion.asset_id == asset.id,
               ContentVersion.version == asset.current_version)
        .order_by(ContentVersion.created_at.desc())
        .limit(1)
    ).scalars().first()
    if version is None:
        blockers.append("缺少当前版本快照")
    elif version.status != "approved":
        blockers.append(f"当前版本 {version.version} 状态为 {version.status}，未通过审批")
    report = asset.fact_check_report or {}
    unverifiable = report.get("unverifiable_items") or []
    if unverifiable and not (asset.reviewer_note or "").strip():
        blockers.append("存在无法核验的事实且审批未留下人工确认说明")
    return blockers


def assert_publishable(db, asset: ContentAsset, *, expected_brand_id: uuid.UUID) -> ContentVersion:
    """审批闸门：任何一项不满足都拒绝发布（fail-closed）。"""
    if asset.brand_id != expected_brand_id:
        raise PublishDenied(ERR_CROSS_BRAND, "内容资产不属于目标品牌")
    blockers = publish_blockers(db, asset)
    if blockers:
        raise PublishDenied(ERR_CONTENT_NOT_APPROVED, "；".join(blockers))
    version = db.execute(
        select(ContentVersion)
        .where(ContentVersion.asset_id == asset.id,
               ContentVersion.version == asset.current_version)
        .order_by(ContentVersion.created_at.desc())
        .limit(1)
    ).scalars().first()
    if version is None:  # pragma: no cover - publish_blockers 已覆盖
        raise PublishDenied(ERR_CONTENT_NOT_APPROVED, "缺少当前版本快照")
    return version


# ---------- 幂等 ----------
def build_idempotency_key(connection_id: uuid.UUID, asset_id: uuid.UUID,
                          version_number: int, publish_mode: str) -> str:
    """确定性幂等键：同一内容版本 + 站点 + 模式唯一。"""
    return f"wp:{connection_id}:{asset_id}:{version_number}:{publish_mode}"


def _content_fingerprint(asset_id: uuid.UUID, version_number: int) -> str:
    return hashlib.sha256(f"{asset_id}:{version_number}".encode()).hexdigest()[:12]


def get_connection(db, connection_id: uuid.UUID, brand_id: uuid.UUID) -> PublishingConnection:
    connection = db.get(PublishingConnection, connection_id)
    if connection is None or connection.brand_id != brand_id:
        raise PublishDenied(ERR_CONNECTION_MISSING, "发布站点不存在或不属于该品牌")
    return connection


def create_or_get_record(
    db,
    *,
    asset: ContentAsset,
    connection: PublishingConnection,
    publish_mode: str,
    request_id: str | None,
    actor: str | None,
) -> tuple[PublishingRecord, bool]:
    """创建（或复用）发布记录；返回 (记录, 是否新建)。"""
    if connection.status != "active":
        raise PublishDenied(ERR_CONNECTION_DISABLED, "发布站点已禁用")
    version = assert_publishable(db, asset, expected_brand_id=connection.brand_id)
    key = build_idempotency_key(connection.id, asset.id, version.version, publish_mode)
    existing = db.execute(
        select(PublishingRecord).where(PublishingRecord.idempotency_key == key)
    ).scalars().first()
    if existing is not None:
        return existing, False
    record = PublishingRecord(
        brand_id=connection.brand_id,
        content_asset_id=asset.id,
        content_version_id=version.id,
        publishing_connection_id=connection.id,
        platform=connection.platform,
        publish_mode=publish_mode,
        publish_status=STATUS_PENDING,
        idempotency_key=key,
        request_id=request_id,
        created_by=actor,
    )
    db.add(record)
    try:
        db.commit()
    except Exception:
        # 并发重复提交：唯一键冲突时复用已存在记录
        db.rollback()
        existing = db.execute(
            select(PublishingRecord).where(PublishingRecord.idempotency_key == key)
        ).scalars().first()
        if existing is None:
            raise
        return existing, False
    db.refresh(record)
    return record, True


# ---------- 客户端构造（测试可替换） ----------
def build_client(site_url: str, username: str, credential: str) -> WordPressClient:
    return WordPressClient(site_url, username, credential)


def _decrypt_credential(connection: PublishingConnection) -> str:
    if not connection.credential_ciphertext:
        raise PublishDenied(ERR_CREDENTIAL, "站点未配置发布凭证")
    try:
        return decrypt_secret(connection.credential_ciphertext)
    except CredentialCryptoError as exc:
        raise PublishDenied(ERR_CREDENTIAL, f"凭证解密失败: {exc}") from exc


def _set_failure(record: PublishingRecord, code: str, message: str, *, status: str) -> None:
    record.publish_status = status
    record.last_error_code = code
    record.last_error_message = message[:2000]


# ---------- Worker 执行 ----------
async def execute_publish(record_id: uuid.UUID) -> dict:
    """执行一次发布；对重复执行、超时与不确定结果均安全。"""
    snapshot = _prepare(record_id)
    if snapshot.get("status") in {"skipped", "already_done", "in_progress", "unknown"}:
        return snapshot

    connection_id = snapshot["connection_id"]
    mode = snapshot["mode"]
    slug = snapshot["slug"]
    asset_id = snapshot["asset_id"]

    try:
        with SessionLocal() as db:
            connection = db.get(PublishingConnection, connection_id)
            if connection is None:
                return _fail(record_id, ERR_CONNECTION_MISSING, "发布站点已删除", retryable=False)
            credential = _decrypt_credential(connection)
            site_url, username = connection.site_url, connection.username
        client = build_client(site_url, username, credential)
        async with client:
            post = await _publish_once(client, snapshot, mode)
        return _succeed(record_id, asset_id, mode, post, slug)
    except PublishDenied as exc:
        return _fail(record_id, exc.code, exc.message, retryable=False)
    except WordPressError as exc:
        status = STATUS_UNKNOWN if exc.uncertain else STATUS_FAILED
        return _fail(record_id, exc.code.value, exc.message, retryable=exc.retryable,
                     status=status)
    except Exception as exc:  # pragma: no cover - 防御性兜底
        logger.exception("发布任务异常: record=%s", record_id)
        return _fail(record_id, ERR_INTERNAL, str(exc), retryable=False)


async def _publish_once(client: WordPressClient, snapshot: dict, mode: str) -> WordPressPost:
    """先按 slug 查询（幂等确认），确认不存在才创建文章。"""
    expected = "publish" if mode == "publish" else "draft"
    existing = await client.find_post_by_slug(snapshot["slug"])
    if existing is not None:
        logger.info("发布幂等命中：slug=%s 已存在文章 %s", snapshot["slug"], existing.id)
        if existing.status != expected:
            # 同名文章状态与目标不一致（例如草稿模式下已存在公开文章），
            # 不能直接当作本次发布成功，也不能再建一篇，交人工核对。
            raise WordPressError(
                PublishErrorCode.UNKNOWN,
                f"同名文章已存在但状态为 {existing.status}（期望 {expected}），需人工核对",
            )
        return existing
    return await client.create_post(
        title=snapshot["title"],
        content=snapshot["content_html"],
        excerpt=snapshot["excerpt"],
        slug=snapshot["slug"],
        status=expected,
    )


def _prepare(record_id: uuid.UUID) -> dict:
    """加行锁完成状态校验与快照提取；返回执行计划或提前结束原因。"""
    with SessionLocal() as db:
        record = db.execute(
            select(PublishingRecord).where(PublishingRecord.id == record_id).with_for_update()
        ).scalars().first()
        if record is None:
            return {"status": "skipped", "reason": "record_not_found"}
        if record.publish_status in FINAL_OK_STATUSES:
            return {"status": "already_done", "record_status": record.publish_status}
        if record.publish_status == STATUS_UNKNOWN:
            return {"status": "unknown", "reason": "result_uncertain_requires_review"}
        if record.publish_status == STATUS_PUBLISHING:
            attempted = record.last_attempt_at
            if attempted is not None:
                if attempted.tzinfo is None:
                    attempted = attempted.replace(tzinfo=timezone.utc)
                if _now() - attempted < timedelta(seconds=STALE_PUBLISHING_SECONDS):
                    return {"status": "in_progress", "reason": "already_publishing"}

        connection = db.get(PublishingConnection, record.publishing_connection_id) \
            if record.publishing_connection_id else None
        asset = db.get(ContentAsset, record.content_asset_id) \
            if record.content_asset_id else None
        if connection is None:
            _set_failure(record, ERR_CONNECTION_MISSING, "发布站点已删除", status=STATUS_FAILED)
            db.commit()
            return {"status": "skipped", "reason": ERR_CONNECTION_MISSING}
        if connection.brand_id != record.brand_id:
            _set_failure(record, ERR_CROSS_BRAND, "站点与记录品牌不一致", status=STATUS_FAILED)
            db.commit()
            return {"status": "skipped", "reason": ERR_CROSS_BRAND}
        if connection.status != "active":
            _set_failure(record, ERR_CONNECTION_DISABLED, "发布站点已禁用", status=STATUS_FAILED)
            db.commit()
            return {"status": "skipped", "reason": ERR_CONNECTION_DISABLED}
        if asset is None:
            _set_failure(record, ERR_CONTENT_MISSING, "内容资产已删除", status=STATUS_FAILED)
            db.commit()
            return {"status": "skipped", "reason": ERR_CONTENT_MISSING}
        try:
            version = assert_publishable(db, asset, expected_brand_id=record.brand_id)
        except PublishDenied as exc:
            _set_failure(record, exc.code, exc.message, status=STATUS_FAILED)
            db.commit()
            return {"status": "skipped", "reason": exc.code}

        record.publish_status = STATUS_PUBLISHING
        record.attempts = (record.attempts or 0) + 1
        record.last_attempt_at = _now()
        record.last_error_code = None
        record.last_error_message = None
        db.commit()

        title = asset.title
        return {
            "status": "ready",
            "asset_id": asset.id,
            "connection_id": connection.id,
            "mode": record.publish_mode,
            "title": title,
            "content_html": to_html(asset.body),
            "excerpt": plain_text(asset.body, 200),
            "slug": build_slug(title, suffix=_content_fingerprint(asset.id, version.version)),
            "content_version_id": version.id,
        }


def _succeed(record_id: uuid.UUID, asset_id: uuid.UUID | None, mode: str,
             post: WordPressPost, slug: str) -> dict:
    with SessionLocal() as db:
        record = db.execute(
            select(PublishingRecord).where(PublishingRecord.id == record_id).with_for_update()
        ).scalars().first()
        if record is None:  # pragma: no cover - 记录被删除
            return {"status": "skipped", "reason": "record_not_found"}
        record.external_post_id = post.id
        record.external_url = post.link
        record.external_slug = post.slug or slug
        record.publish_status = STATUS_PUBLISHED if mode == "publish" else STATUS_DRAFT_CREATED
        record.published_at = _now() if mode == "publish" else record.published_at
        record.last_error_code = None
        record.last_error_message = None
        asset = db.get(ContentAsset, asset_id) if asset_id else None
        if asset is not None and mode == "publish":
            asset.canonical_url = post.link
            asset.published_at = record.published_at
            asset.status = "published"
            asset.primary_platform = "wordpress"
        db.commit()
        return {
            "status": record.publish_status,
            "external_post_id": post.id,
            "external_url": post.link,
        }


def _fail(record_id: uuid.UUID, code: str, message: str, *, retryable: bool,
          status: str = STATUS_FAILED) -> dict:
    with SessionLocal() as db:
        record = db.execute(
            select(PublishingRecord).where(PublishingRecord.id == record_id).with_for_update()
        ).scalars().first()
        if record is None:  # pragma: no cover
            return {"status": "skipped", "reason": "record_not_found"}
        _set_failure(record, code, message, status=status)
        db.commit()
    logger.warning("发布失败: record=%s code=%s retryable=%s", record_id, code, retryable)
    return {"status": status, "error_code": code, "message": message, "retryable": retryable}


def retry_allowed(record: PublishingRecord) -> bool:
    """失败重试规则：只有明确失败且错误可重试时才允许重试。"""
    if record.publish_status != STATUS_FAILED:
        return False
    code = record.last_error_code or ""
    if code in NON_RETRYABLE_CODES:
        return False
    return code not in {
        ERR_CONTENT_NOT_APPROVED, ERR_CONTENT_MISSING, ERR_CONNECTION_MISSING,
        ERR_CONNECTION_DISABLED, ERR_CROSS_BRAND, ERR_CREDENTIAL, ERR_INTERNAL,
    }


def reset_for_retry(record: PublishingRecord) -> None:
    record.publish_status = STATUS_PENDING
    record.last_error_code = None
    record.last_error_message = None
