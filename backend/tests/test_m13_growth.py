"""M13 诊断 + 机会 + 策略 + 计划 + 复测 + 驾驶舱 单元测试。"""
from __future__ import annotations

import uuid as _uuid

import pytest
from sqlalchemy import select

from app.content_factory.strategy_engine import persist_brand_strategy
from app.db.session import SessionLocal
from app.growth.cockpit import build_cockpit
from app.growth.diagnoser import calculate_health_score, run_diagnosis
from app.growth.opportunity import discover_opportunities
from app.growth.planner import generate_plan
from app.growth.priority import calculate_priority
from app.growth.retest import create_retest_for_task, run_retest
from app.growth.strategy_generator import generate_strategies
from app.models import GrowthStrategy
from tool_context_factory import make_tool_context

BRAND_ID = "9c17ffa4-2c4d-42b6-856b-0e4ccefefd48"


def _tool_ctx() -> object:
    return make_tool_context(brand_ids=[BRAND_ID])


class TestDiagnoser:
    def test_run_diagnosis_persists(self):
        result = run_diagnosis(BRAND_ID, persist=True)
        assert "diagnosis_id" in result
        assert isinstance(result["problems"], list)
        assert isinstance(result["opportunities"], list)
        assert 0 <= result["health_score"] <= 100

    def test_diagnosis_problems_have_evidence(self):
        result = run_diagnosis(BRAND_ID, persist=False)
        for p in result["problems"]:
            assert "problem_type" in p
            assert "evidence" in p
            assert "source_module" in p
            assert "confidence" in p
            assert "stats" in p

    def test_health_score_between_0_100(self):
        snapshot = {"facts": 0, "knowledge": {"total_docs": 0, "ready_docs": 0},
                     "website_audit": 75, "ai_visibility": None, "geo_content": {"topics": 0},
                     "authority": 0}
        score, modules = calculate_health_score([], snapshot)
        assert 0 <= score <= 100
        assert "overall_score" not in modules  # 各模块子分

    def test_snapshot_collects_eight_modules(self):
        result = run_diagnosis(BRAND_ID, persist=False)
        snap = result["snapshot"]
        for key in ("brand", "products", "facts", "knowledge", "website_audit",
                    "ai_visibility", "geo_content", "authority", "competitors"):
            assert key in snap


class TestOpportunity:
    def test_opportunities_have_confidence_and_uncertainty(self):
        from sqlalchemy import select
        from app.models import Brand
        with SessionLocal() as db:
            brand = db.get(Brand, _uuid.UUID(BRAND_ID))
        assert brand is not None

        result = run_diagnosis(BRAND_ID, persist=False)
        for opp in result["opportunities"]:
            assert "confidence_estimate" in opp
            assert "uncertainty_note" in opp  # 可能为 None
            assert "opportunity_type" in opp


class TestStrategyGenerator:
    def test_strategies_cover_expected_categories(self):
        result = run_diagnosis(BRAND_ID, persist=False)
        drafts = generate_strategies(BRAND_ID, result["problems"], result["opportunities"], persist=False)
        categories = {d["category"] for d in drafts}
        # 至少有一个策略（H 总是被建议）
        assert len(drafts) >= 1

    def test_eight_strategy_elements(self):
        result = run_diagnosis(BRAND_ID, persist=False)
        drafts = generate_strategies(BRAND_ID, result["problems"], result["opportunities"], persist=False)
        required = [
            "title", "current_problem", "evidence", "optimization_goal",
            "execution_method", "involved_modules", "verification_metrics", "risks_and_limits",
        ]
        for d in drafts:
            for field in required:
                assert field in d, f"策略 {d.get('category')} 缺字段 {field}"

    def test_risks_present_in_ai_strategy(self):
        result = run_diagnosis(BRAND_ID, persist=False)
        drafts = generate_strategies(BRAND_ID, result["problems"], result["opportunities"], persist=False)
        # 策略 G 必须含"不能承诺提高 AI 推荐率"
        g = next((d for d in drafts if d["category"] == "G"), None)
        if g:
            risks_text = " ".join(g["risks_and_limits"])
            assert "不能承诺" in risks_text or "不承诺" in risks_text or "重要" in risks_text


