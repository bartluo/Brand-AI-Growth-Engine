"""M12 意图识别器测试。"""
from __future__ import annotations

from app.content_factory.intent_recognizer import recognize_intent


def test_basic_informational():
    result = recognize_intent("什么是 GEO？", brand_keywords=["GEO"])
    assert result["final_intent"] in ("informational", "industry_education"), f"got {result['final_intent']}"


def test_commercial_with_product():
    result = recognize_intent("SoloAgent 有哪些核心功能？", brand_name="SoloAgent",
                              product_names=["SoloAgent 平台"])
    assert result["final_intent"] == "commercial"
    assert result["confidence"] > 0.5


def test_transactional_price():
    result = recognize_intent("SoloAgent 多少钱？价格怎么算？", brand_name="SoloAgent")
    assert result["final_intent"] in ("transactional", "commercial")


def test_navigational_official():
    result = recognize_intent("SoloAgent 官网在哪里？", brand_name="SoloAgent")
    assert result["final_intent"] == "navigational"


def test_comparison():
    result = recognize_intent("GEO 与 SEO 有什么区别？")
    assert result["final_intent"] in ("comparison", "informational")


def test_evidence_includes_brand_hit():
    result = recognize_intent("SoloAgent 怎么样？", brand_name="SoloAgent")
    assert "SoloAgent" in result["evidence"]["brand_hits"]


def test_funnel_stage():
    result = recognize_intent("什么是 GEO？")
    assert result["suggested_funnel_stage"] in ("awareness", "consideration")

    result = recognize_intent("买哪个好？")
    assert result["suggested_funnel_stage"] == "decision"


def test_scores_structure():
    result = recognize_intent("什么是 AI 可见性？")
    assert "scores" in result
    assert "informational" in result["scores"]
    assert "score" in result["scores"]["informational"]
    assert "signals" in result["scores"]["informational"]
    # 每个意图都有 0-100 分
    for intent, data in result["scores"].items():
        assert 0 <= data["score"] <= 100
