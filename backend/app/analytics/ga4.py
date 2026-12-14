"""Google Analytics 4 Data API 只读查询适配。

指标：sessions / totalUsers / newUsers / engagedSessions / engagementRate /
conversions / eventCount / screenPageViews
维度：date / pagePath / sessionSource / sessionMedium / deviceCategory / country / eventName

口径提醒：GA4 的 conversions 只是该 Property 中标记为转化的**事件计数**，
未配置转化事件时 Google 返回 0；本模块不会把它解释为业务转化。
"""
from __future__ import annotations

from datetime import date

from app.analytics.errors import AnalyticsApiError
from app.analytics.google_api import post_json
from app.analytics.google_oauth import auth_headers
from app.core.config import settings

ALLOWED_DIMENSIONS = (
    "date", "pagePath", "sessionSource", "sessionMedium",
    "deviceCategory", "country", "eventName",
)
METRIC_MAP = {
    "sessions": "sessions",
    "totalUsers": "total_users",
    "newUsers": "new_users",
    "engagedSessions": "engaged_sessions",
    "engagementRate": "engagement_rate",
    "conversions": "conversions",
    "eventCount": "event_count",
    "screenPageViews": "page_views",
}
ROW_LIMIT = 100000


def _number(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _int(value: object) -> int:
    return int(round(_number(value)))


def _row_from_values(dimensions: list[str], dim_values: list, metric_values: list) -> dict:
    row = {
        "date": "",
        "page_path": "",
        "source": "",
        "medium": "",
        "device_category": "",
        "country": "",
        "event_name": "",
        "sessions": 0,
        "total_users": 0,
        "new_users": 0,
        "engaged_sessions": 0,
        "engagement_rate": 0.0,
        "conversions": 0.0,
        "event_count": 0,
        "page_views": 0,
    }
    for index, dimension in enumerate(dimensions):
        if index >= len(dim_values):
            break
        raw = dim_values[index]
        value = str((raw or {}).get("value") if isinstance(raw, dict) else raw or "")
        if dimension == "date":
            # GA4 返回 YYYYMMDD
            cleaned = value.replace("-", "")
            row["date"] = (
                f"{cleaned[0:4]}-{cleaned[4:6]}-{cleaned[6:8]}"
                if len(cleaned) == 8 and cleaned.isdigit() else value
            )
        elif dimension == "pagePath":
            row["page_path"] = value
        elif dimension == "sessionSource":
            row["source"] = value
        elif dimension == "sessionMedium":
            row["medium"] = value
        elif dimension == "deviceCategory":
            row["device_category"] = value
        elif dimension == "country":
            row["country"] = value
        elif dimension == "eventName":
            row["event_name"] = value
    for index, metric in enumerate(METRIC_MAP):
        if index >= len(metric_values):
            break
        column = METRIC_MAP[metric]
        raw = metric_values[index]
        value = (raw or {}).get("value") if isinstance(raw, dict) else raw
        if column in ("engagement_rate", "conversions"):
            row[column] = _number(value)
        else:
            row[column] = _int(value)
    return row


def run_report(
    *,
    access_token: str,
    property_id: str,
    start_date: date,
    end_date: date,
    dimensions: list[str],
    metrics: list[str] | None = None,
    max_pages: int | None = None,
) -> list[dict]:
    """调用 GA4 runReport（只读）并按 offset 翻页。"""
    if not property_id:
        raise AnalyticsApiError("GA4 Property ID 未设置", code="PROPERTY_NOT_FOUND")
    unknown = [item for item in dimensions if item not in ALLOWED_DIMENSIONS]
    if unknown:
        raise AnalyticsApiError(f"GA4 不支持的维度: {', '.join(unknown)}", code="INVALID_REQUEST")
    metric_names = metrics or list(METRIC_MAP)
    bad_metrics = [item for item in metric_names if item not in METRIC_MAP]
    if bad_metrics:
        raise AnalyticsApiError(
            f"GA4 不支持的指标: {', '.join(bad_metrics)}", code="INVALID_REQUEST"
        )
    limit_pages = max_pages or settings.analytics_sync_max_pages
    url = f"{settings.google_analytics_data_endpoint}/properties/{property_id}:runReport"
    headers = auth_headers(access_token)
    rows: list[dict] = []
    offset = 0
    for _ in range(limit_pages):
        payload = {
            "dateRanges": [{"startDate": start_date.isoformat(), "endDate": end_date.isoformat()}],
            "dimensions": [{"name": name} for name in dimensions],
            "metrics": [{"name": name} for name in METRIC_MAP if name in metric_names],
            "limit": ROW_LIMIT,
            "offset": offset,
        }
        body = post_json(url, payload, headers)
        raw_rows = body.get("rows") or []
        if not isinstance(raw_rows, list):
            raise AnalyticsApiError(
                "GA4 返回结构非法", code="INVALID_RESPONSE", retryable=False
            )
        for item in raw_rows:
            if not isinstance(item, dict):
                continue
            rows.append(
                _row_from_values(
                    dimensions,
                    list(item.get("dimensionValues") or []),
                    list(item.get("metricValues") or []),
                )
            )
        if len(raw_rows) < ROW_LIMIT:
            break
        offset += ROW_LIMIT
    return rows
