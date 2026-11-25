"""回答分析器：确定性规则引擎，输出 9 项信号与 L0–L5 内部推荐等级。

设计原则：
1. 全部判断基于可解释的字符串/正则规则，保留命中证据，支持人工复核；
2. L0–L5 是本项目内部分析标准，不代表任何 AI 平台官方评级；
3. AI 输出视为不可信内容，本模块只做客观信号提取，不把其陈述当作事实入库。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

URL_PATTERN = re.compile(r"https?://[^\s\)\]\>\"'，。；、]+", re.IGNORECASE)

RECOMMEND_HINTS = ("推荐", "建议选择", "值得选择", "首选", "可以考虑", "推荐使用",
                    "recommend", "best choice", "suggest choosing", "top pick")
ADVANTAGE_HINTS = ("优势", "优点", "擅长", "亮点", "特色", "强项", "benefit",
                   "advantage", "strength", "good at")
ERROR_HINTS = ("抱歉", "无法", "未能", "没有找到", "未找到", "信息不足", "不确定",
               "sorry", "cannot", "can't", "unable", "not found", "i'm not sure")


@dataclass
class AnalysisInput:
    brand_name: str
    brand_aliases: list[str]
    official_domain: str | None
    product_names: list[str]
    competitor_names: list[str]
    answer: str


@dataclass
class AnalysisResult:
    mentioned: bool = False
    product_introduced: bool = False
    has_brand_link: bool = False
    cites_official_site: bool = False
    cites_third_party: bool = False
    describes_advantages: bool = False
    recommends_brand: bool = False
    has_error_info: bool = False
    competitor_recommended: bool = False
    recommendation_level: int = 0
    evidence: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        data = self.__dict__.copy()
        data["level_definition"] = LEVEL_DEFINITIONS[self.recommendation_level]
        return data


LEVEL_DEFINITIONS = {
    0: "L0 没有提及品牌",
    1: "L1 提及品牌名称",
    2: "L2 正确介绍品牌",
    3: "L3 说明品牌优势",
    4: "L4 进入推荐候选",
    5: "L5 推荐并给出理由或来源",
}


def _extract_urls(text: str) -> list[str]:
    return [u.rstrip(".,;)") for u in URL_PATTERN.findall(text)]


def _domain_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def _name_hits(text: str, names: list[str]) -> list[str]:
    hits = []
    lowered = text.lower()
    for name in names:
        if name and name.lower() in lowered:
            hits.append(name)
    return hits


def _near_keyword(text: str, brand_terms: list[str], hints: tuple[str, ...], window: int = 80) -> bool:
    """品牌词与提示词在指定字符窗口内共现，视为该语义成立。"""
    lowered = text.lower()
    for term in brand_terms:
        pos = lowered.find(term.lower())
        while pos != -1:
            segment = lowered[max(0, pos - window): pos + len(term) + window]
            if any(hint in segment for hint in hints):
                return True
            pos = lowered.find(term.lower(), pos + 1)
    return False


def analyze(data: AnalysisInput) -> AnalysisResult:
    result = AnalysisResult()
    answer = data.answer or ""
    brand_terms = [data.brand_name, *data.brand_aliases]
    brand_hits = _name_hits(answer, brand_terms)
    product_hits = _name_hits(answer, data.product_names)
    competitor_hits = _name_hits(answer, data.competitor_names)
    urls = _extract_urls(answer)
    domains = [_domain_of(u) for u in urls]

    result.mentioned = bool(brand_hits)
    result.product_introduced = bool(product_hits)
    result.has_error_info = any(hint in answer.lower() for hint in ERROR_HINTS)

    official = (data.official_domain or "").lower()
    brand_domains = [d for d in domains if official and (d == official or d.endswith("." + official))]
    third_party_domains = [d for d in domains if d and d not in brand_domains]
    result.has_brand_link = bool(brand_domains)
    result.cites_official_site = bool(brand_domains)
    result.cites_third_party = bool(third_party_domains)

    result.describes_advantages = result.mentioned and _near_keyword(answer, brand_terms, ADVANTAGE_HINTS)
    result.recommends_brand = result.mentioned and _near_keyword(answer, brand_terms, RECOMMEND_HINTS)
    result.competitor_recommended = bool(competitor_hits) and any(
        h in answer.lower() for h in RECOMMEND_HINTS
    )

    # L0–L5 递进分级
    if not result.mentioned:
        level = 0
    elif result.recommends_brand and (result.describes_advantages or result.cites_official_site
                                      or result.cites_third_party):
        level = 5
    elif result.recommends_brand:
        level = 4
    elif result.describes_advantages:
        level = 3
    elif result.product_introduced or len(answer) >= 80:
        level = 2
    else:
        level = 1
    result.recommendation_level = level

    result.evidence = {
        "brand_hits": brand_hits,
        "product_hits": product_hits,
        "competitor_hits": competitor_hits,
        "urls": urls,
        "brand_domains": brand_domains,
        "third_party_domains": third_party_domains,
        "answer_length": len(answer),
    }
    return result