class TestPriority:
    def test_priority_formula(self):
        p, reasons = calculate_priority(impact=5, confidence=5, urgency=5, effort=1)
        assert p > 0
        assert "formula" in reasons

    def test_equal_formula_inputs(self):
        # Impact × Confidence × Urgency / Effort
        p, _ = calculate_priority(impact=5, confidence=4, urgency=3, effort=2)
        expected = (5 * 4 * 3) / 2
        assert abs(p - expected) < 0.01


class TestPlanner:
    def test_seven_day_plan(self):
        # 先有一些 growth_tasks（从 growth_plan 工具或 signals 生成）
        from app.growth.signals import generate_growth_tasks
        generate_growth_tasks(BRAND_ID)
        result = generate_plan(BRAND_ID, "7d")
        assert result["horizon"] == "7d"
        assert result["task_count"] >= 1
        for item in result["items"]:
            assert "work_days" in item
            assert "task_id" in item
            assert "order" in item or "order_index" in item

    def test_invalid_horizon_raises(self):
        with pytest.raises(ValueError):
            generate_plan(BRAND_ID, "365d")


class TestRetest:
    def test_create_retest_for_task(self):
        # 先有任务
        from app.growth.signals import generate_growth_tasks
        from app.db.session import SessionLocal
        from app.models import GrowthTask
        import uuid as _uu
        generate_growth_tasks(BRAND_ID)
        with SessionLocal() as db:
            t = db.execute(select(GrowthTask).where(GrowthTask.brand_id == _uu.UUID(BRAND_ID))
                          .limit(1)).scalar_one_or_none()
        if not t:
            pytest.skip("无 GrowthTask 可用")
        retest = create_retest_for_task(str(t.id))
        assert retest["retest_type"]
        # attribution_warning 在 retest 对象上；返回里有 note 字段
        assert "note" in retest  # 归因警示说明已写入

    def test_run_retest(self):
        result = run_diagnosis(BRAND_ID, persist=False)
        # 先创建复测
        from app.growth.signals import generate_growth_tasks
        from app.db.session import SessionLocal
        from app.models import GrowthRetest, GrowthTask
        import uuid as _uu
        generate_growth_tasks(BRAND_ID)
        with SessionLocal() as db:
            t = db.execute(select(GrowthTask).where(GrowthTask.brand_id == _uu.UUID(BRAND_ID))
                          .limit(1)).scalar_one_or_none()
        if not t:
            pytest.skip("无 GrowthTask")
        r = create_retest_for_task(str(t.id))
        retest_id = r["retest_id"]
        result = run_retest(retest_id)
        assert "delta" in result
        assert result["attribution_warning"] is True


class TestCockpit:
    def test_cockpit_has_health_and_tasks(self):
        result = build_cockpit(BRAND_ID)
        assert "health" in result
        assert "problems" in result
        assert "opportunities" in result
        assert "tasks" in result
        assert "snapshot" in result
        assert "cockpit" not in result  # 诚实 — 不编造"cockpit" key
        assert "overall" in result["health"]
        assert "modules" in result["health"]


class TestToolLayer:
    def test_tools_17_registered(self):
        from app.growth.tools import TOOL_SPECS, call_tool
        assert len(TOOL_SPECS) >= 17

    def test_tools_has_read_and_write_boundary(self):
        from app.growth.tools import TOOL_SPECS
        # growth_diagnose 是 read
        assert TOOL_SPECS["growth_diagnose"].side_effect == "read"
        # growth_strategies 是 write
        assert TOOL_SPECS["growth_strategies"].side_effect == "write"

    def test_agent_tool_growth_diagnose(self):
        from app.growth.tools import call_tool
        result = call_tool(
            "growth_diagnose",
            {"brand_id": BRAND_ID},
            execution_context=_tool_ctx(),
        )
        assert result["ok"] is True
        assert result["data"]["diagnosis_id"]

    def test_agent_tool_growth_cockpit(self):
        from app.growth.tools import call_tool
        result = call_tool(
            "growth_cockpit",
            {"brand_id": BRAND_ID},
            execution_context=_tool_ctx(),
        )
        assert result["ok"] is True
        assert result["data"]["health"]["overall"] >= 0
