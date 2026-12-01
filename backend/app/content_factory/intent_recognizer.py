"""搜索意图识别器。

不依赖 LLM，基于：
1. 问题/短语中的意图信号词（informational/commercial/transactional/navigational/comparison）
2. 关键词词典匹配
3. 品牌/产品名出现 → 抬高 commercial/navigational 权重
4. 问题模板匹配

返回结构化结果，含每类意图的评分和证据，支持解释。
"""
from __future__ import annotations

import re

# —— 意图信号词典 ——
# 每个意图有若干信号词，权重不同
INTENT_SIGNALS: dict[str, dict[str, float]] = {
    "informational": {
        "什么是": 8, "是什么": 8, "怎么": 6, "如何": 6, "方法": 5,
        "教程": 6, "指南": 5, "介绍": 4, "原理": 6, "区别": 4,
        "为什么": 7, "原因": 6, "影响": 5, "定义": 7, "概念": 7,
        "如何理解": 8, "怎么看": 5, "如何评估": 6, "指标": 5,
    },
    "commercial": {
        "推荐": 7, "哪个好": 8, "哪个值得": 8, "适合": 6, "解决方案": 5,
        "产品": 3, "工具": 3, "系统": 3, "服务": 3, "功能": 3,
        "优势": 6, "特点": 5, "效果": 4, "能力": 3, "怎么样": 5,
    },
    "transactional": {
        "购买": 9, "价格": 7, "多少钱": 9, "报价": 8, "费用": 7,
        "定价": 8, "下载": 8, "注册": 7, "试用": 6, "申请": 7,
        "联系": 6, "咨询": 5, "立即": 4, "现在": 3, "免费": 5,
        "买": 8, "付费": 7, "多少钱": 9, "选哪个": 6, "选哪个好": 8,
    },
    "navigational": {
        "官网": 9, "官方": 9, "下载地址": 8, "登录": 7, "注册页面": 8,
        "在哪": 8, "哪里找": 8, "页面": 4, "入口": 5, "网址": 8,
    },
    "comparison": {
        "对比": 9, "比较": 8, "区别": 7, "vs": 9, "VS": 9,
        "哪个好": 7, "哪个适合": 7, "优缺点": 8, "差异": 7,
        "GEO 与 SEO": 9, "和 有什么": 8, "与 怎么": 8,
    },
}

# 通用比较器匹配正则
COMPARISON_PATTERNS = [
    re.compile(r"vs\.?|VS", re.IGNORECASE),
    re.compile(r"[与和跟同]\s+\S+[有做是]?什么?(区别|差异|不同|对比)"),
    re.compile(r"对比一下"),
]


def _signal_scores(text: str) -> dict[str, tuple[float, list[str]]]:
    """对每个意图返回 (分数, 命中的信号词列表)。"""
    scores: dict[str, tuple[float, list[str]]] = {}
    lowered = text.lower()
    for intent, signals in INTENT_SIGNALS.items():
        total = 0.0
        hits: list[str] = []
        for word, weight in signals.items():
            if word.lower() in lowered:
                total += weight
                hits.append(word)
        scores[intent] = (total, hits)
    return scores


def _match_comparison_patterns(text: str) -> list[str]:
    hits: list[str] = []
    for pat in COMPARISON_PATTERNS:
        m = pat.search(text)
        if m:
            hits.append(m.group(0))
    return hits


def recognize_intent(
    question: str,
    *,
    brand_name: str | None = None,
    brand_keywords: list[str] | None = None,
    product_names: list[str] | None = None,
    topic_keywords: list[str] | None = None,
) -> dict:
    """识别搜索意图，返回带证据的多类评分 + 最终判定。

    返回结构：
        {
          "scores": {"informational": {"score": 12, "signals": [...]}, ...},
          "final_intent": "commercial",
          "confidence": 0.72,
          "evidence": {...},
          "suggested_funnel_stage": "consideration",
        }
    """
    scores = _signal_scores(question)
    comparison_hits = _match_comparison_patterns(question)
    if comparison_hits:
        scores["comparison"] = (scores["comparison"][0] + 12, scores["comparison"][1] + comparison_hits)

    # 品牌/产品名出现 → 抬高 commercial + navigational
    brand_hits: list[str] = []
    product_hits: list[str] = []
    if brand_name and brand_name in question:
        brand_hits.append(brand_name)
        scores["navigational"] = (scores["navigational"][0] + 6, scores["navigational"][1] + [f"品牌名匹配: {brand_name}"])
        scores["commercial"] = (scores["commercial"][0] + 3, scores["commercial"][1] + [f"品牌名匹配: {brand_name}"])
    if brand_keywords:
        for kw in brand_keywords:
            if kw and kw in question and kw not in brand_hits:
                brand_hits.append(kw)
    if product_names:
        for pn in product_names:
            if pn and pn in question:
                product_hits.append(pn)
                scores["commercial"] = (scores["commercial"][0] + 5, scores["commercial"][1] + [f"产品名匹配: {pn}"])

    # 归一化到 0-100
    max_raw = max((s[0] for s in scores.values()), default=1)
    normalized = {
        intent: {
            "score": round(s[0] / max(max_raw, 1) * 100, 1),
            "raw_score": s[0],
            "signals": s[1],
        }
        for intent, s in scores.items()
    }

    # 取最高分意图（同分时有优先级：更下游 + 更具体的意图先）
    # transactional > commercial（产品查询）> navigational（找官网）> comparison > informational
    intent_priority = ["transactional", "commercial", "comparison", "navigational", "informational"]
    max_score = max(v["score"] for v in normalized.values())
    candidates = [k for k, v in normalized.items() if v["score"] == max_score]
    # 按优先级选第一个
    final_intent = min(candidates, key=lambda c: intent_priority.index(c) if c in intent_priority else 99)
    top_score = normalized[final_intent]["score"]
    # 置信度：top_score 基线 + 与第二名的差距作为微调
    sorted_scores = sorted((v["score"] for v in normalized.values()), reverse=True)
    gap = sorted_scores[0] - (sorted_scores[1] if len(sorted_scores) > 1 else 0)
    if top_score >= 70:
        base_conf = 0.8
    elif top_score >= 40:
        base_conf = 0.6
    elif top_score > 0:
        base_conf = 0.4
    else:
        base_conf = 0.2
    # gap 贡献：gap/100 * 0.3
    confidence = round(min(1.0, base_conf + gap / 100 * 0.3), 2)

    # 漏斗阶段映射
    funnel_map = {
        "informational": "awareness",
        "commercial": "consideration",
        "comparison": "consideration",
        "transactional": "decision",
        "navigational": "decision",
    }
    suggested_funnel = funnel_map.get(final_intent, "consideration")

    return {
        "scores": normalized,
        "final_intent": final_intent,
        "confidence": confidence,
        "evidence": {
            "brand_hits": brand_hits,
            "product_hits": product_hits,
            "comparison_patterns": comparison_hits,
        },
        "suggested_funnel_stage": suggested_funnel,
    }
