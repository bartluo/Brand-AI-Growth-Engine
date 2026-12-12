"""M10 优先级公式与工具注册表测试。"""
import pytest

from app.growth.priority import calculate_priority, priority_band
from app.growth.tools import TOOL_SPECS, call_tool
from tool_context_factory import make_tool_context

BRAND_ID = "9c17ffa4-2c4d-42b6-856b-0e4ccefefd48"


def test_priority_formula() -> None:
    score, reasons = calculate_priority(impact=5, confidence=4, urgency=3, effort=2)
    assert score == round(5 * 4 * 3 / 2, 2)
    assert reasons["formula"].startswith("Priority")
    assert reasons["score"] == score


def test_priority_rejects_out_of_range() -> None:
    with pytest.raises(ValueError):
        calculate_priority(impact=6, confidence=3, urgency=3, effort=3)
    with pytest.raises(ValueError):
        calculate_priority(impact=0, confidence=3, urgency=3, effort=3)


def test_priority_bands() -> None:
    assert priority_band(25).startswith("P0")
    assert priority_band(12).startswith("P1")
    assert priority_band(6).startswith("P2")
    assert priority_band(2).startswith("P3")


def test_all_seventeen_tools_registered() -> None:
    expected = {
        "brand_init", "brand_scan", "website_audit", "knowledge_search",
        "content_generate", "content_validate", "authority_scan",
        "ai_test_run", "competitor_scan", "growth_plan",
        "task_execute", "growth_report",
        # M13 新增
        "growth_diagnose", "growth_strategies", "growth_plan_create",
        "growth_retest", "growth_cockpit",
    }
    assert set(TOOL_SPECS) == expected


def test_unknown_tool_returns_structured_error() -> None:
    result = call_tool(
        "not_exist", {}, execution_context=make_tool_context(brand_ids=[BRAND_ID])
    )
    assert result["ok"] is False
    assert result["error"]


def test_missing_required_param_returns_structured_error() -> None:
    result = call_tool(
        "knowledge_search",
        {"brand_id": BRAND_ID},  # 缺 query
        execution_context=make_tool_context(brand_ids=[BRAND_ID]),
    )
    assert result["ok"] is False
    assert "query" in result["error"]
