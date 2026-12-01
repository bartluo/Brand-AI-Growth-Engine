"""优化建议引擎。

综合以下模块的数据，生成具体可执行的内容优化建议：
1. AI 测试结果（AITestResult — AI 回答中品牌提及/推荐情况）
2. 官网诊断（WebsiteAudit — 爬虫可见性 / 结构化数据）
3. 内容质量评分（ContentAsset.quality_scores）
4. 知识库缺口（BrandFact / KnowledgeDocument 缺失）
5. 集群覆盖率（ContentCluster.coverage_score）
6. 已有内容重复度（duplicate_similarity）

每项建议包含：问题 / 证据 / 修改方向 / 优先级 / 预期结果 / 验证方式
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import (
    AITestResult,
    BrandFact,
    ContentAsset,
    ContentCluster,
    ContentStrategy,
    KnowledgeDocument,
    WebsiteAudit,
)


def _collect_ai_test_insights(brand_id: str, db) -> list[dict]:
    """从 AI 测试结果收集品牌提及问题。"""
    results = db.execute(
        select(AITestResult).where(AITestResult.brand_id == brand_id)
        .order_by(AITestResult.created_at.desc()).limit(200)
    ).scalars().all()

    insights: list[dict] = []
    if not results:
        return [{
            "module": "ai_test",
            "status": "NO_DATA",
            "suggestion": "尚未执行 AI 测试，先建立测试问题集并运行首轮测试",
            "priority": "high",
        }]

    # 统计
    not_mentioned = sum(1 for r in results if not r.mentioned)
    low_visibility = sum(1 for r in results if (r.recommendation_level or 0) in (0, 1, 2))
    total = len(results)

    if not_mentioned > total * 0.3:
        insights.append({
            "module": "ai_test",
            "problem": f"{not_mentioned}/{total} 次 AI 测试中品牌未被提及（{(not_mentioned/total*100):.0f}%）",
            "evidence": {"not_mentioned": not_mentioned, "total": total},
            "fix_direction": "检查品牌知识库是否完整覆盖核心问题；补充 FAQ 类内容；优化官网结构化数据",
            "priority": "high",
            "expected_outcome": "未提及率降至 < 20%",
            "validation": "重新运行 AI 测试并对比 L1-L5 指标",
        })
    if low_visibility > total * 0.3:
        insights.append({
            "module": "ai_test",
            "problem": f"{low_visibility}/{total} 次测试品牌推荐等级 ≤ L2（未正向推荐）",
            "evidence": {"low_visibility": low_visibility, "total": total},
            "fix_direction": "在高意图问题上增加品牌正面引用；让内容策略引擎针对低可见问题补充内容",
            "priority": "high",
            "expected_outcome": "L3+ 推荐等级比例提升至 50%+",
            "validation": "复测对比",
        })
    return insights


def _collect_website_audit_insights(brand_id: str, db) -> list[dict]:
    """从官网诊断收集技术问题。"""
    audits = db.execute(
        select(WebsiteAudit).where(WebsiteAudit.brand_id == brand_id)
        .order_by(WebsiteAudit.created_at.desc()).limit(1)
    ).scalars().all()

    insights: list[dict] = []
    if not audits:
        return [{
            "module": "website_audit",
            "status": "NO_DATA",
            "suggestion": "尚未执行官网诊断，先跑一次 AI 爬虫可见性检查",
            "priority": "high",
        }]

    audit = audits[0]
    meta = audit.audit_data or {}

    if not meta.get("robots_txt"):
        insights.append({
            "module": "website_audit",
            "problem": "未检测到 AI 爬虫相关 robots.txt 配置",
            "evidence": {"robots_txt": False},
            "fix_direction": "添加 GPTBot / PerplexityBot 等 AI 爬虫的 Allow 规则",
            "priority": "medium",
            "expected_outcome": "AI 爬虫可访问主要页面",
            "validation": "重新诊断后 robots_txt 检测通过",
        })
    if not meta.get("schema_org"):
        insights.append({
            "module": "website_audit",
            "problem": "官网缺少 Schema.org 结构化数据",
            "evidence": {"schema_org": False},
            "fix_direction": "添加 Organization + Product + FAQPage 的 JSON-LD",
            "priority": "medium",
            "expected_outcome": "AI 理解品牌/产品信息的准确性提升",
            "validation": "Google Rich Results Test + 重新诊断",
        })
    return insights


def _collect_quality_insights(brand_id: str, db) -> list[dict]:
    """从内容质量评分收集低分问题。"""
    assets = db.execute(
        select(ContentAsset).where(
            ContentAsset.brand_id == brand_id,
            ContentAsset.status.in_(["draft", "reviewing", "approved", "published"]),
        )
    ).scalars().all()

    insights: list[dict] = []
    if not assets:
        return [{
            "module": "content_quality",
            "status": "NO_DATA",
            "suggestion": "尚未生成任何内容资产，先跑一遍内容生产流程",
            "priority": "high",
        }]

    # 找各类低分资产
    dim_warnings: dict[str, list] = {}
    for a in assets:
        scores = (a.quality_scores or {}).get("categories", {})
        for dim_name, dim_data in scores.items():
            if isinstance(dim_data, dict) and dim_data.get("score", 100) < 60:
                dim_warnings.setdefault(dim_name, []).append({
                    "asset_id": str(a.id),
                    "title": a.title,
                    "score": dim_data["score"],
                    "reason": dim_data.get("rule", ""),
                })

    dim_labels = {
        "information_accuracy": "事实准确性",
        "completeness": "内容完整性",
        "original_value": "原创价值",
        "user_value": "用户价值",
        "structure_clarity": "结构清晰度",
        "search_intent_match": "搜索意图匹配度",
        "source_credibility": "来源可信度",
    }
    for dim, items in dim_warnings.items():
        if len(items) >= 3:
            insights.append({
                "module": "content_quality",
                "problem": f"{dim_labels.get(dim, dim)} 维度有 {len(items)} 篇内容 < 60 分",
                "evidence": {"dimension": dim, "examples": items[:3]},
                "fix_direction": f"提升该维度的内容生产标准；强化质量评分反馈",
                "priority": "medium" if len(items) < 5 else "high",
                "expected_outcome": f"该维度平均分升至 70+",
                "validation": "重新评分 + 复测",
            })
    return insights


def _collect_knowledge_insights(brand_id: str, db) -> list[dict]:
    """知识库缺口。"""
    facts = db.execute(
        select(BrandFact).where(BrandFact.brand_id == brand_id)
    ).scalars().all()
    docs = db.execute(
        select(KnowledgeDocument).where(KnowledgeDocument.brand_id == brand_id)
    ).scalars().all()

    insights: list[dict] = []
    if not facts:
        insights.append({
            "module": "knowledge_gap",
            "problem": "品牌事实库为空",
            "evidence": {"fact_count": 0},
            "fix_direction": "导入品牌定位 / 产品参数 / 核心价值等基础事实",
            "priority": "high",
            "expected_outcome": "至少 10 条品牌事实",
            "validation": "事实库列表确认",
        })
    if not docs:
        insights.append({
            "module": "knowledge_gap",
            "problem": "知识库文档为空",
            "evidence": {"doc_count": 0},
            "fix_direction": "导入官网关于我们 / 产品介绍 / FAQ 等页面作为知识文档",
            "priority": "high",
            "expected_outcome": "至少 5 篇知识文档",
            "validation": "知识文档列表确认",
        })
    return insights


def _collect_cluster_insights(brand_id: str, db) -> list[dict]:
    """集群覆盖率低 → 建议补充内容。"""
    clusters = db.execute(
        select(ContentCluster).where(ContentCluster.brand_id == brand_id)
    ).scalars().all()

    insights: list[dict] = []
    low_coverage = [c for c in clusters if c.coverage_score < 50 and c.topic_count > 0]
    if low_coverage:
        for c in low_coverage:
            insights.append({
                "module": "cluster_coverage",
                "problem": f"'{c.name}' 覆盖率仅 {c.coverage_score}%（{c.covered_count}/{c.topic_count}）",
                "evidence": {
                    "cluster_type": c.cluster_type,
                    "coverage": c.coverage_score,
                    "covered": c.covered_count,
                    "total": c.topic_count,
                    "gaps": c.gaps[:3] if c.gaps else [],
                },
                "fix_direction": f"为该集群的 {c.topic_count - c.covered_count} 个未覆盖主题生成内容",
                "priority": "medium" if c.coverage_score > 20 else "high",
                "expected_outcome": f"'{c.name}' 覆盖率 ≥ 80%",
                "validation": "重新运行集群分析",
            })
    return insights


def generate_optimizations(brand_id: str) -> dict:
    """综合所有模块，输出结构化优化建议清单。"""
    with SessionLocal() as db:
        all_insights = []
        all_insights.extend(_collect_ai_test_insights(brand_id, db))
        all_insights.extend(_collect_website_audit_insights(brand_id, db))
        all_insights.extend(_collect_quality_insights(brand_id, db))
        all_insights.extend(_collect_knowledge_insights(brand_id, db))
        all_insights.extend(_collect_cluster_insights(brand_id, db))

    # 按优先级排序
    priority_order = {"high": 0, "medium": 1, "low": 2}
    all_insights.sort(key=lambda x: priority_order.get(x.get("priority", "low"), 9))

    # 分组统计
    by_module: dict[str, int] = {}
    for item in all_insights:
        mod = item.get("module", "unknown")
        by_module[mod] = by_module.get(mod, 0) + 1

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_suggestions": len(all_insights),
        "by_module": by_module,
        "suggestions": all_insights,
    }


def build_content_performance_record(
    *,
    asset_id: str,
    brand_id: str,
    platform: str,
    url: str | None = None,
    platform_version_id: str | None = None,
) -> dict:
    """构建效果追踪记录（外部数据不可得时标记 NOT_FETCHED）。"""
    return {
        "asset_id": asset_id,
        "platform_version_id": platform_version_id,
        "brand_id": brand_id,
        "platform": platform,
        "url": url,
        "published_at": None,
        "access_data": {},
        "access_data_status": "NOT_FETCHED",
        "ai_test_summary": {},
        "ai_test_status": "NOT_FETCHED",
        "page_status": "unknown",
        "update_records": [],
    }
