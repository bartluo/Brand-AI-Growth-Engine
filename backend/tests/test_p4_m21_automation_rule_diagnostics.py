"""P4-M21 自动化规则效果诊断与优化建议专项测试（真实数据库）。

覆盖（26 项，与授权清单逐条对应）：
 1  正常规则诊断
 2  失败率异常
 3  重试率异常
 4  样本量不足（insufficient_data）
 5  无运行数据（not_computable）
 6  无任务产出
 7  任务长期未完成
 8  关联覆盖率低
 9  有任务但无转化证据
10  不同归因模型隔离
11  同一转化去重
12  不同规则隔离
13  不同规则版本隔离
14  历史诊断不可被覆盖
15  诊断重复执行幂等
16  证据快照可追溯
17  不可计算原因正确
18  跨品牌访问拒绝
19  未授权角色拒绝
20  只读角色权限正确
21  建议状态转换合法
22  非法状态转换拒绝
23  人工审核历史完整
24  GET 无写入副作用
25  不修改 M17/M18 规则状态
26  M14-M20 关键回归

所有断言均基于真实数据库读写，不使用 Mock 结果作为验收依据。
诊断与建议只读 M17-M20 数据，绝不修改规则配置或状态。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text

from app.auth.context import AuthContext
from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    Brand,
    ContentAsset,
    GrowthAutomationRule,
    GrowthAutomationRun,
    GrowthAutomationRuleVersion,
    GrowthAutomationSimulation,
    TeamMember,
    TrackingEvent,
    TrackingProperty,
    UserBrandPermission,
    UserOrgMember,
)
from app.models.automation_conversion import AutomationConversionLink
from app.models.automation_diagnostics import (
    AutomationDiagnostic,
    AutomationDiagnosticRecommendation,
    AutomationDiagnosticRecommendationReview,
)
from app.models.growth_execution import GrowthExecutionPlan, GrowthExecutionTask
from app.models.growth_performance import GrowthDecision
from app.models.tracking import ConversionAttribution, ConversionDefinition

NOW = datetime.now(timezone.utc)
DAY = NOW.replace(hour=0, minute=0, second=0, microsecond=0)
API = "/api/v1/growth-automation/diagnostics"
THRESHOLDS = {
    "min_runs": 5,
    "failure_rate_high": 0.3,
    "retry_rate_high": 0.3,
    "consecutive_failures": 3,
    "no_task_min_runs": 10,
    "task_completion_low": 0.3,
    "task_long_unfinished_days": 7,
    "linkage_coverage_low": 0.3,
    "no_conversion_min_runs": 10,
    "min_conversion_sample": 3,
}


# ============================================================
# 基础设施（真实数据库 + 真实 RBAC）
# ============================================================


def override_get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def env():
    return {"orgs": {}, "users": {}}


@pytest.fixture(scope="module")
def client(env):
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    with SessionLocal() as db:
        db.execute(text("TRUNCATE TABLE users, organizations, teams, brands RESTART IDENTITY CASCADE"))
        db.commit()


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def error_code(resp) -> str:
    body = resp.json()
    return body.get("code") or (body.get("detail") or {}).get("code")


def register(client: TestClient, env, name: str):
    email = f"p4m21-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M21 {name} Org",
        },
    )
    assert_status(resp, 200)
    token = resp.json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=auth)
    user_id = uuid.UUID(me.json()["user"]["id"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    env["orgs"][token] = org_id
    env["users"][token] = user_id
    return auth, str(user_id)


def _downgrade_role(user_id: str, role_code: str) -> None:
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(
            UserOrgMember.__table__.update()
            .where(UserOrgMember.user_id == uid)
            .values(role_code=role_code)
        )
        db.execute(
            TeamMember.__table__.update().where(TeamMember.user_id == uid).values(role_code=role_code)
        )
        db.execute(
            UserBrandPermission.__table__.update()
            .where(UserBrandPermission.user_id == uid)
            .values(role_code=role_code)
        )
        db.commit()


@pytest.fixture(scope="module")
def admin(client, env):
    return register(client, env, "诊断主账号")


@pytest.fixture(scope="module")
def other_admin(client, env):
    return register(client, env, "另一组织账号")


@pytest.fixture(scope="module")
def viewer(client, env):
    auth_user, user_id = register(client, env, "只读角色账号")
    _downgrade_role(user_id, "viewer")
    return auth_user, user_id


@pytest.fixture(scope="module")
def publisher(client, env):
    """仅 content.publish 的角色（验证 implement 需要发布权限）。"""
    auth_user, user_id = register(client, env, "发布角色账号")
    _downgrade_role(user_id, "publisher")
    return auth_user, user_id


@pytest.fixture(scope="module")
def outsider(client, env, admin):
    auth_user, user_id = register(client, env, "无品牌权限账号")
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uid))
        db.commit()
    return auth_user, user_id


def create_brand(env, auth: dict, name: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=f"p4m21-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][auth["Authorization"].split()[1]],
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_rule(db, brand_id: uuid.UUID, **kwargs) -> uuid.UUID:
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=kwargs.get("name", f"M21规则-{uuid.uuid4().hex[:8]}"),
        description="",
        trigger_event_type=kwargs.get("trigger_event_type", "content.published"),
        trigger_conditions={},
        precondition={},
        action_type="create_task",
        action_params={},
        priority=100,
        max_retries=3,
        retry_interval_seconds=60,
        status=kwargs.get("status", "active"),
        current_version=kwargs.get("current_version", 1),
        created_by="test",
    )
    db.add(rule)
    db.commit()
    return rule.id


def make_run(
    db,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    status: str = "succeeded",
    rule_version: int = 1,
    retry_count: int = 0,
    failure_class: str | None = None,
    created_at: datetime | None = None,
    execution_task_id: uuid.UUID | None = None,
) -> uuid.UUID:
    run = GrowthAutomationRun(
        brand_id=brand_id,
        rule_id=rule_id,
        rule_version=rule_version,
        rule_snapshot={},
        status=status,
        precondition_result={},
        planned_action={},
        idempotent_key=f"{uuid.uuid4().hex}:{rule_id}:{rule_version}",
        retry_count=retry_count,
        failure_class=failure_class,
        created_at=created_at or DAY + timedelta(hours=1),
        finished_at=(created_at or DAY + timedelta(hours=1)) + timedelta(minutes=1),
        execution_task_id=execution_task_id,
    )
    db.add(run)
    db.commit()
    return run.id


def make_plan(db, brand_id: uuid.UUID) -> uuid.UUID:
    decision = GrowthDecision(
        brand_id=brand_id,
        target_label="M21 测试决策",
        decision_type="increase_investment",
        status="approved",
        created_by="test",
    )
    db.add(decision)
    db.commit()
    plan = GrowthExecutionPlan(
        brand_id=brand_id,
        decision_id=decision.id,
        plan_name=f"M21计划-{uuid.uuid4().hex[:6]}",
        objective="",
        status="draft",
        priority="medium",
        created_by="test",
    )
    db.add(plan)
    db.commit()
    return plan.id


def make_task(
    db,
    brand_id: uuid.UUID,
    plan_id: uuid.UUID,
    run_id: uuid.UUID,
    status: str = "pending",
    seq: int = 1,
    created_at: datetime | None = None,
    content_asset_id: uuid.UUID | None = None,
) -> uuid.UUID:
    task = GrowthExecutionTask(
        brand_id=brand_id,
        execution_plan_id=plan_id,
        task_type="content_create",
        title=f"M21任务-{uuid.uuid4().hex[:6]}",
        description="",
        priority="medium",
        status=status,
        external_reference=f"auto:{run_id}:{seq}",
        created_at=created_at or DAY + timedelta(hours=1),
        content_asset_id=content_asset_id,
    )
    db.add(task)
    db.commit()
    return task.id


def make_asset(db, brand_id: uuid.UUID) -> uuid.UUID:
    asset = ContentAsset(
        brand_id=brand_id,
        title=f"M21资产-{uuid.uuid4().hex[:6]}",
        content_type="article",
        target_audience="决策者",
        target_question="如何选择？",
        keywords=[],
        outline=[],
        body="测试内容。",
        status="published",
        current_version=1,
    )
    db.add(asset)
    db.commit()
    return asset.id


def make_property(db, brand_id: uuid.UUID) -> uuid.UUID:
    prop = TrackingProperty(
        brand_id=brand_id,
        property_name="M21 测试属性",
        public_tracking_key=f"pk-m21-{uuid.uuid4().hex[:24]}",
        tracking_status="active",
        allowed_domains=["example.com"],
        configuration={"retention_days": 400},
        created_by="test",
    )
    db.add(prop)
    db.commit()
    return prop.id


def make_conversion(
    db,
    brand_id: uuid.UUID,
    prop_id: uuid.UUID,
    model: str,
    asset_id: uuid.UUID | None = None,
    event_name: str = "signup",
) -> tuple[uuid.UUID, uuid.UUID]:
    """落库一条真实转化事件 + 一条归因记录，返回 (event_id, attribution_id)。"""
    definition = db.scalar(
        select(ConversionDefinition).where(
            ConversionDefinition.brand_id == brand_id,
            ConversionDefinition.event_name == event_name,
        )
    )
    if definition is None:
        definition = ConversionDefinition(
            brand_id=brand_id,
            event_name=event_name,
            display_name=f"转化目标-{event_name}",
            conversion_type="signup",
            value_configuration={"mode": "none"},
            is_active=True,
            created_by="test",
        )
        db.add(definition)
        db.commit()
    event = TrackingEvent(
        brand_id=brand_id,
        property_id=prop_id,
        event_id=f"evt-m21-{uuid.uuid4().hex[:16]}",
        event_name=event_name,
        event_type="conversion",
        visitor_id=f"visitor-{uuid.uuid4().hex[:8]}",
        session_id=f"session-{uuid.uuid4().hex[:8]}",
        event_time=DAY + timedelta(hours=2),
        page_url="https://www.example.com/thanks",
        page_path="/thanks",
        is_conversion=True,
        content_asset_id=asset_id,
    )
    db.add(event)
    db.commit()
    attribution = ConversionAttribution(
        brand_id=brand_id,
        conversion_event_id=event.id,
        visitor_id=event.visitor_id,
        session_id=event.session_id,
        content_asset_id=asset_id,
        attribution_model=model,
        attribution_snapshot={"attributed": True},
    )
    db.add(attribution)
    db.commit()
    return event.id, attribution.id


def make_link(
    db,
    brand_id: uuid.UUID,
    run_id: uuid.UUID,
    attribution_id: uuid.UUID,
    conversion_event_id: uuid.UUID,
    link_type: str = "trigger_asset_shared",
    is_valid: bool = True,
) -> uuid.UUID:
    """直接落库 M20 显式证据关联（与 M20 服务写入字段一致）。"""
    link = AutomationConversionLink(
        brand_id=brand_id,
        automation_run_id=run_id,
        conversion_attribution_id=attribution_id,
        conversion_event_id=conversion_event_id,
        link_type=link_type,
        evidence={"run_id": str(run_id), "conversion_event_id": str(conversion_event_id)},
        evidence_source="automation_event.object_id;conversion.content_asset_id",
        is_valid=is_valid,
        created_by="test",
    )
    db.add(link)
    db.commit()
    return link.id


def diagnose(client, auth, brand_id, rule_id, **overrides) -> dict:
    params = {
        "brand_id": str(brand_id),
        "date_from": (DAY - timedelta(days=1)).isoformat(),
        "date_to": (DAY + timedelta(days=2)).isoformat(),
        "timezone_offset_minutes": 480,
    }
    body: dict = {"thresholds": THRESHOLDS}
    params.update(overrides.pop("params", {}))
    if "body" in overrides:
        body = overrides.pop("body")
    resp = client.post(f"{API}/rules/{rule_id}/diagnose", params=params, json=body, headers=auth)
    assert_status(resp, 200)
    return resp.json()


def latest_diag(db, brand_id, rule_id, diag_type: str, rule_version: int = 1) -> AutomationDiagnostic:
    with SessionLocal() as s:
        row = s.scalar(
            select(AutomationDiagnostic)
            .where(
                AutomationDiagnostic.brand_id == brand_id,
                AutomationDiagnostic.rule_id == rule_id,
                AutomationDiagnostic.rule_version == rule_version,
                AutomationDiagnostic.diagnosis_type == diag_type,
            )
            .order_by(AutomationDiagnostic.created_at.desc())
            .limit(1)
        )
        assert row is not None, f"缺少 {diag_type} 诊断记录"
        s.expunge(row)
        return row


def count_rows(model) -> int:
    with SessionLocal() as s:
        return int(s.scalar(select(func.count()).select_from(model)) or 0)


def list_recos(db, brand_id, rule_id) -> list[AutomationDiagnosticRecommendation]:
    with SessionLocal() as s:
        rows = s.scalars(
            select(AutomationDiagnosticRecommendation)
            .where(
                AutomationDiagnosticRecommendation.brand_id == brand_id,
                AutomationDiagnosticRecommendation.rule_id == rule_id,
            )
            .order_by(AutomationDiagnosticRecommendation.created_at.asc())
        ).all()
        for row in rows:
            s.expunge(row)
        return list(rows)


# ============================================================
# 共享数据：主品牌
# ============================================================


@pytest.fixture(scope="module")
def brand(env, admin):
    return create_brand(env, admin[0], "M21 主品牌")


@pytest.fixture(scope="module")
def other_brand(env, other_admin):
    return create_brand(env, other_admin[0], "M21 其他品牌")


# ============================================================
# 1 正常规则诊断
# ============================================================


def test_01_normal_rule_diagnosis(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(8):
            make_run(db, brand, rule_id, status="succeeded")
    result = diagnose(client, admin[0], brand, rule_id)
    assert result["rule_version"] == 1
    assert result["diagnostics_created"] == 4
    assert result["diagnostics_skipped_idempotent"] == 0

    diag = latest_diag(db, brand, rule_id, "execution_reliability")
    assert diag.conclusion_status == "normal"
    assert diag.severity == "info"
    assert diag.evidence_summary["success_rate"] == 1.0
    assert diag.evidence_summary["failure_rate"] == 0.0
    assert len(diag.linked_record_ids["run_ids"]) == 8
    assert diag.data_sufficiency == "sufficient"


# ============================================================
# 2 失败率异常
# ============================================================


def test_02_failure_rate_abnormal(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(4):
            make_run(db, brand, rule_id, status="succeeded")
        for _ in range(6):
            make_run(db, brand, rule_id, status="failed", failure_class="transient")
    diagnose(client, admin[0], brand, rule_id)
    diag = latest_diag(db, brand, rule_id, "execution_reliability")
    assert diag.conclusion_status == "critical"
    assert diag.severity == "critical"
    ev = diag.evidence_summary
    # 分母明确为已完成运行实例
    assert ev["completed"] == 10
    assert ev["failure_rate"] == 0.6
    assert ev["denominators"]["failure_rate"].startswith("已完成运行实例")
    assert ev["concentrated_failure_class"] == "transient"
    # 建议必须携带真实证据，且只建议人工检查，不自动修改规则
    recos = [r for r in list_recos(None, brand, rule_id) if r.rule_version == 1]
    assert any(r.recommendation_type == "check_failure_reasons" for r in recos)
    for r in recos:
        assert r.evidence and r.problem and r.action and r.risk_note
        assert r.status == "pending_review"


# ============================================================
# 3 重试率异常
# ============================================================


def test_03_retry_rate_abnormal(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="succeeded", retry_count=2)
        for _ in range(4):
            make_run(db, brand, rule_id, status="succeeded", retry_count=0)
    diagnose(client, admin[0], brand, rule_id)
    diag = latest_diag(db, brand, rule_id, "execution_reliability")
    assert diag.conclusion_status == "attention"
    ev = diag.evidence_summary
    assert ev["retried_runs"] == 6
    assert ev["retry_rate"] == 0.6
    assert ev["denominators"]["retry_rate"] == "窗口内运行总数"


# ============================================================
# 4 样本量不足
# ============================================================


def test_04_insufficient_sample(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        make_run(db, brand, rule_id, status="failed")
        make_run(db, brand, rule_id, status="succeeded")
    diagnose(client, admin[0], brand, rule_id)
    for diag_type in ("execution_reliability", "task_performance", "business_linkage", "data_quality"):
        diag = latest_diag(db, brand, rule_id, diag_type)
        assert diag.conclusion_status == "insufficient_data"
        assert diag.data_sufficiency == "insufficient"
        assert diag.insufficiency_reason
        assert "2 < 5" in diag.insufficiency_reason or "2 < 5" in diag.conclusion
    # 样本不足不得产生好坏结论类建议
    assert list_recos(None, brand, rule_id) == []


# ============================================================
# 5 无运行数据
# ============================================================


def test_05_no_run_data(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
    diagnose(client, admin[0], brand, rule_id)
    for diag_type in ("execution_reliability", "task_performance", "business_linkage"):
        diag = latest_diag(db, brand, rule_id, diag_type)
        assert diag.conclusion_status == "not_computable"
        assert diag.evidence_summary["run_total"] == 0
    dq = latest_diag(db, brand, rule_id, "data_quality")
    assert dq.conclusion_status == "not_computable"
    codes = {f["code"] for f in dq.evidence_summary["findings"]}
    assert "NO_RUN_DATA" in codes


# ============================================================
# 6 无任务产出
# ============================================================


def test_06_no_task_output(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(10):
            make_run(db, brand, rule_id, status="succeeded")
    diagnose(client, admin[0], brand, rule_id)
    diag = latest_diag(db, brand, rule_id, "task_performance")
    assert diag.conclusion_status == "attention"
    assert diag.evidence_summary["task_total"] == 0
    assert "无可归因任务产出" in diag.conclusion
    types = {r.recommendation_type for r in list_recos(None, brand, rule_id)}
    assert "check_action_config" in types or "check_trigger_conditions" in types
    # 任务产出 ≠ 转化：结论显式声明
    assert "任务产出 ≠ 业务转化" in diag.conclusion


# ============================================================
# 7 任务长期未完成
# ============================================================


def test_07_task_long_unfinished(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        plan_id = make_plan(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="succeeded")
        for i in range(4):
            run_id = make_run(db, brand, rule_id, status="succeeded")
            make_task(
                db, brand, plan_id, run_id, status="pending", seq=i + 1,
                created_at=NOW - timedelta(days=20),
            )
    diagnose(client, admin[0], brand, rule_id)
    diag = latest_diag(db, brand, rule_id, "task_performance")
    assert diag.conclusion_status == "attention"
    assert diag.evidence_summary["long_unfinished_count"] == 4
    assert len(diag.linked_record_ids["long_unfinished_task_ids"]) == 4
    types = {r.recommendation_type for r in list_recos(None, brand, rule_id)}
    assert "check_task_assignment" in types


# ============================================================
# 8 关联覆盖率低
# ============================================================


def _build_linkage_rule(db, brand_id, linked_count: int, unlinked_count: int, model="first_touch"):
    """构造运行 + 真实转化 + M20 显式证据关联（转化样本 ≥ 3）。"""
    rule_id = make_rule(db, brand_id)
    prop_id = make_property(db, brand_id)
    asset_id = make_asset(db, brand_id)
    run_ids = [
        make_run(db, brand_id, rule_id, status="succeeded", execution_task_id=None)
        for _ in range(linked_count + unlinked_count)
    ]
    linked_run_ids = run_ids[:linked_count]
    for run_id in linked_run_ids:
        event_id, attr_id = make_conversion(db, brand_id, prop_id, model, asset_id=asset_id)
        make_link(db, brand_id, run_id, attr_id, event_id)
    return rule_id


def test_08_low_linkage_coverage(client, admin, brand):
    with SessionLocal() as db:
        rule_id = _build_linkage_rule(db, brand, linked_count=1, unlinked_count=9)
    diagnose(client, admin[0], brand, rule_id)
    diag = latest_diag(db, brand, rule_id, "business_linkage")
    assert diag.conclusion_status == "attention"
    per_model = diag.evidence_summary["per_model"]
    assert per_model["first_touch"]["linkage_coverage"] == 0.1
    # 覆盖率 ≠ 转化率，结论中显式声明
    assert "关联覆盖率 ≠ 转化率" in diag.conclusion
    types = {r.recommendation_type for r in list_recos(None, brand, rule_id)}
    assert "check_content_or_campaign_linkage" in types


# ============================================================
# 9 有任务但无转化证据
# ============================================================


def test_09_tasks_without_conversion_evidence(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        plan_id = make_plan(db, brand)
        for i in range(12):
            run_id = make_run(db, brand, rule_id, status="succeeded")
            make_task(db, brand, plan_id, run_id, status="completed", seq=i + 1)
    diagnose(client, admin[0], brand, rule_id)
    task_diag = latest_diag(db, brand, rule_id, "task_performance")
    assert task_diag.evidence_summary["task_total"] == 12
    assert task_diag.evidence_summary["completed"] == 12
    link_diag = latest_diag(db, brand, rule_id, "business_linkage")
    assert link_diag.conclusion_status == "attention"
    per_model = link_diag.evidence_summary["per_model"]
    assert all(m["attributable_conversions"] == 0 for m in per_model.values())
    recos = [r for r in list_recos(None, brand, rule_id)
             if r.recommendation_type == "check_content_or_campaign_linkage"]
    assert recos
    assert "规则无效" in recos[0].risk_note
    assert "关联覆盖率" in recos[0].risk_note


# ============================================================
# 10 不同归因模型隔离
# ============================================================


def test_10_attribution_model_isolation(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        prop_id = make_property(db, brand)
        asset_id = make_asset(db, brand)
        run_ids = [make_run(db, brand, rule_id, status="succeeded") for _ in range(5)]
        # 仅 first_touch 模型存在关联
        for run_id in run_ids[:3]:
            event_id, attr_id = make_conversion(db, brand, prop_id, "first_touch", asset_id=asset_id)
            make_link(db, brand, run_id, attr_id, event_id)
    diagnose(client, admin[0], brand, rule_id)
    diag = latest_diag(db, brand, rule_id, "business_linkage")
    per_model = diag.evidence_summary["per_model"]
    assert per_model["first_touch"]["linked_runs"] == 3
    assert per_model["first_touch"]["linkage_coverage"] == 0.6
    # 其他模型不得被 first_touch 的关联污染
    for model in ("last_non_direct", "last_touch", "direct"):
        assert per_model[model]["linked_runs"] == 0
        assert per_model[model]["linkage_coverage"] == 0.0
        assert per_model[model]["attributable_conversions"] == 0
    # 不可归因数按模型独立计算，不混合
    assert per_model["last_touch"]["total_conversions"] == 0
    assert per_model["last_touch"]["unattributed_conversions"] == 0


# ============================================================
# 11 同一转化去重
# ============================================================


def test_11_same_conversion_dedup(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        prop_id = make_property(db, brand)
        asset_id = make_asset(db, brand)
        run_ids = [make_run(db, brand, rule_id, status="succeeded") for _ in range(5)]
        event_id, attr_id = make_conversion(db, brand, prop_id, "first_touch", asset_id=asset_id)
        # 三个运行关联同一个转化（同一归因记录）
        for run_id in run_ids[:3]:
            make_link(db, brand, run_id, attr_id, event_id)
    diagnose(client, admin[0], brand, rule_id)
    diag = latest_diag(db, brand, rule_id, "business_linkage")
    m = diag.evidence_summary["per_model"]["first_touch"]
    assert m["total_links"] == 3          # 关联记录 3 条
    assert m["attributable_conversions"] == 1  # 转化去重后只算 1 次
    assert m["linked_runs"] == 3          # 运行侧仍为 3 个不同运行


# ============================================================
# 12 不同规则隔离
# ============================================================


def test_12_rule_isolation(client, admin, brand):
    with SessionLocal() as db:
        bad_rule = make_rule(db, brand)
        good_rule = make_rule(db, brand)
        for _ in range(8):
            make_run(db, brand, bad_rule, status="failed", failure_class="permanent")
        for _ in range(8):
            make_run(db, brand, good_rule, status="succeeded")
    diagnose(client, admin[0], brand, bad_rule)
    diagnose(client, admin[0], brand, good_rule)
    assert latest_diag(db, brand, bad_rule, "execution_reliability").conclusion_status == "critical"
    good = latest_diag(db, brand, good_rule, "execution_reliability")
    assert good.conclusion_status == "normal"
    assert good.evidence_summary["run_total"] == 8
    assert good.evidence_summary["failed"] == 0


# ============================================================
# 13 不同规则版本隔离
# ============================================================


def test_13_rule_version_isolation(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand, current_version=2)
        # 历史版本 v1 全失败，当前版本 v2 全成功
        for _ in range(6):
            make_run(db, brand, rule_id, status="failed", rule_version=1, failure_class="transient")
        for _ in range(6):
            make_run(db, brand, rule_id, status="succeeded", rule_version=2)
    result = diagnose(client, admin[0], brand, rule_id)
    assert result["rule_version"] == 2
    diag = latest_diag(db, brand, rule_id, "execution_reliability", rule_version=2)
    assert diag.conclusion_status == "normal"
    assert diag.evidence_summary["run_total"] == 6
    assert diag.evidence_summary["failed"] == 0
    # 版本 1 的运行不得混入版本 2 的诊断
    with SessionLocal() as s:
        versions = set(
            s.scalars(
                select(GrowthAutomationRun.rule_version).where(
                    GrowthAutomationRun.id.in_(
                        [uuid.UUID(r) for r in diag.linked_record_ids["run_ids"]]
                    )
                )
            ).all()
        )
    assert versions == {2}
    assert len(diag.linked_record_ids["run_ids"]) == 6


# ============================================================
# 14 历史诊断不可被覆盖
# ============================================================


def test_14_history_not_overwritten(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="succeeded")
    diagnose(client, admin[0], brand, rule_id)
    first = latest_diag(db, brand, rule_id, "execution_reliability")
    first_id, first_conclusion = first.id, first.conclusion

    # 追加失败运行后，用不同窗口重新诊断
    with SessionLocal() as db:
        for _ in range(6):
            make_run(db, brand, rule_id, status="failed", failure_class="transient")
    diagnose(
        client, admin[0], brand, rule_id,
        params={"date_from": (DAY - timedelta(days=2)).isoformat()},
    )
    with SessionLocal() as s:
        rows = s.scalars(
            select(AutomationDiagnostic).where(
                AutomationDiagnostic.rule_id == rule_id,
                AutomationDiagnostic.diagnosis_type == "execution_reliability",
            )
        ).all()
        ids = {r.id for r in rows}
        assert first_id in ids
        assert len(rows) == 2
        # 历史记录内容保持不变（未被新诊断覆盖）
        old = s.get(AutomationDiagnostic, first_id)
        assert old.conclusion == first_conclusion
        assert old.evidence_summary["run_total"] == 6


# ============================================================
# 15 诊断重复执行幂等
# ============================================================


def test_15_diagnosis_idempotent(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="succeeded")
    before = count_rows(AutomationDiagnostic)
    reco_before = count_rows(AutomationDiagnosticRecommendation)
    first = diagnose(client, admin[0], brand, rule_id)
    assert first["diagnostics_created"] == 4
    mid_diag = count_rows(AutomationDiagnostic)
    mid_reco = count_rows(AutomationDiagnosticRecommendation)
    second = diagnose(client, admin[0], brand, rule_id)
    assert second["diagnostics_created"] == 0
    assert second["diagnostics_skipped_idempotent"] == 4
    assert second["recommendations_created"] == 0
    assert count_rows(AutomationDiagnostic) == mid_diag
    assert count_rows(AutomationDiagnosticRecommendation) == mid_reco
    assert mid_diag - before == 4


# ============================================================
# 16 证据快照可追溯
# ============================================================


def test_16_evidence_snapshot_traceable(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        run_ids = [make_run(db, brand, rule_id, status="failed", failure_class="transient") for _ in range(5)]
    diagnose(client, admin[0], brand, rule_id)
    diag = latest_diag(db, brand, rule_id, "execution_reliability")
    assert diag.window_start and diag.window_end
    assert diag.window_end > diag.window_start
    assert diag.offset_minutes == 480
    assert set(diag.linked_record_ids["failed_run_ids"]) == {str(r) for r in run_ids}
    assert diag.evidence_summary["thresholds_used"]["failure_rate_high"] == 0.3
    # 关联记录真实存在（可回查）
    with SessionLocal() as s:
        existing = set(
            str(x) for x in s.scalars(
                select(GrowthAutomationRun.id).where(
                    GrowthAutomationRun.id.in_([uuid.UUID(r) for r in diag.linked_record_ids["failed_run_ids"]])
                )
            ).all()
        )
    assert existing == set(diag.linked_record_ids["failed_run_ids"])


# ============================================================
# 17 不可计算原因正确
# ============================================================


def test_17_not_computable_reason(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        # 窗口内仅有等待中的运行（无已完成实例，成功率分母为零）
        for _ in range(6):
            make_run(db, brand, rule_id, status="waiting")
    diagnose(client, admin[0], brand, rule_id)
    diag = latest_diag(db, brand, rule_id, "execution_reliability")
    assert diag.evidence_summary["completed"] == 0
    assert diag.evidence_summary["success_rate"] is None
    assert diag.evidence_summary["failure_rate"] is None
    dq = latest_diag(db, brand, rule_id, "data_quality")
    codes = {f["code"] for f in dq.evidence_summary["findings"]}
    assert "RATE_DENOMINATOR_ZERO" in codes
    reason = next(f["reason"] for f in dq.evidence_summary["findings"] if f["code"] == "RATE_DENOMINATOR_ZERO")
    assert "分母为零" in reason


# ============================================================
# 18 跨品牌访问拒绝
# ============================================================


def test_18_cross_brand_rejected(client, admin, other_admin, brand, other_brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="succeeded")
    diagnose(client, admin[0], brand, rule_id)
    rec = list_recos(None, brand, rule_id)[0]

    params = {"brand_id": str(brand)}
    resp = client.get(f"{API}/overview", params=params, headers=other_admin[0])
    assert_status(resp, 403)
    resp = client.get(f"{API}/rules", params=params, headers=other_admin[0])
    assert_status(resp, 403)
    resp = client.get(f"{API}/rules/{rule_id}", params=params, headers=other_admin[0])
    assert_status(resp, 403)
    resp = client.get(f"{API}/recommendations/{rec.id}", headers=other_admin[0])
    assert_status(resp, 403)
    resp = client.post(
        f"{API}/recommendations/{rec.id}/review",
        params={"action": "accept"},
        json={"note": "跨品牌尝试"},
        headers=other_admin[0],
    )
    assert_status(resp, 403)
    resp = client.post(f"{API}/rules/{rule_id}/diagnose", params=params, headers=other_admin[0])
    assert_status(resp, 403)


# ============================================================
# 19 未授权角色拒绝
# ============================================================


def test_19_unauthorized_rejected(client, outsider, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
    params = {"brand_id": str(brand)}
    resp = client.get(f"{API}/overview", params=params, headers=outsider[0])
    assert_status(resp, 403)
    resp = client.post(f"{API}/rules/{rule_id}/diagnose", params=params, headers=outsider[0])
    assert_status(resp, 403)
    # 无凭证
    resp = client.get(f"{API}/overview", params=params)
    assert resp.status_code in (401, 403), resp.text


# ============================================================
# 20 只读角色权限正确
# ============================================================


def test_20_viewer_permissions(client, admin, viewer, brand):
    # 只读角色需被显式授予该品牌权限（真实 RBAC 授权表）
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="succeeded")
        db.add(
            UserBrandPermission(
                user_id=uuid.UUID(viewer[1]),
                brand_id=brand,
                role_code="viewer",
                granted_by=uuid.UUID(admin[1]),
            )
        )
        db.commit()
    # 只读角色可查看（使用主账号已持久化的诊断）
    params = {"brand_id": str(brand)}
    resp = client.get(f"{API}/overview", params=params, headers=viewer[0])
    assert_status(resp, 200)
    resp = client.get(f"{API}/rules", params=params, headers=viewer[0])
    assert_status(resp, 200)
    resp = client.get(f"{API}/rules/{rule_id}", params=params, headers=viewer[0])
    assert_status(resp, 200)
    resp = client.get(f"{API}/recommendations", params=params, headers=viewer[0])
    assert_status(resp, 200)
    # 只读角色不得触发诊断或审核
    resp = client.post(f"{API}/rules/{rule_id}/diagnose", params=params, headers=viewer[0])
    assert_status(resp, 403)
    rec = list_recos(None, brand, rule_id)
    if rec:
        resp = client.post(
            f"{API}/recommendations/{rec[0].id}/review",
            params={"action": "accept"}, json={"note": ""}, headers=viewer[0],
        )
        assert_status(resp, 403)


# ============================================================
# 21 建议状态转换合法
# 22 非法状态转换拒绝
# 23 人工审核历史完整
# ============================================================


def test_21_legal_transitions(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="failed", failure_class="transient")
    diagnose(client, admin[0], brand, rule_id)
    rec = [r for r in list_recos(None, brand, rule_id)
           if r.recommendation_type == "check_failure_reasons"][0]

    def review(action: str, note: str = "") -> dict:
        resp = client.post(
            f"{API}/recommendations/{rec.id}/review",
            params={"action": action}, json={"note": note}, headers=admin[0],
        )
        assert_status(resp, 200)
        return resp.json()

    body = review("accept", "人工确认需要检查失败原因")
    assert body["status"] == "accepted"
    body = review("implement", "已在 M18 仿真中验证并人工调整")
    assert body["status"] == "implemented"
    impl = [r for r in body["reviews"] if r["to_status"] == "implemented"][0]
    assert impl["payload"]["implemented_by"].startswith("user:")
    assert impl["payload"]["rule_version"] == 1
    assert impl["payload"]["implemented_at"]


def test_22_illegal_transition_rejected(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="failed", failure_class="transient")
    diagnose(client, admin[0], brand, rule_id)
    rec = [r for r in list_recos(None, brand, rule_id)
           if r.recommendation_type == "check_failure_reasons"][0]
    # pending_review 不能直接 implement
    resp = client.post(
        f"{API}/recommendations/{rec.id}/review",
        params={"action": "implement"}, json={"note": ""}, headers=admin[0],
    )
    assert_status(resp, 409)
    assert error_code(resp) == "INVALID_TRANSITION"
    # 非法动作
    resp = client.post(
        f"{API}/recommendations/{rec.id}/review",
        params={"action": "auto_apply"}, json={"note": ""}, headers=admin[0],
    )
    assert_status(resp, 422)
    assert error_code(resp) == "INVALID_REVIEW_ACTION"
    # 非法状态筛选
    resp = client.get(
        f"{API}/recommendations", params={"brand_id": str(brand), "status": "bogus"}, headers=admin[0]
    )
    assert_status(resp, 422)


def test_23_review_history_complete(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="failed", failure_class="transient")
    diagnose(client, admin[0], brand, rule_id)
    rec = [r for r in list_recos(None, brand, rule_id)
           if r.recommendation_type == "check_failure_reasons"][0]

    def review(action: str, note: str) -> dict:
        resp = client.post(
            f"{API}/recommendations/{rec.id}/review",
            params={"action": action}, json={"note": note}, headers=admin[0],
        )
        assert_status(resp, 200)
        return resp.json()

    review("reject", "暂不处理，先观察一个窗口")
    review("reopen", "重新评估")
    review("dismiss", "忽略")
    body = review("reopen", "恢复待审核")
    assert body["status"] == "pending_review"
    history = [(r["from_status"], r["to_status"], r["note"]) for r in body["reviews"]]
    assert history == [
        ("pending_review", "rejected", "暂不处理，先观察一个窗口"),
        ("rejected", "pending_review", "重新评估"),
        ("pending_review", "dismissed", "忽略"),
        ("dismissed", "pending_review", "恢复待审核"),
    ]
    assert all(r["actor"].startswith("user:") for r in body["reviews"])
    # 审核历史持久化（真实库）
    with SessionLocal() as s:
        rows = s.scalars(
            select(AutomationDiagnosticRecommendationReview).where(
                AutomationDiagnosticRecommendationReview.recommendation_id == rec.id
            )
        ).all()
        assert len(rows) == 4


# ============================================================
# 24 GET 无写入副作用
# ============================================================


def test_24_get_has_no_side_effects(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="succeeded")
    diagnose(client, admin[0], brand, rule_id)
    rec = list_recos(None, brand, rule_id)
    rec_id = rec[0].id if rec else None

    diag_before = count_rows(AutomationDiagnostic)
    reco_before = count_rows(AutomationDiagnosticRecommendation)
    review_before = count_rows(AutomationDiagnosticRecommendationReview)
    params = {"brand_id": str(brand)}
    for _ in range(3):
        assert_status(client.get(f"{API}/overview", params=params, headers=admin[0]), 200)
        assert_status(client.get(f"{API}/rules", params=params, headers=admin[0]), 200)
        assert_status(client.get(f"{API}/rules/{rule_id}", params=params, headers=admin[0]), 200)
        assert_status(client.get(f"{API}/recommendations", params=params, headers=admin[0]), 200)
        if rec_id:
            assert_status(client.get(f"{API}/recommendations/{rec_id}", headers=admin[0]), 200)
    assert count_rows(AutomationDiagnostic) == diag_before
    assert count_rows(AutomationDiagnosticRecommendation) == reco_before
    assert count_rows(AutomationDiagnosticRecommendationReview) == review_before


# ============================================================
# 25 不修改 M17/M18 规则状态
# ============================================================


def test_25_rule_state_untouched(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand, status="active", current_version=1)
        for _ in range(6):
            make_run(db, brand, rule_id, status="failed", failure_class="transient")
    with SessionLocal() as db:
        before = db.get(GrowthAutomationRule, rule_id)
        snapshot_before = {
            "status": before.status,
            "current_version": before.current_version,
            "trigger_event_type": before.trigger_event_type,
            "action_type": before.action_type,
            "action_params": dict(before.action_params or {}),
            "trigger_conditions": dict(before.trigger_conditions or {}),
            "max_retries": before.max_retries,
            "updated_at": before.updated_at,
        }
        sim_before = int(db.scalar(select(func.count()).select_from(GrowthAutomationSimulation)) or 0)
        rule_version_rows_before = int(db.scalar(select(func.count()).select_from(GrowthAutomationRuleVersion)) or 0)

    diagnose(client, admin[0], brand, rule_id)
    rec = [r for r in list_recos(None, brand, rule_id)
           if r.recommendation_type == "check_failure_reasons"][0]
    for action in ("accept", "implement"):
        assert_status(
            client.post(
                f"{API}/recommendations/{rec.id}/review",
                params={"action": action}, json={"note": "人工处理"}, headers=admin[0],
            ),
            200,
        )

    with SessionLocal() as db:
        after = db.get(GrowthAutomationRule, rule_id)
        snapshot_after = {
            "status": after.status,
            "current_version": after.current_version,
            "trigger_event_type": after.trigger_event_type,
            "action_type": after.action_type,
            "action_params": dict(after.action_params or {}),
            "trigger_conditions": dict(after.trigger_conditions or {}),
            "max_retries": after.max_retries,
            "updated_at": after.updated_at,
        }
        assert snapshot_after == snapshot_before
        assert int(db.scalar(select(func.count()).select_from(GrowthAutomationSimulation)) or 0) == sim_before
        assert int(db.scalar(select(func.count()).select_from(GrowthAutomationRuleVersion)) or 0) == rule_version_rows_before


# ============================================================
# 26 M14-M20 关键回归（诊断前后既有模块行为不变）
# ============================================================


def test_26_m14_m20_regression(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        for _ in range(6):
            make_run(db, brand, rule_id, status="succeeded")
    diagnose(client, admin[0], brand, rule_id)

    # M17：规则列表可读
    resp = client.get(
        "/api/v1/growth-automation/rules", params={"brand_id": str(brand)}, headers=admin[0]
    )
    assert_status(resp, 200)
    # M18：仿真评估接口可读（诊断不绕过仿真）
    resp = client.get(
        f"/api/v1/growth-automation/rules/{rule_id}/release-evaluation",
        params={"brand_id": str(brand)}, headers=admin[0],
    )
    assert resp.status_code in (200, 404), resp.text
    # M19：运营分析可读
    resp = client.get(
        "/api/v1/growth-automation/analytics/overview",
        params={"brand_id": str(brand), "date_from": (DAY - timedelta(days=1)).isoformat(),
                "date_to": (DAY + timedelta(days=2)).isoformat(), "timezone_offset_minutes": 480},
        headers=admin[0],
    )
    assert_status(resp, 200)
    # M20：转化关联分析可读
    resp = client.get(
        "/api/v1/growth-automation/analytics/conversions/overview",
        params={"brand_id": str(brand), "date_from": (DAY - timedelta(days=1)).isoformat(),
                "date_to": (DAY + timedelta(days=2)).isoformat(), "timezone_offset_minutes": 480,
                "attribution_model": "first_touch"},
        headers=admin[0],
    )
    assert_status(resp, 200)
    # M14：追踪属性可读
    resp = client.get(
        "/api/v1/tracking/properties", params={"brand_id": str(brand)}, headers=admin[0]
    )
    assert resp.status_code in (200, 404), resp.text


# ============================================================
# API 只读查询结构（overview / rules / detail / recommendations）
# ============================================================


def test_27_query_api_structure(client, admin, brand):
    params = {"brand_id": str(brand)}
    body = client.get(f"{API}/overview", params=params, headers=admin[0]).json()
    assert body["brand_id"] == str(brand)
    assert body["diagnostics"]["total"] > 0
    assert "by_conclusion_status" in body["diagnostics"]
    assert body["recommendations"]["status_labels"]["pending_review"] == "待审核"

    body = client.get(
        f"{API}/rules", params={**params, "page": 1, "page_size": 5}, headers=admin[0]
    ).json()
    assert body["page_size"] == 5
    assert len(body["items"]) <= 5
    assert body["total"] >= 1

    resp = client.get(f"{API}/rules", params={**params, "page_size": 500}, headers=admin[0])
    assert_status(resp, 422)

    rule_id = body["items"][0]["rule_id"]
    detail = client.get(f"{API}/rules/{rule_id}", params=params, headers=admin[0]).json()
    assert detail["rule_id"] == rule_id
    assert detail["items"]
    resp = client.get(
        f"{API}/rules/{rule_id}", params={**params, "diagnosis_type": "bogus"}, headers=admin[0]
    )
    assert_status(resp, 422)

    recos = client.get(f"{API}/recommendations", params=params, headers=admin[0]).json()
    if recos["items"]:
        rid = recos["items"][0]["id"]
        d = client.get(f"{API}/recommendations/{rid}", headers=admin[0]).json()
        assert d["diagnostic"] is not None
        assert "reviews" in d


def test_28_unknown_threshold_rejected(client, admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
    params = {
        "brand_id": str(brand),
        "date_from": (DAY - timedelta(days=1)).isoformat(),
        "date_to": (DAY + timedelta(days=2)).isoformat(),
    }
    resp = client.post(
        f"{API}/rules/{rule_id}/diagnose", params=params,
        json={"thresholds": {"auto_apply": 1}}, headers=admin[0],
    )
    assert_status(resp, 422)
    assert error_code(resp) == "UNKNOWN_THRESHOLD"
    resp = client.post(
        f"{API}/rules/{rule_id}/diagnose", params=params,
        json={"thresholds": {"min_runs": "many"}}, headers=admin[0],
    )
    assert_status(resp, 422)
    assert error_code(resp) == "INVALID_THRESHOLD_VALUE"
