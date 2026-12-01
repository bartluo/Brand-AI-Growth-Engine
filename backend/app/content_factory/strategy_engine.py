"""品牌内容策略引擎。

从品牌定位、产品信息、目标用户和关键词推导出 10 类内容方向：
1. 品牌认知 — 让用户知道品牌是什么
2. 产品认知 — 让用户知道产品有什么能力
3. 行业教育 — 教育用户关于 GEO/AI 可见性等基础
4. 用户问题解决 — 解决用户遇到的具体问题
5. 应用场景 — 不同团队/角色如何使用
6. 产品对比 — 与竞品的客观对比
7. 购买决策 — 帮助用户做采购决策
8. 使用教程 — 具体功能的使用步骤
9. 专业知识 — 行业深度知识
10. 品牌可信度 — 建立权威和信任

所有推导都返回证据（来自哪个字段、命中哪些关键词），方便解释。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from app.content_factory.intent_recognizer import recognize_intent
from app.db.session import SessionLocal
from app.models import (
    Brand,
    ContentAsset,
    ContentStrategy,
    ContentTopic,
    Product,
)

# 10 类方向的标准配置
DIRECTION_CONFIG: list[dict] = [
    {
        "direction": "brand_awareness",
        "title": "品牌认知",
        "description": "让用户在 AI 搜索中认识品牌是什么、解决什么问题、核心价值是什么",
        "match_hints": ["品牌", "是什么", "介绍", "定位", "核心价值"],
        "target_funnel": "awareness",
        "default_priority": 4,
    },
    {
        "direction": "product_awareness",
        "title": "产品认知",
        "description": "让用户知道产品有哪些核心功能、能力模块、数据流程",
        "match_hints": ["功能", "能力", "模块", "工作流", "功能清单"],
        "target_funnel": "awareness",
        "default_priority": 5,
    },
    {
        "direction": "industry_education",
        "title": "行业教育",
        "description": "教育目标用户理解 GEO/AI 可见性/生成式搜索等基础概念",
        "match_hints": ["什么是", "GEO", "AI可见性", "生成式搜索", "行业"],
        "target_funnel": "awareness",
        "default_priority": 4,
    },
    {
        "direction": "problem_solution",
        "title": "用户问题解决",
        "description": "针对用户在 AI 搜索中遇到的具体问题给出解决方案",
        "match_hints": ["怎么办", "没有品牌", "错误信息", "没被推荐", "问题"],
        "target_funnel": "consideration",
        "default_priority": 5,
    },
    {
        "direction": "use_case",
        "title": "应用场景",
        "description": "不同角色和场景如何使用品牌产品完成具体任务",
        "match_hints": ["场景", "谁用", "市场团队", "增长团队", "入门"],
        "target_funnel": "consideration",
        "default_priority": 4,
    },
    {
        "direction": "comparison",
        "title": "产品对比",
        "description": "与竞品的客观对比，说明差异和适用边界",
        "match_hints": ["对比", "vs", "区别", "不同", "竞品"],
        "target_funnel": "consideration",
        "default_priority": 3,
    },
    {
        "direction": "purchase_decision",
        "title": "购买决策",
        "description": "帮助采购者做决策的内容：定价、ROI、选型建议",
        "match_hints": ["购买", "价格", "选型", "评估", "决策", "预算"],
        "target_funnel": "decision",
        "default_priority": 4,
    },
    {
        "direction": "tutorial",
        "title": "使用教程",
        "description": "产品功能的具体使用步骤、配置指南、最佳实践",
        "match_hints": ["教程", "步骤", "配置", "如何用", "操作指南"],
        "target_funnel": "decision",
        "default_priority": 4,
    },
    {
        "direction": "expertise",
        "title": "专业知识",
        "description": "行业深度内容、方法论、框架和原创观点",
        "match_hints": ["方法", "框架", "指标", "方法论", "深度"],
        "target_funnel": "awareness",
        "default_priority": 3,
    },
    {
        "direction": "credibility",
        "title": "品牌可信度",
        "description": "建立品牌在 AI 搜索领域的权威、合规和可信任形象",
        "match_hints": ["合规", "安全", "数据来源", "真实性", "案例"],
        "target_funnel": "consideration",
        "default_priority": 3,
    },
]


def _extract_brand_facts(brand: Brand, products: list[Product]) -> dict:
    """从 Brand/Product 对象提取用于策略推导的事实。"""
    product_names = [p.name for p in products]
    product_keywords: list[str] = []
    for p in products:
        if isinstance(p.core_features, list):
            product_keywords.extend(p.core_features)
        if isinstance(p.advantages, list):
            product_keywords.extend(p.advantages)
    brand_keywords = list(brand.keywords or [])
    if brand.positioning:
        brand_keywords.append(brand.positioning)
    return {
        "brand_name": brand.name,
        "brand_name_en": brand.name_en or "",
        "brand_industry": brand.industry or "",
        "brand_description": brand.description or "",
        "brand_positioning": brand.positioning or "",
        "brand_target_users": brand.target_users or "",
        "brand_keywords": brand_keywords,
        "product_names": product_names,
        "product_keywords": list(dict.fromkeys(product_keywords)),  # 去重保序
    }


def _score_direction(
    direction_cfg: dict,
    facts: dict,
    existing_topics: list[ContentTopic],
) -> dict:
    """为单个方向打分，返回策略草案。"""
    evidence: list[str] = []
    score = 0

    # 1. 匹配品牌关键词 → +30
    brand_kws = set(facts["brand_keywords"])
    for hint in direction_cfg["match_hints"]:
        if hint in brand_kws:
            score += 30
            evidence.append(f"品牌关键词命中 '{hint}'")

    # 2. 产品功能/优势关键词 → +25
    product_kws = set(facts["product_keywords"])
    matched_product = [k for k in direction_cfg["match_hints"] if k in product_kws]
    if matched_product:
        score += 25
        evidence.append(f"产品关键词命中: {matched_product[:3]}")

    # 3. 品牌描述包含 → +20
    desc_hits = [h for h in direction_cfg["match_hints"] if h in facts["brand_description"]]
    if desc_hits:
        score += 20
        evidence.append(f"品牌描述命中: {desc_hits[:3]}")

    # 4. 已有 topic 数量（反推缺口）
    existing_count = sum(
        1 for t in existing_topics
        if direction_cfg["direction"] in (t.cluster or "") or any(h in (t.title + t.target_question) for h in direction_cfg["match_hints"])
    )
    if existing_count == 0:
        evidence.append("该方向暂无规划主题（新增缺口）")
    else:
        evidence.append(f"已有 {existing_count} 个相关主题")

    # 5. 产品数 → 产品认知方向需要更多内容
    if direction_cfg["direction"] == "product_awareness":
        score += min(20, len(facts["product_names"]) * 5)
        evidence.append(f"产品数 {len(facts['product_names'])} → 需要多个产品认知内容")

    score = min(100, score + 30)  # 基础 30 分保证每个方向都有策略

    return {
        "direction": direction_cfg["direction"],
        "title": direction_cfg["title"],
        "description": direction_cfg["description"],
        "match_hints": direction_cfg["match_hints"],
        "target_funnel": direction_cfg["target_funnel"],
        "score": score,
        "priority": direction_cfg["default_priority"],
        "evidence": evidence,
        "existing_topic_count": existing_count,
    }


def analyze_brand_strategy(brand_id: str) -> list[dict]:
    """对品牌执行策略推导，返回 10 类方向的草案（不写入 DB）。"""
    with SessionLocal() as db:
        brand = db.get(Brand, brand_id)
        if not brand:
            raise FileNotFoundError(f"品牌不存在: {brand_id}")
        products = db.execute(
            select(Product).where(Product.brand_id == brand_id)
        ).scalars().all()
        existing_topics = db.execute(
            select(ContentTopic).where(ContentTopic.brand_id == brand_id)
        ).scalars().all()

        facts = _extract_brand_facts(brand, list(products))

    results = []
    for cfg in DIRECTION_CONFIG:
        results.append(_score_direction(cfg, facts, list(existing_topics)))

    # 按 score 降序
    results.sort(key=lambda r: r["score"], reverse=True)
    return results


def persist_brand_strategy(brand_id: str) -> list[ContentStrategy]:
    """推导并保存策略到 DB（幂等：先删旧策略再写新）。"""
    import uuid as _uuid

    with SessionLocal() as db:
        # 先清旧策略
        db.execute(
            ContentStrategy.__table__.delete().where(ContentStrategy.brand_id == _uuid.UUID(brand_id))
        )
        db.commit()

        drafts = analyze_brand_strategy(brand_id)
        strategies: list[ContentStrategy] = []
        for d in drafts:
            status = "covered" if d["existing_topic_count"] >= 2 else ("gap" if d["existing_topic_count"] == 0 else "active")
            coverage = min(100, d["existing_topic_count"] * 25)
            strategy = ContentStrategy(
                brand_id=_uuid.UUID(brand_id),
                direction=d["direction"],
                title=d["title"],
                description=d["description"],
                source="brand_profile",
                target_audiences=[],
                keywords=d["match_hints"],
                priority=d["priority"],
                status=status,
                coverage=coverage,
                related_topic_ids=[],
                evidence={
                    "derived_at": datetime.now(timezone.utc).isoformat(),
                    "score": d["score"],
                    "evidence_lines": d["evidence"],
                },
            )
            db.add(strategy)
            strategies.append(strategy)
        db.commit()
        for s in strategies:
            db.refresh(s)
        return strategies
