"""主题集群分析器。

将 ContentTopic 按 6 类集群归类：
1. core — 核心主题（品牌/产品基础定位）
2. supporting — 支撑主题（围绕核心展开的解释/扩展）
3. long_tail — 长尾问题（具体场景、细粒度查询）
4. product_related — 产品关联主题（功能、使用、教程）
5. scenario_related — 场景关联主题（谁用、什么时候用、怎么用）
6. decision — 用户决策主题（对比、评估、购买）

同时计算：
- 每个集群的 topic 总数 / 已覆盖数 / 覆盖率
- 集群内关键词去重和关联
- 内容缺口识别（哪些方向有 topic 但缺 asset，或完全无 topic）
"""
from __future__ import annotations

import uuid as _uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import ContentAsset, ContentCluster, ContentTopic

# 6 类集群的识别规则
CLUSTER_RULES: list[dict] = [
    {
        "cluster_type": "core",
        "name": "核心主题",
        "match_keywords": ["品牌介绍", "产品总览", "是什么", "核心功能", "定位", "品牌认知"],
        "cluster": "品牌认知",
    },
    {
        "cluster_type": "supporting",
        "name": "支撑主题",
        "match_keywords": ["区别", "与SEO", "为什么", "影响", "原理", "方法", "框架"],
        "cluster": "GEO基础",
    },
    {
        "cluster_type": "long_tail",
        "name": "长尾问题",
        "match_keywords": ["怎么设计", "怎么写", "如何配置", "如何判断", "如何验证", "多少"],
        "cluster": "长尾问题",
    },
    {
        "cluster_type": "product_related",
        "name": "产品关联主题",
        "match_keywords": ["SoloAgent 功能", "SoloAgent 使用", "功能清单", "模块", "工作流", "产品教程"],
        "cluster": "产品能力",
    },
    {
        "cluster_type": "scenario_related",
        "name": "场景关联主题",
        "match_keywords": ["场景", "解决方案", "谁用", "市场团队", "增长团队", "入门", "预算", "小团队"],
        "cluster": "应用场景",
    },
    {
        "cluster_type": "decision",
        "name": "决策主题",
        "match_keywords": ["对比", "vs", "评估", "选型", "购买", "价格", "决策", "哪个好", "上线前"],
        "cluster": "购买决策",
    },
]


def _classify_topic(topic: ContentTopic) -> str:
    """将单个 topic 归类到 6 类集群之一，返回 cluster_type。"""
    text = f"{topic.title} {topic.target_question} {' '.join(topic.keywords or [])} {topic.cluster or ''}"
    max_score = 0
    best = "supporting"  # 默认
    for rule in CLUSTER_RULES:
        score = sum(1 for kw in rule["match_keywords"] if kw in text)
        if score > max_score:
            max_score = score
            best = rule["cluster_type"]
    # 已有 cluster 字段映射
    if topic.cluster:
        cluster_map = {
            "品牌认知": "core",
            "产品能力": "product_related",
            "GEO基础": "supporting",
            "知识引擎": "supporting",
            "内容生产": "supporting",
            "官网优化": "product_related",
            "增长方案": "scenario_related",
            "对比内容": "decision",
            "教程内容": "product_related",
            "产品信任": "decision",
        }
        mapped = cluster_map.get(topic.cluster)
        if mapped:
            return mapped
    return best


