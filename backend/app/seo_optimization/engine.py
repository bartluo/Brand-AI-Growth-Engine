"""P4-M13 搜索机会识别与评分引擎。

只使用 M12 已持久化的真实数据（`search_performance_daily`、`web_analytics_daily`、
`analytics_page_mappings`）与内容现状。所有阈值集中在 `RULES` 中，并可通过
`GET /api/v1/seo-optimization/rules` 对外说明，不散落在前端。

硬性约束：
- 没有曝光/没有已确认页面关联 → 不产生机会（返回 insufficient_data 计数）；
- 未匹配页面只计数，不归属到任何内容；
- 不同品牌的数据不混合计算基准；
- GEO 建议只是内容优化建议，不代表已测得 AI 引用率或 AI 排名。
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.analytics.url_utils import InvalidUrlError, normalize_url
from app.models import (
    AnalyticsConnection,
    AnalyticsPageMapping,
    ContentAsset,
    SearchPerformanceDaily,
)

# ============================================================
# 可配置规则（展示给前端的唯一来源）
# ============================================================
RULES: dict[str, dict[str, Any]] = {
    "window_days": {
        "value": 28,
        "label": "默认统计窗口（天）",
        "description": "机会识别默认使用最近 28 天的 Search Console 数据",
    },
    "min_impressions": {
        "value": 300,
        "label": "页面最低曝光",
        "description": "页面曝光低于该值不参与低 CTR / 排名机会评分，避免小样本结论",
    },
    "low_ctr_ratio": {
        "value": 0.7,
        "label": "低 CTR 判定系数",
        "description": "页面 CTR 低于同品牌整体 CTR 的该比例时视为低 CTR 机会（不是标题有问题的结论）",
    },
    "ranking_min_position": {
        "value": 4.0,
        "label": "排名机会区间下界",
        "description": "平均排名优于该值说明已在前列，通常不是优先优化对象",
    },
    "ranking_max_position": {
        "value": 15.0,
        "label": "排名机会区间上界",
        "description": "平均排名差于该值视为暂不具备短期提升空间",
    },
    "decline_window_days": {
        "value": 14,
        "label": "变化对比窗口（天）",
        "description": "用最近 N 天与之前 N 天对比点击/曝光变化",
    },
    "decline_ratio": {
        "value": 0.7,
        "label": "下降判定系数",
        "description": "近期指标低于上期的该比例时记为明显下降（不解释为惩罚或算法更新）",
    },
    "decline_min_clicks": {
        "value": 10,
        "label": "下降对比最低点击",
        "description": "上期点击低于该值时不判定下降，避免低基数误报",
    },
    "query_min_impressions": {
        "value": 30,
        "label": "搜索词最低曝光",
        "description": "搜索词进入内容覆盖差距分析的最低曝光",
    },
    "score_high": {
        "value": 70,
        "label": "高优先级分数门槛",
        "description": "评分 ≥ 该值判为高优先级",
    },
    "score_medium": {
        "value": 45,
        "label": "中优先级分数门槛",
        "description": "评分 ≥ 该值判为中优先级，否则低优先级",
    },
    "max_opportunities_per_scan": {
        "value": 50,
        "label": "单次扫描机会上限",
        "description": "防止一次扫描产生过多待办",
    },
}

OPPORTUNITY_LABELS = {
    "low_ctr": "高曝光低点击",
    "ranking_opportunity": "排名提升机会",
    "content_gap": "内容覆盖不足",
    "performance_decline": "表现下降",
    "geo_coverage_gap": "GEO 内容覆盖机会",
}

QUESTION_PATTERN = re.compile(
    r"(如何|怎么|怎样|什么|为什么|哪些|多少|能否|是否|区别|对比|步骤|方法|"
    r"how|what|why|which|where|when|best|vs\.?|guide|steps?)",
    re.IGNORECASE,
)


def rules_payload() -> dict[str, Any]:
    return {
        "rules": [
            {"key": key, "value": item["value"], "label": item["label"], "description": item["description"]}
            for key, item in RULES.items()
        ],
        "opportunity_types": [
            {"code": code, "label": label} for code, label in OPPORTUNITY_LABELS.items()
        ],
        "priority_thresholds": {
            "high": RULES["score_high"]["value"],
            "medium": RULES["score_medium"]["value"],
        },
        "disclaimer": (
            "评分只由真实 Search Console/GA4 数据与内容现状按下列规则计算；"
            "数据不足时不生成评分，未匹配页面不计入任何内容。"
        ),
    }


def rule(key: str) -> Any:
    return RULES[key]["value"]


@dataclass
class Candidate:
    content_asset_id: uuid.UUID
    opportunity_type: str
    source_mapping_id: uuid.UUID | None
    source_page_url: str | None
    score: float | None
    priority: str
    score_breakdown: dict[str, Any]
    evidence: dict[str, Any]
    baseline_metrics: dict[str, Any]
    date_from: date
    date_to: date
    recommendation: str
    source_connection_ids: list[str] = field(default_factory=list)
    source_data_updated_at: Any = None


def _priority(score: float | None) -> str:
    if score is None:
        return "low"
    if score >= float(rule("score_high")):
        return "high"
    if score >= float(rule("score_medium")):
        return "medium"
    return "low"


def _round(value: Any, digits: int = 4) -> float:
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return 0.0


def _ctr(clicks: int, impressions: int) -> float | None:
    if impressions <= 0:
        return None
    return round(clicks / impressions, 6)


# ============================================================
# 数据读取
# ============================================================

def _active_connections(db: Session, brand_id: uuid.UUID) -> list[AnalyticsConnection]:
    return list(db.scalars(
        select(AnalyticsConnection).where(
            AnalyticsConnection.brand_id == brand_id,
            AnalyticsConnection.connection_status == "connected",
        )
    ).all())


def _connection_ids(connections: list[AnalyticsConnection]) -> list[str]:
    return [str(item.id) for item in connections]


def _search_ready(connections: list[AnalyticsConnection]) -> bool:
    return any(item.provider == "google_search_console" for item in connections)


def _page_rows(db: Session, brand_id: uuid.UUID, start: date, end: date):
    return db.execute(
        select(
            SearchPerformanceDaily.page.label("page"),
            func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).label("clicks"),
            func.coalesce(func.sum(SearchPerformanceDaily.impressions), 0).label("impressions"),
            func.coalesce(
                func.sum(SearchPerformanceDaily.average_position * SearchPerformanceDaily.impressions), 0
            ).label("weighted_position"),
            func.max(SearchPerformanceDaily.synced_at).label("synced_at"),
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


def _query_rows(db: Session, brand_id: uuid.UUID, start: date, end: date):
    return db.execute(
        select(
            SearchPerformanceDaily.query.label("query"),
            SearchPerformanceDaily.page.label("page"),
            func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).label("clicks"),
            func.coalesce(func.sum(SearchPerformanceDaily.impressions), 0).label("impressions"),
            func.coalesce(
                func.sum(SearchPerformanceDaily.average_position * SearchPerformanceDaily.impressions), 0
            ).label("weighted_position"),
            func.max(SearchPerformanceDaily.synced_at).label("synced_at"),
        )
        .where(
            SearchPerformanceDaily.brand_id == brand_id,
            SearchPerformanceDaily.date >= start,
            SearchPerformanceDaily.date <= end,
            SearchPerformanceDaily.query != "",
            SearchPerformanceDaily.device == "",
            SearchPerformanceDaily.country == "",
        )
        .group_by(SearchPerformanceDaily.query, SearchPerformanceDaily.page)
    ).all()


def _brand_totals(db: Session, brand_id: uuid.UUID, start: date, end: date):
    return db.execute(
        select(
            func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).label("clicks"),
            func.coalesce(func.sum(SearchPerformanceDaily.impressions), 0).label("impressions"),
            func.coalesce(
                func.sum(SearchPerformanceDaily.average_position * SearchPerformanceDaily.impressions), 0
            ).label("weighted_position"),
        ).where(
            SearchPerformanceDaily.brand_id == brand_id,
            SearchPerformanceDaily.date >= start,
            SearchPerformanceDaily.date <= end,
            SearchPerformanceDaily.query == "",
            SearchPerformanceDaily.page == "",
            SearchPerformanceDaily.device == "",
            SearchPerformanceDaily.country == "",
        )
    ).one()


def _mapping_index(db: Session, brand_id: uuid.UUID) -> dict[str, AnalyticsPageMapping]:
    rows = db.scalars(
        select(AnalyticsPageMapping).where(
            AnalyticsPageMapping.brand_id == brand_id,
            AnalyticsPageMapping.match_status == "confirmed",
        )
    ).all()
    index: dict[str, AnalyticsPageMapping] = {}
    for row in rows:
        index[row.normalized_url] = row
        index[path_key_of_normalized_safe(row.normalized_url)] = row
    return index


def path_key_of_normalized_safe(url: str) -> str:
    try:
        from app.analytics.url_utils import path_key_of_normalized
        return path_key_of_normalized(url)
    except Exception:  # pragma: no cover - 规范化失败时不建立路径索引
        return ""


def _lookup_mapping(index: dict[str, AnalyticsPageMapping], page: str) -> AnalyticsPageMapping | None:
    try:
        normalized = normalize_url(page)
    except InvalidUrlError:
        return None
    return index.get(normalized) or index.get(path_key_of_normalized_safe(normalized))


def _tokens(text: str) -> set[str]:
    return {token for token in re.split(r"[^\w\u4e00-\u9fff]+", (text or "").lower()) if token}


def _covers(asset: ContentAsset, query: str) -> bool:
    """保守判断内容是否覆盖该搜索词（只做包含判断，不做语义推断）。"""
    haystack = " ".join([
        asset.title or "",
        " ".join(str(item) for item in (asset.keywords or [])),
        asset.body or "",
    ]).lower()
    query_lower = query.lower().strip()
    if query_lower and query_lower in haystack:
        return True
    tokens = [item for item in re.split(r"\s+", query_lower) if item]
    if not tokens:
        return True
    return all(token in haystack for token in tokens)


def _asset_index(db: Session, asset_ids: set[uuid.UUID]) -> dict[uuid.UUID, ContentAsset]:
    if not asset_ids:
        return {}
    return {
        row.id: row
        for row in db.scalars(select(ContentAsset).where(ContentAsset.id.in_(asset_ids))).all()
    }


# ============================================================
# 机会识别
# ============================================================

def detect_opportunities(
    db: Session,
    *,
    brand_id: uuid.UUID,
    start: date,
    end: date,
    opportunity_types: list[str] | None = None,
) -> dict[str, Any]:
    """只读扫描：返回候选机会与数据完整性计数，不落库。"""
    connections = _active_connections(db, brand_id)
    wanted = set(opportunity_types or OPPORTUNITY_LABELS.keys())
    result: dict[str, Any] = {
        "brand_id": brand_id,
        "date_from": start,
        "date_to": end,
        "data_state": "ok",
        "insufficient_data": False,
        "unmatched_page_count": 0,
        "candidates": [],
        "counts_by_type": {code: 0 for code in OPPORTUNITY_LABELS},
        "notes": [],
    }
    if not _search_ready(connections):
        result["data_state"] = "not_connected"
        result["insufficient_data"] = True
        result["notes"].append("尚未连接 Search Console，无法基于真实搜索数据识别机会")
        return result

    page_rows = _page_rows(db, brand_id, start, end)
    if not page_rows:
        result["data_state"] = "no_data"
        result["insufficient_data"] = True
        result["notes"].append("所选区间没有 Search Console 数据（可能仍在延迟窗口内）")
        return result

    mapping_index = _mapping_index(db, brand_id)
    totals = _brand_totals(db, brand_id, start, end)
    brand_clicks = int(totals.clicks or 0)
    brand_impressions = int(totals.impressions or 0)
    brand_ctr = _ctr(brand_clicks, brand_impressions)
    brand_position = (
        _round(totals.weighted_position / brand_impressions, 2) if brand_impressions else None
    )
    conn_ids = _connection_ids(connections)
    min_impressions = int(rule("min_impressions"))
    candidates: list[Candidate] = []
    unmatched = 0

    for row in page_rows:
        mapping = _lookup_mapping(mapping_index, row.page or "")
        if mapping is None:
            unmatched += 1
            continue
        impressions = int(row.impressions or 0)
        clicks = int(row.clicks or 0)
        if impressions < min_impressions:
            continue
        page_ctr = _ctr(clicks, impressions)
        avg_position = _round(row.weighted_position / impressions, 2) if impressions else None
        base_evidence = {
            "page_url": row.page,
            "clicks": clicks,
            "impressions": impressions,
            "ctr": page_ctr,
            "average_position": avg_position,
            "window": {"from": start.isoformat(), "to": end.isoformat()},
            "data_source": "google_search_console",
            "synced_at": row.synced_at.isoformat() if row.synced_at else None,
        }
        baseline = {
            "brand_ctr": brand_ctr,
            "brand_average_position": brand_position,
            "brand_clicks": brand_clicks,
            "brand_impressions": brand_impressions,
        }

        if "low_ctr" in wanted and brand_ctr and page_ctr is not None:
            if page_ctr < brand_ctr * float(rule("low_ctr_ratio")):
                gap = brand_ctr - page_ctr
                exposure = min(1.0, impressions / max(min_impressions * 4, 1))
                gap_ratio = min(1.0, gap / max(brand_ctr, 1e-9))
                score = 100 * (0.55 * gap_ratio + 0.45 * exposure)
                candidates.append(Candidate(
                    content_asset_id=mapping.content_asset_id,
                    opportunity_type="low_ctr",
                    source_mapping_id=mapping.id,
                    source_page_url=row.page,
                    score=round(score, 2),
                    priority=_priority(score),
                    score_breakdown={
                        "formula": "55% × CTR 差距比例 + 45% × 曝光规模",
                        "components": [
                            {"label": "CTR 差距比例", "value": round(gap_ratio, 4), "weight": 0.55,
                             "contribution": round(55 * gap_ratio, 2)},
                            {"label": "曝光规模", "value": round(exposure, 4), "weight": 0.45,
                             "contribution": round(45 * exposure, 2)},
                        ],
                        "threshold": {"low_ctr_ratio": rule("low_ctr_ratio"), "min_impressions": min_impressions},
                    },
                    evidence={
                        **base_evidence,
                        "brand_ctr_baseline": brand_ctr,
                        "ctr_gap": round(gap, 6),
                        "reason": "该页面 CTR 明显低于同品牌整体水平；仅说明表达与意图匹配值得检查，不等于标题存在问题",
                    },
                    baseline_metrics=baseline,
                    date_from=start,
                    date_to=end,
                    recommendation=(
                        "检查标题是否清楚表达页面解决的问题，核对搜索意图与落地内容是否一致，"
                        "并确认摘要/描述能体现差异化价值；不要为了提升 CTR 堆砌关键词。"
                    ),
                    source_connection_ids=conn_ids,
                    source_data_updated_at=row.synced_at,
                ))

        if "ranking_opportunity" in wanted and avg_position is not None:
            low = float(rule("ranking_min_position"))
            high = float(rule("ranking_max_position"))
            if low <= avg_position <= high:
                position_factor = 1.0 - (avg_position - low) / max(high - low, 1e-9)
                exposure = min(1.0, impressions / max(min_impressions * 4, 1))
                score = 100 * (0.6 * position_factor + 0.4 * exposure)
                candidates.append(Candidate(
                    content_asset_id=mapping.content_asset_id,
                    opportunity_type="ranking_opportunity",
                    source_mapping_id=mapping.id,
                    source_page_url=row.page,
                    score=round(score, 2),
                    priority=_priority(score),
                    score_breakdown={
                        "formula": "60% × 排名接近区间上界的程度 + 40% × 曝光规模",
                        "components": [
                            {"label": "排名提升空间", "value": round(position_factor, 4), "weight": 0.6,
                             "contribution": round(60 * position_factor, 2)},
                            {"label": "曝光规模", "value": round(exposure, 4), "weight": 0.4,
                             "contribution": round(40 * exposure, 2)},
                        ],
                        "threshold": {
                            "ranking_min_position": low,
                            "ranking_max_position": high,
                            "min_impressions": min_impressions,
                        },
                    },
                    evidence={
                        **base_evidence,
                        "reason": "平均排名处于可优化区间且有真实曝光；平均排名是页面整体水平，不代表任一关键词的精确排名",
                    },
                    baseline_metrics=baseline,
                    date_from=start,
                    date_to=end,
                    recommendation=(
                        "补齐该页面在该主题上的关键段落与可验证信息，检查内部链接与主题簇完整性；"
                        "如需补关键词，请先核对真实搜索词与页面意图是否一致。"
                    ),
                    source_connection_ids=conn_ids,
                    source_data_updated_at=row.synced_at,
                ))

        if "performance_decline" in wanted:
            decline_candidate = _decline_candidate(
                db, brand_id, mapping, row.page, start, end, conn_ids
            )
            if decline_candidate is not None:
                candidates.append(decline_candidate)

    # 搜索词层面的覆盖差距与 GEO 机会
    query_rows = _query_rows(db, brand_id, start, end)
    asset_ids = {row.content_asset_id for row in mapping_index.values()}
    assets = _asset_index(db, asset_ids)
    gap_buckets: dict[uuid.UUID, list[dict]] = {}
    geo_buckets: dict[uuid.UUID, list[dict]] = {}
    for row in query_rows:
        mapping = _lookup_mapping(mapping_index, row.page or "")
        if mapping is None:
            continue
        impressions = int(row.impressions or 0)
        if impressions < int(rule("query_min_impressions")):
            continue
        asset = assets.get(mapping.content_asset_id)
        if asset is None:
            continue
        query = (row.query or "").strip()
        if not query or _covers(asset, query):
            continue
        item = {
            "query": query,
            "clicks": int(row.clicks or 0),
            "impressions": impressions,
            "ctr": _ctr(int(row.clicks or 0), impressions),
            "average_position": (
                _round(row.weighted_position / impressions, 2) if impressions else None
            ),
            "page_url": row.page,
        }
        if "content_gap" in wanted:
            gap_buckets.setdefault(mapping.content_asset_id, []).append(item)
        if "geo_coverage_gap" in wanted and QUESTION_PATTERN.search(query):
            geo_buckets.setdefault(mapping.content_asset_id, []).append(item)

    for asset_id, items in gap_buckets.items():
        items.sort(key=lambda x: x["impressions"], reverse=True)
        impressions = sum(item["impressions"] for item in items)
        exposure = min(1.0, impressions / max(int(rule("min_impressions")), 1))
        breadth = min(1.0, len(items) / 5)
        score = 100 * (0.6 * breadth + 0.4 * exposure)
        candidates.append(Candidate(
            content_asset_id=asset_id,
            opportunity_type="content_gap",
            source_mapping_id=None,
            source_page_url=items[0]["page_url"],
            score=round(score, 2),
            priority=_priority(score),
            score_breakdown={
                "formula": "60% × 未覆盖搜索词数量 + 40% × 未覆盖曝光规模",
                "components": [
                    {"label": "未覆盖搜索词数量", "value": len(items), "weight": 0.6,
                     "contribution": round(60 * breadth, 2)},
                    {"label": "未覆盖曝光规模", "value": impressions, "weight": 0.4,
                     "contribution": round(40 * exposure, 2)},
                ],
                "threshold": {"query_min_impressions": rule("query_min_impressions")},
            },
            evidence={
                "window": {"from": start.isoformat(), "to": end.isoformat()},
                "data_source": "google_search_console",
                "queries_not_covered": items[:10],
                "coverage_check": "仅做标题/关键词/正文的包含判断，未做语义推断",
                "reason": "真实搜索词未在页面文本中出现，可能需要补充对应主题段落",
            },
            baseline_metrics={
                "uncovered_query_count": len(items),
                "uncovered_impressions": impressions,
            },
            date_from=start,
            date_to=end,
            recommendation=(
                "仅为待人工确认的主题补充建议：请先人工核对搜索意图与页面定位，"
                "确认真实需要覆盖的主题后再补充段落，不要机械堆砌关键词。"
            ),
            source_connection_ids=conn_ids,
            source_data_updated_at=items and max(
                (row.synced_at for row in query_rows if row.synced_at), default=None
            ),
        ))

    for asset_id, items in geo_buckets.items():
        items.sort(key=lambda x: x["impressions"], reverse=True)
        asset = assets.get(asset_id)
        has_faq = bool(asset and re.search(r"(FAQ|常见问题|问答|Q&A)", asset.body or "", re.IGNORECASE))
        breadth = min(1.0, len(items) / 3)
        structure = 0.0 if has_faq else 1.0
        score = 100 * (0.5 * breadth + 0.3 * structure + 0.2 * min(
            1.0, sum(i["impressions"] for i in items) / max(int(rule("min_impressions")), 1)
        ))
        candidates.append(Candidate(
            content_asset_id=asset_id,
            opportunity_type="geo_coverage_gap",
            source_mapping_id=None,
            source_page_url=items[0]["page_url"],
            score=round(score, 2),
            priority=_priority(score),
            score_breakdown={
                "formula": "50% × 问答型搜索词数量 + 30% × 缺少问答结构 + 20% × 曝光规模",
                "components": [
                    {"label": "问答型搜索词数量", "value": len(items), "weight": 0.5,
                     "contribution": round(50 * breadth, 2)},
                    {"label": "缺少 FAQ/问答结构", "value": has_faq, "weight": 0.3,
                     "contribution": round(30 * structure, 2)},
                    {"label": "曝光规模", "value": sum(i["impressions"] for i in items), "weight": 0.2,
                     "contribution": round(20 * min(1.0, sum(i["impressions"] for i in items) /
                                                     max(int(rule("min_impressions")), 1)), 2)},
                ],
                "threshold": {"query_min_impressions": rule("query_min_impressions")},
            },
            evidence={
                "window": {"from": start.isoformat(), "to": end.isoformat()},
                "data_source": "google_search_console",
                "question_queries": items[:10],
                "has_faq_structure": has_faq,
                "disclaimer": (
                    "这是内容结构优化建议，不是 AI 搜索表现结论；"
                    "本系统没有 AI 搜索引擎引用数据，不声称已测得 AI 引用率或排名"
                ),
            },
            baseline_metrics={
                "question_query_count": len(items),
                "question_impressions": sum(i["impressions"] for i in items),
            },
            date_from=start,
            date_to=end,
            recommendation=(
                "建议补充可验证的定义、步骤、适用条件与常见问答结构（FAQ/问答段落），"
                "便于搜索与 AI 摘要理解；不要编造数据或引用。"
            ),
            source_connection_ids=conn_ids,
            source_data_updated_at=items and max(
                (row.synced_at for row in query_rows if row.synced_at), default=None
            ),
        ))

    candidates.sort(key=lambda item: item.score or 0, reverse=True)
    limit = int(rule("max_opportunities_per_scan"))
    candidates = candidates[:limit]
    for candidate in candidates:
        result["counts_by_type"][candidate.opportunity_type] += 1
    result["candidates"] = candidates
    result["unmatched_page_count"] = unmatched
    result["insufficient_data"] = not candidates
    if unmatched:
        result["notes"].append(
            f"{unmatched} 个有曝光的页面尚未关联内容，未纳入机会识别（不按零表现处理）"
        )
    return result


def _decline_candidate(
    db: Session,
    brand_id: uuid.UUID,
    mapping: AnalyticsPageMapping,
    page: str,
    end: date,
    full_end: date,
    conn_ids: list[str],
) -> Candidate | None:
    window = int(rule("decline_window_days"))
    recent_end = full_end
    recent_start = recent_end - timedelta(days=window - 1)
    prev_end = recent_start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=window - 1)

    def _agg(start: date, finish: date):
        return db.execute(
            select(
                func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).label("clicks"),
                func.coalesce(func.sum(SearchPerformanceDaily.impressions), 0).label("impressions"),
                func.coalesce(
                    func.sum(SearchPerformanceDaily.average_position * SearchPerformanceDaily.impressions), 0
                ).label("weighted_position"),
            ).where(
                SearchPerformanceDaily.brand_id == brand_id,
                SearchPerformanceDaily.page == page,
                SearchPerformanceDaily.query == "",
                SearchPerformanceDaily.device == "",
                SearchPerformanceDaily.country == "",
                SearchPerformanceDaily.date >= start,
                SearchPerformanceDaily.date <= finish,
            )
        ).one()

    recent = _agg(recent_start, recent_end)
    previous = _agg(prev_start, prev_end)
    prev_clicks = int(previous.clicks or 0)
    prev_impressions = int(previous.impressions or 0)
    recent_clicks = int(recent.clicks or 0)
    recent_impressions = int(recent.impressions or 0)

    click_drop = prev_clicks >= int(rule("decline_min_clicks")) and (
        recent_clicks <= prev_clicks * float(rule("decline_ratio"))
    )
    impression_drop = prev_impressions >= int(rule("min_impressions")) and (
        recent_impressions <= prev_impressions * float(rule("decline_ratio"))
    )
    if not (click_drop or impression_drop):
        return None

    click_change = (
        (recent_clicks - prev_clicks) / prev_clicks if prev_clicks else None
    )
    impression_change = (
        (recent_impressions - prev_impressions) / prev_impressions if prev_impressions else None
    )
    severity = 0.0
    if click_change is not None:
        severity = max(severity, min(1.0, abs(click_change)))
    if impression_change is not None:
        severity = max(severity, min(1.0, abs(impression_change) * 0.8))
    score = 100 * (0.7 * severity + 0.3 * min(1.0, prev_clicks / 100))
    return Candidate(
        content_asset_id=mapping.content_asset_id,
        opportunity_type="performance_decline",
        source_mapping_id=mapping.id,
        source_page_url=page,
        score=round(score, 2),
        priority=_priority(score),
        score_breakdown={
            "formula": "70% × 下降幅度 + 30% × 上期点击规模",
            "components": [
                {"label": "下降幅度", "value": round(severity, 4), "weight": 0.7,
                 "contribution": round(70 * severity, 2)},
                {"label": "上期点击规模", "value": prev_clicks, "weight": 0.3,
                 "contribution": round(30 * min(1.0, prev_clicks / 100), 2)},
            ],
            "threshold": {
                "decline_window_days": window,
                "decline_ratio": rule("decline_ratio"),
                "decline_min_clicks": rule("decline_min_clicks"),
            },
        },
        evidence={
            "page_url": page,
            "data_source": "google_search_console",
            "recent_window": {"from": recent_start.isoformat(), "to": recent_end.isoformat()},
            "previous_window": {"from": prev_start.isoformat(), "to": prev_end.isoformat()},
            "recent": {
                "clicks": recent_clicks,
                "impressions": recent_impressions,
                "ctr": _ctr(recent_clicks, recent_impressions),
                "average_position": (
                    _round(recent.weighted_position / recent_impressions, 2)
                    if recent_impressions else None
                ),
            },
            "previous": {
                "clicks": prev_clicks,
                "impressions": prev_impressions,
                "ctr": _ctr(prev_clicks, prev_impressions),
                "average_position": (
                    _round(previous.weighted_position / prev_impressions, 2)
                    if prev_impressions else None
                ),
            },
            "reason": (
                "点击/曝光在相邻区间明显下降；这是数据观察，不解释为搜索引擎惩罚或算法更新，"
                "自然波动与季节性也需要人工判断"
            ),
        },
        baseline_metrics={
            "previous_clicks": prev_clicks,
            "previous_impressions": prev_impressions,
            "recent_clicks": recent_clicks,
            "recent_impressions": recent_impressions,
            "click_change_rate": click_change,
            "impression_change_rate": impression_change,
        },
        date_from=prev_start,
        date_to=recent_end,
        recommendation=(
            "先核对是否与季节性、站点改动或发布节奏相关；确认需要优化时，"
            "再针对该页面补充内容深度与意图匹配度。"
        ),
        source_connection_ids=conn_ids,
        source_data_updated_at=None,
    )


# ============================================================
# 机会总览
# ============================================================

def opportunity_overview(
    db: Session,
    *,
    brand_id: uuid.UUID,
    start: date,
    end: date,
) -> dict[str, Any]:
    from app.models import SEOOptimizationTask

    scan = detect_opportunities(db, brand_id=brand_id, start=start, end=end)
    tasks = db.scalars(
        select(SEOOptimizationTask).where(SEOOptimizationTask.brand_id == brand_id)
    ).all()
    by_status: dict[str, int] = {}
    for task in tasks:
        by_status[task.task_status] = by_status.get(task.task_status, 0) + 1
    existing = {(task.content_asset_id, task.opportunity_type) for task in tasks}
    pending_candidates = [
        candidate for candidate in scan["candidates"]
        if (candidate.content_asset_id, candidate.opportunity_type) not in existing
    ]
    return {
        "brand_id": brand_id,
        "date_from": start,
        "date_to": end,
        "data_state": scan["data_state"],
        "notes": scan["notes"],
        "unmatched_page_count": scan["unmatched_page_count"],
        "insufficient_data": scan["insufficient_data"],
        "counts_by_type": scan["counts_by_type"],
        "new_opportunity_count": len(pending_candidates),
        "task_counts": {
            "total": len(tasks),
            "high_priority_open": sum(
                1 for task in tasks
                if task.priority == "high" and task.task_status not in ("completed", "closed", "rejected")
            ),
            "pending_review": by_status.get("pending_review", 0),
            "version_created": by_status.get("version_created", 0),
            "published_waiting": by_status.get("published", 0) + by_status.get("monitoring", 0),
            "completed": by_status.get("completed", 0),
            "by_status": by_status,
        },
    }
