"""M05 选题评分、事实核验与质量评分测试。"""
from app.content_factory.planning import score_priority
from app.content_factory.quality import fact_check, quality_score


def test_priority_score_has_explained_reasons() -> None:
    score, reasons = score_priority(
        intent="transactional",
        content_type="solution",
        priority=5,
        keyword_count=4,
        has_outline=True,
        funnel_stage="decision",
    )
    assert score > 80
    assert reasons["total"] == score
    assert "搜索意图价值" in reasons


def test_fact_check_flags_unnumbered_claims_and_fabrication() -> None:
    body = "SoloAgent 可以提升效率 30%。我们有客户案例和媒体报道。详见 [S1]。"
    sources = [{"id": "S1", "status": "verified"}]
    report = fact_check(body, sources, [])
    assert report["passed"] is False
    assert len(report["unverifiable_items"]) >= 2


def test_fact_check_accepts_cited_sources() -> None:
    body = "SoloAgent 提供 AI 可见性监测能力[S1]。系统不会承诺控制第三方推荐结果[S1]。"
    sources = [{"id": "S1", "status": "verified"}]
    report = fact_check(body, sources, [])
    assert report["passed"] is True
    assert "[S1]" in report["citations_used"]


def test_quality_score_seven_categories() -> None:
    body = """# 标题

这是回答目标问题的开头段落[S1]。

## 方法
建议用户检查品牌事实、知识库和官网可访问性[S1]。

## 来源与核验
[S1] 品牌事实
"""
    topic = {
        "title": "标题",
        "keywords": ["品牌事实", "知识库", "官网"],
        "outline": ["方法", "来源"],
        "target_question": "如何检查品牌事实和官网？",
    }
    sources = [{"id": "S1", "status": "verified"}]
    facts = fact_check(body, sources, [])
    scores = quality_score(body=body, title="标题", topic=topic, sources=sources, fact_report=facts)
    assert set(scores["categories"]) == {
        "information_accuracy",
        "completeness",
        "original_value",
        "user_value",
        "structure_clarity",
        "search_intent_match",
        "source_credibility",
    }
    assert all("rule" in value and "evidence" in value for value in scores["categories"].values())


def test_duplicate_content_lowers_originality() -> None:
    body = "这是一段用于重复检测的内容。" * 50
    report = fact_check(body + "[S1]", [{"id": "S1", "status": "verified"}], [body])
    assert report["duplicate_similarity"] >= 0.75
    assert any(w["code"] == "DUPLICATE_CONTENT" for w in report["warnings"])
