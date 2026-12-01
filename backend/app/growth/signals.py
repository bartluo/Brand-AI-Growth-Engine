"""从各模块最新信号生成增长任务（只读取模块数据，写入 growth_tasks）。"""
from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.session import SessionLocal
from app.growth.priority import calculate_priority, priority_band
from app.models import (
    AITestRun,
    Brand,
    Competitor,
    ContentAsset,
    GrowthTask,
    WebsiteAudit,
)


def _add_task(db, *, brand_id, title, category, source_module, source_ref,
              impact, confidence, urgency, effort, action, payload, approval=False) -> GrowthTask:
    score, reasons = calculate_priority(
        impact=impact, confidence=confidence, urgency=urgency, effort=effort
    )
    task = GrowthTask(
        brand_id=brand_id, title=title, category=category, source_module=source_module,
        source_ref=source_ref, impact=impact, confidence=confidence, urgency=urgency,
        effort=effort, priority_score=score, score_reasons=reasons,
        suggested_action=action, action_payload=payload, requires_approval=approval,
        status="open",
    )
    db.add(task)
    return task


def generate_growth_tasks(brand_id: str) -> dict:
    brand_uuid = uuid.UUID(brand_id)
    created: list[dict] = []
    with SessionLocal() as db:
        brand = db.get(Brand, brand_uuid)
        if not brand:
            return {"created": 0, "tasks": [], "error": "品牌不存在"}

        # 1) 官网诊断信号
        audit = db.execute(
            select(WebsiteAudit).where(
                WebsiteAudit.brand_id == brand_uuid, WebsiteAudit.status == "succeeded"
            ).order_by(WebsiteAudit.created_at.desc()).limit(1)
        ).scalar_one_or_none()
        if audit and audit.score is not None and float(audit.score) < 85:
            t = _add_task(
                db, brand_id=brand_uuid,
                title=f"修复官网技术问题（当前得分 {audit.score}）",
                category="website", source_module="M04",
                source_ref={"audit_id": str(audit.id), "issues": audit.report.get("issues", [])[:5]},
                impact=4, confidence=4, urgency=4, effort=3,
                action="manual_website_fix",
                payload={"audit_id": str(audit.id)}, approval=True,
            )
            created.append({"id_placeholder": "after_flush", "title": t.title})

        # 2) AI 可见性信号
        run = db.execute(
            select(AITestRun).where(
                AITestRun.brand_id == brand_uuid, AITestRun.status == "succeeded"
            ).order_by(AITestRun.created_at.desc()).limit(1)
        ).scalar_one_or_none()
        if run and run.metrics.get("overall"):
            m = run.metrics["overall"]
            if m.get("mention_rate") is not None and m["mention_rate"] < 0.8:
                _add_task(
                    db, brand_id=brand_uuid,
                    title=f"提升 AI 品牌提及率（当前 {m['mention_rate']:.0%}）",
                    category="ai_visibility", source_module="M02",
                    source_ref={"run_id": str(run.id)},
                    impact=5, confidence=4, urgency=4, effort=4,
                    action="generate_geo_content", payload={"brand_id": brand_id},
                )
            if m.get("recommend_rate") is not None and m["recommend_rate"] < 0.3:
                _add_task(
                    db, brand_id=brand_uuid,
                    title="强化推荐类/对比类内容以提升推荐率",
                    category="recommendation", source_module="M08",
                    source_ref={"run_id": str(run.id), "avg_level": m.get("avg_recommendation_level")},
                    impact=4, confidence=3, urgency=3, effort=3,
                    action="generate_geo_content", payload={"brand_id": brand_id},
                )

        # 3) 内容缺口信号
        drafts = db.execute(
            select(ContentAsset).where(
                ContentAsset.brand_id == brand_uuid,
                ContentAsset.status.in_(["draft", "rejected"]),
            )
        ).scalars().all()
        for asset in drafts[:3]:
            _add_task(
                db, brand_id=brand_uuid,
                title=f"完善并审核内容：{asset.title[:40]}",
                category="content", source_module="M05",
                source_ref={"asset_id": str(asset.id)},
                impact=3, confidence=4, urgency=3, effort=2,
                action="review_content", payload={"asset_id": str(asset.id)},
            )

        # 4) 竞品信号
        comps = db.execute(
            select(Competitor).where(Competitor.brand_id == brand_uuid, Competitor.status == "active")
        ).scalars().all()
        if not comps:
            _add_task(
                db, brand_id=brand_uuid, title="建立首批竞品档案（至少 2 个）",
                category="competitor", source_module="M09", source_ref={},
                impact=3, confidence=3, urgency=2, effort=2,
                action="manual_create_competitor", payload={"brand_id": brand_id},
            )

        # 兜底：没有任何条件命中时，基于 M12 诊断信号生成基础任务
        if created == 0:
            from app.growth.diagnoser import run_diagnosis
            diag = run_diagnosis(brand_id, persist=False)
            problems = diag.get("problems", [])
            for p in problems[:5]:
                pt = p.get("problem_type", "")
                problem_text = p.get("problem", "")[:60]
                source_mod = p.get("source_module", "diagnosis")
                _add_task(
                    db, brand_id=brand_uuid,
                    title=f"[M12 诊断] {problem_text}",
                    category=f"diagnosis:{pt}", source_module=source_mod,
                    source_ref={"problem": p},
                    impact=4, confidence=3, urgency=4, effort=2,
                    action="manual_fix", payload={"brand_id": brand_id, "problem_type": pt},
                )
                created.append({"title": problem_text})

        db.flush()
        tasks = db.execute(
            select(GrowthTask).where(
                GrowthTask.brand_id == brand_uuid, GrowthTask.status == "open"
            ).order_by(GrowthTask.priority_score.desc())
        ).scalars().all()
        result = [
            {
                "task_id": str(t.id),
                "title": t.title,
                "priority": float(t.priority_score),
                "band": priority_band(float(t.priority_score)),
                "action": t.suggested_action,
                "requires_approval": t.requires_approval,
            }
            for t in tasks
        ]
        db.commit()
        return {"created_or_open": len(tasks), "tasks": result}
