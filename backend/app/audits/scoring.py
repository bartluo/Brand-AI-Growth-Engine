"""诊断评分体系：五类满分 100，扣分项必须含原因与修改建议。"""
from __future__ import annotations


def _issue(severity: str, code: str, reason: str, advice: str) -> dict:
    return {"severity": severity, "code": code, "reason": reason, "advice": advice}


def score_technical(pages: list[dict], render: dict) -> tuple[float, list[dict]]:
    score, issues = 100.0, []
    entry = pages[0] if pages else {}
    status = entry.get("status_code")
    if status != 200:
        score -= 30
        issues.append(_issue("high", "HTTP_STATUS", f"入口页 HTTP 状态为 {status}", "确保服务器稳定返回 200，排查重定向链与错误页"))
    if not render.get("rendered"):
        score -= 15
        issues.append(_issue("medium", "RENDER", f"浏览器渲染检查未完成：{render.get('reason')}", "在可用的 Chromium 环境复跑渲染检测"))
    elif render.get("rendered_word_count", 0) < 50:
        score -= 10
        issues.append(_issue("medium", "THIN_RENDERED_CONTENT", "JS 渲染后正文词数过少", "避免核心内容完全依赖脚本异步注入，保证首屏可读文本"))
    error_pages = [p for p in pages if p.get("status_code") not in (200, None)]
    if error_pages:
        penalty = min(15, 5 * len(error_pages))
        score -= penalty
        issues.append(_issue("medium", "ERROR_PAGES", f"发现 {len(error_pages)} 个非 200 页面", "修复死链与错误响应，维护站点可访问性"))
    return max(score, 0), issues


def score_search_accessibility(robots: dict, sitemap_ok: bool, pages: list[dict]) -> tuple[float, list[dict]]:
    score, issues = 100.0, []
    if not robots.get("robots_exists"):
        score -= 20
        issues.append(_issue("high", "NO_ROBOTS", "站点缺少 robots.txt", "添加 robots.txt 并声明爬虫规则与 Sitemap 地址"))
    if not sitemap_ok:
        score -= 15
        issues.append(_issue("medium", "NO_SITEMAP", "未发现可用 sitemap.xml", "生成 XML Sitemap 并在 robots.txt 中声明"))
    noindex_pages = [p for p in pages if not p.get("indexable", True)]
    if noindex_pages:
        score -= 20
        issues.append(_issue("high", "NOINDEX", f"{len(noindex_pages)} 个页面带 noindex 信号：{noindex_pages[0].get('noindex_reason')}",
                             "核对 noindex 是否为误配，公开可收录页应移除该指令"))
    search_bots = [b for b in robots.get("bots", []) if b["user_agent"] in {"Googlebot", "Bingbot"}]
    blocked = [b["user_agent"] for b in search_bots if not b["allowed"]]
    if blocked:
        score -= 15
        issues.append(_issue("high", "BLOCKED_SEARCH_BOTS", f"搜索爬虫被禁止：{', '.join(blocked)}", "放开公开页面的搜索爬虫访问规则"))
    return max(score, 0), issues


def score_ai_bot_policy(robots: dict, llms: dict) -> tuple[float, list[dict]]:
    score, issues = 100.0, []
    ai_bots = [b for b in robots.get("bots", []) if b["user_agent"] in
               {"OAI-SearchBot", "GPTBot", "ChatGPT-User", "PerplexityBot"}]
    if not robots.get("robots_exists"):
        score -= 25
        issues.append(_issue("high", "NO_BOT_POLICY", "缺少 robots.txt，无法表达 AI 爬虫策略", "按搜索/训练/用户触发三类用途分别声明 User-Agent 规则"))
    else:
        purposes = {b["purpose"] for b in ai_bots}
        if len(purposes) < 3:
            score -= 15
            issues.append(_issue("medium", "POLICY_NOT_SEGMENTED", "未完整区分搜索抓取、模型训练、用户触发访问",
                                 "分别配置 OAI-SearchBot/GPTBot/ChatGPT-User/PerplexityBot 规则"))
    if not llms.get("exists"):
        score -= 5
        issues.append(_issue("low", "NO_LLMS_TXT", "未提供实验性 llms.txt",
                             "可按需补充 llms.txt 帮助 AI 理解站点；注意它不是收录必要条件"))
    return max(score, 0), issues