def analyze_clusters(brand_id: str) -> list[dict]:
    """分析品牌所有 topic 的集群分布（不写 DB）。"""
    with SessionLocal() as db:
        topics = db.execute(
            select(ContentTopic).where(ContentTopic.brand_id == brand_id)
        ).scalars().all()
        assets = db.execute(
            select(ContentAsset).where(
                ContentAsset.brand_id == brand_id,
                ContentAsset.status.in_(["draft", "reviewing", "approved", "published"]),
            )
        ).scalars().all()

    asset_topic_ids = {a.topic_id for a in assets if a.topic_id}
    clusters: dict[str, dict] = {
        rule["cluster_type"]: {
            "cluster_type": rule["cluster_type"],
            "name": rule["name"],
            "description": f"{rule['name']}：{rule['description'] if 'description' in rule else '围绕核心主题展开的内容集群'}",
            "topics": [],
            "covered_topics": 0,
            "uncovered_topics": 0,
            "core_keywords": set(),
            "gaps": [],
        }
        for rule in CLUSTER_RULES
    }

    for t in topics:
        ctype = _classify_topic(t)
        clusters[ctype]["topics"].append({
            "id": str(t.id),
            "title": t.title,
            "cluster_type": ctype,
            "status": t.status,
            "keywords": t.keywords or [],
            "search_intent": t.search_intent,
            "covered": t.id in asset_topic_ids,
        })
        clusters[ctype]["core_keywords"].update(t.keywords or [])
        if t.id in asset_topic_ids:
            clusters[ctype]["covered_topics"] += 1
        else:
            clusters[ctype]["uncovered_topics"] += 1

    results = []
    for ctype, data in clusters.items():
        total = len(data["topics"])
        covered = data["covered_topics"]
        coverage_score = round(covered / max(total, 1) * 100, 1)
        data["coverage_score"] = coverage_score
        data["topic_count"] = total
        data["covered_count"] = covered
        data["core_keywords"] = sorted(data["core_keywords"])
        # 缺口：未覆盖的 topic
        for t in data["topics"]:
            if not t["covered"] and t["status"] in ("planned", "generating"):
                data["gaps"].append({
                    "type": "topic_not_generated",
                    "topic_id": t["id"],
                    "title": t["title"],
                    "reason": f"Topic {t['title']} 已规划但未生成内容资产",
                    "priority": "high",
                })
        results.append(data)

    results.sort(key=lambda r: r["topic_count"], reverse=True)
    return results


def persist_clusters(brand_id: str) -> list[ContentCluster]:
    """分析并保存集群到 DB。"""
    with SessionLocal() as db:
        db.execute(
            ContentCluster.__table__.delete().where(ContentCluster.brand_id == _uuid.UUID(brand_id))
        )
        db.commit()

        analyses = analyze_clusters(brand_id)
        clusters: list[ContentCluster] = []
        for data in analyses:
            cluster = ContentCluster(
                brand_id=_uuid.UUID(brand_id),
                product_id=None,
                cluster_type=data["cluster_type"],
                name=data["name"],
                description=f"{data['name']} 共 {data['topic_count']} 个主题，已覆盖 {data['covered_count']} 个",
                core_keywords=data["core_keywords"],
                topic_count=data["topic_count"],
                covered_count=data["covered_count"],
                coverage_score=int(data["coverage_score"]),
                covered_refs=[t["id"] for t in data["topics"] if t["covered"]],
                gaps=data["gaps"],
            )
            db.add(cluster)
            clusters.append(cluster)
        db.commit()

        # 同时更新 ContentTopic 的 cluster_type / gap_covered
        topics = db.execute(
            select(ContentTopic).where(ContentTopic.brand_id == _uuid.UUID(brand_id))
        ).scalars().all()
        for t in topics:
            t.cluster_type = _classify_topic(t)
            t.gap_covered = 1 if t.id in {g["topic_id"] for d in analyses for g in d["gaps"]} else 0
        db.commit()

        for c in clusters:
            db.refresh(c)
        return clusters


def find_content_gaps(brand_id: str) -> list[dict]:
    """汇总所有集群的内容缺口 + 策略覆盖缺口，返回统一缺口清单。"""
    cluster_gaps = analyze_clusters(brand_id)
    gaps: list[dict] = []
    for c in cluster_gaps:
        for g in c["gaps"]:
            gaps.append({
                "source_cluster": c["cluster_type"],
                "gap_type": g["type"],
                "problem": f"{c['name']}: {g['title']} 尚未生成内容",
                "evidence": {"topic_id": g["topic_id"], "cluster": c["cluster_type"]},
                "priority": "high",
                "fix_direction": f"为 '{g['title']}' 生成内容资产",
                "expected_outcome": f"{c['name']} 覆盖率 +1",
                "validation": "生成后重新运行集群分析",
                "source_modules": ["cluster_analyzer"],
            })
        if c["coverage_score"] < 50 and c["topic_count"] > 0:
            gaps.append({
                "source_cluster": c["cluster_type"],
                "gap_type": "cluster_low_coverage",
                "problem": f"{c['name']} 覆盖率仅 {c['coverage_score']}%（{c['covered_count']}/{c['topic_count']}）",
                "evidence": {"coverage_score": c["coverage_score"], "covered": c["covered_count"], "total": c["topic_count"]},
                "priority": "medium",
                "fix_direction": f"补齐 {c['topic_count'] - c['covered_count']} 个主题的内容",
                "expected_outcome": f"{c['name']} 覆盖率 ≥ 80%",
                "validation": "重新生成集群分析",
                "source_modules": ["cluster_analyzer"],
            })
    gaps.sort(key=lambda g: g["priority"], reverse=True)
    return gaps
