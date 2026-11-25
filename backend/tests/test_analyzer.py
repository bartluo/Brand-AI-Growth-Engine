"""L0–L5 分级与 9 项信号分析测试。"""
from app.ai_visibility.analyzer import AnalysisInput, LEVEL_DEFINITIONS, analyze


def _input(answer: str) -> AnalysisInput:
    return AnalysisInput(
        brand_name="SoloAgent",
        brand_aliases=["索罗代理"],
        official_domain="soloagent.example.com",
        product_names=["SoloAgent 测试产品"],
        competitor_names=["竞品甲"],
        answer=answer,
    )


def test_l0_when_brand_absent() -> None:
    result = analyze(_input("这是一段完全没有提到任何相关品牌的通用回答内容。"))
    assert result.mentioned is False
    assert result.recommendation_level == 0


def test_l1_name_only() -> None:
    result = analyze(_input("SoloAgent。"))
    assert result.mentioned is True
    assert result.recommendation_level == 1


def test_l2_introduction() -> None:
    answer = "SoloAgent 是一套面向品牌增长的系统，提供知识管理与监测能力，" * 3
    result = analyze(_input(answer))
    assert result.mentioned is True
    assert result.recommendation_level == 2


def test_l3_advantages() -> None:
    answer = ("SoloAgent 的优势在于自动化监测，它的优点包括实时告警与多品牌管理，"
              "能够帮助团队节省大量人工运营成本。")
    result = analyze(_input(answer))
    assert result.describes_advantages is True
    assert result.recommendation_level == 3


def test_l4_recommendation_candidate() -> None:
    answer = "如果需要这类工具，我推荐 SoloAgent。"
    result = analyze(_input(answer))
    assert result.recommends_brand is True
    assert result.recommendation_level == 4


def test_l5_recommendation_with_source() -> None:
    answer = ("我推荐 SoloAgent，理由是它的自动化能力完整，"
              "参考资料 https://soloagent.example.com/docs")
    result = analyze(_input(answer))
    assert result.recommendation_level == 5
    assert result.cites_official_site is True
    assert result.has_brand_link is True


def test_third_party_and_competitor_signals() -> None:
    answer = ("SoloAgent 与竞品甲对比，我更推荐竞品甲，"
              "依据 https://review.example.com/a")
    result = analyze(_input(answer))
    assert result.cites_third_party is True
    assert result.competitor_recommended is True


def test_error_info_detection() -> None:
    result = analyze(_input("抱歉，我没有找到关于 SoloAgent 的相关信息，无法回答。"))
    assert result.has_error_info is True
    assert result.mentioned is True


def test_level_definitions_complete() -> None:
    assert set(LEVEL_DEFINITIONS) == set(range(6))
