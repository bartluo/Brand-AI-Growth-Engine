"""事实核验、重复检测、结构/可读性检查与七维质量评分。

所有扣分都必须返回规则解释，不输出无依据分数。
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

CITATION = re.compile(r"\[S\d+\]")
SENTENCE_SPLIT = re.compile(r"[。！？!?\n]+")
NUMBER = re.compile(r"\d+(?:\.\d+)?%?|第[一二三四五六七八九十百千0-9]+")
FABRICATION_TERMS = {
    "客户案例": "出现客户案例表述，除非知识库提供授权案例，否则应删除或标记待确认",
    "媒体报道": "出现媒体报道表述，除非知识库提供来源，否则应删除或标记待确认",
    "用户评价": "出现用户评价表述，除非知识库提供真实评价，否则应删除或标记待确认",
    "客户反馈": "出现客户反馈表述，需提供真实来源",
    "增长了": "出现效果增长数据，需提供可验证数据来源",
    "提升了": "出现提升幅度数据，需提供可验证数据来源",
}


def _sentences(body: str) -> list[str]:
    return [s.strip() for s in SENTENCE_SPLIT.split(body) if s.strip()]


def fact_check(body: str, sources: list[dict], existing_bodies: list[str] | None = None) -> dict:
    sentences = _sentences(body)
    used_citations = set(CITATION.findall(body))
    source_ids = {f"[{s['id']}]" for s in sources}
    unverifiable: list[dict] = []
    warnings: list[dict] = []

    for sentence in sentences:
        cited = bool(CITATION.search(sentence))
        if NUMBER.search(sentence) and not cited:
            unverifiable.append({
                "sentence": sentence[:180],
                "reason": "包含数字/百分比，但句子没有来源标注",
                "severity": "high",
            })
        for term, reason in FABRICATION_TERMS.items():
            if term in sentence and not cited:
                unverifiable.append({"sentence": sentence[:180], "reason": reason, "severity": "high"})

    unknown_citations = sorted(used_citations - source_ids)
    if unknown_citations:
        warnings.append({"code": "UNKNOWN_CITATION", "message": f"引用编号不存在: {', '.join(unknown_citations)}"})

    duplicate_score = 0.0
    duplicate_with = None
    for index, other in enumerate(existing_bodies or []):
        ratio = SequenceMatcher(None, body[:4000], other[:4000]).ratio()
        if ratio > duplicate_score:
            duplicate_score = round(ratio, 3)
            duplicate_with = index
    if duplicate_score >= 0.75:
        warnings.append({
            "code": "DUPLICATE_CONTENT",
            "message": f"与既有内容相似度 {duplicate_score}，存在重复内容风险",
            "similarity": duplicate_score,
            "existing_index": duplicate_with,
        })

    verified_sources = [s for s in sources if s.get("status") in {"verified", "brand_provided", "document"}]
    return {
        "sentence_count": len(sentences),
        "citations_used": sorted(used_citations),
        "available_sources": len(sources),
        "verified_source_count": len(verified_sources),
        "unverifiable_items": unverifiable,
        "warnings": warnings,
        "duplicate_similarity": duplicate_score,
        "passed": len(unverifiable) == 0,
    }


def quality_score(
    *,
    body: str,
    title: str,
    topic: dict,
    sources: list[dict],
    fact_report: dict,
) -> dict:
    scores: dict[str, dict] = {}
    sentences = _sentences(body)
    headings = [line for line in body.splitlines() if line.startswith("#")]
    words = len(body)
    keyword_hits = [kw for kw in topic.get("keywords", []) if kw.lower() in body.lower()]

    unverifiable = len(fact_report["unverifiable_items"])
    accuracy = max(0, 100 - unverifiable * 20 - (10 if fact_report["warnings"] else 0))
    scores["information_accuracy"] = {
        "score": accuracy,
        "rule": "每个未验证数字/案例/报道/评价扣 20 分，引用异常扣 10 分",
        "evidence": {"unverifiable": unverifiable, "warnings": len(fact_report["warnings"])},
    }

    outline = topic.get("outline", [])
    covered = [item for item in outline if any(key in body for key in re.findall(r"[\u4e00-\u9fa5A-Za-z0-9]{2,}", item)[:2])]
    completeness = min(100, 40 + len(covered) / max(len(outline), 1) * 45 + (15 if words >= 800 else words // 60))
    scores["completeness"] = {
        "score": round(completeness, 1),
        "rule": "基础 40 分；大纲覆盖率最高 45 分；达到 800 字加 15 分",
        "evidence": {"outline_total": len(outline), "outline_covered": len(covered), "chars": words},
    }

    duplicate = fact_report["duplicate_similarity"]
    originality = round(max(0, 100 - duplicate * 100), 1)
    scores["original_value"] = {
        "score": originality,
        "rule": "与既有内容的文本相似度越高，原创分越低",
        "evidence": {"max_duplicate_similarity": duplicate},
    }

    action_terms = len(re.findall(r"建议|可以|步骤|方法|检查|如何|使用|配置|审核", body))
    user_value = min(100, 40 + action_terms * 6 + (15 if "待品牌确认" in body else 0) +
                     (10 if topic["target_question"] in body or title else 0))
    scores["user_value"] = {
        "score": round(user_value, 1),
        "rule": "行动建议词、目标问题回应、信息边界声明共同构成用户价值",
        "evidence": {"action_terms": action_terms},
    }

    long_sentences = sum(1 for s in sentences if len(s) > 80)
    structure = 100
    structure_reasons = []
    if not headings:
        structure -= 30; structure_reasons.append("缺少 Markdown 标题")
    if len(headings) < 3:
        structure -= 15; structure_reasons.append("标题层级少于 3 个")
    if long_sentences > max(3, len(sentences) // 5):
        structure -= 15; structure_reasons.append("长句比例偏高")
    if "## 来源" not in body and "来源与核验" not in body:
        structure -= 15; structure_reasons.append("缺少来源与核验段落")
    scores["structure_clarity"] = {
        "score": max(0, structure),
        "rule": "标题、长句比例、来源段落共同决定结构分",
        "evidence": {"headings": len(headings), "long_sentences": long_sentences, "reasons": structure_reasons},
    }

    question_terms = set(re.findall(r"[\u4e00-\u9fa5A-Za-z]{2,}", topic["target_question"]))
    body_terms = set(re.findall(r"[\u4e00-\u9fa5A-Za-z]{2,}", body))
    overlap = len(question_terms & body_terms) / max(len(question_terms), 1)
    intent_score = round(min(100, 40 + overlap * 40 + len(keyword_hits) / max(len(topic.get("keywords", [])), 1) * 30), 1)
    scores["search_intent_match"] = {
        "score": intent_score,
        "rule": "目标问题词覆盖率占 40 分，关键词覆盖率占 30 分，基础 30 分",
        "evidence": {"keyword_hits": keyword_hits, "question_term_overlap": round(overlap, 2)},
    }

    source_status = [s.get("status") for s in sources]
    verified_ratio = len([s for s in source_status if s in {"verified", "brand_provided", "document"}]) / max(len(sources), 1)
    citation_ratio = len(fact_report["citations_used"]) / max(len(sentences), 1)
    credibility = round(min(100, verified_ratio * 60 + min(citation_ratio * 4, 0.4) * 100), 1)
    scores["source_credibility"] = {
        "score": credibility,
        "rule": "可信来源占比 60%，句级引用密度 40%",
        "evidence": {"sources": len(sources), "citations": len(fact_report["citations_used"]),
                     "verified_ratio": round(verified_ratio, 2)},
    }

    overall = round(sum(item["score"] for item in scores.values()) / len(scores), 1)
    return {
        "overall": overall,
        "categories": scores,
        "threshold": {"review_ready": 70, "fact_check_required": True},
    }
