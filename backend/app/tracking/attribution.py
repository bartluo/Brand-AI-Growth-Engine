"""P4-M14 归因计算：触点提取、内容/活动映射与四种归因模型。

可解释性要求：
- 每一条归因结果都带 `attribution_snapshot`，写明所用触点、候选事件数、内容/活动匹配依据；
- 同一转化在四个模型下各存一行，但任何汇总都只在单一模型内计数，禁止跨模型累加；
- 找不到触点的模型显式留空（unknown / unattributed），不猜测、不按标题相似度归属。

归因模型：
- `first_touch`：访客（跨会话，受同意与保留策略约束）最早的带来源触点；
- `last_non_direct`：转化前最近一次"非直接"触点；
- `last_touch`：转化前最近一次触点（含直接访问）；
- `direct`：仅当最近一次触点为直接访问时归给 direct，否则该模型不产生归因。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.url_utils import (
    InvalidUrlError,
    normalize_url,
    page_key_from_path,
    path_key_of_normalized,
)
from app.models import (
    AnalyticsPageMapping,
    CampaignTrackingLink,
    TrackingEvent,
)

TOUCH_KEYS = ("source", "medium", "campaign", "content", "term")
DIRECT_MEDIUM_VALUES = {"", "direct", "(none)", "none", "n/a"}


def touch_from_event(event: TrackingEvent) -> dict[str, Any] | None:
    """把事件转成触点；无 UTM 且无外部 referrer 视为"直接访问"，返回 None。"""
    has_utm = any(
        [
            (event.utm_source or "").strip(),
            (event.utm_medium or "").strip(),
            (event.utm_campaign or "").strip(),
            (event.utm_content or "").strip(),
            (event.utm_term or "").strip(),
        ]
    )
    has_referrer = bool((event.referrer_host or "").strip())
    if not has_utm and not has_referrer:
        return None
    return {
        "source": (event.utm_source or "").strip(),
        "medium": (event.utm_medium or "").strip() or ("referral" if has_referrer else ""),
        "campaign": (event.utm_campaign or "").strip(),
        "content": (event.utm_content or "").strip(),
        "term": (event.utm_term or "").strip(),
        "referrer_host": (event.referrer_host or "").strip(),
        "page_url": event.page_url or "",
        "event_id": event.event_id,
        "event_time": event.event_time.isoformat() if isinstance(event.event_time, datetime) else None,
    }


def is_direct_touch(touch: dict[str, Any] | None) -> bool:
    if not touch:
        return True
    if (touch.get("source") or "").strip():
        return False
    return (touch.get("medium") or "").strip().lower() in DIRECT_MEDIUM_VALUES


def resolve_content_asset(db: Session, brand_id: uuid.UUID, page_url: str) -> tuple[uuid.UUID | None, dict]:
    """用已确认的页面映射把 URL 关联到内容资产；未确认则返回 (None, 依据说明)。"""
    if not page_url:
        return None, {"matched": False, "reason": "no_page_url"}
    try:
        normalized = normalize_url(page_url)
    except InvalidUrlError:
        return None, {"matched": False, "reason": "invalid_url"}
    row = db.scalar(
        select(AnalyticsPageMapping).where(
            AnalyticsPageMapping.brand_id == brand_id,
            AnalyticsPageMapping.normalized_url == normalized,
            AnalyticsPageMapping.match_status == "confirmed",
        )
    )
    if row is not None:
        return row.content_asset_id, {
            "matched": True,
            "via": "normalized_url",
            "mapping_id": str(row.id),
            "match_source": row.match_source,
        }
    path_key = path_key_of_normalized(normalized) or page_key_from_path(normalized)
    if path_key:
        row = db.scalar(
            select(AnalyticsPageMapping).where(
                AnalyticsPageMapping.brand_id == brand_id,
                AnalyticsPageMapping.match_status == "confirmed",
                AnalyticsPageMapping.normalized_url.endswith(path_key),
            )
        )
        if row is not None:
            return row.content_asset_id, {
                "matched": True,
                "via": "path_key",
                "mapping_id": str(row.id),
                "match_source": row.match_source,
            }
    return None, {"matched": False, "reason": "no_confirmed_mapping"}


def resolve_campaign(db: Session, brand_id: uuid.UUID, touch: dict[str, Any] | None) -> tuple[uuid.UUID | None, dict]:
    """用真实活动 UTM 追踪链接匹配增长活动；匹配不到保留未归因。"""
    if not touch:
        return None, {"matched": False, "reason": "no_touch"}
    campaign = (touch.get("campaign") or "").strip()
    if not campaign:
        return None, {"matched": False, "reason": "no_utm_campaign"}
    source = (touch.get("source") or "").strip()
    medium = (touch.get("medium") or "").strip()
    stmt = select(CampaignTrackingLink).where(
        CampaignTrackingLink.brand_id == brand_id,
        CampaignTrackingLink.utm_campaign == campaign,
    )
    if source:
        stmt = stmt.where(CampaignTrackingLink.utm_source == source)
    if medium:
        stmt = stmt.where(CampaignTrackingLink.utm_medium == medium)
    row = db.scalar(stmt.order_by(CampaignTrackingLink.created_at.desc()))
    if row is None and (source or medium):
        # 退一步：只按活动名匹配真实 UTM 链接，并在快照中记录依据
        row = db.scalar(
            select(CampaignTrackingLink)
            .where(
                CampaignTrackingLink.brand_id == brand_id,
                CampaignTrackingLink.utm_campaign == campaign,
            )
            .order_by(CampaignTrackingLink.created_at.desc())
        )
    if row is None:
        return None, {"matched": False, "reason": "no_campaign_tracking_link"}
    return row.campaign_id, {
        "matched": True,
        "tracking_link_id": str(row.id),
        "utm_campaign": row.utm_campaign,
        "utm_source": row.utm_source,
        "utm_medium": row.utm_medium,
    }


def _latest_touch_event(
    db: Session, *, brand_id: uuid.UUID, visitor_id: str, before: datetime, non_direct_only: bool
) -> TrackingEvent | None:
    if not visitor_id:
        return None
    stmt = select(TrackingEvent).where(
        TrackingEvent.brand_id == brand_id,
        TrackingEvent.visitor_id == visitor_id,
        TrackingEvent.event_time <= before,
    )
    if non_direct_only:
        stmt = stmt.where(
            (TrackingEvent.utm_source != "") | (TrackingEvent.utm_medium != "")
        )
    rows = db.scalars(stmt.order_by(TrackingEvent.event_time.desc()).limit(10)).all()
    for row in rows:
        touch = touch_from_event(row)
        if touch is None:
            continue
        if non_direct_only and is_direct_touch(touch):
            continue
        return row
    return None


def _touch_payload(touch: dict[str, Any] | None) -> dict[str, Any]:
    if not touch:
        return {}
    return {
        "source": touch.get("source") or "",
        "medium": touch.get("medium") or "",
        "campaign": touch.get("campaign") or "",
        "content": touch.get("content") or "",
        "term": touch.get("term") or "",
    }


def build_attributions(
    db: Session,
    *,
    event: TrackingEvent,
    visitor_first_touch: dict[str, Any] | None,
    session_first_touch: dict[str, Any] | None,
    session_last_non_direct: dict[str, Any] | None,
    session_last_touch: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """为一个转化事件生成四个归因模型的结果（每个模型一条）。"""
    brand_id = event.brand_id
    current_touch = touch_from_event(event)
    resolved: dict[str, tuple[dict[str, Any] | None, str]] = {}

    # 1) 首次触点：跨会话优先使用访客级快照
    if visitor_first_touch:
        resolved["first_touch"] = (visitor_first_touch, "visitor_first_touch")
    elif session_first_touch:
        resolved["first_touch"] = (session_first_touch, "session_first_touch")
    elif current_touch:
        resolved["first_touch"] = (current_touch, "current_event")
    else:
        resolved["first_touch"] = (None, "no_touch")

    # 2) 最近一次非直接触点
    non_direct_row = _latest_touch_event(
        db, brand_id=brand_id, visitor_id=event.visitor_id,
        before=event.event_time, non_direct_only=True,
    )
    if non_direct_row is not None:
        touch = touch_from_event(non_direct_row)
        if touch and not is_direct_touch(touch):
            resolved["last_non_direct"] = (touch, "latest_non_direct_event")
        else:
            resolved["last_non_direct"] = (session_last_non_direct or None, "session_last_non_direct")
    elif session_last_non_direct:
        resolved["last_non_direct"] = (session_last_non_direct, "session_last_non_direct")
    else:
        resolved["last_non_direct"] = (None, "no_non_direct_touch")

    # 3) 最后一次触点（含直接访问）
    if current_touch:
        resolved["last_touch"] = (current_touch, "current_event")
    else:
        last_row = _latest_touch_event(
            db, brand_id=brand_id, visitor_id=event.visitor_id,
            before=event.event_time, non_direct_only=False,
        )
        if last_row is not None:
            resolved["last_touch"] = (touch_from_event(last_row), "latest_event")
        elif session_last_touch:
            resolved["last_touch"] = (session_last_touch, "session_last_touch")
        else:
            resolved["last_touch"] = (None, "direct_visit")

    # 4) 直接访问归因：只有最后一次触点为直接访问时才成立
    last_touch_value = resolved["last_touch"][0]
    if is_direct_touch(last_touch_value):
        resolved["direct"] = (
            {
                "source": "direct",
                "medium": "direct",
                "campaign": "",
                "content": "",
                "term": "",
            },
            "direct_visit",
        )
    else:
        resolved["direct"] = (None, "last_touch_is_not_direct")

    results: list[dict[str, Any]] = []
    for model, (touch, via) in resolved.items():
        source = (touch or {}).get("source") or ""
        medium = (touch or {}).get("medium") or ""
        campaign = (touch or {}).get("campaign") or ""
        content = (touch or {}).get("content") or ""
        term = (touch or {}).get("term") or ""
        page_url = (touch or {}).get("page_url") or event.page_url or ""
        asset_id, content_match = resolve_content_asset(db, brand_id, page_url)
        campaign_id, campaign_match = resolve_campaign(db, brand_id, touch)
        attributed = bool(source or medium)
        results.append(
            {
                "attribution_model": model,
                "attributed_source": source,
                "attributed_medium": medium,
                "attributed_campaign": campaign,
                "attributed_content": content,
                "attributed_term": term,
                "content_asset_id": asset_id,
                "campaign_id": campaign_id,
                "attribution_snapshot": {
                    "model": model,
                    "attributed": attributed,
                    "resolved_via": via,
                    "touchpoint": _touch_payload(touch),
                    "touch_page_url": page_url,
                    "conversion_event_id": event.event_id,
                    "conversion_event_name": event.event_name,
                    "conversion_event_time": event.event_time.isoformat(),
                    "visitor_id": event.visitor_id,
                    "session_id": event.session_id,
                    "content_match": content_match,
                    "campaign_match": campaign_match,
                    "explanation": _explain(model, via, attributed),
                },
            }
        )
    return results


def _explain(model: str, via: str, attributed: bool) -> str:
    if not attributed:
        if model == "direct":
            return "最后一次触点为非直接来源，direct 模型不对该转化归因"
        if via == "no_utm_campaign":
            return "缺少 utm_campaign，未匹配到真实活动"
        return "未找到可归因触点，保留为未归因"
    mapping = {
        "first_touch": "归因给该访客（跨会话）最早的带来源触点",
        "last_non_direct": "归因给转化前最近一次非直接触点",
        "last_touch": "归因给转化前最近一次触点",
        "direct": "最后一次触点为直接访问，归因给 direct",
    }
    return mapping.get(model, "按归因模型计算")
