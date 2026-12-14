"""P4-M11 增长活动服务：品牌隔离、真实统计、KPI 溯源与 UTM 链接。

事实来源约束：
- 活动品牌来自服务端授权上下文 + 数据库品牌记录；
- 内容关联品牌来自数据库内容资产，并与活动品牌严格一致；
- 平台版本必须绑定明确版本，且 source_version 必须与内容版本一致；
- 排期关联只读取 P4-M10 的 ContentSchedule，不创建或修改发布任务；
- 有真实数据的 KPI 从上述实体实时计算，外部指标只能人工录入真实数据。
"""
from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.content_factory.platform_adapter import PLATFORM_SPECS
from app.core.exceptions import AppError
from app.models.billing import AuditLog
from app.models.brand import Brand
from app.models.campaign import (
    CampaignContent,
    CampaignMetric,
    CampaignTrackingLink,
    GrowthCampaign,
)
from app.models.content import ContentAsset, ContentVersion
from app.models.content_schedule import ContentSchedule
from app.models.platform_variant import (
    ContentPlatformVariant,
    ContentPlatformVariantVersion,
)
from app.models.publishing import PublishingRecord
from app.schemas import campaign as schemas

class ApiException(AppError):
    """与业务异常处理器兼容的便捷构造器。"""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(code=code, message=message, status_code=status_code)


CAMPAIGN_TYPE_LABELS = {
    "brand_awareness": "品牌曝光",
    "product_promotion": "产品推广",
    "lead_conversion": "获客转化",
    "seo_geo_growth": "SEO/GEO 内容增长",
    "seasonal": "节日营销",
    "brand_event": "品牌活动",
    "custom": "自定义活动",
}
CONTENT_ROLE_LABELS = {
    "primary": "主内容",
    "supporting": "辅助内容",
    "social": "社交分发",
    "faq": "FAQ",
    "product_knowledge": "产品知识",
    "landing_page": "活动落地页",
    "other": "其他",
}
METRIC_LABELS = {
    "content_output": "内容产出数量",
    "approved_content": "内容审核通过数量",
    "published_count": "发布数量",
    "publish_success_rate": "发布成功率",
    "plan_completion_rate": "计划完成率",
    "leads": "线索数量",
    "conversions": "转化数量",
    "impressions": "曝光量",
    "clicks": "点击量",
    "custom": "自定义指标",
}
SYSTEM_METRIC_SOURCES = {
    "content_output": "系统计算：CampaignContent",
    "approved_content": "系统计算：内容资产与版本审核状态",
    "published_count": "系统计算：ContentSchedule / PublishingRecord",
    "publish_success_rate": "系统计算：已发布与失败排期",
    "plan_completion_rate": "系统计算：已发布内容与计划内容数",
}
ALLOWED_TRANSITIONS = {
    "draft": {"planned", "active", "cancelled", "archived"},
    "planned": {"active", "cancelled", "archived"},
    "active": {"paused", "completed", "cancelled", "archived"},
    "paused": {"active", "completed", "cancelled", "archived"},
    "completed": {"archived"},
    "cancelled": {"archived"},
    "archived": set(),
}


def _actor(auth: AuthContext) -> str:
    return str(auth.user_id or auth.api_key_id or "system")


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _number(value: Decimal | float | int | None) -> float | None:
    if value is None:
        return None
    return float(Decimal(str(value)))


def _valid_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise ApiException(422, "INVALID_TIMEZONE", f"无效 IANA 时区: {value}")
    return value


def _validate_period(start: datetime | None, end: datetime | None, tz: str) -> None:
    _valid_timezone(tz)
    if start is None or end is None:
        return
    if _aware(start) >= _aware(end):
        raise ApiException(422, "INVALID_CAMPAIGN_PERIOD", "活动开始时间必须早于结束时间")


def _validate_platforms(platforms: list[str] | None) -> list[str]:
    if platforms is None:
        return []
    unknown = [p for p in platforms if p not in PLATFORM_SPECS]
    if unknown:
        raise ApiException(422, "UNKNOWN_PLATFORM", f"未知平台: {', '.join(unknown)}")
    return list(dict.fromkeys(platforms))


def _campaign_out(row: GrowthCampaign, brand_names: dict[uuid.UUID, str], content_count: int, completion_rate: float) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "brand_name": brand_names.get(row.brand_id),
        "name": row.name,
        "description": row.description,
        "campaign_type": row.campaign_type,
        "objective": row.objective,
        "target_audience": row.target_audience,
        "start_at": row.start_at,
        "end_at": row.end_at,
        "timezone": row.timezone,
        "status": row.status,
        "budget_amount": row.budget_amount,
        "currency": row.currency,
        "owner_id": row.owner_id,
        "planned_content_count": row.planned_content_count,
        "platforms": row.platforms or [],
        "created_by": row.created_by,
        "updated_by": row.updated_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "completed_at": row.completed_at,
        "cancelled_at": row.cancelled_at,
        "archived_at": row.archived_at,
        "content_count": content_count,
        "completion_rate": completion_rate,
    }


