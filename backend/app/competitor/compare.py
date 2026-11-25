"""竞品对比：功能、价格、内容主题、公开信源 + AI 测试共现数据。

只基于系统内登记的公开资料与已保存的 AI 测试结果做结构化对比，
不进行未授权访问，也不把 AI 回答内容当作竞品事实入库。
"""
from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import (
    AITestResult,
    AITestRun,
    Competitor,
    ContentTopic,
    Product,
)


def _brand_feature_matrix(db, brand_id: uuid.UUID) -> set[str]:
    rows = db.execute(
        select(Product.core_features).where(
            Product.brand_id == brand_id, Product.status == "active"
        )
    ).scalars().all()
    return {feature for payload in rows for feature in (payload or [])}


def feature_diff(own_features: set[str], competitor_features: set[str]) -> dict:
    """纯函数：功能交集/差异/覆盖率。"""
    shared = sorted(own_features & competitor_features)
    return {
        "shared": shared,
        "brand_only": sorted(own_features - competitor_features),
        "competitor_only": sorted(competitor_features - own_features),
        "coverage": round(len(shared) / len(own_features), 3) if own_features else None,
    }


def _ai_cooccurrence(db, brand_id: uuid.UUID, competitor_name: str) -> dict:
    run_ids = select(AITestRun.id).where(AITestRun.brand_id == brand_id)
    results = db.execute(
        select(AITestResult).where(AITestResult.run_id.in_(run_ids))
    ).scalars().all()
    total = len(results)
    hits = [
        r for r in results
        if competitor_name.lower() in (r.answer_excerpt or "").lower()
        or competitor_name.lower() in str(r.analysis.get("evidence", {}).get("competitor_hits", [])).lower()
    ]
    recommended = [r for r in hits if r.competitor_recommended]
    return {
        "sample_size": total,
        "cooccurrence_count": len(hits),
        "cooccurrence_rate": round(len(hits) / total, 4) if total else None,
        "recommended_count": len(recommended),
        "note": "基于已保存 AI 测试回答的文本共现，样本量见 sample_size",
    }


def compare_competitors(brand_id: str) -> dict:
    brand_uuid = uuid.UUID(brand_id)
    with SessionLocal() as db:
        competitors = db.execute(
            select(Competitor).where(
                Competitor.brand_id == brand_uuid,
                Competitor.status == "active",
            )
        ).scalars().all()
        own_features = _brand_feature_matrix(db, brand_uuid)
        brand_topics = db.execute(
            select(ContentTopic.title, ContentTopic.content_type, ContentTopic.cluster).where(
                ContentTopic.brand_id == brand_uuid
            )
        ).all()

        comparison = []
        for comp in competitors:
            comp_features = set(comp.features or [])
            diff = feature_diff(own_features, comp_features)
            comparison.append({
                "competitor_id": str(comp.id),
                "name": comp.name,
                "website_url": comp.website_url,
                "positioning": comp.positioning,
                "target_users": comp.target_users,
                "pricing": comp.pricing,
                "features": {
                    **diff,
                },
                "content_themes": comp.content_themes,
                "public_sources_count": len(comp.public_sources or []),
                "public_sources": comp.public_sources,
                "ai_cooccurrence": _ai_cooccurrence(db, brand_uuid, comp.name),
            })

        return {
            "brand_id": brand_id,
            "brand_feature_count": len(own_features),
            "brand_topic_count": len(brand_topics),
            "competitors": comparison,
            "disclaimer": "对比基于已登记公开资料和历史 AI 测试样本，不构成对竞品的官方评价",
        }


def competitor_history(competitor_id: str) -> list[dict]:
    comp_uuid = uuid.UUID(competitor_id)
    with SessionLocal() as db:
        from app.models import CompetitorSnapshot

        rows = db.execute(
            select(CompetitorSnapshot)
            .where(CompetitorSnapshot.competitor_id == comp_uuid)
            .order_by(CompetitorSnapshot.created_at.asc())
        ).scalars().all()
        return [
            {
                "snapshot_id": str(r.id),
                "created_at": r.created_at.isoformat(),
                "change_summary": r.change_summary,
                "data": r.data,
            }
            for r in rows
        ]
