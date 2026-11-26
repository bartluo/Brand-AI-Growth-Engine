"""跨模块增长报告：品牌资产、官网、AI 可见性、内容、信源、竞品、任务。"""
from __future__ import annotations

import uuid

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.models import (
    AITestRun,
    AuthoritySource,
    Competitor,
    ContentAsset,
    ContentTopic,
    GrowthTask,
    KnowledgeDocument,
    WebsiteAudit,
)


def build_growth_report(brand_id: str) -> dict:
    brand_uuid = uuid.UUID(brand_id)
    with SessionLocal() as db:
        latest_audit = db.execute(
            select(WebsiteAudit).where(
                WebsiteAudit.brand_id == brand_uuid, WebsiteAudit.status == "succeeded"
            ).order_by(WebsiteAudit.created_at.desc()).limit(1)
        ).scalar_one_or_none()

        latest_ai = db.execute(
            select(AITestRun).where(
                AITestRun.brand_id == brand_uuid, AITestRun.status == "succeeded"
            ).order_by(AITestRun.created_at.desc()).limit(1)
        ).scalar_one_or_none()

        tasks = db.execute(
            select(GrowthTask.status, func.count()).where(
                GrowthTask.brand_id == brand_uuid
            ).group_by(GrowthTask.status)
        ).all()

        top_tasks = db.execute(
            select(GrowthTask).where(
                GrowthTask.brand_id == brand_uuid, GrowthTask.status == "open"
            ).order_by(GrowthTask.priority_score.desc()).limit(5)
        ).scalars().all()

        return {
            "brand_id": brand_id,
            "knowledge": {
                "ready_documents": db.execute(
                    select(func.count()).select_from(KnowledgeDocument).where(
                        KnowledgeDocument.brand_id == brand_uuid,
                        KnowledgeDocument.status == "ready",
                    )
                ).scalar(),
                "topics": db.execute(
                    select(func.count()).select_from(ContentTopic).where(
                        ContentTopic.brand_id == brand_uuid)
                ).scalar(),
                "assets_by_status": dict(db.execute(
                    select(ContentAsset.status, func.count()).where(
                        ContentAsset.brand_id == brand_uuid
                    ).group_by(ContentAsset.status)
                ).all()),
            },
            "website": {
                "latest_score": float(latest_audit.score) if latest_audit and latest_audit.score else None,
                "audit_id": str(latest_audit.id) if latest_audit else None,
            },
            "ai_visibility": {
                "latest_run": str(latest_ai.id) if latest_ai else None,
                "metrics": latest_ai.metrics.get("overall") if latest_ai else None,
            },
            "authority": {
                "sources": db.execute(
                    select(func.count()).select_from(AuthoritySource).where(
                        AuthoritySource.brand_id == brand_uuid)
                ).scalar(),
                "mentioned": db.execute(
                    select(func.count()).select_from(AuthoritySource).where(
                        AuthoritySource.brand_id == brand_uuid,
                        AuthoritySource.last_mentioned.is_(True))
                ).scalar(),
            },
            "competitors": db.execute(
                select(func.count()).select_from(Competitor).where(
                    Competitor.brand_id == brand_uuid, Competitor.status == "active")
            ).scalar(),
            "tasks": {
                "by_status": dict(tasks),
                "top_open": [
                    {"id": str(t.id), "title": t.title,
                     "priority": float(t.priority_score), "action": t.suggested_action,
                     "requires_approval": t.requires_approval}
                    for t in top_tasks
                ],
            },
        }
