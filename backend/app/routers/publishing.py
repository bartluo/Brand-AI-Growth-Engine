"""P4-M07-WP1：WordPress 发布管理 API。

所有端点都执行真实身份/品牌授权；凭证只写不读，响应中仅暴露"是否已配置"。
实际发布走 Worker 异步任务，HTTP 请求不等待 WordPress 完成。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.resource_guard import assert_brand_access, require_resource_brand
from app.core.exceptions import AppError, ConflictError, NotFoundError, ValidationError
from app.db.session import get_db
from app.models import ContentAsset, PublishingConnection, PublishingRecord
from app.publishing import connections as connection_service
from app.publishing.service import (
    STATUS_UNKNOWN,
    create_or_get_record,
    get_connection,
    retry_allowed,
    reset_for_retry,
)
from app.schemas.common import Page
from app.schemas.publishing import (
    ConnectionCreate,
    ConnectionOut,
    ConnectionTestOut,
    ConnectionUpdate,
    PublishRequest,
    RecordOut,
)
from app.worker.queue import enqueue_publishing

logger = logging.getLogger("routers.publishing")

router = APIRouter(prefix="/api/v1/publishing", tags=["P4 内容发布"])


def _connection_out(connection: PublishingConnection) -> ConnectionOut:
    out = ConnectionOut.model_validate(connection)
    return out.model_copy(update={
        "credential_configured": bool(connection.credential_ciphertext),
        "credential_fingerprint": connection.credential_fingerprint,
    })


def _record_out(db: Session, record: PublishingRecord) -> RecordOut:
    connection = db.get(PublishingConnection, record.publishing_connection_id) \
        if record.publishing_connection_id else None
    asset = db.get(ContentAsset, record.content_asset_id) if record.content_asset_id else None
    out = RecordOut.model_validate(record)
    return out.model_copy(update={
        "connection_name": connection.name if connection else None,
        "connection_site_url": connection.site_url if connection else None,
        "content_title": asset.title if asset else None,
    })


def _actor(ctx: AuthContext) -> str | None:
    if ctx.auth_type == "api_key" and ctx.api_key_id:
        return f"api_key:{ctx.api_key_id}"
    if ctx.user_id:
        return f"user:{ctx.user_id}"
    return None


PENDING_REQUEUE_SECONDS = 120


def _is_stale_pending(record: PublishingRecord) -> bool:
    """pending 超过窗口仍未被执行（如队列丢失）才允许补投，避免重复入队。"""
    created = record.created_at or record.updated_at
    if created is None:
        return True
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created).total_seconds() > PENDING_REQUEUE_SECONDS


# ---------- 站点连接 ----------
@router.get("/connections", response_model=Page[ConnectionOut],
            dependencies=[Depends(require_permission("content.view"))])
def list_connections(brand_id: uuid.UUID,
                     page: int = Query(1, ge=1),
                     page_size: int = Query(20, ge=1, le=100),
                     db: Session = Depends(get_db),
                     ctx: AuthContext = Depends(get_auth_context)) -> Page[ConnectionOut]:
    assert_brand_access(ctx, brand_id, "发布站点列表")
    stmt = select(PublishingConnection).where(PublishingConnection.brand_id == brand_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(PublishingConnection.created_at.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[_connection_out(r) for r in rows], total=total,
                page=page, page_size=page_size)


@router.post("/connections", response_model=ConnectionOut, status_code=201,
             dependencies=[Depends(require_permission("content.publish"))])
def create_connection(payload: ConnectionCreate,
                      db: Session = Depends(get_db),
                      ctx: AuthContext = Depends(get_auth_context)) -> ConnectionOut:
    assert_brand_access(ctx, payload.brand_id, "新增发布站点")
    try:
        connection = connection_service.create_connection(
            db,
            brand_id=payload.brand_id,
            name=payload.name,
            site_url=payload.site_url,
            username=payload.username,
            application_password=payload.application_password,
            default_publish_mode=payload.default_publish_mode,
            created_by=_actor(ctx),
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    logger.info("创建发布站点: brand=%s id=%s actor=%s",
                payload.brand_id, connection.id, _actor(ctx))
    return _connection_out(connection)


@router.patch("/connections/{connection_id}", response_model=ConnectionOut,
              dependencies=[Depends(require_permission("content.publish")),
                            Depends(require_resource_brand(PublishingConnection, "connection_id"))])
def update_connection(connection_id: uuid.UUID, payload: ConnectionUpdate,
                      db: Session = Depends(get_db)) -> ConnectionOut:
    connection = db.get(PublishingConnection, connection_id)
    if connection is None:
        raise NotFoundError("发布站点", str(connection_id))
    try:
        connection = connection_service.update_connection(
            db, connection, **payload.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    return _connection_out(connection)


@router.delete("/connections/{connection_id}", status_code=204, response_model=None,
               dependencies=[Depends(require_permission("content.publish")),
                             Depends(require_resource_brand(PublishingConnection, "connection_id"))])
def delete_connection(connection_id: uuid.UUID, db: Session = Depends(get_db)) -> None:
    connection = db.get(PublishingConnection, connection_id)
    if connection is None:
        raise NotFoundError("发布站点", str(connection_id))
    connection_service.delete_connection(db, connection)


@router.post("/connections/{connection_id}/test", response_model=ConnectionTestOut,
             dependencies=[Depends(require_permission("content.publish")),
                           Depends(require_resource_brand(PublishingConnection, "connection_id"))])
async def test_connection(connection_id: uuid.UUID,
                          db: Session = Depends(get_db)) -> ConnectionTestOut:
    connection = db.get(PublishingConnection, connection_id)
    if connection is None:
        raise NotFoundError("发布站点", str(connection_id))
    result = await connection_service.test_connection(db, connection)
    return ConnectionTestOut(**result)


# ---------- 发布记录 ----------
@router.get("/records", response_model=Page[RecordOut],
            dependencies=[Depends(require_permission("content.view"))])
def list_records(brand_id: uuid.UUID,
                 status: str | None = None,
                 content_id: uuid.UUID | None = None,
                 page: int = Query(1, ge=1),
                 page_size: int = Query(20, ge=1, le=100),
                 db: Session = Depends(get_db),
                 ctx: AuthContext = Depends(get_auth_context)) -> Page[RecordOut]:
    assert_brand_access(ctx, brand_id, "发布记录")
    stmt = select(PublishingRecord).where(PublishingRecord.brand_id == brand_id)
    if status:
        stmt = stmt.where(PublishingRecord.publish_status == status)
    if content_id:
        stmt = stmt.where(PublishingRecord.content_asset_id == content_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(PublishingRecord.created_at.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[_record_out(db, r) for r in rows], total=total,
                page=page, page_size=page_size)


@router.get("/records/{record_id}", response_model=RecordOut,
            dependencies=[Depends(require_permission("content.view")),
                          Depends(require_resource_brand(PublishingRecord, "record_id"))])
def get_record(record_id: uuid.UUID, db: Session = Depends(get_db)) -> RecordOut:
    record = db.get(PublishingRecord, record_id)
    if record is None:
        raise NotFoundError("发布记录", str(record_id))
    return _record_out(db, record)


@router.post("/content/{content_id}", response_model=RecordOut, status_code=202,
             dependencies=[Depends(require_permission("content.publish"))])
async def publish_content(content_id: uuid.UUID, payload: PublishRequest,
                          request: Request,
                          db: Session = Depends(get_db),
                          ctx: AuthContext = Depends(get_auth_context)) -> RecordOut:
    asset = db.get(ContentAsset, content_id)
    if asset is None:
        raise NotFoundError("内容资产", str(content_id))
    assert_brand_access(ctx, asset.brand_id, "发布内容")
    try:
        connection = get_connection(db, payload.publishing_connection_id, asset.brand_id)
        record, created = create_or_get_record(
            db,
            asset=asset,
            connection=connection,
            publish_mode=payload.publish_mode,
            request_id=request.headers.get("x-request-id"),
            actor=_actor(ctx),
        )
    except PermissionError as exc:
        # 审批闸门/归属校验拒绝：错误码稳定可枚举，便于前端与审计区分原因
        code = getattr(exc, "code", "publish_denied")
        raise AppError(f"PUBLISH_{str(code).upper()}", str(exc), status_code=403) from exc

    if record.publish_status in {"published", "draft_created"}:
        return _record_out(db, record)
    if record.publish_status == STATUS_UNKNOWN:
        # 结果不确定：不重复创建，交人工核对后走重试入口
        return _record_out(db, record)
    if record.publish_status == "pending" and not created and not _is_stale_pending(record):
        # 重复点击：任务仍在队列/执行窗口内，直接返回原记录，不重复入队
        return _record_out(db, record)
    if created or record.publish_status in {"failed", "pending"}:
        if not created:
            if record.publish_status == "failed" and not retry_allowed(record):
                raise ConflictError(
                    f"该失败不可自动重试（{record.last_error_code or 'unknown'}），"
                    "请修复站点或内容后重新发起"
                )
            reset_for_retry(record)
            db.commit()
        try:
            await enqueue_publishing(str(record.id), brand_id=record.brand_id, ctx=ctx)
        except Exception as exc:  # 队列不可用：保持 pending，等待重试
            logger.warning("发布任务入队失败: record=%s err=%s", record.id, exc)
            raise AppError("QUEUE_UNAVAILABLE", "发布任务排队失败，请稍后重试",
                           status_code=503) from exc
        db.refresh(record)
    return _record_out(db, record)


@router.post("/records/{record_id}/retry", response_model=RecordOut, status_code=202,
             dependencies=[Depends(require_permission("content.publish")),
                           Depends(require_resource_brand(PublishingRecord, "record_id"))])
async def retry_record(record_id: uuid.UUID, db: Session = Depends(get_db),
                       ctx: AuthContext = Depends(get_auth_context)) -> RecordOut:
    record = db.get(PublishingRecord, record_id)
    if record is None:
        raise NotFoundError("发布记录", str(record_id))
    if record.publish_status in {"published", "draft_created"}:
        raise ConflictError("发布已完成，无需重试")
    if record.publish_status == STATUS_UNKNOWN:
        raise ConflictError("上次结果不确定，请先人工确认站点上是否已存在该文章")
    if record.publish_status == "publishing":
        raise ConflictError("发布任务执行中，请稍后刷新状态")
    if not retry_allowed(record):
        raise ConflictError(
            f"该失败不可自动重试（{record.last_error_code or 'unknown'}），请修复站点或内容后重新发起"
        )
    reset_for_retry(record)
    db.commit()
    try:
        await enqueue_publishing(str(record.id), brand_id=record.brand_id, ctx=ctx)
    except Exception as exc:
        logger.warning("发布重试入队失败: record=%s err=%s", record.id, exc)
        raise AppError("QUEUE_UNAVAILABLE", "发布任务排队失败，请稍后重试",
                       status_code=503) from exc
    db.refresh(record)
    return _record_out(db, record)


@router.get("/content/publishable",
            dependencies=[Depends(require_permission("content.view"))])
def list_publishable(brand_id: uuid.UUID, db: Session = Depends(get_db),
                     ctx: AuthContext = Depends(get_auth_context)) -> list[dict]:
    """可发布内容（已审批）与最近一次发布状态，供前端发布台展示。"""
    assert_brand_access(ctx, brand_id, "可发布内容")
    assets = db.execute(
        select(ContentAsset).where(ContentAsset.brand_id == brand_id,
                                   ContentAsset.status == "approved")
        .order_by(ContentAsset.updated_at.desc()).limit(100)
    ).scalars().all()
    result: list[dict] = []
    for asset in assets:
        record = db.execute(
            select(PublishingRecord)
            .where(PublishingRecord.content_asset_id == asset.id)
            .order_by(PublishingRecord.created_at.desc()).limit(1)
        ).scalars().first()
        result.append({
            "content_id": str(asset.id),
            "title": asset.title,
            "status": asset.status,
            "current_version": asset.current_version,
            "updated_at": asset.updated_at.isoformat() if asset.updated_at else None,
            "last_publish_status": record.publish_status if record else None,
            "last_external_url": record.external_url if record else None,
        })
    return result
