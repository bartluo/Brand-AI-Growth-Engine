"""可见性指标聚合：所有指标强制返回样本量与测试条件，避免小样本误导。"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AITestResult, AITestRun, AIPlatform


def _effective_level(row: AITestResult) -> int:
    """人工复核过的结果以复核等级为准。"""
    return row.reviewed_level if row.review_status == "reviewed" and row.reviewed_level is not None \
        else row.recommendation_level


def _aggregate(rows: list[AITestResult]) -> dict:
    sample = len(rows)
    if sample == 0:
        return {
            "sample_size": 0,
            "mention_rate": None,
            "recommend_rate": None,
            "citation_rate": None,
            "accuracy_rate": None,
            "competitor_cooccurrence_rate": None,
            "avg_recommendation_level": None,
            "note": "样本量为 0，无法计算指标",
        }
    mentioned = [r for r in rows if r.mentioned]
    recommends = sum(1 for r in rows if r.recommends_brand)
    citations = sum(1 for r in rows if r.has_brand_link or r.cites_official_site)
    accurate = sum(1 for r in mentioned if not r.has_error_info)
    competitor = sum(1 for r in rows if r.competitor_recommended or r.analysis.get("evidence", {}).get("competitor_hits"))
    avg_level = round(sum(_effective_level(r) for r in rows) / sample, 2)

    def pct(n: int) -> float:
        return round(n / sample, 4)

    return {
        "sample_size": sample,
        "mention_rate": pct(len(mentioned)),
        "recommend_rate": pct(recommends),
        "citation_rate": pct(citations),
        "accuracy_rate": round(accurate / len(mentioned), 4) if mentioned else None,
        "competitor_cooccurrence_rate": pct(competitor),
        "avg_recommendation_level": avg_level,
        "note": (
            "样本量较小，结果仅反映本次测试条件下的表现，不代表平台整体收录或推荐结论"
            if sample < 30 else "样本量满足基础统计要求"
        ),
    }


def compute_run_metrics(run_id: str, db: Session) -> dict:
    """单次运行的总指标与四维拆分。"""
    run = db.get(AITestRun, run_id)
    if run is None:
        return {}
    rows = list(db.execute(select(AITestResult).where(AITestResult.run_id == run_id)).scalars())
    platform = db.get(AIPlatform, run.platform_id)

    splits: dict[str, dict] = {
        "by_category": {},
        "by_language": {},
        "by_web_search": {},
        "by_model": {},
    }
    grouped: dict[str, defaultdict] = {
        "by_category": defaultdict(list),
        "by_language": defaultdict(list),
        "by_web_search": defaultdict(list),
        "by_model": defaultdict(list),
    }
    for row in rows:
        grouped["by_category"][row.category or "unknown"].append(row)
        grouped["by_language"][row.language or "unknown"].append(row)
        grouped["by_web_search"][str(run.web_search)].append(row)
        grouped["by_model"][run.model_name or "unknown"].append(row)
    for key, groups in grouped.items():
        splits[key] = {name: _aggregate(items) for name, items in groups.items()}

    return {
        "run_id": str(run_id),
        "platform_code": platform.code if platform else None,
        "model": run.model_name,
        "language": run.language,
        "web_search": run.web_search,
        "test_conditions": run.config,
        "overall": _aggregate(rows),
        "splits": splits,
    }


def compute_brand_trends(brand_id: str, db: Session, limit: int = 20) -> list[dict]:
    """历史运行趋势：供前端 ECharts 折线图。"""
    runs = db.execute(
        select(AITestRun)
        .where(AITestRun.brand_id == brand_id, AITestRun.status == "succeeded")
        .order_by(AITestRun.created_at.asc())
        .limit(limit)
    ).scalars()
    trends = []
    for run in runs:
        rows = list(db.execute(
            select(AITestResult).where(AITestResult.run_id == run.id)
        ).scalars())
        metrics = _aggregate(rows)
        trends.append({
            "run_id": str(run.id),
            "created_at": run.created_at.isoformat(),
            "model": run.model_name,
            "metrics": metrics,
        })
    return trends
