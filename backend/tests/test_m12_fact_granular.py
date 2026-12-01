"""M12 细粒度事实核验测试 — 5 状态机。"""
from __future__ import annotations

from app.content_factory.fact_granular import verify_statements


def _sources(confidence_pairs: list[tuple]) -> list[dict]:
    """构造来源列表，每个 (id, status, confidence)。"""
    result = []
    for sid, status, conf in confidence_pairs:
        result.append({"id": sid, "status": status, "confidence": conf})
    return result


def test_verified_with_good_source():
    body = "系统支持 50 种以上 AI 模型 [S1]。品牌成立于 2023 年 [S2]。"
    sources = _sources([("S1", "brand_provided", 95), ("S2", "verified", 85)])
    result = verify_statements(body, sources)
    assert result["overall_passed"] is True
    assert result["summary"]["VERIFIED"] >= 1


def test_unverified_missing_citation():
    body = "用户增长率提升了 300%。市场份额第一。"
    # 无来源
    result = verify_statements(body, [])
    assert result["overall_passed"] is False
    assert result["summary"]["UNVERIFIED"] >= 1


def test_sensitive_customer_case_needs_review():
    body = "某客户案例显示使用后增长了 200% [S1]。"
    sources = _sources([("S1", "external", 50)])
    result = verify_statements(body, sources)
    # 敏感词 "客户案例" 应触发 NEEDS_REVIEW
    assert result["summary"]["NEEDS_REVIEW"] >= 1


def test_low_confidence_source():
    body = "系统有 10 种核心功能 [S1]。"
    sources = _sources([("S1", "external", 40)])
    result = verify_statements(body, sources)
    # 来源置信度不足 70 → UNVERIFIED
    # 注意：feature_statement 且有引用但置信度不够 → UNVERIFIED
    assert result["summary"]["UNVERIFIED"] >= 1


def test_statements_have_evidence():
    body = "产品定价 199 美元/月 [S1]。支持 API 调用 [S2]。"
    sources = _sources([("S1", "brand_provided", 90), ("S2", "document", 85)])
    result = verify_statements(body, sources)
    for stmt in result["statements"]:
        assert "reason" in stmt
        assert "evidence" in stmt
        assert stmt["fact_type"] is not None


def test_narrative_text_skipped():
    """纯叙述性文字（非事实声明）不应进入 statements。"""
    body = "本文介绍了品牌的发展历程和核心价值。让我们一起探索。"
    result = verify_statements(body, [])
    assert result["total_statements"] == 0


def test_summary_counts_all_statuses():
    body = "数字声明 42% [S1]。另一个数字 100 [S2]。效果增长了 [S3]。"
    sources = _sources([("S1", "brand_provided", 90), ("S2", "external", 30), ("S3", "verified", 80)])
    result = verify_statements(body, sources)
    assert "VERIFIED" in result["summary"]
    assert "UNVERIFIED" in result["summary"]
    # 总和应等于 total
    total = sum(result["summary"].values())
    assert total == result["total_statements"]


def test_overall_passed_no_unverified():
    """overall_passed 只接受 0 个 UNVERIFIED/CONTRADICTED 的情况。"""
    # 全部 VERIFIED
    body = "核心功能 [S1]。另一点 [S2]。"
    sources = _sources([("S1", "brand_provided", 90), ("S2", "verified", 85)])
    result = verify_statements(body, sources)
    assert result["summary"]["UNVERIFIED"] == 0
    assert result["summary"]["CONTRADICTED"] == 0
    assert result["overall_passed"] is True
