"""robots 解析与六类爬虫策略测试。"""
from app.audits.robots import BOT_PROFILES, analyze_bots, is_allowed, parse_robots

ROBOTS = """
User-agent: Googlebot
Allow: /
User-agent: GPTBot
Disallow: /
User-agent: *
Allow: /
"""


def test_six_bots_classified_by_purpose() -> None:
    result = analyze_bots(ROBOTS, "/", False)
    by_ua = {b["user_agent"]: b for b in result["bots"]}
    assert set(by_ua) == set(BOT_PROFILES)
    assert by_ua["GPTBot"]["purpose"] == "training"
    assert by_ua["GPTBot"]["allowed"] is False
    assert by_ua["ChatGPT-User"]["purpose"] == "user_triggered"
    assert by_ua["Googlebot"]["purpose"] == "search"


def test_wildcard_group_and_allow_priority() -> None:
    groups = parse_robots("User-agent: *\nDisallow: /private/\nAllow: /private/public.html")
    allowed, _ = is_allowed(groups, "UnknownBot", "/private/public.html")
    assert allowed is True
    blocked, _ = is_allowed(groups, "UnknownBot", "/private/secret")
    assert blocked is False


def test_missing_robots_defaults_allow_but_flagged() -> None:
    result = analyze_bots(None, "/", False)
    assert result["robots_exists"] is False
    assert all(bot["allowed"] for bot in result["bots"])
