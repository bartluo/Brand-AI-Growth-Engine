"""P4-M14 公开采集入口：校验、幂等落库、会话累计与转化归因。

安全与隐私：
- 公开 tracking key 只用于定位品牌与追踪配置，不是认证凭证，也不授予任何管理能力；
- 域名白名单 fail-closed（未配置白名单 = 拒绝上报），Origin 与 page_url 主机都要通过；
- 速率限制按属性与客户端（仅内存哈希）两级；
- 敏感字段直接拒绝，不落库；不采集、不保存完整 IP 与设备指纹；
- 同意状态为 denied 或（属性要求同意但未授权）时直接忽略事件，不建会话与访客记录。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.analytics.url_utils import InvalidUrlError, normalize_url
from app.core.exceptions import AppError
from app.models import (
    ConversionAttribution,
    ConversionDefinition,
    TrackingEvent,
    TrackingProperty,
    TrackingSession,
    TrackingVisitor,
)
from app.tracking import attribution as attribution_engine
from app.tracking.privacy import (
    MetadataRejected,
    check_rate_limits,
    domain_allowed,
    sanitize_metadata,
)

logger = logging.getLogger("tracking.ingest")

DEFAULT_RETENTION_DAYS = 400
MAX_EVENT_AGE_DAYS = 30
MAX_FUTURE_SKEW_SECONDS = 300


class IngestError(AppError):
    """采集侧业务错误（公开入口专用，不回显内部细节）。"""


def property_config(prop: TrackingProperty) -> dict[str, Any]:
    """把属性配置标准化为可解释的布尔/数值集合。"""
    cfg = prop.configuration or {}
    try:
        retention_days = int(cfg.get("retention_days") or DEFAULT_RETENTION_DAYS)
    except (TypeError, ValueError):
        retention_days = DEFAULT_RETENTION_DAYS
    retention_days = max(1, min(retention_days, 3650))
    return {
        "require_consent": bool(cfg.get("require_consent", False)),
        "retention_days": retention_days,
        "track_page_views": bool(cfg.get("track_page_views", True)),
        "track_sessions": bool(cfg.get("track_sessions", True)),
        "allow_referrer": bool(cfg.get("allow_referrer", True)),
        "cross_session_attribution": bool(cfg.get("cross_session_attribution", True)),
    }


def resolve_property(db: Session, tracking_key: str) -> TrackingProperty:
    key = (tracking_key or "").strip()
    if not key:
        raise IngestError(code="TRACKING_KEY_REQUIRED", message="缺少 tracking_key", status_code=400)
    prop = db.scalar(select(TrackingProperty).where(TrackingProperty.public_tracking_key == key))
    if prop is None:
        # 不区分"key 不存在"和"key 已轮换"，避免成为枚举工具
        raise IngestError(code="TRACKING_KEY_INVALID", message="tracking_key 无效", status_code=404)
    if prop.tracking_status != "active":
        raise IngestError(code="TRACKING_DISABLED", message="该追踪属性已停用", status_code=403)
    return prop


def _host_of(url: str | None) -> str:
    if not url:
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return ""
    return (parts.hostname or "").strip().lower()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _coerce_time(value: datetime | None) -> tuple[datetime, bool]:
    """统一为 UTC，并限制在合理区间（过旧截断、未来时间纠偏）。"""
    now = _now()
    if value is None:
        return now, False
    moment = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    if moment > now + timedelta(seconds=MAX_FUTURE_SKEW_SECONDS):
        return now, True
    if moment < now - timedelta(days=MAX_EVENT_AGE_DAYS):
        return now - timedelta(days=MAX_EVENT_AGE_DAYS), True
    return moment, False


def _page_path_of(page_url: str, page_path: str | None) -> str:
    if page_path:
        return page_path.strip()[:2000]
    if not page_url:
        return ""
    try:
        parts = urlsplit(page_url)
    except ValueError:
        return ""
    return (parts.path or "/")[:2000]


def _validate_domain(prop: TrackingProperty, page_url: str, origin_host: str) -> None:
    allowed = list(prop.allowed_domains or [])
    if not allowed:
        raise IngestError(
            code="DOMAIN_NOT_CONFIGURED",
            message="该追踪属性尚未配置允许的域名，上报已拒绝",
            status_code=403,
        )
    page_host = _host_of(page_url)
    if page_host and not domain_allowed(page_host, allowed):
        raise IngestError(
            code="DOMAIN_NOT_ALLOWED", message="页面域名不在白名单内", status_code=403
        )
    if origin_host and not domain_allowed(origin_host, allowed):
        raise IngestError(
            code="DOMAIN_NOT_ALLOWED", message="请求来源域名不在白名单内", status_code=403
        )
    if not page_host and not origin_host:
        raise IngestError(
            code="DOMAIN_REQUIRED", message="缺少页面地址，无法校验来源域名", status_code=400
        )


def _upsert_visitor(
    db: Session, prop: TrackingProperty, visitor_id: str, event_time: datetime,
    touch: dict[str, Any] | None, consent_state: str,
) -> tuple[TrackingVisitor, dict[str, Any]]:
    row = db.scalar(
        select(TrackingVisitor).where(
            TrackingVisitor.property_id == prop.id, TrackingVisitor.visitor_id == visitor_id
        )
    )
    if row is None:
        row = TrackingVisitor(
            brand_id=prop.brand_id,
            property_id=prop.id,
            visitor_id=visitor_id,
            first_seen_at=event_time,
            last_seen_at=event_time,
            first_touch=dict(touch or {}),
            consent_state=consent_state,
        )
        db.add(row)
        db.flush()
        return row, {}
    snapshot = dict(row.first_touch or {})
    if event_time < row.first_seen_at:
        row.first_seen_at = event_time
    if event_time > row.last_seen_at:
        row.last_seen_at = event_time
    if not (row.first_touch or {}) and touch:
        row.first_touch = dict(touch)
    if consent_state == "granted":
        row.consent_state = "granted"
    db.flush()
    return row, snapshot


def _upsert_session(
    db: Session, prop: TrackingProperty, event: TrackingEvent,
    touch: dict[str, Any] | None, *, is_page_view: bool, is_conversion: bool,
) -> tuple[TrackingSession, dict[str, Any]]:
    session_id = event.session_id
    row = db.scalar(
        select(TrackingSession).where(
            TrackingSession.property_id == prop.id, TrackingSession.session_id == session_id
        )
    )
    if row is None:
        row = TrackingSession(
            brand_id=prop.brand_id,
            property_id=prop.id,
            session_id=session_id,
            visitor_id=event.visitor_id,
            started_at=event.event_time,
            ended_at=event.event_time,
            landing_page=event.page_url or "",
            landing_referrer=event.referrer or "",
            landing_referrer_host=event.referrer_host or "",
            utm_source=event.utm_source or "",
            utm_medium=event.utm_medium or "",
            utm_campaign=event.utm_campaign or "",
            utm_content=event.utm_content or "",
            utm_term=event.utm_term or "",
            first_touch=dict(touch or {}),
            last_non_direct_touch=dict(touch) if touch and not attribution_engine.is_direct_touch(touch) else {},
            last_touch=dict(touch or {}),
            page_views=1 if is_page_view else 0,
            events_count=1,
            conversion_count=1 if is_conversion else 0,
        )
        db.add(row)
        db.flush()
        return row, {}

    snapshot = {
        "first_touch": dict(row.first_touch or {}),
        "last_non_direct_touch": dict(row.last_non_direct_touch or {}),
        "last_touch": dict(row.last_touch or {}),
    }
    if event.event_time < row.started_at:
        row.started_at = event.event_time
    if row.ended_at is None or event.event_time > row.ended_at:
        row.ended_at = event.event_time
    if touch:
        row.last_touch = dict(touch)
        if not attribution_engine.is_direct_touch(touch):
            row.last_non_direct_touch = dict(touch)
            if not (row.first_touch or {}):
                row.first_touch = dict(touch)
    row.events_count = int(row.events_count or 0) + 1
    if is_page_view:
        row.page_views = int(row.page_views or 0) + 1
    if is_conversion:
        row.conversion_count = int(row.conversion_count or 0) + 1
    db.flush()
    return row, snapshot


def _conversion_value(definition: ConversionDefinition, raw_value: float | None) -> Decimal | None:
    """按转化目标配置决定价值；未配置一律 NULL，绝不折算成 0。"""
    cfg = definition.value_configuration or {}
    mode = str(cfg.get("mode") or "none")
    if mode == "fixed":
        fixed = cfg.get("fixed_value")
        if fixed is None:
            return None
        try:
            return Decimal(str(fixed))
        except Exception:
            return None
    if mode == "from_event":
        if raw_value is None:
            return None
        try:
            value = Decimal(str(raw_value))
        except Exception:
            return None
        return value if value >= 0 else None
    return None


def _persist_attributions(
    db: Session,
    *,
    event: TrackingEvent,
    visitor_first_touch: dict[str, Any] | None,
    session_snapshot: dict[str, Any],
    cross_session: bool,
) -> int:
    results = attribution_engine.build_attributions(
        db,
        event=event,
        visitor_first_touch=visitor_first_touch if cross_session else None,
        session_first_touch=session_snapshot.get("first_touch") or None,
        session_last_non_direct=session_snapshot.get("last_non_direct_touch") or None,
        session_last_touch=session_snapshot.get("last_touch") or None,
    )
    created = 0
    for item in results:
        exists = db.scalar(
            select(ConversionAttribution.id).where(
                ConversionAttribution.conversion_event_id == event.id,
                ConversionAttribution.attribution_model == item["attribution_model"],
            )
        )
        if exists is not None:
            continue
        db.add(
            ConversionAttribution(
                brand_id=event.brand_id,
                conversion_event_id=event.id,
                visitor_id=event.visitor_id,
                session_id=event.session_id,
                content_asset_id=item["content_asset_id"],
                campaign_id=item["campaign_id"],
                attribution_model=item["attribution_model"],
                attributed_source=item["attributed_source"],
                attributed_medium=item["attributed_medium"],
                attributed_campaign=item["attributed_campaign"],
                attributed_content=item["attributed_content"],
                attributed_term=item["attributed_term"],
                attributed_value=event.conversion_value,
                attribution_snapshot=item["attribution_snapshot"],
            )
        )
        created += 1
    db.flush()
    return created


def ingest_event(
    db: Session,
    prop: TrackingProperty,
    payload: dict[str, Any],
    *,
    definitions: dict[str, ConversionDefinition],
    origin_host: str,
) -> dict[str, Any]:
    """处理单个事件。返回 {status, event_id, reason?}，不抛异常给批量路径。"""
    cfg = property_config(prop)
    consent = payload.get("consent") or "unknown"
    if consent == "denied":
        return {"status": "ignored", "reason": "consent_denied", "event_id": payload.get("event_id")}
    if cfg["require_consent"] and consent != "granted":
        return {"status": "ignored", "reason": "consent_required", "event_id": payload.get("event_id")}

    page_url = (payload.get("page_url") or "").strip()
    try:
        if page_url:
            page_url = normalize_url(page_url) if page_url.startswith("http") else page_url
    except InvalidUrlError:
        return {"status": "rejected", "reason": "invalid_page_url", "event_id": payload.get("event_id")}
    if page_url and not page_url.startswith("http"):
        return {"status": "rejected", "reason": "invalid_page_url", "event_id": payload.get("event_id")}
    try:
        _validate_domain(prop, page_url, origin_host)
    except IngestError as exc:
        return {"status": "rejected", "reason": exc.code, "event_id": payload.get("event_id")}

    try:
        metadata = sanitize_metadata(payload.get("metadata"))
    except MetadataRejected as exc:
        return {"status": "rejected", "reason": "metadata_rejected", "detail": str(exc)}

    event_time, clamped = _coerce_time(payload.get("event_time"))
    utm = payload.get("utm") or {}
    utm_source = (utm.get("source") or "")[:200]
    utm_medium = (utm.get("medium") or "")[:200]
    utm_campaign = (utm.get("campaign") or "")[:200]
    utm_content = (utm.get("content") or "")[:200]
    utm_term = (utm.get("term") or "")[:200]

    event_name = payload["event_name"].strip()
    requested_type = payload.get("event_type")
    definition = definitions.get(event_name)
    if definition is not None and not definition.is_active:
        definition = None

    if requested_type == "conversion" or (requested_type is None and definition is not None):
        event_type = "conversion" if definition is not None else "custom"
    elif requested_type in ("page_view", "session_start", "custom"):
        event_type = requested_type
    elif requested_type is None and event_name == "page_view":
        event_type = "page_view"
    elif requested_type is None and event_name == "session_start":
        event_type = "session_start"
    else:
        event_type = "custom"
    is_conversion = event_type == "conversion"
    conversion_value = _conversion_value(definition, payload.get("conversion_value")) if is_conversion else None

    referrer = (payload.get("referrer") or "").strip()[:2000]
    referrer_host = _host_of(referrer) if cfg["allow_referrer"] else ""
    if not cfg["allow_referrer"]:
        referrer = ""

    event_id = (payload.get("event_id") or "").strip() or uuid.uuid4().hex
    event = TrackingEvent(
        brand_id=prop.brand_id,
        property_id=prop.id,
        event_id=event_id,
        event_name=event_name,
        event_type=event_type,
        visitor_id=payload["visitor_id"].strip(),
        session_id=payload["session_id"].strip(),
        event_time=event_time,
        page_url=page_url,
        page_path=_page_path_of(page_url, payload.get("page_path")),
        referrer=referrer,
        referrer_host=referrer_host,
        utm_source=utm_source,
        utm_medium=utm_medium,
        utm_campaign=utm_campaign,
        utm_content=utm_content,
        utm_term=utm_term,
        metadata_json=metadata,
        consent_state=consent,
        is_conversion=is_conversion,
        conversion_value=conversion_value,
    )

    try:
        with db.begin_nested():
            db.add(event)
            db.flush()
    except IntegrityError:
        return {"status": "duplicate", "event_id": event_id}

    touch = attribution_engine.touch_from_event(event)
    # 事件级内容/活动归属：只使用已确认页面映射与真实 UTM 追踪链接，未匹配保持 NULL
    asset_id, _content_match = attribution_engine.resolve_content_asset(
        db, prop.brand_id, event.page_url
    )
    campaign_id, _campaign_match = attribution_engine.resolve_campaign(db, prop.brand_id, touch)
    if asset_id is not None or campaign_id is not None:
        event.content_asset_id = asset_id
        event.campaign_id = campaign_id
        db.flush()

    _visitor, visitor_first_touch = _upsert_visitor(
        db, prop, event.visitor_id, event_time, touch, consent
    )
    session, session_snapshot = _upsert_session(
        db, prop, event, touch,
        is_page_view=event_type == "page_view",
        is_conversion=is_conversion,
    )

    attributed = 0
    if is_conversion:
        attributed = _persist_attributions(
            db,
            event=event,
            visitor_first_touch=visitor_first_touch,
            session_snapshot=session_snapshot,
            cross_session=cfg["cross_session_attribution"],
        )

    result: dict[str, Any] = {
        "status": "accepted",
        "event_id": event_id,
        "event_type": event_type,
        "session_id": session.session_id,
    }
    if requested_type == "conversion" and definition is None:
        result["reason"] = "conversion_definition_missing_or_inactive"
    if clamped:
        result["timestamp_clamped"] = True
    if is_conversion:
        result["attribution_rows"] = attributed
        result["conversion_value"] = str(conversion_value) if conversion_value is not None else None
    return result


def ingest_payload(
    db: Session,
    *,
    tracking_key: str,
    events: list[dict[str, Any]],
    origin_host: str,
    client_host: str | None,
) -> dict[str, Any]:
    """批量入口：先做属性/限流校验，再逐条处理并汇总结果。"""
    prop = resolve_property(db, tracking_key)
    allowed, retry_after, scope = check_rate_limits(str(prop.id), client_host)
    if not allowed:
        raise IngestError(
            code="RATE_LIMITED",
            message=f"采集请求过于频繁（{scope}），请在 {retry_after} 秒后重试",
            status_code=429,
        )

    definitions = {
        row.event_name: row
        for row in db.scalars(
            select(ConversionDefinition).where(ConversionDefinition.brand_id == prop.brand_id)
        ).all()
    }

    accepted = duplicates = ignored = rejected = 0
    results: list[dict[str, Any]] = []
    for payload in events:
        outcome = ingest_event(
            db, prop, payload, definitions=definitions, origin_host=origin_host
        )
        status = outcome.get("status")
        if status == "accepted":
            accepted += 1
        elif status == "duplicate":
            duplicates += 1
        elif status == "ignored":
            ignored += 1
        else:
            rejected += 1
        results.append(outcome)

    return {
        "received": len(events),
        "accepted": accepted,
        "duplicates": duplicates,
        "ignored": ignored,
        "rejected": rejected,
        "results": results,
    }
