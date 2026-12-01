"""增长机会识别引擎。

在诊断的"问题"基础上，识别可行动的增长机会：
- 尚未覆盖的用户问题（QueryQuestion 不在 ContentTopic 中）
- 未覆盖的搜索意图（ContentTopic.search_intent 分布不均）
- 尚未建设的主题集群
- 缺少的产品知识页面
- 缺少的品牌信源
- 竞品已有而品牌缺少的公开内容
- AI 回答中出现的品牌信息缺口
- 可优化的官网页面

每个机会带：opportunity_type / opportunity / basis / confidence_estimate / uncertainty_note。
不编造确定性，必须说明依据和不确定性。
"""
from __future__ import annotations

import uuid

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.models import (
    AITestResult,
    Competitor,
    ContentAsset,
    ContentCluster,
    ContentTopic,
    Product,
    QueryQuestion,
)


def discover_opportunities(brand_uuid, snapshot: dict, problems: list[dict], db) -> list[dict]:
    """从品牌数据 + 已识别问题中发现机会。"""
    opportunities: list[dict] = []

    # 1. 尚未覆盖的用户问题
    questions = db.execute(
        select(QueryQuestion).where(QueryQuestion.brand_id == brand_uuid)
    ).scalars().all()
    topics = db.execute(
        select(ContentTopic).where(ContentTopic.brand_id == brand_uuid)
    ).scalars().all()
    topic_questions = {t.target_question for t in topics}

    uncovered_q = [q for q in questions if q.question_text not in topic_questions]
    if uncovered_q:
        opportunities.append({
            "opportunity_type": "uncovered_user_questions",
            "opportunity": f"{len(uncovered_q)} 个用户测试问题尚未转化为内容选题",
            "basis": f"QueryQuestion 共 {len(questions)} 个，ContentTopic 覆盖 {len(questions) - len(uncovered_q)} 个",
            "confidence_estimate": 0.85,
            "uncertainty_note": "部分未覆盖问题可能已有相关但措辞不同的选题，需人工确认映射",
            "detail": [{"question": q.question_text, "language": q.language} for q in uncovered_q[:5]],
        })

    # 2. 未覆盖的搜索意图
    intent_counts: dict[str, int] = {}
    for t in topics:
        intent_counts[t.search_intent] = intent_counts.get(t.search_intent, 0) + 1
    missing_intents = [i for i in ["transactional", "comparison", "navigational"] if intent_counts.get(i, 0) == 0]
    if missing_intents and topics:
        opportunities.append({
            "opportunity_type": "uncovered_intents",
            "opportunity": f"缺少搜索意图类型: {', '.join(missing_intents)}",
            "basis": f"现有 topic 分布: {intent_counts}",
            "confidence_estimate": 0.8,
            "uncertainty_note": "需结合品牌所处漏斗阶段判断是否真的需要 transactional/navigational 内容",
        })

    # 3. 尚未建设的主题集群
    clusters = db.execute(
        select(ContentCluster).where(ContentCluster.brand_id == brand_uuid)
    ).scalars().all()
    existing_cluster_types = {c.cluster_type for c in clusters}
    all_cluster_types = {"core", "supporting", "long_tail", "product_related", "scenario_related", "decision"}
    missing_clusters = all_cluster_types - existing_cluster_types
    if missing_clusters:
        opportunities.append({
            "opportunity_type": "missing_clusters",
            "opportunity": f"尚未建设集群类型: {', '.join(missing_clusters)}",
            "basis": f"6 类集群中 {len(existing_cluster_types)} 类已有数据",
            "confidence_estimate": 0.7,
            "uncertainty_note": "集群分类是启发式规则，实际可能有跨类型内容",
        })

    # 4. 缺少的产品知识页面
    products = db.execute(
        select(Product).where(Product.brand_id == brand_uuid)
    ).scalars().all()
    products_with_content = set()
    for asset in db.execute(select(ContentAsset).where(ContentAsset.brand_id == brand_uuid)).scalars().all():
        if asset.product_id:
            products_with_content.add(str(asset.product_id))
    missing_product_pages = [p.name for p in products if str(p.id) not in products_with_content]
    if missing_product_pages:
        opportunities.append({
            "opportunity_type": "missing_product_pages",
            "opportunity": f"以下产品缺少专属内容页面: {', '.join(missing_product_pages)}",
            "basis": f"{len(products)} 个产品中 {len(products_with_content)} 个有内容",
            "confidence_estimate": 0.9,
            "uncertainty_note": None,
        })

    # 5. 竞品已有而品牌缺少的公开内容
    comps = db.execute(
        select(Competitor).where(Competitor.brand_id == brand_uuid, Competitor.status == "active")
    ).scalars().all()
    if comps:
        # 简化：用 competitors 的公开内容类型对比品牌
        brand_content_types = {a.content_type for a in db.execute(
            select(ContentAsset).where(ContentAsset.brand_id == brand_uuid)
        ).scalars().all()}
        comp_content_types: set[str] = set()
        for c in comps:
            ct = getattr(c, "content_themes", None)
            if isinstance(ct, list):
                comp_content_types.update(ct)
        missing_comp_types = comp_content_types - brand_content_types
        if missing_comp_types:
            opportunities.append({
                "opportunity_type": "competitor_content_gap",
                "opportunity": f"竞品已有但品牌缺少的内容类型: {', '.join(missing_comp_types)}",
                "basis": f"竞品档案 {len(comps)} 个，品牌内容类型 {len(brand_content_types)} 个",
                "confidence_estimate": 0.6,
                "uncertainty_note": "竞品档案的 content_types 字段可能不完整，且不同品牌内容策略不同，不宜简单追赶",
            })

    # 6. AI 测试中品牌信息缺口（answer_excerpt 里的 NOT_MENTIONED 问题）
    recent_results = db.execute(
        select(AITestResult).where(AITestResult.brand_id == brand_uuid)
        .order_by(AITestResult.created_at.desc()).limit(50)
    ).scalars().all()
    not_mentioned = [r for r in recent_results if not r.mentioned]
    if not_mentioned:
        opportunities.append({
            "opportunity_type": "ai_information_gap",
            "opportunity": f"{len(not_mentioned)} 次 AI 测试中品牌未被提及，存在信息缺口",
            "basis": f"最近 50 次测试中 {len(not_mentioned)} 次 NOT_MENTIONED",
            "confidence_estimate": 0.9,
            "uncertainty_note": "不同 AI 模型/平台的行为差异大，单点模型结果不足以代表整体",
        })

    opportunities.sort(key=lambda o: o.get("confidence_estimate", 0), reverse=True)
    return opportunities
