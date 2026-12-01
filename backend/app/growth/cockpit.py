"""增长驾驶舱 — 品牌健康度 + 问题/机会/任务看板。

所有数据来自真实业务表，不编造。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.growth.diagnoser import run_diagnosis
from app.models import (
    GrowthHealthScore,
    GrowthTask,
)


def build_cockpit(brand_id: str, *, generate_health_score: bool = True) -> dict:
    """生成增长驾驶舱数据。"""
    brand_uuid = uuid.UUID(brand_id)
    with SessionLocal() as db:
        # 1. 实时诊断（不持久化）
        diag = run_diagnosis(brand_id, persist=False, trigger="cockpit")

        # 2. 任务看板
        task_counts = dict(db.execute(
            select(GrowthTask.status, func.count()).where(GrowthTask.brand_id == brand_uuid)
            .group_by(GrowthTask.status)
        ).all())

        top_open = db.execute(
            select(GrowthTask).where(
                GrowthTask.brand_id == brand_uuid, GrowthTask.status == "open", GrowthTask.requires_approval.is_(True)
            ).order_by(GrowthTask.priority_score.desc()).limit(3)
        ).scalars().all()

        running = db.execute(
            select(GrowthTask).where(GrowthTask.brand_id == brand_uuid, GrowthTask.status.in_(["running"]))
        ).scalars().all()

        # 3. 健康度快照持久化（用于时间序列）
        if generate_health_score:
            health = diag["module_scores"]
            hs = GrowthHealthScore(
                brand_id=brand_uuid,
                overall_score=diag["health_score"],
                brand_knowledge_score=health.get("brand_knowledge_score", 0),
                website_score=health.get("website_score", 0),
                ai_visibility_score=health.get("ai_visibility_score", 0),
                geo_content_score=health.get("geo_content_score", 0),
                authority_score=health.get("authority_score", 0),
                execution_score=health.get("execution_score", 0),
                problem_count=len(diag["problems"]),
                opportunity_count=len(diag["opportunities"]),
            )
            db.add(hs)
            db.commit()

    return {
        "brand_id": brand_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "health": {
            "overall": diag["health_score"],
            "modules": diag["module_scores"],
        },
        "problems": {
            "total": len(diag["problems"]),
            "by_severity": _group_by(diag["problems"], "severity"),
            "top": [
                {"type": p["problem_type"], "problem": p["problem"], "evidence": p.get("evidence", {})}
                for p in diag["problems"][:5]
            ],
        },
        "opportunities": {
            "total": len(diag["opportunities"]),
            "top": [
                {"type": o["opportunity_type"], "opportunity": o["opportunity"],
                 "confidence": o.get("confidence_estimate"), "uncertainty": o.get("uncertainty_note")}
                for o in diag["opportunities"][:5]
            ],
        },
        "tasks": {
            "by_status": task_counts,
            "pending_approval": [
                {"id": str(t.id), "title": t.title, "priority": float(t.priority_score)}
                for t in top_open
            ],
            "running": [
                {"id": str(t.id), "title": t.title}
                for t in running
            ],
        },
        "snapshot": diag["snapshot"],
    }


def _group_by(items: list[dict], key: str) -> dict[str, int]:
    result: dict[str, int] = {}
    for item in items:
        k = item.get(key, "unknown")
        result[k] = result.get(k, 0) + 1
    return result
