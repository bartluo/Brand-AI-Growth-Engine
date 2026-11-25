"""内容规划与优先级评分。规则透明，每个分数都返回原因。"""
from __future__ import annotations

INTENT_WEIGHTS = {
    "informational": 16,
    "commercial": 24,
    "transactional": 28,
    "navigational": 12,
    "comparison": 26,
}

TYPE_WEIGHTS = {
    "brand_intro": 20,
    "product_intro": 22,
    "guide": 18,
    "industry_article": 15,
    "solution": 21,
    "faq": 17,
    "comparison": 24,
    "tutorial": 16,
    "case_study": 12,
    "release_note": 10,
}


def score_priority(
    *,
    intent: str,
    content_type: str,
    priority: int,
    keyword_count: int,
    has_outline: bool,
    funnel_stage: str,
) -> tuple[float, dict]:
    """0–100 分：用户意图、内容类型、人工优先级、关键词完整度、漏斗位置。"""
    reasons: dict[str, float] = {}

    intent_score = INTENT_WEIGHTS.get(intent, 12)
    reasons["搜索意图价值"] = float(intent_score)

    type_score = TYPE_WEIGHTS.get(content_type, 12)
    reasons["内容类型匹配"] = float(type_score)

    priority_score = round(priority / 5 * 20, 1)
    reasons["人工优先级"] = priority_score

    keyword_score = min(15.0, keyword_count * 3.0)
    reasons["关键词覆盖"] = keyword_score

    structure_score = 10.0 if has_outline else 0.0
    reasons["结构完整度"] = structure_score

    funnel_score = {"awareness": 8, "consideration": 12, "decision": 15}.get(funnel_stage, 8)
    reasons["漏斗阶段"] = float(funnel_score)

    raw_total = round(sum(reasons.values()), 1)
    total = min(raw_total, 100.0)
    reasons["raw_total"] = raw_total
    reasons["total"] = total
    return total, reasons