def score_content_structure(pages: list[dict]) -> tuple[float, list[dict]]:
    score, issues = 100.0, []
    if not pages:
        return 0.0, [_issue("high", "NO_PAGES", "未抓取到任何页面", "检查入口 URL 与服务器可用性")]
    entry = pages[0]
    if not entry.get("title"):
        score -= 15
        issues.append(_issue("high", "NO_TITLE", "入口页缺少 title 标签", "为每个页面设置唯一、描述性的标题"))
    if not entry.get("meta_description"):
        score -= 12
        issues.append(_issue("medium", "NO_META_DESC", "入口页缺少 meta description", "补充 120–160 字的页面摘要"))
    h1 = entry.get("headings", {}).get("h1", [])
    if len(h1) == 0:
        score -= 15
        issues.append(_issue("high", "NO_H1", "入口页缺少 H1", "每页设置一个与主题一致的 H1"))
    elif len(h1) > 1:
        score -= 8
        issues.append(_issue("low", "MULTI_H1", f"入口页存在 {len(h1)} 个 H1", "保持单页单 H1，其余层级用 H2/H3"))
    if entry.get("images_total") and entry.get("images_missing_alt", 0) > 0:
        ratio = entry["images_missing_alt"] / max(entry["images_total"], 1)
        penalty = round(min(12, ratio * 12), 1)
        score -= penalty
        issues.append(_issue("medium", "IMG_ALT", f"{entry['images_missing_alt']}/{entry['images_total']} 张图片缺 alt",
                             "为信息性图片补充描述性 alt，装饰图可用空 alt"))
    if entry.get("internal_links", 0) == 0:
        score -= 10
        issues.append(_issue("medium", "NO_INTERNAL_LINKS", "入口页没有内链", "建立清晰的内链结构帮助爬虫发现页面"))
    hashes = [p.get("content_hash") for p in pages if p.get("content_hash")]
    if len(hashes) != len(set(hashes)) and len(hashes) > 1:
        score -= 10
        issues.append(_issue("medium", "DUPLICATE_CONTENT", "发现内容哈希重复的页面", "合并重复页或使用 canonical 指明规范页"))
    if not entry.get("canonical"):
        score -= 8
        issues.append(_issue("low", "NO_CANONICAL", "入口页缺少 canonical", "为每个页面声明规范链接，降低重复内容风险"))
    return max(score, 0), issues


def score_structured_data(pages: list[dict]) -> tuple[float, list[dict]]:
    score, issues = 100.0, []
    entry = pages[0] if pages else {}
    if entry.get("json_ld_blocks", 0) == 0:
        score -= 30
        issues.append(_issue("high", "NO_JSONLD", "入口页未检测到 JSON-LD 结构化数据",
                             "按 Schema.org 补充 Organization/WebSite/Product 等 JSON-LD"))
    elif not entry.get("schema_types"):
        score -= 15
        issues.append(_issue("medium", "INVALID_JSONLD", "存在 JSON-LD 但未解析出有效 @type", "校验 JSON-LD 语法与字段完整性"))
    total_blocks = sum(p.get("json_ld_blocks", 0) for p in pages)
    if 0 < total_blocks < len(pages):
        score -= 10
        issues.append(_issue("low", "PARTIAL_SCHEMA", "结构化数据未覆盖全部抓取页", "为模板化页面统一注入 Schema.org 数据"))
    return max(score, 0), issues


def build_scores(pages: list[dict], robots: dict, sitemap_ok: bool, llms: dict, render: dict) -> dict:
    categories = {
        "technical": score_technical(pages, render),
        "search_accessibility": score_search_accessibility(robots, sitemap_ok, pages),
        "ai_bot_policy": score_ai_bot_policy(robots, llms),
        "content_structure": score_content_structure(pages),
        "structured_data": score_structured_data(pages),
    }
    breakdown = {key: round(value[0], 1) for key, value in categories.items()}
    all_issues = []
    for key, (_, issues) in categories.items():
        for item in issues:
            item["category"] = key
            all_issues.append(item)
    overall = round(sum(breakdown.values()) / len(breakdown), 1)
    return {"overall": overall, "breakdown": breakdown, "issues": all_issues}
