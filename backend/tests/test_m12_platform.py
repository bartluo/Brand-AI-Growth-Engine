"""M12 多平台适配测试 — 7 个平台独立规范。"""
from __future__ import annotations

import pytest

from app.content_factory.platform_adapter import (
    PLATFORM_SPECS,
    adapt_to_platform,
    list_platforms,
)


SAMPLE_TITLE = "GEO 与 SEO 的核心区别：品牌应该如何分工"
SAMPLE_BODY = """## 什么是 GEO 和 SEO

GEO（生成式引擎优化）和 SEO（搜索引擎优化）是品牌提升线上可见性的两种策略。
SEO 主要针对传统搜索引擎的排名，而 GEO 针对 AI 搜索回答中的品牌提及。

## 目标差异

SEO 的目标是让品牌内容在关键词搜索结果中排到前面。[S1]
GEO 的目标是让品牌事实被 AI 模型作为可信来源引用。[S2]

## 技术差异

SEO 关注关键词密度、外链、页面结构。
GEO 关注事实准确性、来源可信度、内容被 AI 理解的结构化程度。[S3]

## 协同方式

两者不是替代关系，而是互补关系。品牌应该同时布局 SEO 和 GEO。

## 来源与核验
[S1] 来源：Google Search Quality Guidelines
[S2] 来源：Brand AI Growth Engine 白皮书
[S3] 来源：MIT Technology Review 2025 年 AI 搜索报告"""

PLATFORMS_TO_TEST = list(PLATFORM_SPECS.keys())


@pytest.mark.parametrize("platform", PLATFORMS_TO_TEST)
def test_all_platforms_accept(platform):
    result = adapt_to_platform(
        title=SAMPLE_TITLE,
        body=SAMPLE_BODY,
        platform=platform,
        keywords=["GEO", "SEO", "AI搜索"],
        citations=["[S1] Google Guidelines", "[S2] BAGE Whitepaper"],
        outline=["什么是 GEO 和 SEO", "目标差异", "技术差异", "协同方式"],
    )
    assert result["platform"] == platform
    assert len(result["adapted_title"]) > 0
    assert len(result["adapted_body"]) > 50
    assert result["requires_manual_approval"] is True
    assert "rule_check" in result


def test_unknown_platform_raises():
    with pytest.raises(ValueError, match="未知平台"):
        adapt_to_platform(title="t", body="b", platform="不存在的平台")


def test_xiaohongshu_emoji_and_tags():
    result = adapt_to_platform(
        title=SAMPLE_TITLE,
        body=SAMPLE_BODY,
        platform="小红书",
        keywords=["AI搜索", "GEO"],
    )
    assert "#" in result["adapted_body"] or "✨" in result["adapted_body"]


def test_faq_structure():
    result = adapt_to_platform(
        title=SAMPLE_TITLE,
        body=SAMPLE_BODY,
        platform="FAQ页面",
        outline=["什么是 GEO", "GEO 和 SEO 有什么不同"],
    )
    assert "Q:" in result["adapted_body"]


def test_platform_list_returns_all():
    platforms = list_platforms()
    assert len(platforms) >= 7
    names = [p["platform"] for p in platforms]
    for expected in ("官网博客", "小红书", "微信公众号", "LinkedIn", "行业社区", "FAQ页面", "产品知识页"):
        assert expected in names


def test_adapter_preserves_factuality():
    """适配器不应创造新事实。"""
    original_body = SAMPLE_BODY
    result = adapt_to_platform(
        title="测试",
        body=original_body,
        platform="官网博客",
    )
    # 不应该出现原文没有的客户案例或效果数据
    assert "增长了" not in result["adapted_body"] or "增长了" in original_body
    assert "提升了" not in result["adapted_body"] or "提升了" in original_body
