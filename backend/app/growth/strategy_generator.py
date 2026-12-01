"""增长策略生成器。

从诊断 problems + 机会 opportunities 推导出 8 类策略：
A. 品牌基础建设
B. 官网技术优化
C. 品牌知识完善
D. GEO 内容建设
E. 第三方信源建设
F. 竞品差异化
G. AI 可见性优化
H. 内容更新和维护

不承诺任何操作一定提高 AI 推荐率。每条策略带风险与限制。
"""
from __future__ import annotations

import uuid

from app.db.session import SessionLocal
from app.models import GrowthStrategy

# A-H 每类策略的模板（结构化，不依赖 LLM）
STRATEGY_TEMPLATES: list[dict] = [
    {
        "category": "A",
        "title": "品牌基础建设",
        "description": "补齐品牌档案的基础字段：行业、定位、目标用户、关键词",
        "matches": ["brand_info_incomplete"],
        "default_priority": 5,
        "default_workload": "low",
        "default_estimated_days": 1,
        "modules": ["brand_profile", "knowledge"],
        "risks": ["不涉及 AI 搜索算法本身，只影响品牌信息基础质量"],
    },
    {
        "category": "B",
        "title": "官网技术优化",
        "description": "修复官网诊断发现的技术问题，配置 AI 爬虫可访问的结构化数据",
        "matches": ["website_technical_issues", "website_not_audited"],
        "default_priority": 4,
        "default_workload": "high",
        "default_estimated_days": 14,
        "modules": ["website_audit", "authority"],
        "risks": ["修改官网需要人工操作", "AI 爬虫索引更新有延迟（通常数天）", "不同 AI 爬虫行为不同"],
    },
    {
        "category": "C",
        "title": "品牌知识完善",
        "description": "补齐品牌事实库和知识库文档，让 AI 搜索有可信品牌事实可引用",
        "matches": ["knowledge_empty"],
        "default_priority": 5,
        "default_workload": "medium",
        "default_estimated_days": 7,
        "modules": ["knowledge", "brand_profile", "content"],
        "risks": ["知识库更新后 AI 模型需要重新索引", "知识过期风险 — 事实变更需要同步更新"],
    },
    {
        "category": "D",
        "title": "GEO 内容建设",
        "description": "为低覆盖率的主题集群生成 GEO 内容，重点覆盖未发布的选题",
        "matches": ["geo_content_coverage_low", "geo_content_not_published"],
        "default_priority": 5,
        "default_workload": "medium",
        "default_estimated_days": 14,
        "modules": ["geo_content", "content_strategy"],
        "risks": ["内容发布后需要数天才能被 AI 爬虫索引", "内容质量不达 AI 引用标准的风险"],
    },
    {
        "category": "E",
        "title": "第三方信源建设",
        "description": "建立品牌在第三方公开平台上的权威信号（维基类、行业目录、媒体提及）",
        "matches": ["authority_source_low"],
        "default_priority": 3,
        "default_workload": "high",
        "default_estimated_days": 30,
        "modules": ["authority", "content"],
        "risks": ["第三方平台审核/收录不受品牌控制", "SEO/权威信号对 AI 搜索的直接影响尚不确定"],
    },
    {
        "category": "F",
        "title": "竞品差异化",
        "description": "对比竞品公开内容，找到品牌差异化表达点，避免同质化",
        "matches": ["competitor_missing", "competitor_content_gap"],
        "default_priority": 3,
        "default_workload": "medium",
        "default_estimated_days": 14,
        "modules": ["competitor", "content_strategy"],
        "risks": ["过度关注竞品容易丢失品牌独特定位", "竞品信息可能不完整或已过时"],
    },
    {
        "category": "G",
        "title": "AI 可见性优化",
        "description": "针对 AI 测试中品牌提及不足/推荐率低的问题，从知识+内容+官网三方面提升",
        "matches": ["ai_not_mentioned", "ai_brand_not_mentioned", "ai_brand_not_recommended", "ai_not_tested"],
        "default_priority": 5,
        "default_workload": "high",
        "default_estimated_days": 30,
        "modules": ["ai_visibility", "knowledge", "geo_content", "website_audit"],
        "risks": [
            "**重要：不能承诺某项操作一定提高 AI 推荐率**",
            "AI 搜索行为由多个不可控因素决定（模型版本、上下文、竞争对手、时效性）",
            "短期波动不代表长期趋势，需要持续复测",
        ],
    },
    {
        "category": "H",
        "title": "内容更新和维护",
        "description": "建立定期内容更新机制：复查已发布内容是否过旧，补全新出现的用户问题",
        "matches": [],  # 非问题触发，而是机会触发
        "default_priority": 3,
        "default_workload": "low",
        "default_estimated_days": 7,
        "modules": ["geo_content", "content_strategy"],
        "risks": ["内容更新不频繁不会有负效果，但过于频繁可能稀释权重"],
    },
]


