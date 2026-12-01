"""品牌增长诊断引擎。

从 8 个模块聚合数据，识别 12 类品牌问题。
每条问题带：problem_type / problem / severity / evidence / source_module / confidence / stats。
证据直接来自业务数据，不编造。

诊断 → 机会 → 策略 的闭环入口。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.models import (
    AITestResult,
    AITestRun,
    AuthoritySource,
    BrandFact,
    Competitor,
    ContentAsset,
    ContentCluster,
    ContentStrategy,
    ContentTopic,
    KnowledgeDocument,
    Product,
    QueryQuestion,
    WebsiteAudit,
    Brand,
)


def _collect_snapshot(brand_uuid, db) -> dict:
    """收集诊断快照（各模块关键指标，用于存 GrowthDiagnosis.snapshot）。"""
    brand = db.get(Brand, brand_uuid)
    return {
        "brand": {
            "name": brand.name,
            "industry": brand.industry,
            "website_url": brand.website_url,
            "keywords_count": len(brand.keywords or []),
            "positioning": bool(brand.positioning),
            "target_users": bool(brand.target_users),
        },
        "products": db.execute(select(func.count()).select_from(Product).where(Product.brand_id == brand_uuid)).scalar() or 0,
        "facts": db.execute(select(func.count()).select_from(BrandFact).where(BrandFact.brand_id == brand_uuid)).scalar() or 0,
        "knowledge": {
            "total_docs": db.execute(select(func.count()).select_from(KnowledgeDocument).where(KnowledgeDocument.brand_id == brand_uuid)).scalar() or 0,
            "ready_docs": db.execute(select(func.count()).select_from(KnowledgeDocument).where(
                KnowledgeDocument.brand_id == brand_uuid, KnowledgeDocument.status == "ready"
            )).scalar() or 0,
        },
        "website_audit": db.execute(
            select(WebsiteAudit.score).where(WebsiteAudit.brand_id == brand_uuid, WebsiteAudit.status == "succeeded")
            .order_by(WebsiteAudit.created_at.desc()).limit(1)
        ).scalar_one_or_none(),
        "ai_visibility": _latest_ai_metrics(brand_uuid, db),
        "geo_content": {
            "topics": db.execute(select(func.count()).select_from(ContentTopic).where(ContentTopic.brand_id == brand_uuid)).scalar() or 0,
            "assets": db.execute(select(func.count()).select_from(ContentAsset).where(ContentAsset.brand_id == brand_uuid)).scalar() or 0,
            "published": db.execute(select(func.count()).select_from(ContentAsset).where(
                ContentAsset.brand_id == brand_uuid, ContentAsset.status == "published"
            )).scalar() or 0,
        },
        "content_clusters": [
            {"type": c.cluster_type, "coverage": c.coverage_score}
            for c in db.execute(select(ContentCluster).where(ContentCluster.brand_id == brand_uuid)).scalars().all()
        ],
        "authority": db.execute(select(func.count()).select_from(AuthoritySource).where(AuthoritySource.brand_id == brand_uuid)).scalar() or 0,
        "competitors": db.execute(select(func.count()).select_from(Competitor).where(
            Competitor.brand_id == brand_uuid, Competitor.status == "active"
        )).scalar() or 0,
        "questions": db.execute(select(func.count()).select_from(QueryQuestion).where(QueryQuestion.brand_id == brand_uuid)).scalar() or 0,
    }


def _latest_ai_metrics(brand_uuid, db) -> dict | None:
    run = db.execute(
        select(AITestRun).where(AITestRun.brand_id == brand_uuid, AITestRun.status == "succeeded")
        .order_by(AITestRun.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    if not run:
        return None
    return run.metrics.get("overall") if run.metrics else None


def _diagnose(snapshot: dict, brand_uuid, db) -> list[dict]:
    """基于快照识别 12 类问题。每条带 evidence。"""
    problems: list[dict] = []
    brand = snapshot["brand"]

    # 1. 品牌基础信息不完整
    missing = []
    if not brand.get("industry"):
        missing.append("行业")
    if not brand.get("positioning"):
        missing.append("定位")
    if not brand.get("target_users"):
        missing.append("目标用户")
    if brand.get("keywords_count", 0) == 0:
        missing.append("关键词")
    if missing:
        problems.append({
            "problem_type": "brand_info_incomplete",
            "problem": f"品牌基础信息缺失：{', '.join(missing)}",
            "severity": "high",
            "evidence": {"missing_fields": missing, "brand": brand["name"]},
            "source_module": "brand_profile",
            "confidence": 1.0,
            "stats": {"keywords_count": brand.get("keywords_count", 0)},
        })

    # 2. 产品信息缺失
    if snapshot["products"] == 0:
        problems.append({
            "problem_type": "product_info_missing",
            "problem": "未配置任何产品",
            "severity": "high",
            "evidence": {"product_count": 0},
            "source_module": "product",
            "confidence": 1.0,
            "stats": {"product_count": 0},
        })

    # 3. 官网内容结构不合理 / 4. 官网技术可访问性不足
    audit_score = snapshot.get("website_audit")
    if audit_score is None:
        if brand.get("website_url"):
            problems.append({
                "problem_type": "website_not_audited",
                "problem": "有官网 URL 但从未执行官网诊断",
                "severity": "medium",
                "evidence": {"website_url": brand["website_url"]},
                "source_module": "website_audit",
                "confidence": 0.9,
                "stats": {},
            })
    elif float(audit_score) < 85:
        problems.append({
            "problem_type": "website_technical_issues",
            "problem": f"官网技术诊断得分偏低 ({float(audit_score):.0f}/100)",
            "severity": "medium" if float(audit_score) >= 60 else "high",
            "evidence": {"audit_score": float(audit_score)},
            "source_module": "website_audit",
            "confidence": 1.0,
            "stats": {"audit_score": float(audit_score)},
        })

    # 5. AI 回答中品牌提及不足
    ai = snapshot.get("ai_visibility")
    if ai is None:
        problems.append({
            "problem_type": "ai_not_tested",
            "problem": "从未执行 AI 可见性测试",
            "severity": "high",
            "evidence": {},
            "source_module": "ai_visibility",
            "confidence": 1.0,
            "stats": {},
        })
    else:
        mention_rate = ai.get("mention_rate")
        if mention_rate is not None and float(mention_rate) < 0.8:
            problems.append({
                "problem_type": "ai_brand_not_mentioned",
                "problem": f"AI 测试中品牌提及率不足 ({float(mention_rate):.0%} < 80%)",
                "severity": "high",
                "evidence": {"mention_rate": float(mention_rate), "metrics": ai},
                "source_module": "ai_visibility",
                "confidence": 0.95,
                "stats": {"mention_rate": float(mention_rate)},
            })
        recommend_rate = ai.get("recommend_rate")
        if recommend_rate is not None and float(recommend_rate) < 0.3:
            problems.append({
                "problem_type": "ai_brand_not_recommended",
                "problem": f"AI 推荐率不足 ({float(recommend_rate):.0%} < 30%)",
                "severity": "high",
                "evidence": {"recommend_rate": float(recommend_rate)},
                "source_module": "ai_visibility",
                "confidence": 0.9,
                "stats": {"recommend_rate": float(recommend_rate)},
            })

    # 8. 品牌第三方信源不足
    if snapshot["authority"] < 3:
        problems.append({
            "problem_type": "authority_source_low",
            "problem": f"第三方信源数量不足（{snapshot['authority']} < 3）",
            "severity": "medium",
            "evidence": {"source_count": snapshot["authority"]},
            "source_module": "authority",
            "confidence": 0.9,
            "stats": {"authority_sources": snapshot["authority"]},
        })

    # 9. GEO 内容覆盖不足
    geo = snapshot.get("geo_content", {})
    clusters = snapshot.get("content_clusters", [])
    low_clusters = [c for c in clusters if c["coverage"] < 50]
    if low_clusters:
        problems.append({
            "problem_type": "geo_content_coverage_low",
            "problem": f"{len(low_clusters)} 个集群覆盖率低于 50%",
            "severity": "medium",
            "evidence": {"low_clusters": low_clusters},
            "source_module": "geo_content",
            "confidence": 0.9,
            "stats": {"cluster_count": len(clusters), "low_count": len(low_clusters)},
        })
    if geo.get("topics", 0) > 0 and geo.get("published", 0) == 0:
        problems.append({
            "problem_type": "geo_content_not_published",
            "problem": f"有 {geo['topics']} 个选题但无已发布内容",
            "severity": "high",
            "evidence": {"topics": geo["topics"], "published": 0},
            "source_module": "geo_content",
            "confidence": 1.0,
            "stats": geo,
        })

    # 10. 知识库缺口
    knowledge = snapshot.get("knowledge", {})
    if knowledge.get("total_docs", 0) == 0 or knowledge.get("ready_docs", 0) == 0:
        problems.append({
            "problem_type": "knowledge_empty",
            "problem": "知识库为空，AI 搜索无品牌事实可引用",
            "severity": "high",
            "evidence": {"facts": snapshot["facts"], "knowledge": knowledge},
            "source_module": "knowledge",
            "confidence": 1.0,
            "stats": {"facts": snapshot["facts"], "docs": knowledge.get("total_docs", 0)},
        })

    # 12. 竞品数量不足
    if snapshot["competitors"] == 0:
        problems.append({
            "problem_type": "competitor_missing",
            "problem": "未建立竞品档案，缺少差异化基准",
            "severity": "medium",
            "evidence": {},
            "source_module": "competitor",
            "confidence": 0.9,
            "stats": {"competitor_count": 0},
        })

    return problems


def calculate_health_score(problems: list[dict], snapshot: dict) -> tuple[float, dict]:
    """计算健康度综合分 0-100，各模块子分。"""
    module_scores: dict[str, float] = {}
    # brand_knowledge
    brand_knowledge = 100.0
    if snapshot["facts"] == 0:
        brand_knowledge -= 50
    if snapshot.get("knowledge", {}).get("ready_docs", 0) == 0:
        brand_knowledge -= 40
    module_scores["brand_knowledge_score"] = max(0, brand_knowledge)

    # website
    ws = snapshot.get("website_audit")
    module_scores["website_score"] = float(ws) if ws is not None else 40.0

    # ai_visibility
    ai = snapshot.get("ai_visibility")
    if ai and ai.get("mention_rate") is not None:
        module_scores["ai_visibility_score"] = float(ai["mention_rate"]) * 100
    else:
        module_scores["ai_visibility_score"] = 30.0

    # geo_content
    geo = snapshot.get("geo_content", {})
    geo_score = 30.0
    if geo.get("topics", 0) > 0:
        geo_score = min(100, 30 + geo.get("assets", 0) * 5 + geo.get("published", 0) * 10)
    module_scores["geo_content_score"] = geo_score

    # authority
    auth = snapshot.get("authority", 0)
    module_scores["authority_score"] = min(100, auth * 20)

    # execution (tasks) — 简单估算
    module_scores["execution_score"] = 60.0  # 基线

    weights = {"brand_knowledge_score": 0.2, "website_score": 0.15, "ai_visibility_score": 0.25,
               "geo_content_score": 0.2, "authority_score": 0.1, "execution_score": 0.1}
    overall = sum(module_scores.get(k, 0) * w for k, w in weights.items())
    return round(overall, 2), {k: round(v, 2) for k, v in module_scores.items()}


def run_diagnosis(brand_id: str, *, persist: bool = True, trigger: str = "manual") -> dict:
    """执行诊断并可选持久化。"""
    brand_uuid = uuid.UUID(brand_id)
    with SessionLocal() as db:
        brand = db.get(Brand, brand_uuid)
        if not brand:
            raise FileNotFoundError(f"品牌不存在: {brand_id}")

        snapshot = _collect_snapshot(brand_uuid, db)
        problems = _diagnose(snapshot, brand_uuid, db)
        from app.growth.opportunity import discover_opportunities
        opportunities = discover_opportunities(brand_uuid, snapshot, problems, db)
        health_score, module_scores = calculate_health_score(problems, snapshot)

        result = {
            "brand_id": brand_id,
            "trigger": trigger,
            "snapshot": snapshot,
            "problems": problems,
            "opportunities": opportunities,
            "health_score": health_score,
            "module_scores": module_scores,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

        if persist:
            from app.models import GrowthDiagnosis
            diag = GrowthDiagnosis(
                brand_id=brand_uuid, trigger=trigger, snapshot=snapshot,
                problems=problems, opportunities=opportunities,
                health_score=health_score, module_scores=module_scores,
            )
            db.add(diag)
            db.commit()
            db.refresh(diag)
            result["diagnosis_id"] = str(diag.id)

        return result
