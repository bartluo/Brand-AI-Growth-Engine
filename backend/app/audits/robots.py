"""robots.txt 解析与六类爬虫策略识别。

用途分类（严格区分，不混为一谈）：
- 搜索抓取：Googlebot、Bingbot、OAI-SearchBot、PerplexityBot
- 模型训练抓取：GPTBot
- 用户触发访问：ChatGPT-User
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BotProfile:
    user_agent: str
    purpose: str
    label_zh: str


BOT_PROFILES: dict[str, BotProfile] = {
    "Googlebot": BotProfile("Googlebot", "search", "Google 搜索抓取"),
    "Bingbot": BotProfile("Bingbot", "search", "Bing 搜索抓取"),
    "OAI-SearchBot": BotProfile("OAI-SearchBot", "search", "OpenAI 搜索抓取"),
    "GPTBot": BotProfile("GPTBot", "training", "OpenAI 模型训练抓取"),
    "ChatGPT-User": BotProfile("ChatGPT-User", "user_triggered", "ChatGPT 用户触发访问"),
    "PerplexityBot": BotProfile("PerplexityBot", "search", "Perplexity AI 搜索抓取"),
}


def parse_robots(content: str) -> dict[str, list[dict[str, str]]]:
    """解析为 {大写 User-Agent: [{rule: value}]}；* 为通配组。"""
    groups: dict[str, list[dict[str, str]]] = {}
    current: set[str] = set()
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            current = {value.lower()}
            groups.setdefault(value.lower(), [])
        elif key in {"disallow", "allow", "crawl-delay"} and current:
            for ua in current:
                groups.setdefault(ua, []).append({"rule": key, "value": value})
    return groups


def _matches(path_pattern: str, target_path: str) -> bool:
    if not path_pattern:
        return False
    if path_pattern == "/":
        return True
    if "*" in path_pattern:
        # 简化通配：转义后把 * 转为正则 .*
        import re

        pattern = re.escape(path_pattern).replace(r"\*", ".*").rstrip("$")
        return re.match(f"^{pattern}", target_path) is not None
    return target_path.startswith(path_pattern)


def is_allowed(groups: dict[str, list[dict[str, str]]], ua: str, target_path: str) -> tuple[bool, str]:
    """返回（是否允许，依据说明）。允许规则优先于同长度禁止规则。"""
    ua_lower = ua.lower()
    rules = groups.get(ua_lower)
    if rules is None:
        wildcard = groups.get("*", [])
        if not wildcard:
            return True, "robots.txt 未对该爬虫声明规则，默认允许"
        rules = wildcard
    # 最长匹配优先，Allow 与 Disallow 冲突时 Allow 胜出
    best = ("allow", -1)
    for rule in rules:
        if rule["rule"] in {"allow", "disallow"} and _matches(rule["value"], target_path):
            if len(rule["value"]) > best[1]:
                best = (rule["rule"], len(rule["value"]))
    if best[1] < 0:
        return True, "无匹配禁止规则"
    return best[0] == "allow", f"命中 robots {best[0]} 规则"


def analyze_bots(robots_content: str | None, target_path: str, sitemap_found: bool) -> dict:
    if robots_content is None:
        return {
            "robots_exists": False,
            "sitemap_declared": False,
            "bots": [
                {
                    "user_agent": ua,
                    "purpose": profile.purpose,
                    "label_zh": profile.label_zh,
                    "allowed": True,
                    "reason": "robots.txt 不存在，默认允许（但缺少明确策略）",
                }
                for ua, profile in BOT_PROFILES.items()
            ],
        }
    groups = parse_robots(robots_content)
    sitemap_declared = any(
        any(rule["rule"] == "crawl-delay" or True for rule in rules) for rules in groups.values()
    ) and "sitemap:" in robots_content.lower()
    bots = []
    for ua, profile in BOT_PROFILES.items():
        allowed, reason = is_allowed(groups, ua, target_path)
        bots.append(
            {
                "user_agent": ua,
                "purpose": profile.purpose,
                "label_zh": profile.label_zh,
                "allowed": allowed,
                "reason": reason,
            }
        )
    return {
        "robots_exists": True,
        "sitemap_declared": sitemap_declared or sitemap_found,
        "raw_group_count": len(groups),
        "bots": bots,
    }