def _resolve_brand_id(db: Session, auth: AuthContext, requested: uuid.UUID | None) -> uuid.UUID:
    if requested is not None:
        brand = db.get(Brand, requested)
        if brand is None:
            raise ApiException(404, "BRAND_NOT_FOUND", "指定品牌不存在")
        if not auth.can_access_brand(requested):
            raise ApiException(403, "BRAND_FORBIDDEN", "无权在该品牌下创建活动")
        return requested
    if auth.is_super_admin:
        raise ApiException(422, "BRAND_REQUIRED", "超级管理员创建活动时也必须显式指定真实品牌")
    if not auth.brand_ids:
        raise ApiException(403, "BRAND_FORBIDDEN", "当前身份没有可访问品牌")
    if len(auth.brand_ids) > 1:
        raise ApiException(422, "BRAND_REQUIRED", "当前身份可访问多个品牌，必须显式指定 brand_id")
    return next(iter(auth.brand_ids))


def get_campaign_row(db: Session, campaign_id: uuid.UUID, auth: AuthContext) -> GrowthCampaign:
    row = db.get(GrowthCampaign, campaign_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise ApiException(404, "CAMPAIGN_NOT_FOUND", "活动不存在或无权访问")
    return row


def _ensure_mutable(campaign: GrowthCampaign) -> None:
    if campaign.status in {"completed", "cancelled", "archived"} or campaign.archived_at is not None:
        raise ApiException(409, "CAMPAIGN_LOCKED", f"活动当前状态 {campaign.status} 不允许修改关联内容")


def _apply_status(campaign: GrowthCampaign, target: str, actor: str) -> None:
    if target not in ALLOWED_TRANSITIONS:
        raise ApiException(422, "INVALID_CAMPAIGN_STATUS", f"未知活动状态: {target}")
    if target == campaign.status:
        return
    if target not in ALLOWED_TRANSITIONS.get(campaign.status, set()):
        raise ApiException(409, "INVALID_STATUS_TRANSITION", f"活动不能从 {campaign.status} 变更为 {target}")
    now = datetime.now(timezone.utc)
    campaign.status = target
    campaign.updated_by = actor
    if target == "active":
        campaign.completed_at = None
        campaign.cancelled_at = None
    elif target == "paused":
        campaign.completed_at = None
    elif target == "completed":
        campaign.completed_at = now
    elif target == "cancelled":
        campaign.cancelled_at = now
    elif target == "archived":
        campaign.archived_at = now


def _content_bundle(db: Session, campaign_id: uuid.UUID) -> dict[str, Any]:
    contents = db.scalars(
        select(CampaignContent).where(CampaignContent.campaign_id == campaign_id).order_by(CampaignContent.created_at)
    ).all()
    asset_ids = {c.content_asset_id for c in contents}
    version_ids = {c.content_version_id for c in contents}
    variant_ids = {c.platform_variant_id for c in contents if c.platform_variant_id}
    variant_version_ids = {c.platform_variant_version_id for c in contents if c.platform_variant_version_id}
    schedule_ids = {c.content_schedule_id for c in contents if c.content_schedule_id}

    assets = {
        row.id: row
        for row in db.scalars(select(ContentAsset).where(ContentAsset.id.in_(asset_ids))).all()
    } if asset_ids else {}
    versions = {
        row.id: row
        for row in db.scalars(select(ContentVersion).where(ContentVersion.id.in_(version_ids))).all()
    } if version_ids else {}
    variants = {
        row.id: row
        for row in db.scalars(select(ContentPlatformVariant).where(ContentPlatformVariant.id.in_(variant_ids))).all()
    } if variant_ids else {}
    variant_versions = {
        row.id: row
        for row in db.scalars(
            select(ContentPlatformVariantVersion).where(ContentPlatformVariantVersion.id.in_(variant_version_ids))
        ).all()
    } if variant_version_ids else {}
    schedules = {
        row.id: row
        for row in db.scalars(select(ContentSchedule).where(ContentSchedule.id.in_(schedule_ids))).all()
    } if schedule_ids else {}
    record_ids = {s.publishing_record_id for s in schedules.values() if s.publishing_record_id}
    records = {
        row.id: row
        for row in db.scalars(select(PublishingRecord).where(PublishingRecord.id.in_(record_ids))).all()
    } if record_ids else {}
    return {
        "contents": contents,
        "assets": assets,
        "versions": versions,
        "variants": variants,
        "variant_versions": variant_versions,
        "schedules": schedules,
        "records": records,
    }


def _content_out(bundle: dict[str, Any], row: CampaignContent) -> dict[str, Any]:
    asset = bundle["assets"].get(row.content_asset_id)
    version = bundle["versions"].get(row.content_version_id)
    variant = bundle["variants"].get(row.platform_variant_id) if row.platform_variant_id else None
    variant_version = bundle["variant_versions"].get(row.platform_variant_version_id) if row.platform_variant_version_id else None
    schedule = bundle["schedules"].get(row.content_schedule_id) if row.content_schedule_id else None
    record = bundle["records"].get(schedule.publishing_record_id) if schedule and schedule.publishing_record_id else None
    return {
        "id": row.id,
        "campaign_id": row.campaign_id,
        "brand_id": row.brand_id,
        "content_asset_id": row.content_asset_id,
        "asset_title": asset.title if asset else None,
        "asset_status": asset.status if asset else None,
        "content_version_id": row.content_version_id,
        "content_version": version.version if version else None,
        "version_status": version.status if version else None,
        "platform_variant_id": row.platform_variant_id,
        "platform": variant.platform if variant else None,
        "platform_variant_version_id": row.platform_variant_version_id,
        "platform_variant_version": variant_version.version if variant_version else None,
        "platform_review_status": variant_version.review_status if variant_version else None,
        "content_schedule_id": row.content_schedule_id,
        "schedule": {
            "id": schedule.id,
            "scheduled_at": schedule.scheduled_at,
            "timezone": schedule.timezone,
            "schedule_status": schedule.schedule_status,
            "publish_mode": schedule.publish_mode,
            "publish_status": record.publish_status if record else None,
            "external_url": record.external_url if record else None,
            "last_error_code": schedule.last_error_code,
            "last_error_message": schedule.last_error_message,
        } if schedule else None,
        "content_role": row.content_role,
        "planned_publish_at": row.planned_publish_at,
        "status": row.status,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _compute_stats(campaign: GrowthCampaign, bundle: dict[str, Any]) -> dict[str, Any]:
    contents = bundle["contents"]
    approved: set[uuid.UUID] = set()
    adapted: set[uuid.UUID] = set()
    scheduled: set[uuid.UUID] = set()
    published: set[uuid.UUID] = set()
    failed: set[uuid.UUID] = set()
    needs_manual: set[uuid.UUID] = set()
    platform_counter: Counter[str] = Counter()

    for row in contents:
        asset = bundle["assets"].get(row.content_asset_id)
        version = bundle["versions"].get(row.content_version_id)
        variant_version = bundle["variant_versions"].get(row.platform_variant_version_id) if row.platform_variant_version_id else None
        schedule = bundle["schedules"].get(row.content_schedule_id) if row.content_schedule_id else None
        record = bundle["records"].get(schedule.publishing_record_id) if schedule and schedule.publishing_record_id else None

        if (
            asset is not None
            and asset.status == "approved"
            and version is not None
            and version.status == "approved"
            and (variant_version is None or variant_version.review_status == "approved")
        ):
            approved.add(row.id)

        if variant_version is not None and variant_version.review_status == "approved":
            adapted.add(row.id)

        if schedule is not None and schedule.schedule_status != "cancelled":
            scheduled.add(row.id)
            platform_counter[schedule.platform] += 1
            if schedule.schedule_status == "published" or (record and record.publish_status == "published"):
                published.add(row.id)
            if schedule.schedule_status == "failed" or (record and record.publish_status == "failed"):
                failed.add(row.id)
            if schedule.schedule_status == "needs_review" or (record and record.publish_status == "unknown"):
                needs_manual.add(row.id)
        elif variant_version is not None:
            platform_counter[variant_version.platform] += 1

    linked_count = len({c.content_asset_id for c in contents})
    target_count = campaign.planned_content_count or linked_count
    completion = min(1.0, len(published) / target_count) if target_count else 0.0
    success_denominator = len(published) + len(failed)
    success_rate = len(published) / success_denominator if success_denominator else 0.0

    return {
        "planned_content_count": campaign.planned_content_count,
        "linked_content_count": linked_count,
        "approved_content_count": len(approved),
        "adapted_content_count": len(adapted),
        "scheduled_content_count": len(scheduled),
        "published_content_count": len(published),
        "failed_content_count": len(failed),
        "needs_manual_count": len(needs_manual),
        "completion_rate": round(completion, 4),
        "publish_success_rate": round(success_rate, 4),
        "role_distribution": dict(Counter(CONTENT_ROLE_LABELS.get(c.content_role, c.content_role) for c in contents)),
        "asset_status_distribution": dict(
            Counter((bundle["assets"].get(c.content_asset_id).status if bundle["assets"].get(c.content_asset_id) else "missing") for c in contents)
        ),
        "platform_distribution": [
            {"platform": platform, "count": count} for platform, count in sorted(platform_counter.items())
        ],
    }


def _metric_dict(row: CampaignMetric) -> dict[str, Any]:
    return {
        "id": row.id,
        "campaign_id": row.campaign_id,
        "brand_id": row.brand_id,
        "metric_name": row.metric_name,
        "metric_type": row.metric_type,
        "target_value": row.target_value,
        "actual_value": row.actual_value,
        "statistics_period": row.statistics_period,
        "source_kind": row.source_kind,
        "data_source": row.data_source,
        "recorded_at": row.recorded_at,
        "entered_by": row.entered_by,
        "notes": row.notes,
        "is_current": row.is_current,
        "supersedes_id": row.supersedes_id,
        "created_at": row.created_at,
    }


def _system_metric(campaign: GrowthCampaign, metric_type: str, actual: float, target: float | None = None, period: str | None = None) -> dict[str, Any]:
    return {
        "id": None,
        "campaign_id": campaign.id,
        "brand_id": campaign.brand_id,
        "metric_name": METRIC_LABELS[metric_type],
        "metric_type": metric_type,
        "target_value": target,
        "actual_value": actual,
        "statistics_period": period or f"{campaign.start_at.isoformat()} ~ {campaign.end_at.isoformat()}",
        "source_kind": "system",
        "data_source": SYSTEM_METRIC_SOURCES[metric_type],
        "recorded_at": datetime.now(timezone.utc),
        "entered_by": None,
        "notes": "由关联的真实内容、排期与发布记录实时计算，不落库伪造。",
        "is_current": True,
        "supersedes_id": None,
        "created_at": None,
    }


def _metrics_payload(
    db: Session,
    campaign: GrowthCampaign,
    stats: dict[str, Any],
    include_history: bool = False,
) -> list[dict[str, Any]]:
    system_values = {
        "content_output": (stats["linked_content_count"], stats["planned_content_count"]),
        "approved_content": (stats["approved_content_count"], stats["planned_content_count"]),
        "published_count": (stats["published_content_count"], stats["planned_content_count"]),
        "publish_success_rate": (round(stats["publish_success_rate"] * 100, 2), 100),
        "plan_completion_rate": (round(stats["completion_rate"] * 100, 2), 100),
    }
    result = [
        _system_metric(campaign, metric_type, actual, target)
        for metric_type, (actual, target) in system_values.items()
    ]
    stmt = select(CampaignMetric).where(CampaignMetric.campaign_id == campaign.id)
    if not include_history:
        stmt = stmt.where(CampaignMetric.is_current.is_(True))
    rows = db.scalars(stmt.order_by(CampaignMetric.recorded_at.desc())).all()
    result.extend(_metric_dict(row) for row in rows)
    return result


def _overview_payload(db: Session, campaign: GrowthCampaign, stats: dict[str, Any]) -> dict[str, Any]:
    targets = {
        row["metric_type"]: _number(row["target_value"])
        for row in _metrics_payload(db, campaign, stats)
        if row["source_kind"] in {"manual", "external"} and row["target_value"] is not None
    }
    return {
        "campaign_id": campaign.id,
        "plan": {
            "objective": campaign.objective,
            "target_audience": campaign.target_audience,
            "start_at": campaign.start_at,
            "end_at": campaign.end_at,
            "timezone": campaign.timezone,
            "planned_content_count": campaign.planned_content_count,
            "platforms": campaign.platforms or [],
            "metric_targets": targets,
        },
        "actual": stats,
        "metrics": _metrics_payload(db, campaign, stats),
        "platform_distribution": stats["platform_distribution"],
        "search_performance": _campaign_search_performance(db, campaign),
    }


def _tracking_out(row: CampaignTrackingLink) -> dict[str, Any]:
    return {
        "id": row.id,
        "campaign_id": row.campaign_id,
        "brand_id": row.brand_id,
        "base_url": row.base_url,
        "generated_url": row.generated_url,
        "utm_source": row.utm_source,
        "utm_medium": row.utm_medium,
        "utm_campaign": row.utm_campaign,
        "utm_content": row.utm_content,
        "utm_term": row.utm_term,
        "content_asset_id": row.content_asset_id,
        "platform": row.platform,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def list_campaigns(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID | None,
    status: str | None,
    campaign_type: str | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    if brand_id is not None and not auth.can_access_brand(brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权查看该品牌活动")
    stmt = select(GrowthCampaign)
    if not auth.is_super_admin:
        if not auth.brand_ids:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        stmt = stmt.where(GrowthCampaign.brand_id.in_(auth.brand_ids))
    if brand_id is not None:
        stmt = stmt.where(GrowthCampaign.brand_id == brand_id)
    if status is not None:
        stmt = stmt.where(GrowthCampaign.status == status)
    if campaign_type is not None:
        stmt = stmt.where(GrowthCampaign.campaign_type == campaign_type)

    total = len(db.scalars(stmt).all())
    rows = db.scalars(
        stmt.order_by(GrowthCampaign.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    brand_ids = {row.brand_id for row in rows}
    brand_names = {
        row.id: row.name
        for row in db.scalars(select(Brand).where(Brand.id.in_(brand_ids))).all()
    } if brand_ids else {}
    items = []
    for row in rows:
        bundle = _content_bundle(db, row.id)
        stats = _compute_stats(row, bundle)
        completions = stats["completion_rate"]
        items.append(_campaign_out(row, brand_names, stats["linked_content_count"], completions))
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def create_campaign(db: Session, auth: AuthContext, payload: schemas.CampaignCreate) -> dict[str, Any]:
    brand_id = _resolve_brand_id(db, auth, payload.brand_id)
    _validate_period(payload.start_at, payload.end_at, payload.timezone)
    platforms = _validate_platforms(payload.platforms)
    actor = _actor(auth)
    row = GrowthCampaign(
        brand_id=brand_id,
        name=payload.name.strip(),
        description=payload.description,
        campaign_type=payload.campaign_type,
        objective=payload.objective,
        target_audience=payload.target_audience,
        start_at=_aware(payload.start_at),
        end_at=_aware(payload.end_at),
        timezone=_valid_timezone(payload.timezone),
        status=payload.status,
        budget_amount=payload.budget_amount,
        currency=payload.currency,
        owner_id=payload.owner_id,
        planned_content_count=payload.planned_content_count,
        platforms=platforms,
        created_by=actor,
        updated_by=actor,
    )
    db.add(row)
    db.flush()
    brand = db.get(Brand, brand_id)
    return _campaign_out(row, {brand_id: brand.name if brand else ""}, 0, 0.0)


def get_campaign_detail(db: Session, auth: AuthContext, campaign_id: uuid.UUID) -> dict[str, Any]:
    row = get_campaign_row(db, campaign_id, auth)
    bundle = _content_bundle(db, campaign_id)
    stats = _compute_stats(row, bundle)
    overview = _overview_payload(db, row, stats)
    brand = db.get(Brand, row.brand_id)
    result = _campaign_out(row, {row.brand_id: brand.name if brand else ""}, stats["linked_content_count"], stats["completion_rate"])
    result.update({
        "overview": overview,
        "contents": [_content_out(bundle, c) for c in bundle["contents"]],
        "metrics": overview["metrics"],
        "tracking_links": [
            {
                "id": link.id,
                "campaign_id": link.campaign_id,
                "brand_id": link.brand_id,
                "base_url": link.base_url,
                "generated_url": link.generated_url,
                "utm_source": link.utm_source,
                "utm_medium": link.utm_medium,
                "utm_campaign": link.utm_campaign,
                "utm_content": link.utm_content,
                "utm_term": link.utm_term,
                "content_asset_id": link.content_asset_id,
                "platform": link.platform,
                "created_by": link.created_by,
                "created_at": link.created_at,
            }
            for link in db.scalars(
                select(CampaignTrackingLink)
                .where(CampaignTrackingLink.campaign_id == campaign_id)
                .order_by(CampaignTrackingLink.created_at.desc())
            ).all()
        ],
        "activity": _activity(db, row),
    })
    return result


def _campaign_search_performance(db: Session, campaign: GrowthCampaign) -> dict[str, Any]:
    """活动维度的真实搜索/站点表现（P4-M12）。

    只基于已确认的内容页面 URL 关联；未连接数据源时返回 not_connected，不展示虚构的 0。
    """
    from app.analytics import service as analytics_service

    asset_ids = set(
        db.scalars(
            select(CampaignContent.content_asset_id).where(
                CampaignContent.campaign_id == campaign.id
            )
        ).all()
    )
    start = campaign.start_at.date() if campaign.start_at else campaign.created_at.date()
    end = campaign.end_at.date() if campaign.end_at else start
    return analytics_service.campaign_search_performance(
        db,
        brand_id=campaign.brand_id,
        content_asset_ids=asset_ids,
        start=start,
        end=end,
    )


def get_overview(db: Session, auth: AuthContext, campaign_id: uuid.UUID) -> dict[str, Any]:
    row = get_campaign_row(db, campaign_id, auth)
    stats = _compute_stats(row, _content_bundle(db, campaign_id))
    return _overview_payload(db, row, stats)


def update_campaign(db: Session, auth: AuthContext, campaign_id: uuid.UUID, payload: schemas.CampaignPatch) -> dict[str, Any]:
    row = get_campaign_row(db, campaign_id, auth)
    if row.archived_at is not None:
        raise ApiException(409, "CAMPAIGN_LOCKED", "已归档活动不可编辑")
    actor = _actor(auth)
    data = payload.model_dump(exclude_unset=True)
    target_status = data.pop("status", None)
    if target_status is not None:
        _apply_status(row, target_status, actor)
    mutable_fields = {
        "name", "description", "campaign_type", "objective", "target_audience",
        "budget_amount", "currency", "owner_id", "planned_content_count",
    }
    if mutable_fields.intersection(data) and row.status in {"completed", "cancelled"}:
        raise ApiException(409, "CAMPAIGN_LOCKED", "活动已完成或取消，不能修改计划字段")
    for field in mutable_fields:
        if field in data and data[field] is not None:
            setattr(row, field, data[field].strip() if field == "name" and isinstance(data[field], str) else data[field])
    if "platforms" in data and data["platforms"] is not None:
        row.platforms = _validate_platforms(data["platforms"])
    start = data.get("start_at") or row.start_at
    end = data.get("end_at") or row.end_at
    tz = data.get("timezone") or row.timezone
    _validate_period(start, end, tz)
    for field in ("start_at", "end_at"):
        if field in data and data[field] is not None:
            setattr(row, field, _aware(data[field]))
    if "timezone" in data and data["timezone"] is not None:
        row.timezone = _valid_timezone(data["timezone"])
    row.updated_by = actor
    db.flush()
    bundle = _content_bundle(db, row.id)
    stats = _compute_stats(row, bundle)
    brand = db.get(Brand, row.brand_id)
    return _campaign_out(row, {row.brand_id: brand.name if brand else ""}, stats["linked_content_count"], stats["completion_rate"])


def change_status(db: Session, auth: AuthContext, campaign_id: uuid.UUID, target: str) -> dict[str, Any]:
    row = get_campaign_row(db, campaign_id, auth)
    _apply_status(row, target, _actor(auth))
    db.flush()
    bundle = _content_bundle(db, row.id)
    stats = _compute_stats(row, bundle)
    brand = db.get(Brand, row.brand_id)
    return _campaign_out(row, {row.brand_id: brand.name if brand else ""}, stats["linked_content_count"], stats["completion_rate"])


def delete_campaign(db: Session, auth: AuthContext, campaign_id: uuid.UUID) -> None:
    """归档而非物理删除：关联内容、KPI 历史与追踪链接全部保留。"""
    row = get_campaign_row(db, campaign_id, auth)
    _apply_status(row, "archived", _actor(auth))
    db.flush()


def list_contents(db: Session, auth: AuthContext, campaign_id: uuid.UUID) -> list[dict[str, Any]]:
    get_campaign_row(db, campaign_id, auth)
    bundle = _content_bundle(db, campaign_id)
    return [_content_out(bundle, row) for row in bundle["contents"]]


def add_content(db: Session, auth: AuthContext, campaign_id: uuid.UUID, payload: schemas.CampaignContentCreate) -> dict[str, Any]:
    campaign = get_campaign_row(db, campaign_id, auth)
    _ensure_mutable(campaign)

    asset = db.get(ContentAsset, payload.content_asset_id)
    if asset is None or not auth.can_access_brand(asset.brand_id):
        raise ApiException(404, "CONTENT_ASSET_NOT_FOUND", "内容资产不存在或无权访问")
    if asset.brand_id != campaign.brand_id:
        raise ApiException(409, "CROSS_BRAND_CONTENT", "内容资产与活动品牌不一致")

    version = db.get(ContentVersion, payload.content_version_id)
    if version is None or version.asset_id != asset.id:
        raise ApiException(404, "CONTENT_VERSION_NOT_FOUND", "内容版本不存在或不属于该内容资产")

    variant = None
    variant_version = None
    if payload.platform_variant_id or payload.platform_variant_version_id:
        if not payload.platform_variant_id or not payload.platform_variant_version_id:
            raise ApiException(422, "PLATFORM_VERSION_REQUIRED", "平台适配版本必须同时提供主记录 ID 和版本 ID")
        variant = db.get(ContentPlatformVariant, payload.platform_variant_id)
        if variant is None or variant.asset_id != asset.id or variant.brand_id != campaign.brand_id:
            raise ApiException(409, "PLATFORM_VARIANT_MISMATCH", "平台适配与内容资产或品牌不一致")
        variant_version = db.get(ContentPlatformVariantVersion, payload.platform_variant_version_id)
        if (
            variant_version is None
            or variant_version.variant_id != variant.id
            or variant_version.asset_id != asset.id
            or variant_version.brand_id != campaign.brand_id
            or variant_version.source_version != version.version
        ):
            raise ApiException(409, "PLATFORM_VERSION_MISMATCH", "平台版本与该内容版本无法建立溯源关系")

    schedule = None
    if payload.content_schedule_id is not None:
        schedule = db.get(ContentSchedule, payload.content_schedule_id)
        if (
            schedule is None
            or schedule.brand_id != campaign.brand_id
            or schedule.content_asset_id != asset.id
            or schedule.content_version_id != version.id
            or (payload.platform_variant_version_id and schedule.platform_variant_version_id != payload.platform_variant_version_id)
        ):
            raise ApiException(409, "SCHEDULE_MISMATCH", "排期与内容版本或平台版本不一致")

    pvv_condition = (
        CampaignContent.platform_variant_version_id.is_(None)
        if payload.platform_variant_version_id is None
        else CampaignContent.platform_variant_version_id == payload.platform_variant_version_id
    )
    schedule_condition = (
        CampaignContent.content_schedule_id.is_(None)
        if payload.content_schedule_id is None
        else CampaignContent.content_schedule_id == payload.content_schedule_id
    )
    duplicate = db.scalar(
        select(CampaignContent).where(
            CampaignContent.campaign_id == campaign.id,
            CampaignContent.content_asset_id == asset.id,
            CampaignContent.content_version_id == version.id,
            pvv_condition,
            schedule_condition,
        )
    )
    if duplicate is not None:
        raise ApiException(409, "CONTENT_ALREADY_LINKED", "该内容版本已在活动中关联")

    row = CampaignContent(
        campaign_id=campaign.id,
        brand_id=campaign.brand_id,
        content_asset_id=asset.id,
        content_version_id=version.id,
        platform_variant_id=variant.id if variant else None,
        platform_variant_version_id=variant_version.id if variant_version else None,
        content_schedule_id=schedule.id if schedule else None,
        content_role=payload.content_role,
        planned_publish_at=_aware(payload.planned_publish_at) if payload.planned_publish_at else None,
        status=payload.status,
    )
    db.add(row)
    db.flush()
    bundle = _content_bundle(db, campaign.id)
    refreshed = db.get(CampaignContent, row.id)
    return _content_out(bundle | {"contents": [refreshed]}, refreshed)


def update_content(db: Session, auth: AuthContext, campaign_id: uuid.UUID, content_id: uuid.UUID, payload: schemas.CampaignContentPatch) -> dict[str, Any]:
    campaign = get_campaign_row(db, campaign_id, auth)
    _ensure_mutable(campaign)
    row = db.get(CampaignContent, content_id)
    if row is None or row.campaign_id != campaign.id:
        raise ApiException(404, "CAMPAIGN_CONTENT_NOT_FOUND", "活动内容关联不存在")
    data = payload.model_dump(exclude_unset=True)
    if "content_schedule_id" in data and data["content_schedule_id"] is not None:
        schedule = db.get(ContentSchedule, data["content_schedule_id"])
        if (
            schedule is None
            or schedule.brand_id != campaign.brand_id
            or schedule.content_asset_id != row.content_asset_id
            or schedule.content_version_id != row.content_version_id
            or (row.platform_variant_version_id and schedule.platform_variant_version_id != row.platform_variant_version_id)
        ):
            raise ApiException(409, "SCHEDULE_MISMATCH", "排期与活动内容版本或平台版本不一致")
    for field in ("content_role", "content_schedule_id", "status"):
        if field in data and data[field] is not None:
            setattr(row, field, data[field])
    if "planned_publish_at" in data:
        row.planned_publish_at = _aware(data["planned_publish_at"]) if data["planned_publish_at"] else None
    db.flush()
    bundle = _content_bundle(db, campaign.id)
    return _content_out(bundle, row)


def remove_content(db: Session, auth: AuthContext, campaign_id: uuid.UUID, content_id: uuid.UUID) -> None:
    campaign = get_campaign_row(db, campaign_id, auth)
    _ensure_mutable(campaign)
    row = db.get(CampaignContent, content_id)
    if row is None or row.campaign_id != campaign.id:
        raise ApiException(404, "CAMPAIGN_CONTENT_NOT_FOUND", "活动内容关联不存在")
    db.delete(row)
    db.flush()


def list_metrics(db: Session, auth: AuthContext, campaign_id: uuid.UUID, include_history: bool = False) -> list[dict[str, Any]]:
    campaign = get_campaign_row(db, campaign_id, auth)
    stats = _compute_stats(campaign, _content_bundle(db, campaign_id))
    return _metrics_payload(db, campaign, stats, include_history=include_history)


def create_metric(db: Session, auth: AuthContext, campaign_id: uuid.UUID, payload: schemas.CampaignMetricCreate) -> dict[str, Any]:
    campaign = get_campaign_row(db, campaign_id, auth)
    _ensure_mutable(campaign)
    if payload.actual_value is None and payload.target_value is None:
        raise ApiException(422, "METRIC_VALUE_REQUIRED", "目标值与实际值至少需要填写一项")
    row = CampaignMetric(
        campaign_id=campaign.id,
        brand_id=campaign.brand_id,
        metric_name=payload.metric_name.strip(),
        metric_type=payload.metric_type,
        target_value=payload.target_value,
        actual_value=payload.actual_value,
        statistics_period=payload.statistics_period,
        source_kind="manual",
        data_source=payload.data_source.strip(),
        recorded_at=_aware(payload.recorded_at) if payload.recorded_at else datetime.now(timezone.utc),
        entered_by=_actor(auth),
        notes=payload.notes,
        is_current=True,
    )
    db.add(row)
    db.flush()
    return _metric_dict(row)


def update_metric(db: Session, auth: AuthContext, campaign_id: uuid.UUID, metric_id: uuid.UUID, payload: schemas.CampaignMetricPatch) -> dict[str, Any]:
    campaign = get_campaign_row(db, campaign_id, auth)
    _ensure_mutable(campaign)
    old = db.get(CampaignMetric, metric_id)
    if old is None or old.campaign_id != campaign.id:
        raise ApiException(404, "CAMPAIGN_METRIC_NOT_FOUND", "指标记录不存在")
    if old.source_kind != "manual":
        raise ApiException(409, "METRIC_NOT_EDITABLE", "系统计算或外部同步指标不可在此修正")
    old.is_current = False
    data = payload.model_dump(exclude_unset=True)
    row = CampaignMetric(
        campaign_id=campaign.id,
        brand_id=campaign.brand_id,
        metric_name=(data.get("metric_name") or old.metric_name).strip(),
        metric_type=old.metric_type,
        target_value=data.get("target_value", old.target_value),
        actual_value=data.get("actual_value", old.actual_value),
        statistics_period=data.get("statistics_period", old.statistics_period),
        source_kind="manual",
        data_source=(data.get("data_source") or old.data_source).strip(),
        recorded_at=_aware(data["recorded_at"]) if data.get("recorded_at") else datetime.now(timezone.utc),
        entered_by=_actor(auth),
        notes=data.get("notes", old.notes) or "",
        is_current=True,
        supersedes_id=old.id,
    )
    db.add(row)
    db.flush()
    return _metric_dict(row)


def _validate_url(raw: str) -> tuple[str, list[tuple[str, str]], str]:
    value = raw.strip()
    if not value or any(ch.isspace() or ord(ch) < 32 for ch in value) or "\\" in value:
        raise ApiException(422, "INVALID_URL", "URL 不能包含空白、控制字符或反斜杠")
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ApiException(422, "UNSAFE_URL_PROTOCOL", "仅允许 http/https 链接")
    if not parsed.netloc or not parsed.hostname or parsed.username or parsed.password:
        raise ApiException(422, "INVALID_URL", "URL 必须包含合法域名且不能包含认证信息")
    try:
        parsed.port
    except ValueError:
        raise ApiException(422, "INVALID_URL", "URL 端口号无效")
    return value, parse_qsl(parsed.query, keep_blank_values=True), parsed.fragment


def _build_tracking_url(base_url: str, params: dict[str, str | None]) -> str:
    value, existing, fragment = _validate_url(base_url)
    filtered = [(key, val) for key, val in existing if not key.lower().startswith("utm_")]
    filtered.extend((key, val) for key, val in params.items() if val not in (None, ""))
    parsed = urlsplit(value)
    return urlunsplit((parsed.scheme.lower(), parsed.netloc, parsed.path or "/", urlencode(filtered), fragment))


def list_tracking_links(db: Session, auth: AuthContext, campaign_id: uuid.UUID) -> list[dict[str, Any]]:
    get_campaign_row(db, campaign_id, auth)
    rows = db.scalars(
        select(CampaignTrackingLink)
        .where(CampaignTrackingLink.campaign_id == campaign_id)
        .order_by(CampaignTrackingLink.created_at.desc())
    ).all()
    return [_tracking_out(row) for row in rows]


def create_tracking_link(db: Session, auth: AuthContext, campaign_id: uuid.UUID, payload: schemas.CampaignTrackingLinkCreate) -> dict[str, Any]:
    campaign = get_campaign_row(db, campaign_id, auth)
    _ensure_mutable(campaign)
    if payload.content_asset_id is not None:
        asset = db.get(ContentAsset, payload.content_asset_id)
        if asset is None or not auth.can_access_brand(asset.brand_id) or asset.brand_id != campaign.brand_id:
            raise ApiException(409, "CONTENT_BRAND_MISMATCH", "追踪链接绑定的内容资产与活动品牌不一致")
        linked = db.scalar(
            select(CampaignContent.id).where(
                CampaignContent.campaign_id == campaign.id,
                CampaignContent.content_asset_id == payload.content_asset_id,
            ).limit(1)
        )
        if linked is None:
            raise ApiException(409, "CONTENT_NOT_IN_CAMPAIGN", "追踪链接只能绑定已关联到活动的内容资产")
    if payload.platform is not None and payload.platform not in PLATFORM_SPECS:
        raise ApiException(422, "UNKNOWN_PLATFORM", f"未知平台: {payload.platform}")
    generated_url = _build_tracking_url(
        payload.base_url,
        {
            "utm_source": payload.utm_source.strip(),
            "utm_medium": payload.utm_medium.strip(),
            "utm_campaign": (payload.utm_campaign or campaign.name).strip(),
            "utm_content": payload.utm_content.strip() if payload.utm_content else None,
            "utm_term": payload.utm_term.strip() if payload.utm_term else None,
        },
    )
    row = CampaignTrackingLink(
        campaign_id=campaign.id,
        brand_id=campaign.brand_id,
        base_url=payload.base_url.strip(),
        generated_url=generated_url,
        utm_source=payload.utm_source.strip(),
        utm_medium=payload.utm_medium.strip(),
        utm_campaign=(payload.utm_campaign or campaign.name).strip(),
        utm_content=payload.utm_content.strip() if payload.utm_content else None,
        utm_term=payload.utm_term.strip() if payload.utm_term else None,
        content_asset_id=payload.content_asset_id,
        platform=payload.platform,
        created_by=_actor(auth),
    )
    db.add(row)
    db.flush()
    return _tracking_out(row)


def _activity(db: Session, campaign: GrowthCampaign) -> list[dict[str, Any]]:
    prefix = f"/api/v1/campaigns/{campaign.id}"
    rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.path.like(prefix + "%"))
        .order_by(AuditLog.created_at.desc())
        .limit(50)
    ).all()
    return [
        {
            "id": row.id,
            "method": row.method,
            "path": row.path,
            "status_code": row.status_code,
            "actor": row.user_id or (str(row.api_key_id) if row.api_key_id else None),
            "created_at": row.created_at,
        }
        for row in rows
    ]
