"""P4-M12 SEO/GEO 数据分析服务层。

职责边界：
- 连接管理：品牌隔离、属性类型校验、凭证加密、OAuth state 一次性校验；
- 同步执行：只读拉取、幂等 upsert、受控重试、失败不改写为成功；
- 查询聚合：严格按"维度粒度"取数，避免把不同粒度行相加造成重复计算；
- 内容 URL 关联：来自真实发布记录或人工确认，绝不按标题相似度自动归属。

数据事实来源：
- 连接状态、同步任务状态以数据库为准；
- 外部指标只来自 Google 返回；
- 未连接 / 无数据 / 未匹配 用 `data_state` 明确表达，绝不返回编造的 0。
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Select, and_, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.analytics import ga4, google_oauth, search_console
from app.analytics.errors import AnalyticsApiError, AnalyzeConfigError
from app.analytics.url_utils import (
    InvalidUrlError,
    normalize_url,
    page_key_from_path,
    path_key_of_normalized,
    validate_url,
)
from app.auth.context import AuthContext
from app.core.config import settings
from app.core.exceptions import AppError, NotFoundError
from app.db.session import SessionLocal
from app.growth_automation.outbox import emit_business_event
from app.models import (
    AnalyticsConnection,
    AnalyticsPageMapping,
    AnalyticsSyncJob,
    Brand,
    ContentAsset,
    ContentVersion,
    PublishingRecord,
    SearchPerformanceDaily,
    WebAnalyticsDaily,
)
from app.models.analytics import PROVIDER_GA4, PROVIDER_GSC, PROVIDERS
from app.security.credential_crypto import (
    CredentialCryptoError,
    credential_fingerprint,
    decrypt_secret,
    encrypt_secret,
)

logger = logging.getLogger("analytics.service")


class ApiException(AppError):
    """带 HTTP 状态的业务异常（与现有 AppError 处理器兼容）。"""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(code=code, message=message, status_code=status_code)


PROVIDER_LABELS = {
    PROVIDER_GSC: "Google Search Console",
    PROVIDER_GA4: "Google Analytics 4",
}

# Search Console 同步的维度组合（每个组合一个粒度层，聚合时不会互相叠加）
GSC_DIMENSION_SETS: tuple[tuple[str, ...], ...] = (
    ("date", "search_type"),
    ("date", "query"),
    ("date", "page"),
    ("date", "device"),
    ("date", "country"),
)
# GA4 同步的维度组合
GA4_DIMENSION_SETS: tuple[tuple[str, ...], ...] = (
    ("date",),
    ("date", "pagePath"),
    ("date", "sessionSource", "sessionMedium"),
    ("date", "deviceCategory"),
    ("date", "country"),
)

MAX_DATE_RANGE_DAYS = 480
UPSERT_CHUNK = 500
COUNTRY_LENGTH = 10


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _actor(auth: AuthContext) -> str:
    if auth.user_id:
        return f"user:{auth.user_id}"
    if auth.api_key_id:
        return f"apikey:{auth.api_key_id}"
    return "anonymous"


# ============================================================
# 品牌与连接
# ============================================================

def _resolve_brand(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    brand = db.get(Brand, brand_id)
    if brand is None:
        raise ApiException(404, "BRAND_NOT_FOUND", "品牌不存在")
    return brand.id


def _validate_property(provider: str, property_id: str) -> str:
    value = (property_id or "").strip()
    if not value:
        raise ApiException(422, "PROPERTY_REQUIRED", "必须提供 Google 属性 ID")
    if provider == PROVIDER_GSC:
        if not (value.startswith("http://") or value.startswith("https://") or value.startswith("sc-domain:")):
            raise ApiException(
                422, "PROPERTY_INVALID",
                "Search Console 属性必须是站点地址（https://…）或 sc-domain: 形式",
            )
        if value.startswith("http"):
            try:
                validate_url(value)
            except InvalidUrlError as exc:
                raise ApiException(422, "PROPERTY_INVALID", f"站点属性不合法：{exc}") from exc
        return value
    if provider == PROVIDER_GA4:
        if not value.isdigit():
            raise ApiException(422, "PROPERTY_INVALID", "GA4 Property ID 必须是纯数字")
        return value
    raise ApiException(422, "PROVIDER_INVALID", f"不支持的数据源类型：{provider}")


def _connection_out(row: AnalyticsConnection) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "provider": row.provider,
        "provider_label": PROVIDER_LABELS.get(row.provider, row.provider),
        "property_id": row.property_id,
        "property_name": row.property_name,
        "connection_status": row.connection_status,
        "credential_configured": bool(row.encrypted_credentials),
        "credential_fingerprint": row.credential_fingerprint,
        "last_sync_at": row.last_sync_at,
        "last_error": row.last_error,
        "last_error_at": row.last_error_at,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def get_connection_row(db: Session, auth: AuthContext, connection_id: uuid.UUID) -> AnalyticsConnection:
    row = db.get(AnalyticsConnection, connection_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("数据连接", str(connection_id))
    return row


def get_connection(db: Session, auth: AuthContext, connection_id: uuid.UUID) -> dict[str, Any]:
    return _connection_out(get_connection_row(db, auth, connection_id))


def connection_out(row: AnalyticsConnection) -> dict[str, Any]:
    return _connection_out(row)


def mark_enqueue_failed(db: Session, job: AnalyticsSyncJob, message: str) -> None:
    """入队失败时如实标记失败，绝不把未执行的任务显示为成功。"""
    job.sync_status = "failed"
    job.error_code = "ENQUEUE_FAILED"
    job.error_message = (message or "队列不可用")[:1000]
    job.completed_at = _now()
    db.flush()


def list_connections(db: Session, auth: AuthContext, brand_id: uuid.UUID | None) -> list[dict[str, Any]]:
    if brand_id is not None:
        _resolve_brand(db, auth, brand_id)
    stmt = select(AnalyticsConnection)
    if not auth.is_super_admin:
        if not auth.brand_ids:
            return []
        stmt = stmt.where(AnalyticsConnection.brand_id.in_(auth.brand_ids))
    if brand_id is not None:
        stmt = stmt.where(AnalyticsConnection.brand_id == brand_id)
    rows = db.scalars(stmt.order_by(AnalyticsConnection.created_at.desc())).all()
    return [_connection_out(row) for row in rows]


def create_connection(db: Session, auth: AuthContext, payload) -> dict[str, Any]:
    brand_id = _resolve_brand(db, auth, payload.brand_id)
    provider = payload.provider
    if provider not in PROVIDERS:
        raise ApiException(422, "PROVIDER_INVALID", f"不支持的数据源类型：{provider}")
    property_id = _validate_property(provider, payload.property_id)
    duplicate = db.scalar(
        select(AnalyticsConnection).where(
            AnalyticsConnection.brand_id == brand_id,
            AnalyticsConnection.provider == provider,
            AnalyticsConnection.property_id == property_id,
        )
    )
    if duplicate is not None:
        raise ApiException(409, "CONNECTION_EXISTS", "该品牌下已存在同一属性连接")
    row = AnalyticsConnection(
        brand_id=brand_id,
        provider=provider,
        property_id=property_id,
        property_name=(payload.property_name or "").strip(),
        connection_status="pending_authorization",
        created_by=_actor(auth),
    )
    db.add(row)
    db.flush()
    return _connection_out(row)


def update_connection(db: Session, auth: AuthContext, connection_id: uuid.UUID, payload) -> dict[str, Any]:
    row = get_connection_row(db, auth, connection_id)
    if payload.property_name is not None:
        row.property_name = payload.property_name.strip()
    db.flush()
    return _connection_out(row)


def authorize_connection(db: Session, auth: AuthContext, connection_id: uuid.UUID) -> dict[str, Any]:
    """生成 OAuth 授权 URL；state 只落库哈希，明文只回传一次。"""
    row = get_connection_row(db, auth, connection_id)
    try:
        google_oauth.ensure_oauth_configured()
    except AnalyzeConfigError as exc:
        # 明确标记"生产授权未验证"，不伪造已连接
        raise ApiException(503, "OAUTH_NOT_CONFIGURED", exc.message) from exc
    state = google_oauth.generate_state()
    row.oauth_state_hash = google_oauth.hash_state(state)
    row.oauth_state_expires_at = google_oauth.state_expiry()
    if row.connection_status == "error":
        row.last_error = None
        row.last_error_at = None
    db.flush()
    return {
        "connection_id": row.id,
        "provider": row.provider,
        "authorize_url": google_oauth.build_authorize_url(row.provider, state),
        "state_expires_at": row.oauth_state_expires_at,
    }


def complete_oauth(
    db: Session,
    *,
    connection_id: uuid.UUID,
    state: str,
    code: str,
) -> AnalyticsConnection:
    """OAuth 回调：校验一次性 state → 换 token → 加密保存。"""
    row = db.get(AnalyticsConnection, connection_id)
    if row is None:
        raise ApiException(404, "CONNECTION_NOT_FOUND", "数据连接不存在")
    if not row.oauth_state_hash or not row.oauth_state_expires_at:
        raise ApiException(400, "OAUTH_STATE_MISSING", "该连接没有待完成的授权请求")
    if google_oauth.hash_state(state or "") != row.oauth_state_hash:
        raise ApiException(400, "OAUTH_STATE_INVALID", "OAuth state 校验失败")
    expires_at = row.oauth_state_expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < _now():
        raise ApiException(400, "OAUTH_STATE_EXPIRED", "OAuth state 已过期，请重新发起授权")
    try:
        credentials = google_oauth.exchange_code(code or "")
    except AnalyzeConfigError as exc:
        raise ApiException(503, "OAUTH_NOT_CONFIGURED", exc.message) from exc
    except AnalyticsApiError as exc:
        raise ApiException(502, exc.code, exc.message) from exc
    _store_credentials(row, credentials)
    row.connection_status = "connected"
    row.oauth_state_hash = None
    row.oauth_state_expires_at = None
    row.last_error = None
    row.last_error_at = None
    db.flush()
    logger.info("analytics oauth connected: connection=%s provider=%s", row.id, row.provider)
    return row


def _store_credentials(row: AnalyticsConnection, credentials: dict) -> None:
    import json

    try:
        ciphertext = encrypt_secret(json.dumps(credentials, ensure_ascii=False))
    except CredentialCryptoError as exc:
        raise ApiException(500, "CREDENTIAL_ENCRYPT_FAILED", f"凭证加密失败：{exc}") from exc
    row.encrypted_credentials = ciphertext
    row.credential_fingerprint = credential_fingerprint(
        str(credentials.get("refresh_token") or credentials.get("access_token") or "")
    )
    row.credential_updated_at = _now()


def _load_credentials(row: AnalyticsConnection) -> dict:
    import json

    if not row.encrypted_credentials:
        raise ApiException(409, "CREDENTIALS_MISSING", "该连接尚未完成授权")
    try:
        return json.loads(decrypt_secret(row.encrypted_credentials))
    except CredentialCryptoError as exc:
        raise ApiException(409, "CREDENTIALS_INVALID", "凭证无法解密，请重新授权") from exc
    except ValueError as exc:
        raise ApiException(409, "CREDENTIALS_INVALID", "凭证结构非法，请重新授权") from exc


def disconnect_connection(db: Session, auth: AuthContext, connection_id: uuid.UUID) -> dict[str, Any]:
    """主动断开：清空凭证、状态置 disconnected，历史指标保留。"""
    row = get_connection_row(db, auth, connection_id)
    row.connection_status = "disconnected"
    row.encrypted_credentials = None
    row.credential_fingerprint = None
    row.credential_updated_at = None
    row.oauth_state_hash = None
    row.oauth_state_expires_at = None
    db.flush()
    return _connection_out(row)


# ============================================================
# 同步任务
# ============================================================

def sync_job_out(row: AnalyticsSyncJob) -> dict[str, Any]:
    return {
        "id": row.id,
        "connection_id": row.connection_id,
        "brand_id": row.brand_id,
        "provider": row.provider,
        "date_from": row.date_from,
        "date_to": row.date_to,
        "sync_status": row.sync_status,
        "started_at": row.started_at,
        "completed_at": row.completed_at,
        "rows_received": row.rows_received,
        "rows_written": row.rows_written,
        "error_code": row.error_code,
        "error_message": row.error_message,
        "retry_count": row.retry_count,
        "triggered_by": row.triggered_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _resolve_range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    today = datetime.now(timezone.utc).date()
    end = date_to or today
    start = date_from or (end - timedelta(days=max(1, settings.analytics_sync_default_days) - 1))
    if start > end:
        raise ApiException(422, "INVALID_RANGE", "开始日期不能晚于结束日期")
    if (end - start).days + 1 > MAX_DATE_RANGE_DAYS:
        raise ApiException(422, "RANGE_TOO_LARGE", f"单次同步最多 {MAX_DATE_RANGE_DAYS} 天")
    if end > today:
        raise ApiException(422, "FUTURE_RANGE", "不能同步未来日期")
    return start, end


def create_sync_job(
    db: Session,
    auth: AuthContext,
    connection_id: uuid.UUID,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    require_connected: bool = True,
) -> AnalyticsSyncJob:
    row = get_connection_row(db, auth, connection_id)
    if require_connected and row.connection_status != "connected":
        raise ApiException(409, "CONNECTION_NOT_READY", "该连接尚未完成授权，无法同步")
    start, end = _resolve_range(date_from, date_to)
    job = AnalyticsSyncJob(
        connection_id=row.id,
        brand_id=row.brand_id,
        provider=row.provider,
        date_from=start,
        date_to=end,
        sync_status="queued",
        triggered_by=_actor(auth),
    )
    db.add(job)
    db.flush()
    return job


def list_sync_jobs(
    db: Session,
    auth: AuthContext,
    connection_id: uuid.UUID,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    row = get_connection_row(db, auth, connection_id)
    rows = db.scalars(
        select(AnalyticsSyncJob)
        .where(AnalyticsSyncJob.connection_id == row.id)
        .order_by(AnalyticsSyncJob.created_at.desc())
        .limit(limit)
    ).all()
    return [sync_job_out(item) for item in rows]


def _access_token_for_sync(db: Session, connection: AnalyticsConnection) -> str:
    credentials = _load_credentials(connection)
    if google_oauth.access_token_is_fresh(credentials):
        return str(credentials.get("access_token") or "")
    try:
        refreshed = google_oauth.refresh_access_token(credentials)
    except AnalyzeConfigError as exc:
        raise ApiException(503, "OAUTH_NOT_CONFIGURED", exc.message) from exc
    _store_credentials(connection, refreshed)
    db.flush()
    return str(refreshed.get("access_token") or "")


def _upsert_search_rows(
    db: Session,
    *,
    brand_id: uuid.UUID,
    connection_id: uuid.UUID,
    rows: list[dict],
    synced_at: datetime,
) -> int:
    if not rows:
        return 0
    written = 0
    for start in range(0, len(rows), UPSERT_CHUNK):
        chunk = rows[start:start + UPSERT_CHUNK]
        values = [{
            "id": uuid.uuid4(),
            "brand_id": brand_id,
            "connection_id": connection_id,
            "date": item["date"],
            "query": (item.get("query") or "")[:500],
            "page": item.get("page") or "",
            "device": (item.get("device") or "")[:30],
            "country": (item.get("country") or "")[:COUNTRY_LENGTH],
            "search_type": (item.get("search_type") or "")[:20],
            "clicks": int(item.get("clicks") or 0),
            "impressions": int(item.get("impressions") or 0),
            "ctr": item.get("ctr") or 0,
            "average_position": item.get("average_position") or 0,
            "source": PROVIDER_GSC,
            "synced_at": synced_at,
        } for item in chunk]
        stmt = pg_insert(SearchPerformanceDaily).values(values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_search_performance_daily_dim",
            set_={
                "clicks": stmt.excluded.clicks,
                "impressions": stmt.excluded.impressions,
                "ctr": stmt.excluded.ctr,
                "average_position": stmt.excluded.average_position,
                "source": stmt.excluded.source,
                "synced_at": stmt.excluded.synced_at,
            },
        )
        db.execute(stmt)
        written += len(values)
    return written


def _upsert_web_rows(
    db: Session,
    *,
    brand_id: uuid.UUID,
    connection_id: uuid.UUID,
    rows: list[dict],
    synced_at: datetime,
) -> int:
    if not rows:
        return 0
    written = 0
    for start in range(0, len(rows), UPSERT_CHUNK):
        chunk = rows[start:start + UPSERT_CHUNK]
        values = [{
            "id": uuid.uuid4(),
            "brand_id": brand_id,
            "connection_id": connection_id,
            "date": item["date"],
            "page_path": item.get("page_path") or "",
            "source": (item.get("source") or "")[:200],
            "medium": (item.get("medium") or "")[:200],
            "device_category": (item.get("device_category") or "")[:30],
            "country": (item.get("country") or "")[:COUNTRY_LENGTH],
            "sessions": int(item.get("sessions") or 0),
            "total_users": int(item.get("total_users") or 0),
            "new_users": int(item.get("new_users") or 0),
            "engaged_sessions": int(item.get("engaged_sessions") or 0),
            "engagement_rate": item.get("engagement_rate") or 0,
            "conversions": item.get("conversions") or 0,
            "event_count": int(item.get("event_count") or 0),
            "page_views": int(item.get("page_views") or 0),
            "provider": PROVIDER_GA4,
            "synced_at": synced_at,
        } for item in chunk]
        stmt = pg_insert(WebAnalyticsDaily).values(values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_web_analytics_daily_dim",
            set_={
                "sessions": stmt.excluded.sessions,
                "total_users": stmt.excluded.total_users,
                "new_users": stmt.excluded.new_users,
                "engaged_sessions": stmt.excluded.engaged_sessions,
                "engagement_rate": stmt.excluded.engagement_rate,
                "conversions": stmt.excluded.conversions,
                "event_count": stmt.excluded.event_count,
                "page_views": stmt.excluded.page_views,
                "provider": stmt.excluded.provider,
                "synced_at": stmt.excluded.synced_at,
            },
        )
        db.execute(stmt)
        written += len(values)
    return written


def _fetch_and_store(
    db: Session,
    connection: AnalyticsConnection,
    job: AnalyticsSyncJob,
) -> int:
    access_token = _access_token_for_sync(db, connection)
    synced_at = _now()
    total_written = 0
    if connection.provider == PROVIDER_GSC:
        for dimensions in GSC_DIMENSION_SETS:
            rows = search_console.query_search_analytics(
                access_token=access_token,
                site_url=connection.property_id,
                start_date=job.date_from,
                end_date=job.date_to,
                dimensions=list(dimensions),
            )
            job.rows_received = int(job.rows_received or 0) + len(rows)
            total_written += _upsert_search_rows(
                db,
                brand_id=connection.brand_id,
                connection_id=connection.id,
                rows=rows,
                synced_at=synced_at,
            )
        return total_written
    if connection.provider == PROVIDER_GA4:
        for dimensions in GA4_DIMENSION_SETS:
            rows = ga4.run_report(
                access_token=access_token,
                property_id=connection.property_id,
                start_date=job.date_from,
                end_date=job.date_to,
                dimensions=list(dimensions),
            )
            job.rows_received = int(job.rows_received or 0) + len(rows)
            total_written += _upsert_web_rows(
                db,
                brand_id=connection.brand_id,
                connection_id=connection.id,
                rows=rows,
                synced_at=synced_at,
            )
        return total_written
    raise ApiException(422, "PROVIDER_INVALID", f"不支持的数据源类型：{connection.provider}")


def run_sync_job(job_id: uuid.UUID) -> dict[str, Any]:
    """执行一次同步任务（Worker 与测试共用的唯一入口）。

    - 数据库是状态事实来源：先落 running，再写 succeeded/failed；
    - 受控重试：只在可重试错误上退避重试，达到上限即失败；
    - 幂等：upsert 不累加，重复执行结果一致。
    """
    attempts = max(1, int(settings.analytics_sync_max_attempts))
    with SessionLocal() as db:
        job = db.get(AnalyticsSyncJob, job_id)
        if job is None:
            return {"status": "skipped", "reason": "job_not_found"}
        if job.sync_status == "succeeded":
            return {"status": "skipped", "reason": "already_succeeded"}
        connection = db.get(AnalyticsConnection, job.connection_id)
        if connection is None:
            job.sync_status = "failed"
            job.error_code = "CONNECTION_NOT_FOUND"
            job.error_message = "数据连接已删除"
            job.completed_at = _now()
            db.commit()
            return {"status": "failed", "reason": "connection_not_found"}

        job.sync_status = "running"
        job.started_at = job.started_at or _now()
        job.error_code = None
        job.error_message = None
        db.commit()

        attempt = 0
        while attempt < attempts:
            attempt += 1
            try:
                written = _fetch_and_store(db, connection, job)
                job.rows_written = written
                job.sync_status = "succeeded"
                job.completed_at = _now()
                job.retry_count = attempt - 1
                job.error_code = None
                job.error_message = None
                connection.last_sync_at = job.completed_at
                connection.last_error = None
                connection.last_error_at = None
                if connection.connection_status != "connected":
                    connection.connection_status = "connected"
                # P4-M17-R1: 同步成功事件，随本事务 commit 一起提交/回滚。
                # 只放 id/状态/行数/时间，禁止把凭证/密钥/error_message 放进 payload。
                emit_business_event(
                    db,
                    event_type="analytics.sync_completed",
                    brand_id=job.brand_id,
                    object_type="analytics_sync_job",
                    object_id=job.id,
                    dedup_key=f"m12:analytics-sync:{job.id}:succeeded",
                    payload={
                        "job_id": job.id,
                        "status": "succeeded",
                        "rows_written": written,
                        "triggered_by": job.triggered_by,
                        "completed_at": job.completed_at,
                    },
                )
                db.commit()
                logger.info(
                    "analytics sync succeeded: job=%s provider=%s rows=%s",
                    job.id, job.provider, written,
                )
                return {"status": "succeeded", "rows_written": written}
            except ApiException as exc:
                # 内部配置/凭证问题：不可重试
                db.rollback()
                job = db.get(AnalyticsSyncJob, job_id)
                return _fail_job(db, job, connection, exc.code, exc.message, attempt)
            except AnalyticsApiError as exc:
                db.rollback()
                job = db.get(AnalyticsSyncJob, job_id)
                connection = db.get(AnalyticsConnection, job.connection_id)
                job.retry_count = attempt
                if exc.retryable and attempt < attempts:
                    db.commit()
                    backoff = min(2 ** attempt, 8)
                    if exc.retry_after_seconds:
                        backoff = min(float(exc.retry_after_seconds), 30.0)
                    logger.warning(
                        "analytics sync retryable error: job=%s code=%s attempt=%s/%s",
                        job.id, exc.code, attempt, attempts,
                    )
                    time.sleep(backoff)
                    continue
                return _fail_job(db, job, connection, exc.code, exc.message, attempt)
            except CredentialCryptoError as exc:  # pragma: no cover - 极少数密钥异常
                db.rollback()
                job = db.get(AnalyticsSyncJob, job_id)
                connection = db.get(AnalyticsConnection, job.connection_id)
                return _fail_job(db, job, connection, "CREDENTIALS_INVALID", str(exc), attempt)
            except Exception as exc:  # pragma: no cover - 兜底，不吞掉错误信息
                db.rollback()
                job = db.get(AnalyticsSyncJob, job_id)
                connection = db.get(AnalyticsConnection, job.connection_id)
                return _fail_job(
                    db, job, connection, "SYNC_ERROR", f"同步失败：{type(exc).__name__}", attempt
                )
        return {"status": "failed", "reason": "attempts_exhausted"}


def _fail_job(
    db: Session,
    job: AnalyticsSyncJob,
    connection: AnalyticsConnection | None,
    code: str,
    message: str,
    attempt: int,
) -> dict[str, Any]:
    job.sync_status = "failed"
    job.error_code = code
    job.error_message = (message or "")[:1000]
    job.completed_at = _now()
    job.retry_count = max(0, attempt - 1)
    if connection is not None:
        connection.last_error = f"{code}: {message}"[:1000]
        connection.last_error_at = _now()
        if code in ("CREDENTIALS_EXPIRED", "CREDENTIALS_INVALID", "CREDENTIALS_MISSING", "FORBIDDEN"):
            connection.connection_status = "error"
    db.commit()
    logger.warning("analytics sync failed: job=%s code=%s", job.id, code)
    return {"status": "failed", "error_code": code}


# ============================================================
# 查询聚合
# ============================================================

def _search_scope(granularity: str):
    """按粒度层取数，避免不同粒度行被相加。"""
    empty = {
        "query": SearchPerformanceDaily.query == "",
        "page": SearchPerformanceDaily.page == "",
        "device": SearchPerformanceDaily.device == "",
        "country": SearchPerformanceDaily.country == "",
    }
    if granularity == "query":
        return [SearchPerformanceDaily.query != "", empty["page"], empty["device"], empty["country"]]
    if granularity == "page":
        return [SearchPerformanceDaily.page != "", empty["query"], empty["device"], empty["country"]]
    if granularity == "device":
        return [SearchPerformanceDaily.device != "", empty["query"], empty["page"], empty["country"]]
    if granularity == "country":
        return [SearchPerformanceDaily.country != "", empty["query"], empty["page"], empty["device"]]
    if granularity == "search_type":
        return [
            SearchPerformanceDaily.search_type != "",
            empty["query"], empty["page"], empty["device"], empty["country"],
        ]
    # total / date：基础总量层
    return [empty["query"], empty["page"], empty["device"], empty["country"]]


def _web_scope(granularity: str):
    empty = {
        "page": WebAnalyticsDaily.page_path == "",
        "source": and_(WebAnalyticsDaily.source == "", WebAnalyticsDaily.medium == ""),
        "device": WebAnalyticsDaily.device_category == "",
        "country": WebAnalyticsDaily.country == "",
    }
    if granularity == "page":
        return [WebAnalyticsDaily.page_path != "", empty["source"], empty["device"], empty["country"]]
    if granularity == "source":
        return [WebAnalyticsDaily.source != "", empty["page"], empty["device"], empty["country"]]
    if granularity == "device":
        return [WebAnalyticsDaily.device_category != "", empty["page"], empty["source"], empty["country"]]
    if granularity == "country":
        return [WebAnalyticsDaily.country != "", empty["page"], empty["source"], empty["device"]]
    return [empty["page"], empty["source"], empty["device"], empty["country"]]


def _connection_states(
    db: Session, brand_id: uuid.UUID, provider: str, connection_id: uuid.UUID | None = None
) -> list[AnalyticsConnection]:
    stmt = select(AnalyticsConnection).where(
        AnalyticsConnection.brand_id == brand_id,
        AnalyticsConnection.provider == provider,
    )
    if connection_id is not None:
        stmt = stmt.where(AnalyticsConnection.id == connection_id)
    return list(db.scalars(stmt).all())


def _data_state(connections: list[AnalyticsConnection], has_rows: bool) -> str:
    if not any(item.connection_status == "connected" for item in connections):
        return "not_connected"
    if not has_rows:
        return "no_data"
    return "ok"


def _search_agg_payload(row) -> dict[str, Any]:
    clicks = int(row.clicks or 0)
    impressions = int(row.impressions or 0)
    ctr = round(clicks / impressions, 6) if impressions else 0.0
    weighted_position = None
    if impressions and row.weighted_position is not None:
        weighted_position = round(float(row.weighted_position) / impressions, 2)
    elif row.average_position is not None:
        weighted_position = round(float(row.average_position), 2)
    return {
        "clicks": clicks,
        "impressions": impressions,
        "ctr": ctr,
        "average_position": weighted_position,
    }


def _web_agg_payload(row) -> dict[str, Any]:
    sessions = int(row.sessions or 0)
    engaged = int(row.engaged_sessions or 0)
    return {
        "sessions": sessions,
        "total_users": int(row.total_users or 0),
        "new_users": int(row.new_users or 0),
        "engaged_sessions": engaged,
        "engagement_rate": round(engaged / sessions, 6) if sessions else None,
        "conversions": float(row.conversions or 0),
        "event_count": int(row.event_count or 0),
        "page_views": int(row.page_views or 0),
    }


def _search_select(
    brand_id: uuid.UUID,
    start: date,
    end: date,
    connection_id: uuid.UUID | None,
    granularity: str,
) -> Select:
    stmt = select(
        func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).label("clicks"),
        func.coalesce(func.sum(SearchPerformanceDaily.impressions), 0).label("impressions"),
        func.coalesce(func.sum(SearchPerformanceDaily.average_position), 0).label("average_position"),
        func.coalesce(
            func.sum(SearchPerformanceDaily.average_position * SearchPerformanceDaily.impressions), 0
        ).label("weighted_position"),
    ).where(
        SearchPerformanceDaily.brand_id == brand_id,
        SearchPerformanceDaily.date >= start,
        SearchPerformanceDaily.date <= end,
        *_search_scope(granularity),
    )
    if connection_id is not None:
        stmt = stmt.where(SearchPerformanceDaily.connection_id == connection_id)
    return stmt


def search_performance(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    start: date,
    end: date,
    connection_id: uuid.UUID | None = None,
    group_by: str = "total",
    query_text: str | None = None,
    page: str | None = None,
    device: str | None = None,
    country: str | None = None,
    search_type: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    _resolve_brand(db, auth, brand_id)
    if end < start:
        raise ApiException(422, "INVALID_RANGE", "结束日期不能早于开始日期")
    connections = _connection_states(db, brand_id, PROVIDER_GSC, connection_id)
    if connection_id is not None and not connections:
        raise NotFoundError("数据连接", str(connection_id))

    granularity = "date" if group_by == "date" else group_by
    if group_by not in ("total", "date", "query", "page", "device", "country", "search_type"):
        raise ApiException(422, "INVALID_GROUP", f"不支持的分组维度：{group_by}")

    filters = []
    if query_text:
        filters.append(SearchPerformanceDaily.query.ilike(f"%{query_text}%"))
    if page:
        filters.append(SearchPerformanceDaily.page.ilike(f"%{page}%"))
    if device:
        filters.append(SearchPerformanceDaily.device == device)
    if country:
        filters.append(SearchPerformanceDaily.country == country)
    if search_type:
        filters.append(SearchPerformanceDaily.search_type == search_type)

    stmt = _search_select(brand_id, start, end, connection_id, granularity)
    stmt = stmt.where(*filters)

    totals_row = db.execute(stmt).one()
    has_rows = int(totals_row.impressions or 0) > 0 or int(totals_row.clicks or 0) > 0

    items: list[dict[str, Any]] = []
    if group_by == "date":
        rows = db.execute(
            stmt.add_columns(SearchPerformanceDaily.date.label("bucket"))
            .group_by(SearchPerformanceDaily.date)
            .order_by(SearchPerformanceDaily.date)
        ).all()
        items = [
            {"key": row.bucket.isoformat(), "date": row.bucket.isoformat(), **_search_agg_payload(row)}
            for row in rows
        ]
    elif group_by in ("query", "page", "device", "country", "search_type"):
        column = {
            "query": SearchPerformanceDaily.query,
            "page": SearchPerformanceDaily.page,
            "device": SearchPerformanceDaily.device,
            "country": SearchPerformanceDaily.country,
            "search_type": SearchPerformanceDaily.search_type,
        }[group_by]
        rows = db.execute(
            stmt.add_columns(column.label("bucket"))
            .group_by(column)
            .order_by(func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).desc())
            .limit(limit)
        ).all()
        items = [
            {"key": row.bucket, group_by: row.bucket, **_search_agg_payload(row)}
            for row in rows
        ]

    last_sync = max(
        (item.last_sync_at for item in connections if item.last_sync_at), default=None
    )
    state = _data_state(connections, has_rows)
    totals = _search_agg_payload(totals_row)
    if state != "ok":
        # 没有真实返回时不给"0"，避免把缺失当成零表现
        totals = {key: None for key in totals}
    return {
        "brand_id": brand_id,
        "provider": PROVIDER_GSC,
        "source": "google_search_console",
        "date_from": start,
        "date_to": end,
        "group_by": group_by,
        "data_state": state,
        "data_delay_note": "Search Console 数据通常延迟 2-3 天，同步窗口默认回补最近数天",
        "totals": totals,
        "items": items,
        "last_sync_at": last_sync,
        "connections": [_connection_out(item) for item in connections],
    }


def web_analytics(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    start: date,
    end: date,
    connection_id: uuid.UUID | None = None,
    group_by: str = "total",
    page_path: str | None = None,
    source: str | None = None,
    medium: str | None = None,
    device_category: str | None = None,
    country: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    _resolve_brand(db, auth, brand_id)
    if end < start:
        raise ApiException(422, "INVALID_RANGE", "结束日期不能早于开始日期")
    connections = _connection_states(db, brand_id, PROVIDER_GA4, connection_id)
    if connection_id is not None and not connections:
        raise NotFoundError("数据连接", str(connection_id))
    if group_by not in ("total", "date", "page", "source", "device", "country"):
        raise ApiException(422, "INVALID_GROUP", f"不支持的分组维度：{group_by}")

    filters = []
    if page_path:
        filters.append(WebAnalyticsDaily.page_path.ilike(f"%{page_path}%"))
    if source:
        filters.append(WebAnalyticsDaily.source == source)
    if medium:
        filters.append(WebAnalyticsDaily.medium == medium)
    if device_category:
        filters.append(WebAnalyticsDaily.device_category == device_category)
    if country:
        filters.append(WebAnalyticsDaily.country == country)

    base = select(
        func.coalesce(func.sum(WebAnalyticsDaily.sessions), 0).label("sessions"),
        func.coalesce(func.sum(WebAnalyticsDaily.total_users), 0).label("total_users"),
        func.coalesce(func.sum(WebAnalyticsDaily.new_users), 0).label("new_users"),
        func.coalesce(func.sum(WebAnalyticsDaily.engaged_sessions), 0).label("engaged_sessions"),
        func.coalesce(func.sum(WebAnalyticsDaily.conversions), 0).label("conversions"),
        func.coalesce(func.sum(WebAnalyticsDaily.event_count), 0).label("event_count"),
        func.coalesce(func.sum(WebAnalyticsDaily.page_views), 0).label("page_views"),
    ).where(
        WebAnalyticsDaily.brand_id == brand_id,
        WebAnalyticsDaily.date >= start,
        WebAnalyticsDaily.date <= end,
        *_web_scope("total" if group_by == "date" else group_by),
        *filters,
    )
    if connection_id is not None:
        base = base.where(WebAnalyticsDaily.connection_id == connection_id)
    totals_row = db.execute(base).one()
    has_rows = int(totals_row.sessions or 0) > 0 or int(totals_row.page_views or 0) > 0

    items: list[dict[str, Any]] = []
    if group_by == "date":
        rows = db.execute(
            base.add_columns(WebAnalyticsDaily.date.label("bucket"))
            .group_by(WebAnalyticsDaily.date)
            .order_by(WebAnalyticsDaily.date)
        ).all()
        items = [
            {"key": row.bucket.isoformat(), "date": row.bucket.isoformat(), **_web_agg_payload(row)}
            for row in rows
        ]
    elif group_by in ("page", "source", "device", "country"):
        column = {
            "page": WebAnalyticsDaily.page_path,
            "source": WebAnalyticsDaily.source,
            "device": WebAnalyticsDaily.device_category,
            "country": WebAnalyticsDaily.country,
        }[group_by]
        rows = db.execute(
            base.add_columns(column.label("bucket"))
            .group_by(column)
            .order_by(func.coalesce(func.sum(WebAnalyticsDaily.sessions), 0).desc())
            .limit(limit)
        ).all()
        items = [
            {"key": row.bucket, group_by: row.bucket, **_web_agg_payload(row)}
            for row in rows
        ]

    last_sync = max(
        (item.last_sync_at for item in connections if item.last_sync_at), default=None
    )
    state = _data_state(connections, has_rows)
    totals = _web_agg_payload(totals_row)
    if state != "ok":
        totals = {key: None for key in totals}
    return {
        "brand_id": brand_id,
        "provider": PROVIDER_GA4,
        "source": "google_analytics_4",
        "date_from": start,
        "date_to": end,
        "group_by": group_by,
        "data_state": state,
        "totals": totals,
        "items": items,
        "last_sync_at": last_sync,
        "connections": [_connection_out(item) for item in connections],
        "conversions_note": "GA4 conversions 仅为该 Property 配置的转化事件计数；未配置转化事件时为 0，不代表真实业务转化",
    }


def overview(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    start: date,
    end: date,
) -> dict[str, Any]:
    search = search_performance(
        db, auth, brand_id=brand_id, start=start, end=end, group_by="total"
    )
    web = web_analytics(db, auth, brand_id=brand_id, start=start, end=end, group_by="total")
    connections = list_connections(db, auth, brand_id)
    return {
        "brand_id": brand_id,
        "date_from": start,
        "date_to": end,
        "connections": connections,
        "search": {
            "data_state": search["data_state"],
            "totals": search["totals"],
            "last_sync_at": search["last_sync_at"],
            "data_delay_note": search["data_delay_note"],
        },
        "web": {
            "data_state": web["data_state"],
            "totals": web["totals"],
            "last_sync_at": web["last_sync_at"],
            "conversions_note": web["conversions_note"],
        },
        "updated_at": _now(),
    }


# ============================================================
# 页面 URL 关联
# ============================================================

def _mapping_out(row: AnalyticsPageMapping, asset_title: str | None = None) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "content_asset_id": row.content_asset_id,
        "content_version_id": row.content_version_id,
        "publishing_record_id": row.publishing_record_id,
        "asset_title": asset_title,
        "url": row.url,
        "normalized_url": row.normalized_url,
        "match_source": row.match_source,
        "match_status": row.match_status,
        "note": row.note,
        "created_by": row.created_by,
        "confirmed_by": row.confirmed_by,
        "confirmed_at": row.confirmed_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def list_page_mappings(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    content_asset_id: uuid.UUID | None = None,
    match_status: str | None = None,
) -> list[dict[str, Any]]:
    _resolve_brand(db, auth, brand_id)
    stmt = select(AnalyticsPageMapping).where(AnalyticsPageMapping.brand_id == brand_id)
    if content_asset_id is not None:
        stmt = stmt.where(AnalyticsPageMapping.content_asset_id == content_asset_id)
    if match_status is not None:
        stmt = stmt.where(AnalyticsPageMapping.match_status == match_status)
    rows = db.scalars(stmt.order_by(AnalyticsPageMapping.created_at.desc())).all()
    titles = {
        asset.id: asset.title
        for asset in db.scalars(
            select(ContentAsset).where(ContentAsset.id.in_({row.content_asset_id for row in rows}))
        ).all()
    } if rows else {}
    return [_mapping_out(row, titles.get(row.content_asset_id)) for row in rows]


def create_page_mapping(db: Session, auth: AuthContext, payload) -> dict[str, Any]:
    _resolve_brand(db, auth, payload.brand_id)
    asset = db.get(ContentAsset, payload.content_asset_id)
    if asset is None or asset.brand_id != payload.brand_id:
        raise ApiException(409, "CROSS_BRAND_CONTENT", "内容资产与品牌不一致或不存在")
    if not auth.can_access_brand(asset.brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该内容所属品牌")
    version = None
    if payload.content_version_id is not None:
        version = db.get(ContentVersion, payload.content_version_id)
        if version is None or version.asset_id != asset.id:
            raise ApiException(422, "VERSION_MISMATCH", "内容版本不属于该内容资产")
    try:
        raw_url = validate_url(payload.url)
        normalized = normalize_url(raw_url)
    except InvalidUrlError as exc:
        raise ApiException(422, "INVALID_URL", f"页面地址不合法：{exc}") from exc
    duplicate = db.scalar(
        select(AnalyticsPageMapping).where(
            AnalyticsPageMapping.brand_id == payload.brand_id,
            AnalyticsPageMapping.normalized_url == normalized,
        )
    )
    if duplicate is not None:
        raise ApiException(409, "MAPPING_EXISTS", "该页面地址已关联到内容")
    actor = _actor(auth)
    row = AnalyticsPageMapping(
        brand_id=payload.brand_id,
        content_asset_id=asset.id,
        content_version_id=version.id if version else None,
        url=raw_url,
        normalized_url=normalized,
        match_source="manual",
        match_status="confirmed",
        note=payload.note or "",
        created_by=actor,
        confirmed_by=actor,
        confirmed_at=_now(),
    )
    db.add(row)
    db.flush()
    return _mapping_out(row, asset.title)


def update_page_mapping(db: Session, auth: AuthContext, mapping_id: uuid.UUID, payload) -> dict[str, Any]:
    row = db.get(AnalyticsPageMapping, mapping_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("页面关联", str(mapping_id))
    if payload.content_asset_id is not None and payload.content_asset_id != row.content_asset_id:
        asset = db.get(ContentAsset, payload.content_asset_id)
        if asset is None or asset.brand_id != row.brand_id:
            raise ApiException(409, "CROSS_BRAND_CONTENT", "内容资产与品牌不一致或不存在")
        row.content_asset_id = asset.id
        row.content_version_id = None
    if payload.content_version_id is not None:
        version = db.get(ContentVersion, payload.content_version_id)
        if version is None or version.asset_id != row.content_asset_id:
            raise ApiException(422, "VERSION_MISMATCH", "内容版本不属于该内容资产")
        row.content_version_id = version.id
    if payload.match_status is not None:
        row.match_status = payload.match_status
        if payload.match_status == "confirmed":
            row.confirmed_by = _actor(auth)
            row.confirmed_at = _now()
    if payload.note is not None:
        row.note = payload.note
    db.flush()
    asset = db.get(ContentAsset, row.content_asset_id)
    return _mapping_out(row, asset.title if asset else None)


def delete_page_mapping(db: Session, auth: AuthContext, mapping_id: uuid.UUID) -> None:
    row = db.get(AnalyticsPageMapping, mapping_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("页面关联", str(mapping_id))
    db.delete(row)
    db.flush()


def sync_publishing_mappings(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> dict[str, Any]:
    """把真实发布记录里的 external_url 同步为页面关联（可追溯到发布记录）。

    只使用发布记录中的真实 URL，不做标题相似度推断。
    """
    _resolve_brand(db, auth, brand_id)
    records = db.scalars(
        select(PublishingRecord).where(
            PublishingRecord.brand_id == brand_id,
            PublishingRecord.external_url.is_not(None),
            PublishingRecord.publish_status == "published",
        )
    ).all()
    created = 0
    skipped = 0
    for record in records:
        url = (record.external_url or "").strip()
        if not url or record.content_asset_id is None:
            skipped += 1
            continue
        try:
            normalized = normalize_url(url)
        except InvalidUrlError:
            skipped += 1
            continue
        exists = db.scalar(
            select(AnalyticsPageMapping.id).where(
                AnalyticsPageMapping.brand_id == brand_id,
                AnalyticsPageMapping.normalized_url == normalized,
            )
        )
        if exists:
            skipped += 1
            continue
        db.add(AnalyticsPageMapping(
            brand_id=brand_id,
            content_asset_id=record.content_asset_id,
            content_version_id=record.content_version_id,
            publishing_record_id=record.id,
            url=url,
            normalized_url=normalized,
            match_source="publishing_record",
            match_status="confirmed",
            created_by=_actor(auth),
            confirmed_by=_actor(auth),
            confirmed_at=_now(),
        ))
        created += 1
    db.flush()
    return {"created": created, "skipped": skipped, "scanned": len(records)}


# ============================================================
# 页面 / 内容表现
# ============================================================

def _mapping_index(db: Session, brand_id: uuid.UUID) -> tuple[dict[str, AnalyticsPageMapping], dict[str, AnalyticsPageMapping]]:
    rows = db.scalars(
        select(AnalyticsPageMapping).where(
            AnalyticsPageMapping.brand_id == brand_id,
            AnalyticsPageMapping.match_status == "confirmed",
        )
    ).all()
    by_url = {row.normalized_url: row for row in rows}
    by_path = {path_key_of_normalized(row.normalized_url): row for row in rows}
    return by_url, by_path


def pages_performance(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    start: date,
    end: date,
    connection_id: uuid.UUID | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """页面级表现：分别来自 Search Console 与 GA4，不混算成一个未定义总分。"""
    _resolve_brand(db, auth, brand_id)
    by_url, by_path = _mapping_index(db, brand_id)

    search_rows = db.execute(
        select(
            SearchPerformanceDaily.page.label("page"),
            func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).label("clicks"),
            func.coalesce(func.sum(SearchPerformanceDaily.impressions), 0).label("impressions"),
            func.coalesce(
                func.sum(SearchPerformanceDaily.average_position * SearchPerformanceDaily.impressions), 0
            ).label("weighted_position"),
            func.coalesce(func.sum(SearchPerformanceDaily.average_position), 0).label("average_position"),
        )
        .where(
            SearchPerformanceDaily.brand_id == brand_id,
            SearchPerformanceDaily.date >= start,
            SearchPerformanceDaily.date <= end,
            SearchPerformanceDaily.page != "",
            SearchPerformanceDaily.query == "",
            SearchPerformanceDaily.device == "",
            SearchPerformanceDaily.country == "",
        )
        .group_by(SearchPerformanceDaily.page)
        .order_by(func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).desc())
        .limit(limit)
    ).all()

    web_rows = db.execute(
        select(
            WebAnalyticsDaily.page_path.label("page_path"),
            func.coalesce(func.sum(WebAnalyticsDaily.sessions), 0).label("sessions"),
            func.coalesce(func.sum(WebAnalyticsDaily.total_users), 0).label("total_users"),
            func.coalesce(func.sum(WebAnalyticsDaily.new_users), 0).label("new_users"),
            func.coalesce(func.sum(WebAnalyticsDaily.engaged_sessions), 0).label("engaged_sessions"),
            func.coalesce(func.sum(WebAnalyticsDaily.page_views), 0).label("page_views"),
        )
        .where(
            WebAnalyticsDaily.brand_id == brand_id,
            WebAnalyticsDaily.date >= start,
            WebAnalyticsDaily.date <= end,
            WebAnalyticsDaily.page_path != "",
            WebAnalyticsDaily.source == "",
            WebAnalyticsDaily.medium == "",
            WebAnalyticsDaily.device_category == "",
            WebAnalyticsDaily.country == "",
        )
        .group_by(WebAnalyticsDaily.page_path)
        .order_by(func.coalesce(func.sum(WebAnalyticsDaily.sessions), 0).desc())
        .limit(limit)
    ).all()

    bucket: dict[str, dict[str, Any]] = {}

    def ensure(key: str, url: str | None, *, normalized: str | None = None) -> dict[str, Any]:
        item = bucket.get(key)
        if item is None:
            mapping = by_path.get(key) or (by_url.get(normalized) if normalized else None)
            item = {
                "key": key,
                "url": url,
                "normalized_url": normalized,
                "content_asset_id": mapping.content_asset_id if mapping else None,
                "mapping_id": mapping.id if mapping else None,
                "match_status": "confirmed" if mapping else "unmatched",
                "match_source": mapping.match_source if mapping else None,
                "search": None,
                "web": None,
            }
            bucket[key] = item
        elif url and not item.get("url"):
            item["url"] = url
        return item

    for row in search_rows:
        normalized = _safe_normalize(row.page)
        key = path_key_of_normalized(normalized) if normalized else row.page
        item = ensure(key, row.page, normalized=normalized or None)
        impressions = int(row.impressions or 0)
        item["search"] = {
            "clicks": int(row.clicks or 0),
            "impressions": impressions,
            "ctr": round(int(row.clicks or 0) / impressions, 6) if impressions else 0.0,
            "average_position": (
                round(float(row.weighted_position) / impressions, 2)
                if impressions and row.weighted_position is not None else None
            ),
        }

    for row in web_rows:
        key = page_key_from_path(row.page_path)
        if not key:
            continue
        item = ensure(key, row.page_path)
        sessions = int(row.sessions or 0)
        item["web"] = {
            "sessions": sessions,
            "total_users": int(row.total_users or 0),
            "new_users": int(row.new_users or 0),
            "engaged_sessions": int(row.engaged_sessions or 0),
            "page_views": int(row.page_views or 0),
        }

    items = sorted(
        bucket.values(),
        key=lambda item: (
            (item["search"] or {}).get("clicks", 0),
            (item["web"] or {}).get("sessions", 0),
        ),
        reverse=True,
    )
    unmatched = [item for item in items if item["match_status"] == "unmatched"]
    search_connections = _connection_states(db, brand_id, PROVIDER_GSC, connection_id)
    web_connections = _connection_states(db, brand_id, PROVIDER_GA4, connection_id)
    return {
        "brand_id": brand_id,
        "date_from": start,
        "date_to": end,
        "items": items,
        "summary": {
            "page_count": len(items),
            "matched_count": len(items) - len(unmatched),
            "unmatched_count": len(unmatched),
            "search_data_state": _data_state(search_connections, bool(search_rows)),
            "web_data_state": _data_state(web_connections, bool(web_rows)),
        },
        "data_delay_note": "Search Console 与 GA4 口径不同：本接口分列展示，不做合并总分",
    }


def content_performance(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    start: date,
    end: date,
    content_asset_id: uuid.UUID | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """按真实关联的内容资产汇总搜索与站点表现（仅使用已确认页面关联）。"""
    _resolve_brand(db, auth, brand_id)
    mapping_stmt = select(AnalyticsPageMapping).where(
        AnalyticsPageMapping.brand_id == brand_id,
        AnalyticsPageMapping.match_status == "confirmed",
    )
    if content_asset_id is not None:
        mapping_stmt = mapping_stmt.where(AnalyticsPageMapping.content_asset_id == content_asset_id)
    mappings = db.scalars(mapping_stmt).all()
    if not mappings:
        connections = _connection_states(db, brand_id, PROVIDER_GSC)
        return {
            "brand_id": brand_id,
            "date_from": start,
            "date_to": end,
            "items": [],
            "unmatched_page_count": 0,
            "data_state": _data_state(connections, False),
            "note": "没有已确认的页面关联，无法把外部数据归因到内容",
        }

    asset_ids = {row.content_asset_id for row in mappings}
    assets = {
        row.id: row
        for row in db.scalars(select(ContentAsset).where(ContentAsset.id.in_(asset_ids))).all()
    }
    normalized_by_asset: dict[uuid.UUID, set[str]] = {}
    path_by_asset: dict[uuid.UUID, set[str]] = {}
    for row in mappings:
        normalized_by_asset.setdefault(row.content_asset_id, set()).add(row.normalized_url)
        path_by_asset.setdefault(row.content_asset_id, set()).add(
            path_key_of_normalized(row.normalized_url)
        )

    search_rows = db.execute(
        select(
            SearchPerformanceDaily.page.label("page"),
            func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).label("clicks"),
            func.coalesce(func.sum(SearchPerformanceDaily.impressions), 0).label("impressions"),
            func.coalesce(
                func.sum(SearchPerformanceDaily.average_position * SearchPerformanceDaily.impressions), 0
            ).label("weighted_position"),
        )
        .where(
            SearchPerformanceDaily.brand_id == brand_id,
            SearchPerformanceDaily.date >= start,
            SearchPerformanceDaily.date <= end,
            SearchPerformanceDaily.page != "",
            SearchPerformanceDaily.query == "",
            SearchPerformanceDaily.device == "",
            SearchPerformanceDaily.country == "",
        )
        .group_by(SearchPerformanceDaily.page)
    ).all()
    web_rows = db.execute(
        select(
            WebAnalyticsDaily.page_path.label("page_path"),
            func.coalesce(func.sum(WebAnalyticsDaily.sessions), 0).label("sessions"),
            func.coalesce(func.sum(WebAnalyticsDaily.total_users), 0).label("total_users"),
            func.coalesce(func.sum(WebAnalyticsDaily.page_views), 0).label("page_views"),
        )
        .where(
            WebAnalyticsDaily.brand_id == brand_id,
            WebAnalyticsDaily.date >= start,
            WebAnalyticsDaily.date <= end,
            WebAnalyticsDaily.page_path != "",
            WebAnalyticsDaily.source == "",
            WebAnalyticsDaily.medium == "",
            WebAnalyticsDaily.device_category == "",
            WebAnalyticsDaily.country == "",
        )
        .group_by(WebAnalyticsDaily.page_path)
    ).all()

    per_asset: dict[uuid.UUID, dict[str, Any]] = {
        asset_id: {
            "content_asset_id": asset_id,
            "asset_title": assets[asset_id].title if asset_id in assets else None,
            "content_status": assets[asset_id].status if asset_id in assets else None,
            "published_at": assets[asset_id].published_at if asset_id in assets else None,
            "urls": sorted(normalized_by_asset.get(asset_id, set())),
            "clicks": 0,
            "impressions": 0,
            "weighted_position": 0.0,
            "sessions": 0,
            "total_users": 0,
            "page_views": 0,
            "matched_url_count": 0,
        }
        for asset_id in asset_ids
    }
    url_to_asset = {
        url: asset_id for asset_id, urls in normalized_by_asset.items() for url in urls
    }
    path_to_asset = {
        path_key_of_normalized(url): asset_id
        for asset_id, urls in normalized_by_asset.items() for url in urls
    }
    seen_search_urls: set[str] = set()
    for row in search_rows:
        try:
            normalized = normalize_url(row.page)
        except InvalidUrlError:
            continue
        asset_id = url_to_asset.get(normalized) or path_to_asset.get(path_key_of_normalized(normalized))
        if asset_id is None:
            continue
        seen_search_urls.add(normalized)
        entry = per_asset[asset_id]
        entry["clicks"] += int(row.clicks or 0)
        entry["impressions"] += int(row.impressions or 0)
        entry["weighted_position"] += float(row.weighted_position or 0)

    seen_web_paths: set[str] = set()
    for row in web_rows:
        key = page_key_from_path(row.page_path)
        asset_id = path_to_asset.get(key)
        if asset_id is None:
            continue
        seen_web_paths.add(key)
        entry = per_asset[asset_id]
        entry["sessions"] += int(row.sessions or 0)
        entry["total_users"] += int(row.total_users or 0)
        entry["page_views"] += int(row.page_views or 0)

    all_mapped_urls = set(url_to_asset)
    unmatched_search = {
        normalize_url(row.page)
        for row in search_rows
        if row.page and _safe_normalize(row.page) not in all_mapped_urls
    }
    items = []
    for entry in per_asset.values():
        impressions = entry["impressions"]
        entry["ctr"] = round(entry["clicks"] / impressions, 6) if impressions else None
        entry["average_position"] = (
            round(entry["weighted_position"] / impressions, 2) if impressions else None
        )
        entry.pop("weighted_position", None)
        entry["matched_url_count"] = len(
            normalized_by_asset.get(entry["content_asset_id"], set())
        )
        items.append(entry)
    items.sort(key=lambda item: (item["clicks"], item["sessions"]), reverse=True)
    search_connections = _connection_states(db, brand_id, PROVIDER_GSC)
    has_data = bool(seen_search_urls or seen_web_paths)
    return {
        "brand_id": brand_id,
        "date_from": start,
        "date_to": end,
        "items": items[:limit],
        "unmatched_page_count": len(unmatched_search),
        "data_state": _data_state(search_connections, has_data),
        "note": "仅统计已确认页面关联；未匹配页面单独计数，不计入任何内容",
    }


def _safe_normalize(url: str) -> str:
    try:
        return normalize_url(url)
    except InvalidUrlError:
        return ""


# ============================================================
# 活动 KPI 联动
# ============================================================

def campaign_search_performance(
    db: Session,
    *,
    brand_id: uuid.UUID,
    content_asset_ids: set[uuid.UUID],
    start: date,
    end: date,
) -> dict[str, Any]:
    """活动维度搜索/站点表现（基于已确认页面关联）。

    口径约束：
    - 只累加已确认关联到活动内容的页面；未匹配页面单独计数，不按零表现处理；
    - 不混入其它品牌或其它内容的数据；
    - 没有任何数据连接时返回 not_connected，而不是 0。
    """
    search_connections = _connection_states(db, brand_id, PROVIDER_GSC)
    web_connections = _connection_states(db, brand_id, PROVIDER_GA4)
    connected = any(item.connection_status == "connected" for item in search_connections + web_connections)
    base = {
        "data_state": "not_connected" if not connected else "no_data",
        "clicks": None,
        "impressions": None,
        "ctr": None,
        "average_position": None,
        "sessions": None,
        "page_views": None,
        "matched_url_count": 0,
        "unmatched_page_count": 0,
        "content_count": len(content_asset_ids),
        "last_sync_at": max(
            (item.last_sync_at for item in search_connections + web_connections if item.last_sync_at),
            default=None,
        ),
        "note": "未连接 Google 数据源，活动搜索表现为未连接状态，不展示虚构的 0",
    }
    if not content_asset_ids:
        base["note"] = "活动尚未关联内容，无法统计搜索表现"
        return base

    mappings = db.scalars(
        select(AnalyticsPageMapping).where(
            AnalyticsPageMapping.brand_id == brand_id,
            AnalyticsPageMapping.match_status == "confirmed",
            AnalyticsPageMapping.content_asset_id.in_(content_asset_ids),
        )
    ).all()
    if not mappings:
        base["note"] = "活动内容还没有已确认的页面 URL 关联"
        return base

    normalized_urls = {row.normalized_url for row in mappings}
    paths = {path_key_of_normalized(row.normalized_url) for row in mappings}
    search_rows = db.execute(
        select(
            SearchPerformanceDaily.page.label("page"),
            func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).label("clicks"),
            func.coalesce(func.sum(SearchPerformanceDaily.impressions), 0).label("impressions"),
            func.coalesce(
                func.sum(SearchPerformanceDaily.average_position * SearchPerformanceDaily.impressions), 0
            ).label("weighted_position"),
        )
        .where(
            SearchPerformanceDaily.brand_id == brand_id,
            SearchPerformanceDaily.date >= start,
            SearchPerformanceDaily.date <= end,
            SearchPerformanceDaily.page != "",
            SearchPerformanceDaily.query == "",
            SearchPerformanceDaily.device == "",
            SearchPerformanceDaily.country == "",
        )
        .group_by(SearchPerformanceDaily.page)
    ).all()
    web_rows = db.execute(
        select(
            WebAnalyticsDaily.page_path.label("page_path"),
            func.coalesce(func.sum(WebAnalyticsDaily.sessions), 0).label("sessions"),
            func.coalesce(func.sum(WebAnalyticsDaily.page_views), 0).label("page_views"),
        )
        .where(
            WebAnalyticsDaily.brand_id == brand_id,
            WebAnalyticsDaily.date >= start,
            WebAnalyticsDaily.date <= end,
            WebAnalyticsDaily.page_path != "",
            WebAnalyticsDaily.source == "",
            WebAnalyticsDaily.medium == "",
            WebAnalyticsDaily.device_category == "",
            WebAnalyticsDaily.country == "",
        )
        .group_by(WebAnalyticsDaily.page_path)
    ).all()

    clicks = impressions = 0
    weighted_position = 0.0
    matched_urls: set[str] = set()
    unmatched: set[str] = set()
    for row in search_rows:
        normalized = _safe_normalize(row.page or "")
        path = path_key_of_normalized(normalized) if normalized else ""
        if normalized in normalized_urls or path in paths:
            matched_urls.add(normalized or row.page)
            clicks += int(row.clicks or 0)
            impressions += int(row.impressions or 0)
            weighted_position += float(row.weighted_position or 0)
        elif normalized:
            unmatched.add(normalized)

    sessions = page_views = 0
    matched_paths: set[str] = set()
    for row in web_rows:
        key = page_key_from_path(row.page_path)
        if key in paths:
            matched_paths.add(key)
            sessions += int(row.sessions or 0)
            page_views += int(row.page_views or 0)

    state = "ok" if (matched_urls or matched_paths) else "no_data"
    if state == "ok":
        base.update({
            "clicks": clicks,
            "impressions": impressions,
            "ctr": round(clicks / impressions, 6) if impressions else None,
            "average_position": round(weighted_position / impressions, 2) if impressions else None,
            "sessions": sessions,
            "page_views": page_views,
        })
    base.update({
        "data_state": state,
        "matched_url_count": len(matched_urls | matched_paths),
        "unmatched_page_count": len(unmatched),
        "note": "未匹配页面单独计数，不计入活动表现；数据来自 Google 真实返回",
    })
    return base
