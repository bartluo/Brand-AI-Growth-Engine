"""仪表盘 KPI 聚合：全部来自真实表，无数据返回 None，由前端显示空状态。"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import Integer, cast, func, select

from app.db.session import SessionLocal
from app.models import (
    AITestResult,
    AITestRun,
    AIPlatform,
    AuthoritySource,
    Brand,
    BrandFact,
    ContentAsset,
    GrowthTask,
    KnowledgeDocument,
    Product,
    WebsiteAudit,
)


def _brand_completeness(db, brand: Brand) -> dict:
    checks = {
        "website": bool(brand.website_url),
        "industry": bool(brand.industry),
        "positioning": bool(brand.positioning),
        "facts": db.execute(
            select(func.count()).select_from(BrandFact).where(BrandFact.brand_id == brand.id)
        ).scalar() > 0,
        "products": db.execute(
            select(func.count()).select_from(Product).where(
                Product.brand_id == brand.id, Product.status == "active")
        ).scalar() > 0,
        "knowledge_docs": db.execute(
            select(func.count()).select_from(KnowledgeDocument).where(
                KnowledgeDocument.brand_id == brand.id,
                KnowledgeDocument.status == "ready")
        ).scalar() > 0,
    }
    score = round(sum(checks.values()) / len(checks) * 100, 1)
    return {"score": score, "checks": checks, "missing": [k for k, ok in checks.items() if not ok]}


def _latest_ai_metrics(db, brand_id: uuid.UUID) -> dict:
    run = db.execute(
        select(AITestRun).where(
            AITestRun.brand_id == brand_id, AITestRun.status == "succeeded"
        ).order_by(AITestRun.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    if not run or not run.metrics.get("overall"):
        return {"has_data": False, "run_id": None, "overall": None}
    return {"has_data": True, "run_id": str(run.id),
            "created_at": run.created_at.isoformat(), "overall": run.metrics["overall"]}


def _level_distribution(db, brand_id: uuid.UUID) -> list[dict]:
    rows = db.execute(
        select(AITestResult.recommendation_level, func.count())
        .where(AITestResult.brand_id == brand_id)
        .group_by(AITestResult.recommendation_level)
    ).all()
    return [{"level": level, "count": count} for level, count in sorted(rows)]


def _platform_comparison(db, brand_id: uuid.UUID) -> list[dict]:
    rows = db.execute(
        select(
            AIPlatform.code, AIPlatform.name,
            func.count(AITestResult.id),
            func.sum(cast(AITestResult.mentioned, Integer)),
        )
        .join(AITestRun, AITestResult.run_id == AITestRun.id)
        .join(AIPlatform, AITestRun.platform_id == AIPlatform.id)
        .where(AITestResult.brand_id == brand_id)
        .group_by(AIPlatform.code, AIPlatform.name)
    ).all()
    return [{"platform_code": c, "platform_name": n, "samples": s, "mentioned": int(m or 0)}
            for c, n, s, m in rows]


def build_dashboard(brand_id: str) -> dict:
    brand_uuid = uuid.UUID(brand_id)
    with SessionLocal() as db:
        brand = db.get(Brand, brand_uuid)
        if not brand:
            return {"error": "品牌不存在"}

        total_brands = db.execute(select(func.count()).select_from(Brand)).scalar()
        completeness = _brand_completeness(db, brand)

        latest_audit = db.execute(
            select(WebsiteAudit).where(
                WebsiteAudit.brand_id == brand_uuid,
                WebsiteAudit.status == "succeeded"
            ).order_by(WebsiteAudit.created_at.desc()).limit(1)
        ).scalar_one_or_none()

        ai = _latest_ai_metrics(db, brand_uuid)

        content_count = db.execute(
            select(func.count()).select_from(ContentAsset).where(
                ContentAsset.brand_id == brand_uuid)
        ).scalar()
        source_count = db.execute(
            select(func.count()).select_from(AuthoritySource).where(
                AuthoritySource.brand_id == brand_uuid)
        ).scalar()
        open_tasks = db.execute(
            select(func.count()).select_from(GrowthTask).where(
                GrowthTask.brand_id == brand_uuid,
                GrowthTask.status.in_(["open", "blocked", "running"]))
        ).scalar()

        # 近 14 天增长趋势：每天完成的任务数
        since = datetime.now(timezone.utc) - timedelta(days=14)
        trend_rows = db.execute(
            select(func.date(GrowthTask.updated_at), func.count())
            .where(GrowthTask.brand_id == brand_uuid,
                   GrowthTask.status == "done",
                   GrowthTask.updated_at >= since)
            .group_by(func.date(GrowthTask.updated_at))
        ).all()

        return {
            "brand": {"id": str(brand.id), "name": brand.name},
            "total_brands": total_brands,
            "knowledge_completeness": completeness,
            "website_score": float(latest_audit.score) if latest_audit and latest_audit.score else None,
            "ai_visibility": ai,
            "level_distribution": _level_distribution(db, brand_uuid),
            "platform_comparison": _platform_comparison(db, brand_uuid),
            "content_assets": content_count,
            "authority_sources": source_count,
            "open_tasks": open_tasks,
            "growth_trend_14d": [{"date": str(d), "done_tasks": c} for d, c in trend_rows],
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
