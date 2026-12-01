"""多平台内容适配器。

同一 ContentAsset 输出 7 个平台的适配版本，每个平台有独立规范：
- 官网博客（长文 Markdown，带引用）
- 小红书（300-800 字，emoji，分段短）
- 微信公众号（800-2000 字，HTML/Mix 风格）
- LinkedIn（300-1200 字，专业，数据驱动）
- 行业社区（问答形式，技术导向）
- FAQ 页面（问答结构，JSON-LD 兼容）
- 产品知识页（功能导向，步骤清晰）

不做 LLM 调用 — 这是规则引擎：从原文抽取 + 平台规则裁剪。
"""
from __future__ import annotations

import re

# —— 7 个平台的规范 ——
PLATFORM_SPECS: dict[str, dict] = {
    "官网博客": {
        "target_length": (800, 2000),
        "format": "markdown",
        "paragraph_max": 200,
        "needs_citations": True,
        "needs_disclaimer": True,
        "call_to_action": True,
        "title_max_len": 60,
        "meta": {
            "suggested_tags": ["GEO", "AI可见性", "品牌增长"],
            "seo_notes": ["保留 H1-H3 层级", "末尾加来源段落"],
        },
    },
    "小红书": {
        "target_length": (300, 800),
        "format": "plain",
        "paragraph_max": 100,
        "needs_citations": False,
        "needs_disclaimer": False,
        "call_to_action": True,
        "title_max_len": 20,
        "emoji_density": 0.3,  # 每 3 段一个 emoji
        "max_paragraphs": 8,
        "meta": {
            "suggested_tags": ["#AI搜索", "#GEO", "#品牌增长"],
            "cover_suggestion": "简洁数据图或产品截图",
        },
    },
    "微信公众号": {
        "target_length": (800, 2000),
        "format": "markdown",
        "paragraph_max": 180,
        "needs_citations": True,
        "needs_disclaimer": True,
        "call_to_action": True,
        "title_max_len": 30,
        "allow_html_inline": True,
        "meta": {
            "suggested_tags": ["AI增长", "品牌营销", "GEO"],
            "opening_hook": "开头 1-2 句点明痛点或亮点",
        },
    },
    "LinkedIn": {
        "target_length": (300, 1200),
        "format": "plain",
        "paragraph_max": 150,
        "needs_citations": True,
        "needs_disclaimer": False,
        "call_to_action": True,
        "title_max_len": 150,
        "hashtag_max": 5,
        "hashtag_position": "bottom",
        "meta": {
            "suggested_hashtags": ["#GenerativeAI", "#BrandVisibility", "#Marketing"],
            "tone": "professional_data_driven",
        },
    },
    "行业社区": {
        "target_length": (400, 1000),
        "format": "markdown",
        "paragraph_max": 250,
        "needs_citations": True,
        "needs_disclaimer": False,
        "call_to_action": False,
        "title_max_len": 80,
        "structure": "question_answer",
        "meta": {
            "community_types": ["知乎", "V2EX", "行业论坛"],
            "format_notes": ["开头直接回答问题", "中间分点展开", "结尾欢迎评论"],
        },
    },
    "FAQ页面": {
        "target_length": (80, 300),
        "format": "markdown",
        "paragraph_max": 120,
        "needs_citations": True,
        "needs_disclaimer": False,
        "call_to_action": False,
        "title_max_len": 100,
        "structure": "qa_pairs",
        "meta": {
            "schema_compatible": "FAQPage JSON-LD",
            "questions_from_outline": True,
        },
    },
    "产品知识页": {
        "target_length": (300, 1200),
        "format": "markdown",
        "paragraph_max": 180,
        "needs_citations": False,
        "needs_disclaimer": False,
        "call_to_action": True,
        "title_max_len": 40,
        "structure": "feature_guide",
        "meta": {
            "structure_notes": ["功能概述", "步骤说明", "使用场景", "注意事项"],
            "screenshot_placeholders": True,
        },
    },
}


# —— 通用裁剪/格式化函数 ——

def _split_paragraphs(body: str) -> list[str]:
    """按换行/段落切分。"""
    lines = [l.strip() for l in body.splitlines() if l.strip()]
    paras = []
    current = ""
    for line in lines:
        if line.startswith("#") or line.startswith("来源"):
            if current:
                paras.append(current)
                current = ""
            paras.append(line)
        elif len(current) + len(line) + 1 > 400:
            if current:
                paras.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        paras.append(current)
    return paras


def _truncate_to_length(paras: list[str], target_max: int) -> list[str]:
    total = 0
    result = []
    for p in paras:
        if total + len(p) > target_max:
            # 截断最后一段
            remaining = target_max - total - 3
            if remaining > 30:
                result.append(p[:remaining] + "...")
            break
        result.append(p)
        total += len(p)
    return result


def _strip_markdown(body: str) -> str:
    """去掉 Markdown 标记，保留纯文本。"""
    body = re.sub(r"#+\s*", "", body)
    body = re.sub(r"[*\u2022]\s*", "", body)
    body = re.sub(r"^-\s*", "", body, flags=re.MULTILINE)
    body = re.sub(r"^\d+\.\s*", "", body, flags=re.MULTILINE)
    body = re.sub(r"\[S\d+\]", "", body)  # 来源标注
    return body


def _strip_citations(body: str) -> str:
    """去掉 [S1][S2] 来源标注。"""
    return re.sub(r"\[S\d+\]", "", body)


