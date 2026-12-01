"""细粒度事实核验器。

针对内容中的事实声明，逐条拆分并核验，输出 5 种状态：
- VERIFIED — 来源匹配确认
- UNVERIFIED — 无来源或来源不足
- CONTRADICTED — 来源之间矛盾（当前版本简化为来源不一致标记）
- OUTDATED — 来源日期过旧（> 1 年）
- NEEDS_REVIEW — 品牌事实但知识库未覆盖，需人工审核

分类（fact_type）：
- brand_fact, product_param, product_feature, industry_data, market_data,
  customer_case, third_party_review, research_conclusion

核心原则：
- 任何无法映射到来源的事实，不得标记 VERIFIED
- 虚构客户案例/媒体报道/用户评价 → 直接 UNVERIFIED
- 所有核验结果返回证据（来源 ID、匹配方式）

不依赖 LLM，基于：
1. 句子切分
2. 事实声明识别（数字、产品参数、比较词、效果描述）
3. 来源匹配（引用编号 + 知识库来源列表）
4. 来源置信度评估
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

# —— 事实声明识别规则 ——
# 每个句子的特征 → 判定为哪类事实
FACT_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\d+(?:\.\d+)?%?"), "numeric_statement"),
    (re.compile(r"第[一二三四五六七八九十百千\d]+[名大高低]"), "comparative_statement"),
    (re.compile(r"(增长了|提升了|降低了|减少了|达到|超过|突破)"), "effect_statement"),
    (re.compile(r"客户案例|用户评价|媒体报道|第三方评价"), "third_party_statement"),
    (re.compile(r"(价格|定价|费用|报价|版本|版本号)"), "product_param_statement"),
    (re.compile(r"(支持|提供|具备|包含|核心功能|主要能力)"), "product_feature_statement"),
    (re.compile(r"(市场|行业|报告|研究|数据显示|据统计)"), "industry_data_statement"),
]

# 虚构敏感词 → 直接 NEEDS_REVIEW / UNVERIFIED
SENSITIVE_TERMS: dict[str, str] = {
    "客户案例": "NEEDS_REVIEW — 客户案例需品牌授权，虚构禁止",
    "增长了": "UNVERIFIED — 效果增长数据需提供可验证来源",
    "提升了": "UNVERIFIED — 提升幅度需提供来源",
    "媒体报道": "NEEDS_REVIEW — 媒体报道需真实来源链接",
    "用户评价": "NEEDS_REVIEW — 用户评价需真实来源",
    "行业领先": "UNVERIFIED — 领先性声明需数据支撑",
    "第一": "UNVERIFIED — 排名声明需权威来源",
    "最好": "UNVERIFIED — 最高级声明需支撑",
}

# 日期识别
DATE_PATTERN = re.compile(
    r"(20\d{2}[-/年][0-1]?\d[-/月][0-3]?\d[日]?|20\d{2}年|20\d{2}季度|Q[1-4]\s*20\d{2})"
)

CITATION_RE = re.compile(r"\[S(\d+)\]")


def _extract_citations(sentence: str) -> list[str]:
    """返回带 S 前缀的 citation ids，如 ['S1', 'S2']。"""
    raw = CITATION_RE.findall(sentence)
    return [f"S{n}" for n in raw]


SENTENCE_SPLIT = re.compile(r"[。！？!?\n]+")


def _classify_sentence(sentence: str) -> str | None:
    """返回该句的事实类别，或 None 表示非事实性陈述。"""
    for pat, ftype in FACT_PATTERNS:
        if pat.search(sentence):
            return ftype
    return None


def _parse_source_date(source: dict) -> datetime | None:
    """从来源对象提取日期（多种字段尝试）。"""
    date_str = None
    for key in ("published_at", "source_date", "date", "verified_at"):
        val = source.get(key) if isinstance(source, dict) else None
        if val:
            date_str = val
            break
    if not date_str:
        # 正文内找日期
        content = source.get("content", source.get("title", "")) if isinstance(source, dict) else ""
        m = DATE_PATTERN.search(str(content))
        if m:
            return None  # 简化：正文中的日期不解析
        return None
    try:
        if isinstance(date_str, datetime):
            return date_str if date_str.tzinfo else date_str.replace(tzinfo=timezone.utc)
        # ISO 格式
        return datetime.fromisoformat(str(date_str).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _source_is_old(source: dict, now: datetime | None = None) -> bool:
    """来源日期距今超过 1 年 → 标记 OUTDATED 候选。"""
    date = _parse_source_date(source)
    if not date:
        return False
    now = now or datetime.now(timezone.utc)
    return (now - date) > timedelta(days=365)


def _source_confidence(source: dict) -> int:
    """来源置信度 0-100。"""
    if not isinstance(source, dict):
        return 20
    status = source.get("status", "")
    confidence = source.get("confidence", None)
    if confidence is not None:
        return int(confidence)
    mapping = {
        "brand_provided": 90,
        "verified": 85,
        "document": 75,
        "brand_internal": 70,
        "external": 50,
        "unknown": 20,
    }
    return mapping.get(status, 30)


def verify_statements(
    body: str,
    sources: list[dict],
) -> dict:
    """对内容中的每个事实声明做细粒度核验。

    sources 是来源列表，每个元素应有 id/status 等字段。
    返回：
        {
          "statements": [
            {
              "sentence": "...",
              "fact_type": "numeric_statement",
              "status": "UNVERIFIED",
              "citations_found": [],
              "citations_expected": ["S1", "S2"],
              "source_confidence": 0.0,
              "reason": "包含数字但无来源标注",
              "evidence": {...},
            },
            ...
          ],
          "summary": {
            "VERIFIED": 5, "UNVERIFIED": 2, ...
          },
          "overall_passed": True,  # 只接受 0 个 UNVERIFIED/CONTRADICTED 的情况
        }
    """
    sentences = [s.strip() for s in SENTENCE_SPLIT.split(body) if s.strip()]
    source_by_id = {}
    for s in sources:
        sid = str(s.get("id", ""))
        if sid:
            source_by_id[sid] = s

    statements: list[dict] = []
    summary = {
        "VERIFIED": 0, "UNVERIFIED": 0, "CONTRADICTED": 0,
        "OUTDATED": 0, "NEEDS_REVIEW": 0,
    }

    for sent in sentences:
        ftype = _classify_sentence(sent)
        if ftype is None:
            continue  # 非事实陈述跳过

        # 检查敏感词
        sensitive_hit = None
        for term, reason in SENSITIVE_TERMS.items():
            if term in sent:
                sensitive_hit = (term, reason)
                break

        citations = _extract_citations(sent)
        cited_sources = [source_by_id[c] for c in citations if c in source_by_id]

        status = "UNVERIFIED"
        reason = ""
        evidence: dict = {}

        # 1. 敏感词命中
        if sensitive_hit:
            term, reason = sensitive_hit
            status = "NEEDS_REVIEW" if "NEEDS_REVIEW" in reason else "UNVERIFIED"
            evidence["sensitive_term"] = term
        # 2. 有来源引用
        elif cited_sources:
            confidences = [_source_confidence(cs) for cs in cited_sources]
            avg_conf = sum(confidences) / len(confidences)
            evidence["citation_ids"] = citations
            evidence["source_count"] = len(cited_sources)
            evidence["avg_confidence"] = round(avg_conf, 1)

            # 3. 检查矛盾（简化：两个来源置信度差异 > 40）
            if len(cited_sources) >= 2 and max(confidences) - min(confidences) > 40:
                status = "CONTRADICTED"
                reason = f"多个来源置信度差异大({min(confidences)} vs {max(confidences)})，需人工核验"
            # 4. 检查过期
            elif any(_source_is_old(cs) for cs in cited_sources):
                status = "OUTDATED"
                reason = "引用来源日期超过 1 年"
            # 5. VERIFIED：至少一个高置信来源
            elif avg_conf >= 70:
                status = "VERIFIED"
                reason = f"引用 {len(cited_sources)} 个来源，平均置信度 {avg_conf:.0f}"
            else:
                status = "UNVERIFIED"
                reason = f"来源置信度不足（平均 {avg_conf:.0f}，需 ≥ 70）"
        # 6. 无引用但有敏感事实
        elif ftype in ("numeric_statement", "effect_statement", "third_party_statement"):
            status = "UNVERIFIED"
            reason = f"{ftype} 类声明但无来源引用"
            evidence["missing_citation"] = True
        else:
            status = "NEEDS_REVIEW"
            reason = f"事实声明（{ftype}）但无来源支撑，需人工判断"

        summary[status] = summary.get(status, 0) + 1
        statements.append({
            "sentence": sent[:200],
            "fact_type": ftype,
            "status": status,
            "citations_found": citations,
            "source_confidence": evidence.get("avg_confidence", 0),
            "reason": reason,
            "evidence": evidence,
        })

    return {
        "total_statements": len(statements),
        "statements": statements,
        "summary": summary,
        "overall_passed": summary["UNVERIFIED"] == 0 and summary["CONTRADICTED"] == 0,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def classify_fact_domain(content_type: str, keywords: list[str]) -> str:
    """根据内容类型和关键词判定事实声明属于哪个领域。"""
    if content_type in ("comparison", "product_intro"):
        return "product_param"
    if content_type == "case_study":
        return "customer_case"
    if any(kw in content_type for kw in ("industry", "education")):
        return "industry_data"
    if any("用户评价" in kw or "客户反馈" in kw for kw in keywords):
        return "third_party_review"
    if any("研究" in kw or "报告" in kw for kw in keywords):
        return "research_conclusion"
    return "brand_fact"
