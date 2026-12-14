"""Google Search Console 只读搜索表现查询适配。

只实现 searchAnalytics 查询：clicks / impressions / ctr / position，
维度支持 date / query / page / device / country / search_type。

分页规则：Search Console 单次最多返回 rowLimit 行，需要 startRow 翻页；
单次同步有最大翻页上限，避免一次任务耗尽配额。
"""
from __future__ import annotations

from datetime import date
from urllib.parse import quote

from app.analytics.errors import AnalyticsApiError
from app.analytics.google_api import post_json
from app.analytics.google_oauth import auth_headers
from app.core.config import settings

ALLOWED_DIMENSIONS = ("date", "query", "page", "device", "country", "search_type")
ROW_LIMIT = 25000


def _date_str(value: date) -> str:
    return value.isoformat()


def _int(value: object) -> int:
    try:
        return int(round(float(value)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _float(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _row_from_keys(dimensions: list[str], keys: list, metrics: dict) -> dict:
    row = {
        "date": "",
        "query": "",
        "page": "",
        "device": "",
        "country": "",
        "search_type": "",
        "clicks": _int(metrics.get("clicks")),
        "impressions": _int(metrics.get("impressions")),
        "ctr": _float(metrics.get("ctr")),
        "average_position": _float(metrics.get("position")),
    }
    for index, dimension in enumerate(dimensions):
        if index < len(keys) and dimension in row:
            row[dimension] = str(keys[index] or "")
    return row


def query_search_analytics(
    *,
    access_token: str,
    site_url: str,
    start_date: date,
    end_date: date,
    dimensions: list[str],
    max_pages: int | None = None,
) -> list[dict]:
    """按维度拉取搜索表现，返回已解析的行（不含品牌/连接信息）。"""
    if not site_url:
        raise AnalyticsApiError("Search Console 属性未设置", code="PROPERTY_NOT_FOUND")
    unknown = [item for item in dimensions if item not in ALLOWED_DIMENSIONS]
    if unknown:
        raise AnalyticsApiError(
            f"Search Console 不支持的维度: {', '.join(unknown)}", code="INVALID_REQUEST"
        )
    limit_pages = max_pages or settings.analytics_sync_max_pages
    url = (
        f"{settings.google_search_console_endpoint}/sites/"
        f"{quote(site_url, safe='')}/searchAnalytics/query"
    )
    headers = auth_headers(access_token)
    rows: list[dict] = []
    start_row = 0
    for _ in range(limit_pages):
        payload = {
            "startDate": _date_str(start_date),
            "endDate": _date_str(end_date),
            "dimensions": dimensions,
            "rowLimit": ROW_LIMIT,
            "startRow": start_row,
            "dataState": "all",
        }
        body = post_json(url, payload, headers)
        raw_rows = body.get("rows") or []
        if not isinstance(raw_rows, list):
            raise AnalyticsApiError(
                "Search Console 返回结构非法", code="INVALID_RESPONSE", retryable=False
            )
        for item in raw_rows:
            if not isinstance(item, dict):
                continue
            keys = item.get("keys") or []
            rows.append(_row_from_keys(dimensions, list(keys), item))
        if len(raw_rows) < ROW_LIMIT:
            break
        start_row += ROW_LIMIT
    return rows