def _add_emojis(paras: list[str]) -> list[str]:
    """每 3 段加一个 emoji 装饰（为小红书）。"""
    emojis = ["✨", "📌", "💡", "🔥", "👇", "✅", "📝", "🎯", "💪"]
    result = []
    for i, p in enumerate(paras):
        result.append(p)
        if (i + 1) % 3 == 0 and i < len(paras) - 1:
            result.append(emojis[i % len(emojis)])
    return result


def _build_citation_section(citations: list[str]) -> str:
    if not citations:
        return ""
    lines = ["", "**来源与核验**"]
    for c in citations:
        lines.append(f"- {c}")
    return "\n".join(lines)


# —— 平台适配器主函数 ——

def adapt_to_platform(
    *,
    title: str,
    body: str,
    platform: str,
    keywords: list[str] | None = None,
    citations: list[str] | None = None,
    outline: list[str] | None = None,
) -> dict:
    """将通用内容适配到指定平台，返回适配结果 + 规则检查报告。"""
    spec = PLATFORM_SPECS.get(platform)
    if not spec:
        raise ValueError(f"未知平台: {platform}。支持: {list(PLATFORM_SPECS.keys())}")

    keywords = keywords or []
    citations = citations or []
    outline = outline or []

    paras = _split_paragraphs(body)
    para_texts = [_strip_markdown(p) if spec["format"] == "plain" else p for p in paras]

    # 长度裁剪
    min_len, max_len = spec["target_length"]
    trimmed = _truncate_to_length(para_texts, max_len)

    # 各平台专属处理
    if platform == "小红书":
        trimmed = _add_emojis(trimmed[:spec["max_paragraphs"]])
        adapted_title = title[:spec["title_max_len"]]
        if keywords:
            hashtag_line = " " + " ".join(f"#{kw}" for kw in keywords[:5])
        else:
            hashtag_line = " #AI搜索 #品牌增长 #GEO"
        adapted_body = "\n\n".join(trimmed) + "\n\n" + hashtag_line
    elif platform == "LinkedIn":
        trimmed = _add_emojis(trimmed)
        adapted_title = title[:spec["title_max_len"]]
        if keywords:
            hashtag_line = "\n\n" + " ".join(f"#{kw.replace(' ', '')}" for kw in keywords[:spec["hashtag_max"]]).replace("#", "#")
        else:
            hashtag_line = "\n\n#GenerativeAI #BrandVisibility #Marketing"
        adapted_body = "\n\n".join(trimmed) + hashtag_line
    elif platform == "FAQ页面":
        # 从 outline 生成问答对
        if outline:
            qa_pairs = []
            for item in outline[:10]:
                qa_pairs.append(f"**Q: {item}**\nA: 详见上文说明。")
            adapted_body = "\n\n".join(qa_pairs)
        else:
            adapted_body = _strip_citations("\n\n".join(trimmed))
        adapted_title = f"{title} — 常见问题"[:spec["title_max_len"]]
    elif platform == "产品知识页":
        adapted_title = title[:spec["title_max_len"]]
        adapted_body = "\n\n".join(trimmed)
        if spec["call_to_action"]:
            adapted_body += "\n\n---\n*想了解更多？联系我们获取产品演示。*"
    else:  # 官网博客 / 微信公众号 / 行业社区
        adapted_title = title[:spec["title_max_len"]]
        adapted_body = "\n\n".join(trimmed)
        if spec.get("needs_citations") and citations:
            adapted_body += _build_citation_section(citations)
        if spec.get("needs_disclaimer"):
            adapted_body += "\n\n*本文仅供信息参考，不构成任何产品承诺。*"

    # 规则检查
    rule_check = _check_rules(adapted_title, adapted_body, spec)

    return {
        "platform": platform,
        "adapted_title": adapted_title,
        "adapted_body": adapted_body,
        "adapted_summary": adapted_body[:200],
        "platform_meta": spec["meta"],
        "rule_check": rule_check,
        "target_length": spec["target_length"],
        "requires_manual_approval": True,  # 发布必须人工审批
    }


def _check_rules(title: str, body: str, spec: dict) -> dict:
    """检查是否符合平台规范，返回每项检查的 pass/fail。"""
    result: dict[str, dict] = {}
    result["title_length"] = {
        "pass": len(title) <= spec["title_max_len"],
        "value": len(title),
        "max": spec["title_max_len"],
    }
    result["body_length"] = {
        "pass": spec["target_length"][0] <= len(body) <= spec["target_length"][1],
        "value": len(body),
        "min": spec["target_length"][0],
        "max": spec["target_length"][1],
    }
    paragraphs = body.count("\n\n") + 1
    result["paragraph_count"] = {
        "pass": paragraphs <= spec.get("max_paragraphs", 50),
        "value": paragraphs,
        "max": spec.get("max_paragraphs", 50),
    }
    if spec.get("needs_citations"):
        result["has_citations"] = {
            "pass": "来源" in body or "[S" in body,
            "note": "需要来源标注段落",
        }
    return {
        "all_passed": all(r["pass"] for r in result.values()),
        "checks": result,
    }


def list_platforms() -> list[dict]:
    """返回所有支持的平台列表。"""
    return [
        {
            "platform": name,
            "target_length": spec["target_length"],
            "format": spec["format"],
            "call_to_action": spec.get("call_to_action", False),
            "notes": spec["meta"],
        }
        for name, spec in PLATFORM_SPECS.items()
    ]
