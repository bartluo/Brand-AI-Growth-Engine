"""P4-M10 内容日历服务。

事实来源：content_schedules 表。Redis/ARQ 只负责触发，不保存排期真相。
所有品牌、版本、审核与发布权限均从数据库/认证上下文读取，不信任客户端声明。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.resolver import ResolvedUser
from app.content_factory.platform_adapter import PLATFORM_SPECS
from app.core.exceptions import AppError, ConflictError, NotFoundError, ValidationError
from app.growth_automation.outbox import emit_business_event
from app.models import (
    ApiKey,
    ContentAsset,
    ContentPlatformVariant,
    ContentPlatformVariantVersion,
    ContentSchedule,
    ContentVersion,
    PublishingConnection,
    PublishingRecord,
)
from app.publishing.service import (
    ERR_CONNECTION_DISABLED,
    ERR_CROSS_BRAND,
    PublishDenied,
    assert_publishable,
    create_or_get_record,
    execute_publish,
)

AUTO_PUBLISH_PLATFORM = "官网博客"
ACTIVE_STATUSES = ("scheduled", "dispatching", "publishing")
CONFLICT_WINDOW = timedelta(minutes=5)
STALE_CLAIM_SECONDS = 900
STALE_PUBLISH_SECONDS = 900

ERR_APPROVAL_CHANGED = "approval_changed"
ERR_BRAND_MISMATCH = "brand_mismatch"
ERR_MANUAL_PLATFORM = "manual_publish_required"
ERR_PUBLISH_PERMISSION = "publish_permission_missing"
ERR_CONFLICT = "schedule_conflict"
ERR_INVALID_TIMEZONE = "invalid_timezone"
ERR_PAST_TIME = "scheduled_time_in_past"
ERR_DISPATCH_TIMEOUT = "dispatch_timeout"
ERR_WORKER_TIMEOUT = "worker_timeout"
ERR_RETRY_NOT_ALLOWED = "retry_not_allowed"


def now() -> datetime:
    return datetime.now(timezone.utc)


def actor(ctx: AuthContext) -> str:
    if ctx.user_id:
        return f"user:{ctx.user_id}"
    if ctx.api_key_id:
        return f"apikey:{ctx.api_key_id}"
    return "anonymous"


def parse_timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise ValidationError(f"无效 IANA 时区: {name}") from exc


def to_utc(value: datetime, tz_name: str) -> datetime:
    tz = parse_timezone(tz_name)
    if value.tzinfo is None:
        value = value.replace(tzinfo=tz)
    return value.astimezone(timezone.utc)


def _ensure_future(value: datetime) -> None:
    if value <= now():
        raise ValidationError("排期时间必须晚于当前时间")


def _validate_platform(platform: str) -> None:
    if platform not in PLATFORM_SPECS:
        raise ValidationError(f"未知平台: {platform}")


def _assert_no_conflict(
    db: Session,
    *,
    brand_id: uuid.UUID,
    platform: str,
    scheduled_at: datetime,
    exclude_id: uuid.UUID | None = None,
) -> None:
    """同一品牌同一平台 ±5 分钟只允许一个待执行/执行中的排期。"""
    stmt = select(ContentSchedule).where(
        ContentSchedule.brand_id == brand_id,
        ContentSchedule.platform == platform,
        ContentSchedule.schedule_status.in_(ACTIVE_STATUSES),
        ContentSchedule.scheduled_at >= scheduled_at - CONFLICT_WINDOW,
        ContentSchedule.scheduled_at <= scheduled_at + CONFLICT_WINDOW,
    )
    if exclude_id is not None:
        stmt = stmt.where(ContentSchedule.id != exclude_id)
    existing = db.execute(stmt.limit(1)).scalars().first()
    if existing is not None:
        raise ConflictError(
            f"该品牌在 {platform} 平台的 {scheduled_at.isoformat()} 附近已有排期，请调整时间"
        )


def _load_asset_for_brand(
    db: Session, asset_id: uuid.UUID, ctx: AuthContext
) -> ContentAsset:
    asset = db.get(ContentAsset, asset_id)
    if asset is None or not ctx.can_access_brand(asset.brand_id):
        raise NotFoundError("内容资产", str(asset_id))
    return asset


def _load_schedule_for_brand(
    db: Session, schedule_id: uuid.UUID, ctx: AuthContext
) -> ContentSchedule:
    schedule = db.get(ContentSchedule, schedule_id)
    if schedule is None or not ctx.can_access_brand(schedule.brand_id):
        raise NotFoundError("内容排期", str(schedule_id))
    return schedule


def _parse_creator(created_by: str) -> tuple[str, uuid.UUID | None]:
    if created_by.startswith("user:"):
        try:
            return "user", uuid.UUID(created_by.split(":", 1)[1])
        except ValueError:
            return "invalid", None
    if created_by.startswith("apikey:"):
        try:
            return "apikey", uuid.UUID(created_by.split(":", 1)[1])
        except ValueError:
            return "invalid", None
    return "invalid", None


def _creator_can_publish(db: Session, schedule: ContentSchedule) -> bool:
    """执行前复核创建者仍保有发布权限与品牌授权。"""
    kind, identifier = _parse_creator(schedule.created_by)
    if kind == "user" and identifier:
        resolved = ResolvedUser(identifier)
        resolved.load()
        return resolved.has_permission("content.publish") and resolved.can_access_brand(schedule.brand_id)
    if kind == "apikey" and identifier:
        key = db.get(ApiKey, identifier)
        if key is None or key.status != "active":
            return False
        if key.expires_at and key.expires_at < now():
            return False
        if key.brand_scope_mode == "restricted":
            if str(schedule.brand_id) not in {str(x) for x in (key.scoped_brand_ids or [])}:
                return False
        codes = set(key.permission_codes or [])
        return key.role_code == "super_admin" or "content.publish" in codes
    return False


def _gate_conflict(code: str, message: str) -> None:
    exc = ConflictError(message)
    exc.code = code
    raise exc


def validate_input(
    db: Session, payload, ctx: AuthContext
) -> dict:
    """创建/编辑共用的服务端审核闸门；brand_id 仅用于核对，不作为授权依据。"""
    _validate_platform(payload.platform)
    asset = _load_asset_for_brand(db, payload.content_asset_id, ctx)
    if getattr(payload, "brand_id", None) is not None and payload.brand_id != asset.brand_id:
        raise ConflictError("brand_id 与内容资产真实归属不一致，已拒绝伪造品牌参数")

    version = db.execute(
        select(ContentVersion).where(
            ContentVersion.asset_id == asset.id,
            ContentVersion.version == payload.content_version,
        )
    ).scalars().first()
    if version is None or version.asset_id != asset.id:
        raise NotFoundError("内容版本", f"{asset.id}#v{payload.content_version}")
    try:
        assert_publishable(
            db, asset, expected_brand_id=asset.brand_id, version_number=payload.content_version
        )
    except PublishDenied as exc:
        raise ConflictError(f"内容版本未通过审核闸门: {exc.message}") from exc

    variant = None
    variant_version = None
    if payload.platform_variant_id is not None:
        if payload.platform_variant_version is None:
            raise ValidationError("使用平台适配版本时必须指定明确的版本号")
        variant = db.get(ContentPlatformVariant, payload.platform_variant_id)
        if variant is None or variant.brand_id != asset.brand_id or variant.asset_id != asset.id:
            raise NotFoundError("平台版本", str(payload.platform_variant_id))
        if variant.platform != payload.platform:
            raise ConflictError("平台版本与目标平台不一致")
        variant_version = db.execute(
            select(ContentPlatformVariantVersion).where(
                ContentPlatformVariantVersion.variant_id == variant.id,
                ContentPlatformVariantVersion.version == payload.platform_variant_version,
            )
        ).scalars().first()
        if (variant_version is None or variant_version.brand_id != asset.brand_id
                or variant_version.asset_id != asset.id):
            raise NotFoundError("平台版本", f"{variant.id}#v{payload.platform_variant_version}")
        if variant_version.review_status != "approved" or variant.review_status != "approved":
            raise ConflictError("平台适配版本未通过审核，不能进入排期")
        if variant_version.source_version != payload.content_version:
            raise ConflictError("平台适配版本的原始内容版本与指定版本不一致")

    connection = None
    if payload.publish_mode == "manual":
        if payload.publishing_connection_id is not None:
            raise ConflictError("人工发布平台不能绑定 WordPress 站点")
    else:
        if payload.platform != AUTO_PUBLISH_PLATFORM:
            raise ConflictError(f"{payload.platform} 尚未接通自动发布，请选择 manual 模式")
        if payload.publishing_connection_id is None:
            raise ValidationError("自动发布排期必须指定 WordPress 发布站点")
        connection = db.get(PublishingConnection, payload.publishing_connection_id)
        if connection is None or connection.brand_id != asset.brand_id:
            raise NotFoundError("发布站点", str(payload.publishing_connection_id))
        if connection.platform != "wordpress" or connection.status != "active":
            raise ConflictError(ERR_CONNECTION_DISABLED + ": 发布站点不可用")
        if not connection.credential_ciphertext:
            raise ConflictError("发布站点未配置有效凭证")

    scheduled_at = to_utc(payload.scheduled_at, payload.timezone)
    _ensure_future(scheduled_at)
    return {
        "asset": asset,
        "version": version,
        "variant": variant,
        "variant_version": variant_version,
        "connection": connection,
        "scheduled_at": scheduled_at,
    }


def create_schedule(db: Session, payload, ctx: AuthContext) -> ContentSchedule:
    checked = validate_input(db, payload, ctx)
    _assert_no_conflict(
        db,
        brand_id=checked["asset"].brand_id,
        platform=payload.platform,
        scheduled_at=checked["scheduled_at"],
    )
    user = actor(ctx)
    schedule = ContentSchedule(
        brand_id=checked["asset"].brand_id,  # 来自数据库，不接受客户端传值
        content_asset_id=checked["asset"].id,
        content_version=payload.content_version,
        content_version_id=checked["version"].id,
        platform_variant_id=checked["variant"].id if checked["variant"] else None,
        platform_variant_version=(
            checked["variant_version"].version if checked["variant_version"] else None
        ),
        platform_variant_version_id=(
            checked["variant_version"].id if checked["variant_version"] else None
        ),
        platform=payload.platform,
        publishing_connection_id=checked["connection"].id if checked["connection"] else None,
        scheduled_at=checked["scheduled_at"],
        timezone=payload.timezone,
        schedule_status="scheduled",
        publish_mode=payload.publish_mode,
        created_by=user,
        updated_by=user,
    )
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return schedule


def _plan_batch_times(items, interval_minutes, start_date, daily_time) -> list[datetime]:
    if start_date is None and daily_time is None and interval_minutes is None:
        return [item.scheduled_at for item in items]
    if start_date is None or daily_time is None:
        raise ValidationError("批量排期使用起始日期时必须同时提供每日发布时间")
    hour, minute = (int(x) for x in daily_time.split(":"))
    results: list[datetime] = []
    for index, item in enumerate(items):
        tz = parse_timezone(item.timezone)
        base = datetime.combine(start_date, time(hour=hour, minute=minute), tzinfo=tz)
        if interval_minutes is not None:
            base += timedelta(minutes=interval_minutes * index)
        else:
            base += timedelta(days=index)
        results.append(base.astimezone(timezone.utc))
    return results


def create_batch(db: Session, payload, ctx: AuthContext) -> dict:
    times = _plan_batch_times(
        payload.items, payload.interval_minutes, payload.start_date, payload.daily_time
    )
    results = []
    success = 0
    for index, item in enumerate(payload.items):
        item.scheduled_at = times[index]
        try:
            schedule = create_schedule(db, item, ctx)
            results.append({
                "index": index,
                "success": True,
                "schedule": schedule_out(db, schedule),
                "error_code": None,
                "error_message": None,
            })
            success += 1
        except AppError as exc:
            db.rollback()
            results.append({
                "index": index,
                "success": False,
                "schedule": None,
                "error_code": exc.code,
                "error_message": exc.message,
            })
        except Exception as exc:  # pragma: no cover - 防止单条失败影响批量
            db.rollback()
            results.append({
                "index": index,
                "success": False,
                "schedule": None,
                "error_code": "internal_error",
                "error_message": str(exc)[:500],
            })
    return {
        "results": results,
        "success_count": success,
        "failed_count": len(results) - success,
    }


def _record_for(schedule: ContentSchedule) -> PublishingRecord | None:
    if schedule.publishing_record_id is None:
        return None
    with SessionLocalScope() as db:
        return db.get(PublishingRecord, schedule.publishing_record_id)


class SessionLocalScope:
    """惰性导入会话工厂，避免测试 patch 会话时绑定过早。"""

    def __enter__(self):
        from app.db.session import SessionLocal
        self._session = SessionLocal()
        return self._session

    def __exit__(self, exc_type, exc, tb):
        self._session.close()


def _publish_status(schedule: ContentSchedule) -> str:
    if schedule.publish_mode == "manual":
        if schedule.schedule_status == "published":
            return "manual_published"
        return "manual_pending"
    record = _record_for(schedule)
    return record.publish_status if record else "not_started"


def _review_status(schedule: ContentSchedule) -> str:
    with SessionLocalScope() as db:
        asset = db.get(ContentAsset, schedule.content_asset_id) if schedule.content_asset_id else None
        version = (
            db.get(ContentVersion, schedule.content_version_id)
            if schedule.content_version_id else None
        )
        if asset is None or asset.status != "approved":
            return asset.status if asset else "missing"
        if version is None or version.status != "approved":
            return version.status if version else "missing"
        if schedule.platform_variant_version_id:
            snapshot = db.get(ContentPlatformVariantVersion, schedule.platform_variant_version_id)
            if snapshot is None or snapshot.review_status != "approved":
                return snapshot.review_status if snapshot else "missing"
        return "approved"


def schedule_out(db: Session, schedule: ContentSchedule):
    from app.schemas.content_calendar import ScheduleOut

    record = (
        db.get(PublishingRecord, schedule.publishing_record_id)
        if schedule.publishing_record_id else None
    )
    asset = db.get(ContentAsset, schedule.content_asset_id) if schedule.content_asset_id else None
    version = (
        db.get(ContentVersion, schedule.content_version_id)
        if schedule.content_version_id else None
    )
    snapshot = (
        db.get(ContentPlatformVariantVersion, schedule.platform_variant_version_id)
        if schedule.platform_variant_version_id else None
    )
    publish_status = _publish_status(schedule)
    can_retry = (
        schedule.schedule_status == "failed"
        and record is not None
        and record.publish_status != "unknown"
    )
    return ScheduleOut(
        id=schedule.id,
        brand_id=schedule.brand_id,
        content_asset_id=schedule.content_asset_id,
        content_version=schedule.content_version,
        content_version_id=schedule.content_version_id,
        platform_variant_id=schedule.platform_variant_id,
        platform_variant_version=schedule.platform_variant_version,
        platform=schedule.platform,
        publishing_connection_id=schedule.publishing_connection_id,
        scheduled_at=schedule.scheduled_at,
        timezone=schedule.timezone,
        schedule_status=schedule.schedule_status,
        publish_mode=schedule.publish_mode,
        publishing_record_id=schedule.publishing_record_id,
        last_error_code=schedule.last_error_code,
        last_error_message=schedule.last_error_message,
        execution_attempt=schedule.execution_attempt,
        worker_job_id=schedule.worker_job_id,
        created_by=schedule.created_by,
        updated_by=schedule.updated_by,
        created_at=schedule.created_at,
        updated_at=schedule.updated_at,
        dispatched_at=schedule.dispatched_at,
        completed_at=schedule.completed_at,
        cancelled_at=schedule.cancelled_at,
        asset_title=asset.title if asset else None,
        asset_review_status=asset.status if asset else None,
        version_review_status=version.status if version else None,
        variant_review_status=snapshot.review_status if snapshot else None,
        publish_status=publish_status,
        external_url=record.external_url if record else None,
        can_retry=can_retry,
        auto_publish_supported=schedule.platform == AUTO_PUBLISH_PLATFORM,
    )


def list_schedules(
    db: Session,
    ctx: AuthContext,
    *,
    start: datetime,
    end: datetime,
    timezone_name: str,
    brand_id: uuid.UUID | None,
    platform: str | None,
    statuses: list[str] | None,
):
    from app.schemas.content_calendar import CalendarEventOut, CalendarQueryOut

    stmt = select(ContentSchedule).where(
        ContentSchedule.scheduled_at >= start,
        ContentSchedule.scheduled_at <= end,
    )
    if brand_id is not None:
        if not ctx.can_access_brand(brand_id):
            raise AppError("FORBIDDEN", "无权访问该品牌日历", 403)
        stmt = stmt.where(ContentSchedule.brand_id == brand_id)
    elif not ctx.is_super_admin:
        if not ctx.brand_ids:
            stmt = stmt.where(False)
        else:
            stmt = stmt.where(ContentSchedule.brand_id.in_(ctx.brand_ids))
    if platform:
        _validate_platform(platform)
        stmt = stmt.where(ContentSchedule.platform == platform)
    if statuses:
        stmt = stmt.where(ContentSchedule.schedule_status.in_(statuses))

    rows = db.execute(stmt.order_by(ContentSchedule.scheduled_at)).scalars().all()
    events = []
    for schedule in rows:
        out = schedule_out(db, schedule)
        events.append(CalendarEventOut(
            id=schedule.id,
            asset_id=schedule.content_asset_id,
            title=out.asset_title or "（内容已删除）",
            platform=schedule.platform,
            scheduled_at=schedule.scheduled_at,
            timezone=schedule.timezone,
            review_status=_review_status(schedule),
            schedule_status=schedule.schedule_status,
            publish_status=out.publish_status or "not_started",
            publish_mode=schedule.publish_mode,
            needs_manual_publish=schedule.publish_mode == "manual",
            publishing_record_id=schedule.publishing_record_id,
            external_url=out.external_url,
            last_error_code=schedule.last_error_code,
            last_error_message=schedule.last_error_message,
        ))
    return CalendarQueryOut(events=events, start=start, end=end, timezone=timezone_name)


def summary(db: Session, ctx: AuthContext, brand_id: uuid.UUID | None):
    from app.schemas.content_calendar import CalendarSummaryOut

    stmt = select(ContentSchedule)
    if brand_id is not None:
        if not ctx.can_access_brand(brand_id):
            raise AppError("FORBIDDEN", "无权访问该品牌日历", 403)
        stmt = stmt.where(ContentSchedule.brand_id == brand_id)
    elif not ctx.is_super_admin:
        if not ctx.brand_ids:
            stmt = stmt.where(False)
        else:
            stmt = stmt.where(ContentSchedule.brand_id.in_(ctx.brand_ids))
    rows = db.execute(stmt).scalars().all()
    counts = {
        "total": len(rows),
        "scheduled": sum(1 for s in rows if s.schedule_status == "scheduled"),
        "in_progress": sum(1 for s in rows if s.schedule_status in ("dispatching", "publishing")),
        "published": sum(1 for s in rows if s.schedule_status == "published"),
        "failed": sum(1 for s in rows if s.schedule_status == "failed"),
        "needs_review": sum(1 for s in rows if s.schedule_status == "needs_review"),
    }
    return CalendarSummaryOut(**counts)


def availability(
    db: Session,
    ctx: AuthContext,
    *,
    start: datetime,
    end: datetime,
    timezone_name: str,
    brand_id: uuid.UUID | None,
    platform: str | None,
):
    from app.schemas.content_calendar import AvailabilityOut, AvailabilitySlotOut

    stmt = select(ContentSchedule).where(
        ContentSchedule.scheduled_at >= start,
        ContentSchedule.scheduled_at <= end,
        ContentSchedule.schedule_status.in_(ACTIVE_STATUSES),
    )
    if brand_id is not None:
        if not ctx.can_access_brand(brand_id):
            raise AppError("FORBIDDEN", "无权访问该品牌日历", 403)
        stmt = stmt.where(ContentSchedule.brand_id == brand_id)
    elif not ctx.is_super_admin:
        if not ctx.brand_ids:
            stmt = stmt.where(False)
        else:
            stmt = stmt.where(ContentSchedule.brand_id.in_(ctx.brand_ids))
    if platform:
        _validate_platform(platform)
        stmt = stmt.where(ContentSchedule.platform == platform)
    rows = db.execute(stmt.order_by(ContentSchedule.scheduled_at)).scalars().all()
    slots = []
    for row in rows:
        asset = db.get(ContentAsset, row.content_asset_id) if row.content_asset_id else None
        slots.append(AvailabilitySlotOut(
            schedule_id=row.id,
            title=asset.title if asset else "（内容已删除）",
            platform=row.platform,
            scheduled_at=row.scheduled_at,
            schedule_status=row.schedule_status,
        ))
    conflicting: set[uuid.UUID] = set()
    for i, left in enumerate(rows):
        for right in rows[i + 1:]:
            if left.brand_id != right.brand_id or left.platform != right.platform:
                continue
            if abs(left.scheduled_at - right.scheduled_at) <= CONFLICT_WINDOW:
                conflicting.add(left.id)
                conflicting.add(right.id)
    return AvailabilityOut(
        start=start,
        end=end,
        timezone=timezone_name,
        platform=platform,
        slots=[s for s in slots if s.schedule_id not in conflicting],
        conflicts=[s for s in slots if s.schedule_id in conflicting],
    )


def update_schedule(db: Session, schedule_id: uuid.UUID, payload, ctx: AuthContext):
    schedule = _load_schedule_for_brand(db, schedule_id, ctx)
    if schedule.schedule_status != "scheduled":
        raise ConflictError("只有尚未执行的排期可以编辑")
    target_tz = payload.timezone or schedule.timezone
    scheduled_at = (
        to_utc(payload.scheduled_at, target_tz) if payload.scheduled_at else schedule.scheduled_at
    )
    _ensure_future(scheduled_at)
    mode = payload.publish_mode or schedule.publish_mode
    if mode != "manual" and schedule.platform != AUTO_PUBLISH_PLATFORM:
        raise ConflictError(f"{schedule.platform} 尚未接通自动发布，请选择 manual 模式")
    connection_id = (
        schedule.publishing_connection_id
        if payload.publishing_connection_id is None
        else payload.publishing_connection_id
    )
    connection = None
    if mode == "manual":
        connection_id = None
    else:
        if connection_id is None:
            raise ValidationError("自动发布排期必须指定 WordPress 发布站点")
        connection = db.get(PublishingConnection, connection_id)
        if connection is None or connection.brand_id != schedule.brand_id:
            raise NotFoundError("发布站点", str(connection_id))
        if connection.platform != "wordpress" or connection.status != "active":
            raise ConflictError("发布站点不可用")
        if not connection.credential_ciphertext:
            raise ConflictError("发布站点未配置有效凭证")
    _assert_no_conflict(
        db,
        brand_id=schedule.brand_id,
        platform=schedule.platform,
        scheduled_at=scheduled_at,
        exclude_id=schedule.id,
    )
    schedule.scheduled_at = scheduled_at
    schedule.timezone = target_tz
    schedule.publish_mode = mode
    schedule.publishing_connection_id = connection.id if connection else None
    schedule.updated_by = actor(ctx)
    db.commit()
    db.refresh(schedule)
    return schedule


def cancel_schedule(db: Session, schedule_id: uuid.UUID, ctx: AuthContext):
    schedule = _load_schedule_for_brand(db, schedule_id, ctx)
    if schedule.schedule_status not in ("scheduled", "dispatching"):
        raise ConflictError("只有尚未开始发布的排期可以取消")
    schedule.schedule_status = "cancelled"
    schedule.cancelled_at = now()
    schedule.completed_at = schedule.cancelled_at
    # 清除 fencing token，避免已经领取但尚未执行的旧任务继续发布
    schedule.claim_token = None
    schedule.last_error_code = None
    schedule.last_error_message = None
    schedule.updated_by = actor(ctx)
    # P4-M17-R1: 排期取消事件（真实状态流转→cancelled）。
    emit_business_event(
        db,
        event_type="schedule.status_changed",
        brand_id=schedule.brand_id,
        object_type="content_schedule",
        object_id=schedule.id,
        dedup_key=f"m10:schedule:{schedule.id}:{schedule.execution_attempt}:cancelled",
        payload={
            "schedule_id": schedule.id,
            "to_status": "cancelled",
            "attempt": schedule.execution_attempt,
            "actor": actor(ctx),
        },
    )
    db.commit()
    db.refresh(schedule)
    return schedule


def retry_schedule(db: Session, schedule_id: uuid.UUID, ctx: AuthContext):
    schedule = _load_schedule_for_brand(db, schedule_id, ctx)
    if schedule.schedule_status != "failed":
        raise ConflictError("只有失败排期可以重试")
    record = (
        db.get(PublishingRecord, schedule.publishing_record_id)
        if schedule.publishing_record_id else None
    )
    if record is not None and record.publish_status == "unknown":
        raise ConflictError("外部发布结果不确定，必须人工核对，不能自动重试")
    try:
        check = revalidate_existing(db, schedule)
    except AppError:
        raise
    _assert_no_conflict(
        db,
        brand_id=schedule.brand_id,
        platform=schedule.platform,
        scheduled_at=now(),
        exclude_id=schedule.id,
    )
    schedule.schedule_status = "scheduled"
    schedule.scheduled_at = now()
    schedule.execution_attempt += 1
    schedule.claim_token = None
    schedule.worker_job_id = None
    schedule.dispatched_at = None
    schedule.completed_at = None
    schedule.cancelled_at = None
    schedule.last_error_code = None
    schedule.last_error_message = None
    schedule.updated_by = actor(ctx)
    # publishing_record_id 保留最近一次尝试的追溯；新尝试会创建新记录
    # P4-M17-R1: 排期重试事件（失败→scheduled，attempt 已递增，作为稳定幂等键）。
    emit_business_event(
        db,
        event_type="schedule.status_changed",
        brand_id=schedule.brand_id,
        object_type="content_schedule",
        object_id=schedule.id,
        dedup_key=f"m10:schedule:{schedule.id}:{schedule.execution_attempt}:scheduled",
        payload={
            "schedule_id": schedule.id,
            "to_status": "scheduled",
            "attempt": schedule.execution_attempt,
            "actor": actor(ctx),
        },
    )
    db.commit()
    db.refresh(schedule)
    return schedule


def revalidate_existing(db: Session, schedule: ContentSchedule) -> dict:
    """执行前/重试前二次检查，全部从数据库读取。"""
    if schedule.content_asset_id is None or schedule.content_version_id is None:
        _gate_conflict(ERR_APPROVAL_CHANGED, "绑定的内容版本已不存在")
    asset = db.get(ContentAsset, schedule.content_asset_id)
    if asset is None or asset.brand_id != schedule.brand_id:
        _gate_conflict(ERR_BRAND_MISMATCH, "内容资产不存在或品牌不匹配")
    version = db.get(ContentVersion, schedule.content_version_id)
    if (version is None or version.asset_id != asset.id
            or version.version != schedule.content_version):
        _gate_conflict(ERR_APPROVAL_CHANGED, "内容版本不存在或已变更")
    try:
        assert_publishable(
            db, asset, expected_brand_id=schedule.brand_id, version_number=version.version
        )
    except PublishDenied as exc:
        _gate_conflict(ERR_APPROVAL_CHANGED, exc.message)

    variant = None
    variant_version = None
    if schedule.platform_variant_id is not None:
        if (schedule.platform_variant_version is None
                or schedule.platform_variant_version_id is None):
            _gate_conflict(ERR_APPROVAL_CHANGED, "平台版本未明确指定")
        variant = db.get(ContentPlatformVariant, schedule.platform_variant_id)
        variant_version = db.get(
            ContentPlatformVariantVersion, schedule.platform_variant_version_id
        )
        if (variant is None or variant.asset_id != asset.id
                or variant.brand_id != schedule.brand_id
                or variant_version is None
                or variant_version.variant_id != variant.id
                or variant_version.version != schedule.platform_variant_version
                or variant_version.brand_id != schedule.brand_id
                or variant_version.asset_id != asset.id
                or variant_version.source_version != version.version
                or variant.platform != schedule.platform
                or variant.review_status != "approved"
                or variant_version.review_status != "approved"):
            _gate_conflict(ERR_APPROVAL_CHANGED, "平台版本未通过审核或溯源不一致")

    connection = None
    if schedule.publish_mode != "manual":
        if schedule.platform != AUTO_PUBLISH_PLATFORM:
            raise ConflictError(ERR_MANUAL_PLATFORM)
        if schedule.publishing_connection_id is None:
            raise ConflictError("自动发布排期缺少发布站点")
        connection = db.get(PublishingConnection, schedule.publishing_connection_id)
        if connection is None or connection.brand_id != schedule.brand_id:
            raise ConflictError(ERR_BRAND_MISMATCH + ": 发布站点不存在或品牌不匹配")
        if connection.platform != "wordpress" or connection.status != "active":
            _gate_conflict(ERR_CONNECTION_DISABLED, "发布站点不可用")
        if not connection.credential_ciphertext:
            raise ConflictError("发布站点凭证已失效")
    if not _creator_can_publish(db, schedule):
        raise ConflictError(ERR_PUBLISH_PERMISSION + ": 创建者已失去发布权限")
    return {
        "asset": asset,
        "version": version,
        "variant": variant,
        "variant_version": variant_version,
        "connection": connection,
    }


def _mark_schedule(
    db: Session,
    schedule: ContentSchedule,
    *,
    status: str,
    code: str | None = None,
    message: str | None = None,
    completed: bool = True,
) -> None:
    schedule.schedule_status = status
    schedule.last_error_code = code
    schedule.last_error_message = message[:2000] if message else None
    if completed:
        schedule.completed_at = now()


async def run_due_schedule(
    schedule_id: uuid.UUID, *, expected_brand_id: uuid.UUID, claim_token: str
) -> dict:
    """Worker 执行入口：校验 fencing + 二次审核 + 幂等发布 + 回写结果。"""
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        schedule = db.execute(
            select(ContentSchedule).where(ContentSchedule.id == schedule_id).with_for_update()
        ).scalars().first()
        if schedule is None:
            return {"status": "skipped", "reason": "schedule_not_found"}
        if schedule.brand_id != expected_brand_id:
            return {"status": "skipped", "reason": ERR_BRAND_MISMATCH}
        if schedule.claim_token != claim_token:
            return {"status": "skipped", "reason": "stale_fencing_token"}
        if schedule.schedule_status not in ("dispatching", "publishing"):
            return {"status": "skipped", "reason": "not_claimable"}
        if schedule.schedule_status == "publishing":
            return {"status": "skipped", "reason": "already_publishing"}
        schedule.schedule_status = "publishing"
        schedule.updated_by = "system"
        db.commit()

        if schedule.publish_mode == "manual":
            _mark_schedule(
                db, schedule,
                status="needs_review",
                code=ERR_MANUAL_PLATFORM,
                message="该平台尚未接通真实发布连接器，请人工发布后自行标记完成",
            )
            db.commit()
            return {"status": "needs_review", "reason": ERR_MANUAL_PLATFORM}

        try:
            checked = revalidate_existing(db, schedule)
        except AppError as exc:
            status = "failed" if exc.code == ERR_PUBLISH_PERMISSION else "needs_review"
            _mark_schedule(db, schedule, status=status, code=exc.code, message=exc.message)
            db.commit()
            return {"status": status, "reason": exc.code}

        record_id: uuid.UUID | None = None
        try:
            record, _ = create_or_get_record(
                db,
                asset=checked["asset"],
                connection=checked["connection"],
                publish_mode=schedule.publish_mode,
                request_id=claim_token,
                actor=schedule.created_by,
                version_number=checked["version"].version,
                variant=checked["variant"],
                variant_version=checked["variant_version"],
                idempotency_suffix=f"{schedule.id}:{schedule.execution_attempt}",
            )
            record_id = record.id
            schedule.publishing_record_id = record_id
            db.commit()
        except (PublishDenied, AppError) as exc:
            code = getattr(exc, "code", ERR_APPROVAL_CHANGED)
            message = getattr(exc, "message", str(exc))
            _mark_schedule(db, schedule, status="needs_review", code=code, message=message)
            db.commit()
            return {"status": "needs_review", "reason": code}

    result = await execute_publish(record_id)  # type: ignore[arg-type]
    with SessionLocal() as db:
        schedule = db.execute(
            select(ContentSchedule).where(ContentSchedule.id == schedule_id).with_for_update()
        ).scalars().first()
        if schedule is None:
            return {"status": "skipped", "reason": "schedule_not_found"}
        record = db.get(PublishingRecord, record_id)
        status = result.get("status")
        if status in ("published", "draft_created"):
            _mark_schedule(db, schedule, status="published")
        elif status == "unknown":
            _mark_schedule(
                db, schedule, status="needs_review",
                code="publish_result_unknown",
                message="外部发布结果不确定，请人工核对，系统不会自动重试",
            )
        elif status in ("skipped", "in_progress", "already_done"):
            if record and record.publish_status in ("published", "draft_created"):
                _mark_schedule(db, schedule, status="published")
            elif status == "in_progress":
                _mark_schedule(db, schedule, status="publishing", completed=False)
            else:
                code = result.get("reason", "publish_skipped")
                _mark_schedule(
                    db, schedule,
                    status="needs_review",
                    code=code,
                    message=record.last_error_message if record else None,
                )
        else:
            _mark_schedule(
                db, schedule, status="failed",
                code=record.last_error_code if record else "publish_failed",
                message=record.last_error_message if record else str(result),
            )
        # P4-M17-R1: 排期最终状态变更事件（覆盖 published/needs_review/failed/publishing）。
        # 用 final_status + attempt 作稳定键；只放 id/状态/错误码/attempt，禁止 message 自由文本。
        final_status = schedule.schedule_status
        emit_business_event(
            db,
            event_type="schedule.status_changed",
            brand_id=schedule.brand_id,
            object_type="content_schedule",
            object_id=schedule.id,
            dedup_key=f"m10:schedule:{schedule.id}:{schedule.execution_attempt}:{final_status}",
            payload={
                "schedule_id": schedule.id,
                "to_status": final_status,
                "attempt": schedule.execution_attempt,
                "error_code": schedule.last_error_code,
            },
        )
        db.commit()
    return {"status": final_status, "result": result}


def recover_stale_schedules() -> dict:
    """Worker 重启/任务过期恢复：不盲目重发外部文章。"""
    from app.db.session import SessionLocal

    cutoff = now() - timedelta(seconds=STALE_CLAIM_SECONDS)
    recovered = 0
    quarantined = 0
    with SessionLocal() as db:
        stale_claims = db.execute(
            select(ContentSchedule).where(
                ContentSchedule.schedule_status == "dispatching",
                ContentSchedule.dispatched_at <= cutoff,
            )
        ).scalars().all()
        for schedule in stale_claims:
            schedule.schedule_status = "scheduled"
            schedule.claim_token = None
            schedule.worker_job_id = None
            schedule.last_error_code = ERR_DISPATCH_TIMEOUT
            schedule.last_error_message = "任务分发超时，已放回待扫描队列"
            recovered += 1

        stale_publishing = db.execute(
            select(ContentSchedule).where(
                ContentSchedule.schedule_status == "publishing",
                ContentSchedule.updated_at <= cutoff,
            )
        ).scalars().all()
        for schedule in stale_publishing:
            record = (
                db.get(PublishingRecord, schedule.publishing_record_id)
                if schedule.publishing_record_id else None
            )
            if record and record.publish_status in ("published", "draft_created"):
                _mark_schedule(db, schedule, status="published")
                recovered += 1
                continue
            _mark_schedule(
                db, schedule, status="needs_review",
                code=ERR_WORKER_TIMEOUT,
                message="Worker 执行超时，结果未确认，转人工处理；不会自动重新创建文章",
            )
            quarantined += 1
        db.commit()
    return {"recovered": recovered, "quarantined": quarantined}