def generate_strategies(
    brand_id: str,
    problems: list[dict],
    opportunities: list[dict],
    *,
    diagnosis_id: str | None = None,
    persist: bool = True,
) -> list[dict]:
    """基于 problems + opportunities 生成 8 类策略草案。"""
    matched_types = {p.get("problem_type") for p in problems}
    strategy_drafts: list[dict] = []

    for tmpl in STRATEGY_TEMPLATES:
        # H 是常规维护策略，总是建议
        if tmpl["category"] == "H":
            matches = []
        else:
            matches = [m for m in tmpl["matches"] if m in matched_types]

        if not matches and tmpl["category"] != "H":
            continue

        # 收集证据
        related_problems = [p for p in problems if p.get("problem_type") in (matches if matches else [])]
        related_opportunities = [
            o for o in opportunities
            if any(kw in o.get("opportunity_type", "") for kw in tmpl["modules"])
            or tmpl["category"] == "H"
        ]

        current_problem = related_problems[0]["problem"] if related_problems else "暂无特定问题，建议预防性维护"
        execution_method = [
            f"1. 汇总 {tmpl['modules']} 模块最新数据",
            f"2. 按 {tmpl['title']} 方向生成增长任务",
            f"3. 执行后复测关键指标",
        ]
        verification_metrics = [
            f"{m} 模块关键指标变化" for m in tmpl["modules"]
        ] + ["复测前对比测试数据"]

        draft = {
            "category": tmpl["category"],
            "title": tmpl["title"],
            "description": tmpl["description"],
            "current_problem": current_problem,
            "evidence": {
                "matched_problem_types": matches,
                "related_problems_count": len(related_problems),
                "related_opportunities_count": len(related_opportunities),
            },
            "optimization_goal": f"完成「{tmpl['title']}」，改善上述问题",
            "execution_method": execution_method,
            "involved_modules": tmpl["modules"],
            "workload": tmpl["default_workload"],
            "priority": tmpl["default_priority"],
            "estimated_completion_days": tmpl["default_estimated_days"],
            "verification_metrics": verification_metrics,
            "risks_and_limits": tmpl["risks"],
        }
        strategy_drafts.append(draft)

    if persist:
        _persist(brand_id, strategy_drafts, diagnosis_id)

    return strategy_drafts


def _persist(brand_id: str, drafts: list[dict], diagnosis_id: str | None):
    brand_uuid = uuid.UUID(brand_id)
    diag_uuid = uuid.UUID(diagnosis_id) if diagnosis_id else None
    with SessionLocal() as db:
        # 幂等：删旧策略
        db.execute(
            GrowthStrategy.__table__.delete().where(GrowthStrategy.brand_id == brand_uuid)
        )
        db.commit()
        for d in drafts:
            db.add(GrowthStrategy(
                brand_id=brand_uuid, diagnosis_id=diag_uuid,
                category=d["category"], title=d["title"], description=d["description"],
                current_problem=d["current_problem"], evidence=d["evidence"],
                optimization_goal=d["optimization_goal"], execution_method=d["execution_method"],
                involved_modules=d["involved_modules"], workload=d["workload"],
                priority=d["priority"], estimated_completion_days=d["estimated_completion_days"],
                verification_metrics=d["verification_metrics"], risks_and_limits=d["risks_and_limits"],
            ))
        db.commit()
