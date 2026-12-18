"""P4-M23 自动化规则全局治理与冲突预警专项测试（真实数据库）。

覆盖（39 项，与授权清单逐条对应）：
 1  品牌规则概览
 2  跨品牌数据隔离
 3  相同触发事件检测
 4  触发条件重叠识别
 5  潜在冲突与确认冲突区分
 6  不同规则版本隔离
 7  重复任务风险检测
 8  稳定任务关联证据
 9  不依赖标题猜测任务关系
10  动作冲突识别
11  依赖目标不存在
12  依赖规则停用
13  循环依赖检测
14  依赖链过长
15  高频执行检测
16  失败率异常
17  重试率异常
18  版本快照缺失
19  旧仿真证据过期
20  旧诊断证据过期
21  M22 旧版本复盘失效
22  风险等级正确
23  样本不足处理
24  无数据处理
25  扫描幂等
26  历史扫描不可覆盖
27  规则变化后重新扫描
28  治理问题创建
29  治理问题状态转换
30  非法状态转换拒绝
31  治理历史追加
32  误报处理
33  M16 整改任务创建
34  只读角色不能处理问题
35  无权限角色拒绝
36  GET 无写入副作用
37  不修改规则
38  不自动暂停规则
39  M14-M22 关键回归

所有断言基于真实数据库读写与真实 RBAC；治理为只读检测 + 治理表写入，
绝不修改任何自动化规则。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text

from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    Brand,
    GrowthAutomationDependency,
    GrowthAutomationEvent,
    GrowthAutomationRule,
    GrowthAutomationRuleVersion,
    GrowthAutomationRun,
    GrowthAutomationSimulation,
    TeamMember,
    UserBrandPermission,
    UserOrgMember,
)
from app.models.automation_diagnostics import AutomationDiagnostic
from app.models.automation_governance import (
    AutomationGovernanceIssue,
    AutomationGovernanceIssueHistory,
    AutomationGovernanceScan,
)
from app.models.automation_optimization import (
    AutomationOptimizationComparison,
    AutomationOptimizationImplementation,
)
from app.models.growth_execution import GrowthExecutionPlan, GrowthExecutionTask
from app.models.growth_performance import GrowthDecision

NOW = datetime.now(timezone.utc)
DAY = NOW.replace(hour=0, minute=0, second=0, microsecond=0)
API = "/api/v1/growth-automation/governance"
RULES_API = "/api/v1/growth-automation/rules"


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
    email = f"p4m23-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M23 {name} Org",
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
    return register(client, env, "治理主账号")


@pytest.fixture(scope="module")
def other_admin(client, env):
    return register(client, env, "治理另一组织账号")


@pytest.fixture(scope="module")
def viewer(client, env):
    auth_user, user_id = register(client, env, "治理只读账号")
    _downgrade_role(user_id, "viewer")
    return auth_user, user_id


@pytest.fixture(scope="module")
def editor(client, env):
    auth_user, user_id = register(client, env, "治理编辑账号")
    _downgrade_role(user_id, "editor")
    return auth_user, user_id


@pytest.fixture(scope="module")
def outsider(client, env, admin):
    auth_user, user_id = register(client, env, "治理无品牌权限账号")
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uid))
        db.commit()
    return auth_user, user_id


def create_brand(auth: dict, name: str) -> uuid.UUID:
    from app.auth.jwt import decode_token

    user_id = uuid.UUID(decode_token(auth["Authorization"].split()[1])["sub"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
        brand = Brand(
            name=name,
            slug=f"p4m23-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


# ============================================================
# 数据构造（全部真实落库）
# ============================================================


def make_rule(
    db,
    brand_id: uuid.UUID,
    *,
    name: str | None = None,
    trigger_event_type: str = "content.published",
    trigger_conditions: dict | None = None,
    action_type: str = "create_task",
    action_params: dict | None = None,
    status: str = "active",
    with_snapshot: bool = True,
    version: int = 1,
) -> uuid.UUID:
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=name or f"M23规则-{uuid.uuid4().hex[:8]}",
        description="",
        trigger_event_type=trigger_event_type,
        trigger_conditions=trigger_conditions or {},
        precondition={},
        action_type=action_type,
        action_params=action_params or {},
        priority=100,
        max_retries=3,
        retry_interval_seconds=60,
        status=status,
        current_version=version,
        created_by="test",
    )
    db.add(rule)
    db.flush()
    if with_snapshot:
        db.add(
            GrowthAutomationRuleVersion(
                rule_id=rule.id,
                brand_id=brand_id,
                version=version,
                snapshot={
                    "name": rule.name,
                    "trigger_event_type": rule.trigger_event_type,
                    "trigger_conditions": rule.trigger_conditions,
                    "action_type": rule.action_type,
                    "action_params": rule.action_params,
                    "status": rule.status,
                },
                created_by="test",
            )
        )
    db.commit()
    return rule.id


def make_event(
    db, brand_id: uuid.UUID, event_type: str = "content.published",
    object_id: uuid.UUID | None = None,
) -> uuid.UUID:
    event = GrowthAutomationEvent(
        brand_id=brand_id,
        event_type=event_type,
        object_type="content_asset",
        object_id=object_id or uuid.uuid4(),
        payload={},
        status="processed",
        dedup_key=f"m23-{uuid.uuid4().hex}",
        occurred_at=DAY + timedelta(hours=1),
    )
    db.add(event)
    db.commit()
    return event.id


def make_run(
    db,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    *,
    status: str = "succeeded",
    rule_version: int = 1,
    retry_count: int = 0,
    created_at: datetime | None = None,
    event_id: uuid.UUID | None = None,
    execution_task_id: uuid.UUID | None = None,
) -> uuid.UUID:
    run = GrowthAutomationRun(
        brand_id=brand_id,
        rule_id=rule_id,
        rule_version=rule_version,
        rule_snapshot={},
        event_id=event_id,
        status=status,
        precondition_result={},
        planned_action={},
        idempotent_key=f"{uuid.uuid4().hex}:{rule_id}:{rule_version}",
        retry_count=retry_count,
        created_at=created_at or DAY + timedelta(hours=1),
        finished_at=(created_at or DAY + timedelta(hours=1)) + timedelta(minutes=1),
        execution_task_id=execution_task_id,
    )
    db.add(run)
    db.commit()
    return run.id


def make_dependency(db, brand_id: uuid.UUID, run_id: uuid.UUID, depends_on_run_id: uuid.UUID):
    db.add(
        GrowthAutomationDependency(
            brand_id=brand_id,
            run_id=run_id,
            depends_on_run_id=depends_on_run_id,
            dependency_type="run_completed",
        )
    )
    db.commit()


def make_plan(db, brand_id: uuid.UUID) -> uuid.UUID:
    decision = GrowthDecision(
        brand_id=brand_id,
        target_label="M23 测试决策",
        decision_type="increase_investment",
        status="approved",
        created_by="test",
    )
    db.add(decision)
    db.commit()
    plan = GrowthExecutionPlan(
        brand_id=brand_id,
        decision_id=decision.id,
        plan_name=f"M23计划-{uuid.uuid4().hex[:6]}",
        objective="",
        status="draft",
        priority="medium",
        created_by="test",
    )
    db.add(plan)
    db.commit()
    return plan.id


def make_task(
    db, brand_id: uuid.UUID, plan_id: uuid.UUID, run_id: uuid.UUID,
    *, seq: int = 1, title: str | None = None, task_type: str = "content_create",
) -> uuid.UUID:
    task = GrowthExecutionTask(
        brand_id=brand_id,
        execution_plan_id=plan_id,
        task_type=task_type,
        title=title or f"M23任务-{uuid.uuid4().hex[:6]}",
        description="",
        priority="medium",
        status="pending",
        external_reference=f"auto:{run_id}:{seq}",
        created_at=DAY + timedelta(hours=1),
    )
    db.add(task)
    db.commit()
    return task.id


def make_simulation(db, brand_id: uuid.UUID, rule_id: uuid.UUID, rule_version: int) -> uuid.UUID:
    sim = GrowthAutomationSimulation(
        brand_id=brand_id,
        rule_id=rule_id,
        rule_version=rule_version,
        simulation_status="completed",
        input_snapshot={},
        rule_snapshot={},
        sample_count=5,
        matched_count=3,
        unmatched_count=2,
        expected_action_count=3,
        expected_task_count=3,
        risk_level="low",
        created_by="test",
    )
    db.add(sim)
    db.commit()
    return sim.id


def make_diagnostic(db, brand_id: uuid.UUID, rule_id: uuid.UUID, rule_version: int) -> uuid.UUID:
    diag = AutomationDiagnostic(
        brand_id=brand_id,
        rule_id=rule_id,
        rule_version=rule_version,
        diagnosis_type="execution_reliability",
        severity="warning",
        conclusion_status="attention",
        conclusion="运行失败率偏高。",
        evidence_summary={"run_total": 20, "failure_rate": 0.4},
        linked_record_ids={"run_ids": []},
        data_sufficiency="sufficient",
        window_start=DAY - timedelta(days=14),
        window_end=DAY,
        offset_minutes=0,
        created_by="test",
    )
    db.add(diag)
    db.commit()
    return diag.id


def make_implementation(
    db, brand_id: uuid.UUID, rule_id: uuid.UUID, implemented_version: int
) -> uuid.UUID:
    diag_id = make_diagnostic(db, brand_id, rule_id, 1)
    from app.models.automation_diagnostics import AutomationDiagnosticRecommendation

    reco = AutomationDiagnosticRecommendation(
        brand_id=brand_id,
        diagnostic_id=diag_id,
        rule_id=rule_id,
        rule_version=1,
        recommendation_type="high_failure_rate",
        title="降低动作重试间隔",
        severity="medium",
        problem="失败率偏高",
        evidence={"rule_id": str(rule_id)},
        impact="该规则运行可靠性下降",
        action="调整重试间隔",
        reason="失败率超过阈值",
        risk_note="调整需经 M18 仿真验证",
        status="accepted",
        created_by="test",
    )
    db.add(reco)
    db.commit()
    impl = AutomationOptimizationImplementation(
        brand_id=brand_id,
        recommendation_id=reco.id,
        diagnostic_id=diag_id,
        rule_id=rule_id,
        diagnosis_type="execution_reliability",
        recommendation_type="high_failure_rate",
        original_rule_version=1,
        implemented_rule_version=implemented_version,
        version_evidence={"content_changed": True},
        implementation_status="verified",
        implemented_by="user:test",
        implemented_at=DAY,
        baseline_window_start=DAY - timedelta(days=14),
        baseline_window_end=DAY,
        after_window_start=DAY,
        after_window_end=DAY + timedelta(days=7),
        offset_minutes=0,
    )
    db.add(impl)
    db.commit()
    cmp_row = AutomationOptimizationComparison(
        brand_id=brand_id,
        implementation_id=impl.id,
        recommendation_id=reco.id,
        diagnostic_id=diag_id,
        rule_id=rule_id,
        diagnosis_type="execution_reliability",
        original_rule_version=1,
        implemented_rule_version=implemented_version,
        baseline_window_start=DAY - timedelta(days=14),
        baseline_window_end=DAY,
        after_window_start=DAY,
        after_window_end=DAY + timedelta(days=7),
        offset_minutes=0,
        metrics={},
        sample_sizes={},
        comparison_status="pending_review",
    )
    db.add(cmp_row)
    db.commit()
    return impl.id


def scan(client, auth, brand_id, **payload):
    body = {"brand_id": str(brand_id), "window_days": 14, "timezone_offset_minutes": 0}
    body.update(payload)
    return client.post(f"{API}/scans", json=body, headers=auth)


def conflicts(client, auth, brand_id, **params):
    query = {"brand_id": str(brand_id), "window_days": 14, "timezone_offset_minutes": 0,
             "page_size": 100}
    query.update(params)
    return client.get(f"{API}/conflicts", params=query, headers=auth)


def types_of(resp) -> set[str]:
    return {item["risk_type"] for item in resp.json()["items"]}


def items_of(resp, risk_type: str) -> list[dict]:
    return [item for item in resp.json()["items"] if item["risk_type"] == risk_type]


@pytest.fixture(scope="module")
def brand(admin):
    return create_brand(admin[0], "M23 治理品牌")


@pytest.fixture(scope="module")
def other_brand(other_admin):
    return create_brand(other_admin[0], "M23 另一品牌")


# ============================================================
# 1. 品牌规则概览
# ============================================================


def test_01_brand_rule_overview(client, admin, brand):
    auth = admin[0]
    with SessionLocal() as db:
        make_rule(db, brand, status="active")
        make_rule(db, brand, status="paused")
        make_rule(db, brand, status="disabled")
        make_rule(db, brand, status="draft")
    resp = client.get(
        f"{API}/overview", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(resp, 200)
    data = resp.json()
    assert data["rules"]["rule_count"] == 4
    assert data["rules"]["active"] == 1
    assert data["rules"]["paused"] == 1
    assert data["rules"]["disabled"] == 1
    assert data["rules"]["draft"] == 1
    assert "version_distribution" in data["rules"]
    assert data["runs"]["failure_rate_denominator"] == 0
    assert data["runs"]["failure_rate"] is None  # 无分母不返回 0%
    assert "labels" in data


# ============================================================
# 2. 跨品牌数据隔离
# ============================================================


def test_02_cross_brand_isolation(client, admin, other_admin, brand, other_brand):
    auth, other_auth = admin[0], other_admin[0]
    with SessionLocal() as db:
        make_rule(db, other_brand, name="另一品牌规则")
    resp = client.get(f"{API}/overview", params={"brand_id": str(other_brand)}, headers=auth)
    assert_status(resp, 403)  # 品牌访问由鉴权中间件直接拒绝
    resp = conflicts(client, auth, other_brand)
    assert_status(resp, 403)
    resp = scan(client, auth, other_brand)
    assert_status(resp, 403)
    resp = client.get(f"{API}/rules", params={"brand_id": str(brand)}, headers=other_auth)
    assert_status(resp, 403)
    # 另一品牌概览只统计自己的规则
    resp = client.get(f"{API}/overview", params={"brand_id": str(other_brand)}, headers=other_auth)
    assert_status(resp, 200)
    assert resp.json()["rules"]["rule_count"] == 1


# ============================================================
# 3-6. 触发条件重叠
# ============================================================


def test_03_same_trigger_event_detected(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 同事件品牌")
    with SessionLocal() as db:
        make_rule(db, b, trigger_event_type="task.completed")
        make_rule(db, b, trigger_event_type="task.completed")
    resp = conflicts(client, auth, b)
    assert_status(resp, 200)
    assert "TRIGGER_OVERLAP" in types_of(resp)
    # 两个空条件 + 同动作 + 均 Active → 确认冲突
    items = items_of(resp, "TRIGGER_OVERLAP")
    assert any(i["risk_category"] == "confirmed" for i in items)


def test_04_trigger_condition_overlap(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 条件重叠品牌")
    with SessionLocal() as db:
        make_rule(
            db, b, trigger_event_type="content.published",
            trigger_conditions={"payload": {"channel": {"equals": "wechat"}}},
        )
        make_rule(
            db, b, trigger_event_type="content.published",
            trigger_conditions={"payload": {"channel": {"in": ["wechat", "weibo"]}}},
        )
    resp = conflicts(client, auth, b)
    items = items_of(resp, "TRIGGER_OVERLAP")
    assert items, "条件包含关系应识别为潜在冲突"
    kinds = {i["statistics"]["overlap_kind"] for i in items}
    assert "subset" in kinds
    assert all(i["risk_category"] == "potential" for i in items)


def test_05_potential_vs_confirmed(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 冲突分级品牌")
    with SessionLocal() as db:
        make_rule(db, b, trigger_event_type="asset.reviewed")
        make_rule(db, b, trigger_event_type="asset.reviewed", status="paused")
        make_rule(
            db, b, trigger_event_type="asset.reviewed",
            trigger_conditions={"payload": {"kind": {"equals": "video"}}},
        )
        make_rule(
            db, b, trigger_event_type="asset.reviewed",
            trigger_conditions={"payload": {"kind": {"equals": "image"}}},
        )
    resp = conflicts(client, auth, b)
    items = items_of(resp, "TRIGGER_OVERLAP")
    categories = {i["risk_category"] for i in items}
    assert "potential" in categories  # 一方暂停 → 潜在
    confirmed = [i for i in items if i["risk_category"] == "confirmed"]
    assert all(i["statistics"]["both_active"] for i in confirmed)
    # 取值互斥的两条规则不得判定为冲突
    for item in items:
        left = item["evidence_ids"]["left_conditions"].get("payload", {}).get("kind")
        right = item["evidence_ids"]["right_conditions"].get("payload", {}).get("kind")
        assert not (left and right), "互斥取值不应产生风险"


def test_06_different_rule_version_isolated(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 版本隔离品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="report.ready")
        make_rule(db, b, trigger_event_type="report.ready")
    resp = conflicts(client, auth, b)
    item = items_of(resp, "TRIGGER_OVERLAP")
    assert item
    assert item[0]["rule_versions"][str(rule)] == 1


# ============================================================
# 7-10. 动作冲突 / 重复任务
# ============================================================


def test_07_duplicate_task_risk(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 重复任务品牌")
    with SessionLocal() as db:
        plan = make_plan(db, b)
        rule_a = make_rule(db, b, trigger_event_type="lead.created")
        rule_b = make_rule(db, b, trigger_event_type="lead.created")
        run_a = make_run(db, b, rule_a)
        run_b = make_run(db, b, rule_b)
        make_task(db, b, plan, run_a)
        make_task(db, b, plan, run_b)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "DUPLICATE_TASK_CREATION")
    assert items
    assert items[0]["risk_category"] == "confirmed"
    assert len(items[0]["evidence_ids"]["task_ids"]) == 2


def test_08_stable_task_linkage_evidence(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 稳定关联品牌")
    with SessionLocal() as db:
        plan = make_plan(db, b)
        rule_a = make_rule(db, b, trigger_event_type="lead.created")
        rule_b = make_rule(db, b, trigger_event_type="lead.created")
        run_a = make_run(db, b, rule_a)
        run_b = make_run(db, b, rule_b)
        make_task(db, b, plan, run_a)
        make_task(db, b, plan, run_b)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "DUPLICATE_TASK_CREATION")
    evidence = items[0]["evidence_ids"]
    assert evidence["plan_id"] == str(plan)
    assert evidence["tasks_by_rule"]
    assert "仅使用 M17 运行实例 execution_task_id" in items[0]["judgment_basis"]


def test_09_no_title_guess(client, admin):
    """同标题任务但无稳定关联 → 不判定重复创建。"""
    auth = admin[0]
    b = create_brand(auth, "M23 标题不猜测品牌")
    same_title = "统一标题任务"
    with SessionLocal() as db:
        plan = make_plan(db, b)
        rule_a = make_rule(db, b, trigger_event_type="lead.created")
        rule_b = make_rule(db, b, trigger_event_type="lead.created")
        run_a = make_run(db, b, rule_a)
        run_b = make_run(db, b, rule_b)
        make_task(db, b, plan, run_a, title=same_title)
        # 无 external_reference 的同标题任务（非自动化创建）
        db.add(
            GrowthExecutionTask(
                brand_id=b, execution_plan_id=plan, task_type="content_create",
                title=same_title, description="", priority="medium", status="pending",
                external_reference=None, created_at=DAY + timedelta(hours=1),
            )
        )
        db.commit()
        make_task(db, b, plan, run_b, title=same_title)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "DUPLICATE_TASK_CREATION")
    assert items
    task_ids = items[0]["evidence_ids"]["task_ids"]
    with SessionLocal() as db:
        refs = db.execute(
            select(GrowthExecutionTask.external_reference).where(
                GrowthExecutionTask.id.in_([uuid.UUID(t) for t in task_ids])
            )
        ).scalars().all()
    assert all(r and r.startswith("auto:") for r in refs)


def test_10_action_conflict(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 动作冲突品牌")
    with SessionLocal() as db:
        plan = make_plan(db, b)
        obj = uuid.uuid4()
        event = make_event(db, b, "content.published", object_id=obj)
        rule_a = make_rule(
            db, b, trigger_event_type="content.published", action_type="create_task",
            action_params={"execution_plan_id": str(plan), "task_type": "content_create"},
        )
        rule_b = make_rule(
            db, b, trigger_event_type="content.published", action_type="route_to_manual",
        )
        make_run(db, b, rule_a, event_id=event)
        make_run(db, b, rule_b, event_id=event)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "ACTION_CONFLICT")
    assert items
    assert items[0]["risk_category"] == "confirmed"
    assert len(items[0]["statistics"]["action_types"]) >= 2


# ============================================================
# 11-14. 依赖关系风险
# ============================================================


def test_11_dependency_target_missing(client, admin):
    """依赖目标运行已取消 → 依赖满足永久失败（依赖目标无法正常执行）。"""
    auth = admin[0]
    b = create_brand(auth, "M23 依赖目标缺失品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="plan.ready")
        dep_rule = make_rule(db, b, trigger_event_type="plan.precheck")
        run = make_run(db, b, rule)
        dep_run = make_run(db, b, dep_rule, status="cancelled")
        make_dependency(db, b, run, dep_run)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "DEPENDENCY_RISK")
    assert any("依赖目标异常" in i["title"] for i in items)


def test_12_dependency_rule_disabled(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 依赖停用品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="plan.ready")
        dep_rule = make_rule(db, b, trigger_event_type="plan.precheck", status="disabled")
        run = make_run(db, b, rule)
        dep_run = make_run(db, b, dep_rule, status="succeeded")
        make_dependency(db, b, run, dep_run)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "DEPENDENCY_RISK")
    assert any("依赖规则停用" in i["title"] for i in items)


def test_13_circular_dependency(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 循环依赖品牌")
    with SessionLocal() as db:
        rule_a = make_rule(db, b, trigger_event_type="loop.a")
        rule_b = make_rule(db, b, trigger_event_type="loop.b")
        run_a = make_run(db, b, rule_a)
        run_b = make_run(db, b, rule_b)
        make_dependency(db, b, run_a, run_b)
        make_dependency(db, b, run_b, run_a)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "DEPENDENCY_RISK")
    cycle = [i for i in items if "循环依赖" in i["title"]]
    assert cycle
    assert cycle[0]["risk_level"] == "critical"


def test_14_dependency_chain_too_long(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 长依赖链品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="chain.start")
        prev = make_run(db, b, rule)
        for _ in range(5):
            run = make_run(db, b, rule)
            make_dependency(db, b, run, prev)
            prev = run
    resp = conflicts(client, auth, b)
    items = items_of(resp, "DEPENDENCY_RISK")
    long_chain = [i for i in items if "依赖链过长" in i["title"]]
    assert long_chain
    assert long_chain[0]["statistics"]["longest_chain"] > 4


# ============================================================
# 15-17. 执行频率风险
# ============================================================


def test_15_high_frequency(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 高频品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="pulse")
        for idx in range(40):
            make_run(db, b, rule, created_at=NOW - timedelta(days=10) + timedelta(minutes=idx))
    resp = conflicts(client, auth, b)
    items = items_of(resp, "EXECUTION_FREQUENCY")
    freq = [i for i in items if "短时间高频触发" in i["title"]]
    assert freq
    assert freq[0]["statistics"]["burst_run_count"] >= 20
    assert freq[0]["statistics"]["burst_window_minutes"] == 60


def test_16_failure_rate_anomaly(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 失败率品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="flaky")
        for idx in range(10):
            make_run(
                db, b, rule, status="failed" if idx < 5 else "succeeded",
                created_at=NOW - timedelta(days=3) + timedelta(minutes=idx),
            )
    resp = conflicts(client, auth, b)
    items = items_of(resp, "EXECUTION_FREQUENCY")
    fail = [i for i in items if "失败率异常" in i["title"]]
    assert fail
    assert fail[0]["statistics"]["failure_rate"] == 0.5
    assert fail[0]["statistics"]["failure_rate_denominator"] == 10


def test_17_retry_rate_anomaly(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 重试率品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="retry")
        for idx in range(8):
            make_run(
                db, b, rule, retry_count=2 if idx < 4 else 0,
                created_at=NOW - timedelta(days=2) + timedelta(minutes=idx),
            )
    resp = conflicts(client, auth, b)
    items = items_of(resp, "EXECUTION_FREQUENCY")
    retry = [i for i in items if "重试率异常" in i["title"]]
    assert retry
    assert retry[0]["statistics"]["retry_rate"] == 0.5


# ============================================================
# 18-22. 版本与证据风险
# ============================================================


def test_18_version_snapshot_missing(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 版本快照缺失品牌")
    with SessionLocal() as db:
        make_rule(db, b, trigger_event_type="snap", with_snapshot=False)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "VERSION_EVIDENCE")
    assert any("版本快照缺失" in i["title"] for i in items)


def test_19_stale_simulation(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 仿真过期品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="sim", version=2)
        make_simulation(db, b, rule, rule_version=1)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "EVIDENCE_STALE")
    stale = [i for i in items if "仿真证据过期" in i["title"]]
    assert stale
    assert stale[0]["evidence_ids"]["simulation_rule_version"] == 1
    assert stale[0]["evidence_ids"]["current_version"] == 2


def test_20_stale_diagnostic(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 诊断过期品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="diag", version=3)
        make_diagnostic(db, b, rule, rule_version=1)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "EVIDENCE_STALE")
    assert any("诊断证据过期" in i["title"] for i in items)


def test_21_stale_m22_comparison(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 复盘失效品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="cmp", version=4)
        make_implementation(db, b, rule, implemented_version=2)
    resp = conflicts(client, auth, b)
    items = items_of(resp, "EVIDENCE_STALE")
    assert any("M22 复盘失效" in i["title"] for i in items)


def test_22_risk_levels_correct(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 风险等级品牌")
    with SessionLocal() as db:
        make_rule(db, b, trigger_event_type="lvl", with_snapshot=False)
        make_rule(db, b, trigger_event_type="lvl2")
        make_rule(db, b, trigger_event_type="lvl2")
    resp = conflicts(client, auth, b)
    levels = {i["risk_level"] for i in resp.json()["items"]}
    assert levels <= {"informational", "low", "medium", "high", "critical"}
    snapshot_risk = [
        i for i in items_of(resp, "VERSION_EVIDENCE") if "版本快照缺失" in i["title"]
    ]
    assert snapshot_risk[0]["risk_level"] == "high"
    assert snapshot_risk[0]["confidence"] == "high"
    # 风险项必须包含完整字段
    item = resp.json()["items"][0]
    for key in ("risk_type", "brand_id", "rule_ids", "rule_versions", "evidence_ids",
                "judgment_basis", "impact_scope", "suggested_action",
                "data_sufficiency", "confidence", "statistics"):
        assert key in item


# ============================================================
# 23-24. 样本不足 / 无数据
# ============================================================


def test_23_insufficient_sample(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 样本不足品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="sparse")
        make_run(db, b, rule, created_at=NOW - timedelta(days=1))
    resp = conflicts(client, auth, b)
    items = items_of(resp, "EXECUTION_FREQUENCY")
    assert any(i["data_sufficiency"] == "insufficient" for i in items)
    assert all(i["risk_category"] == "potential" for i in items)
    # 扫描记录数据充分性
    scan_resp = scan(client, auth, b)
    assert_status(scan_resp, 200)
    assert scan_resp.json()["data_sufficiency"] in ("partial", "insufficient")


def test_24_no_data(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 无数据品牌")
    resp = conflicts(client, auth, b)
    assert_status(resp, 200)
    assert resp.json()["total"] == 0
    resp = scan(client, auth, b)
    assert_status(resp, 200)
    data = resp.json()
    assert data["rule_count"] == 0
    assert data["risk_count"] == 0
    assert data["data_sufficiency"] == "insufficient"
    assert data["insufficiency_reason"]


# ============================================================
# 25-27. 扫描幂等 / 历史不可覆盖 / 规则变化后重扫
# ============================================================


@pytest.fixture(scope="module")
def scan_brand(admin):
    auth = admin[0]
    b = create_brand(auth, "M23 扫描品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="scan", with_snapshot=False)
        make_rule(db, b, trigger_event_type="scan", with_snapshot=False)
    return b


def test_25_scan_idempotent(client, admin, scan_brand):
    auth = admin[0]
    first = scan(client, auth, scan_brand)
    assert_status(first, 200)
    assert first.json()["created"] is True
    second = scan(client, auth, scan_brand)
    assert_status(second, 200)
    assert second.json()["created"] is False
    assert second.json()["id"] == first.json()["id"]
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count()).select_from(AutomationGovernanceScan).where(
                AutomationGovernanceScan.brand_id == scan_brand
            )
        )
    assert count == 1


def test_26_scan_history_not_overwritten(client, admin, scan_brand):
    auth = admin[0]
    first = scan(client, auth, scan_brand).json()
    with SessionLocal() as db:
        rule = db.scalars(
            select(GrowthAutomationRule).where(GrowthAutomationRule.brand_id == scan_brand)
        ).first()
        rule.current_version = 2
        rule.status = "paused"
        db.commit()
    third = scan(client, auth, scan_brand)
    assert_status(third, 200)
    assert third.json()["created"] is True
    assert third.json()["id"] != first["id"]
    history = client.get(
        f"{API}/scans", params={"brand_id": str(scan_brand)}, headers=auth
    ).json()
    assert history["total"] >= 2
    old = client.get(f"{API}/scans/{first['id']}", headers=auth)
    assert_status(old, 200)
    assert old.json()["ruleset_fingerprint"] == first["ruleset_fingerprint"]
    assert old.json()["rule_version_distribution"] == first["rule_version_distribution"]


def test_27_rescan_after_rule_change(client, admin, scan_brand):
    auth = admin[0]
    with SessionLocal() as db:
        make_rule(db, scan_brand, trigger_event_type="scan-new", with_snapshot=False)
    resp = scan(client, auth, scan_brand)
    assert_status(resp, 200)
    assert resp.json()["created"] is True
    assert resp.json()["rule_count"] == 3
    scans = client.get(
        f"{API}/scans", params={"brand_id": str(scan_brand)}, headers=auth
    ).json()
    assert scans["total"] >= 3
    # 扫描快照不可修改：再次同指纹扫描不新增
    again = scan(client, auth, scan_brand).json()
    assert again["created"] is False


# ============================================================
# 28-33. 治理问题生命周期
# ============================================================


@pytest.fixture(scope="module")
def issue(client, admin, scan_brand):
    auth = admin[0]
    scan(client, auth, scan_brand)
    with SessionLocal() as db:
        row = db.scalars(
            select(AutomationGovernanceIssue).where(
                AutomationGovernanceIssue.brand_id == scan_brand
            )
        ).first()
    assert row is not None
    return row.id


def test_28_issue_created(client, admin, issue, scan_brand):
    auth = admin[0]
    resp = client.get(f"{API}/issues/{issue}", headers=auth)
    assert_status(resp, 200)
    data = resp.json()
    assert data["status"] == "open"
    assert data["risk_type"]
    assert data["risk_level"] in ("informational", "low", "medium", "high", "critical")
    assert data["evidence_ids"] is not None
    assert data["judgment_basis"]
    assert data["rule_versions"]
    listing = client.get(
        f"{API}/issues", params={"brand_id": str(scan_brand)}, headers=auth
    ).json()
    assert listing["total"] >= 1


def test_29_issue_status_transition(client, admin, issue):
    auth = admin[0]
    resp = client.post(
        f"{API}/issues/{issue}/review",
        json={"decision": "accept_risk", "note": "已评估，可接受", "target_status": "acknowledged"},
        headers=auth,
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "acknowledged"
    resp = client.post(
        f"{API}/issues/{issue}/review",
        json={"decision": "continue_observing", "note": "继续观察 7 天"},
        headers=auth,
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "investigating"


def test_30_illegal_transition_rejected(client, admin, issue):
    auth = admin[0]
    # 当前状态 investigating → acknowledged 不在允许转换内
    resp = client.post(
        f"{API}/issues/{issue}/review",
        json={"decision": "accept_risk", "target_status": "acknowledged", "note": "x"},
        headers=auth,
    )
    assert_status(resp, 409)
    assert error_code(resp) == "ILLEGAL_ISSUE_TRANSITION"
    resp = client.post(
        f"{API}/issues/{issue}/review",
        json={"decision": "unknown_decision", "note": "x"},
        headers=auth,
    )
    assert_status(resp, 422)


def test_31_issue_history_appended(client, admin, issue):
    auth = admin[0]
    before = client.get(f"{API}/issues/{issue}/history", headers=auth).json()
    resp = client.post(
        f"{API}/issues/{issue}/review",
        json={"decision": "close", "note": "已由人工整改闭环",
              "evidence": {"task_id": "manual"}},
        headers=auth,
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "resolved"
    after = client.get(f"{API}/issues/{issue}/history", headers=auth).json()
    assert len(after["items"]) > len(before["items"])
    transitions = [i for i in after["items"] if i["action"] == "status_changed"]
    last = transitions[-1]
    assert last["from_status"] == "investigating"
    assert last["to_status"] == "resolved"
    assert last["actor"].startswith("user:")
    assert last["note"] == "已由人工整改闭环"
    assert last["scan_id"]
    decisions = [i for i in after["items"] if i["action"] == "decision"]
    assert any(d["decision"] == "close" for d in decisions)
    # 已解决的问题再次扫描未发现时不会被删除
    brand_id = client.get(f"{API}/issues/{issue}", headers=auth).json()["brand_id"]
    assert_status(client.post(f"{API}/scans", json={"brand_id": brand_id}, headers=auth), 200)
    still = client.get(f"{API}/issues/{issue}", headers=auth)
    assert_status(still, 200)
    assert still.json()["status"] == "resolved"


def test_32_false_positive(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 误报品牌")
    with SessionLocal() as db:
        make_rule(db, b, trigger_event_type="fp", with_snapshot=False)
    scan(client, auth, b)
    with SessionLocal() as db:
        row = db.scalars(
            select(AutomationGovernanceIssue).where(AutomationGovernanceIssue.brand_id == b)
        ).first()
        issue_id = row.id
    resp = client.post(
        f"{API}/issues/{issue_id}/review",
        json={"decision": "mark_false_positive", "note": "规则已停用，误报",
              "evidence": {"checked_by": "ops"}},
        headers=auth,
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "dismissed"
    # 缺少依据时拒绝
    b2 = create_brand(auth, "M23 误报缺依据品牌")
    with SessionLocal() as db:
        make_rule(db, b2, trigger_event_type="fp2", with_snapshot=False)
    scan(client, auth, b2)
    with SessionLocal() as db:
        row2 = db.scalars(
            select(AutomationGovernanceIssue).where(AutomationGovernanceIssue.brand_id == b2)
        ).first()
        issue2 = row2.id
    bad = client.post(
        f"{API}/issues/{issue2}/review",
        json={"decision": "mark_false_positive", "note": "误报"},
        headers=auth,
    )
    assert_status(bad, 422)


def test_33_create_remediation_task(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 整改任务品牌")
    with SessionLocal() as db:
        make_rule(db, b, trigger_event_type="fix", with_snapshot=False)
        plan = make_plan(db, b)
    scan(client, auth, b)
    with SessionLocal() as db:
        row = db.scalars(
            select(AutomationGovernanceIssue).where(AutomationGovernanceIssue.brand_id == b)
        ).first()
        issue_id = row.id
    resp = client.post(
        f"{API}/issues/{issue_id}/create-task",
        json={"execution_plan_id": str(plan), "note": "请运营补齐版本快照",
              "title": "治理整改：补齐版本快照"},
        headers=auth,
    )
    assert_status(resp, 200)
    data = resp.json()
    assert data["created"] is True
    task_id = data["task_id"]
    with SessionLocal() as db:
        task = db.get(GrowthExecutionTask, uuid.UUID(task_id))
        assert task.external_reference == f"governance:{issue_id}"
        assert task.brand_id == b
    # 幂等：重复创建返回既有任务
    again = client.post(
        f"{API}/issues/{issue_id}/create-task",
        json={"execution_plan_id": str(plan), "note": "重复请求"},
        headers=auth,
    )
    assert_status(again, 200)
    assert again.json()["created"] is False
    assert again.json()["task_id"] == task_id
    detail = client.get(f"{API}/issues/{issue_id}", headers=auth).json()
    assert detail["remediation_task_id"] == task_id
    # 缺少说明拒绝
    bad = client.post(
        f"{API}/issues/{issue_id}/create-task", json={"execution_plan_id": str(plan)},
        headers=auth,
    )
    assert_status(bad, 422)


# ============================================================
# 34-38. RBAC / 只读副作用 / 不修改规则
# ============================================================


def test_34_viewer_cannot_review(client, viewer, admin, scan_brand):
    viewer_auth, viewer_id = viewer
    admin_auth = admin[0]
    # 授予只读角色对治理品牌的最小访问权限
    uid = uuid.UUID(viewer_id)
    with SessionLocal() as db:
        exists = db.scalar(
            select(UserBrandPermission).where(
                UserBrandPermission.user_id == uid,
                UserBrandPermission.brand_id == scan_brand,
            )
        )
        if exists is None:
            db.add(
                UserBrandPermission(
                    user_id=uid, brand_id=scan_brand, role_code="viewer"
                )
            )
            db.commit()
        row = db.scalars(
            select(AutomationGovernanceIssue).where(
                AutomationGovernanceIssue.brand_id == scan_brand
            )
        ).first()
        issue_id = row.id
    # 只读角色可读
    ok = client.get(f"{API}/issues/{issue_id}", headers=viewer_auth)
    assert_status(ok, 200)
    denied = client.post(
        f"{API}/issues/{issue_id}/review",
        json={"decision": "accept_risk", "note": "x", "target_status": "acknowledged"},
        headers=viewer_auth,
    )
    assert_status(denied, 403)
    denied = client.post(f"{API}/scans", json={"brand_id": str(scan_brand)}, headers=viewer_auth)
    assert_status(denied, 403)
    assert admin_auth  # 保持 fixture 依赖


def test_35_outsider_denied(client, outsider, brand):
    auth = outsider[0]
    resp = client.get(f"{API}/overview", params={"brand_id": str(brand)}, headers=auth)
    assert_status(resp, 403)
    resp = client.get(f"{API}/issues", params={"brand_id": str(brand)}, headers=auth)
    assert_status(resp, 403)


def test_36_get_has_no_side_effects(client, admin, scan_brand):
    auth = admin[0]
    counts = {}
    for model in (AutomationGovernanceScan, AutomationGovernanceIssue,
                  AutomationGovernanceIssueHistory):
        with SessionLocal() as db:
            counts[model.__tablename__] = int(
                db.scalar(select(func.count()).select_from(model)) or 0
            )
    client.get(f"{API}/overview", params={"brand_id": str(scan_brand)}, headers=auth)
    conflicts(client, auth, scan_brand)
    client.get(f"{API}/rules", params={"brand_id": str(scan_brand)}, headers=auth)
    client.get(f"{API}/scans", params={"brand_id": str(scan_brand)}, headers=auth)
    client.get(f"{API}/issues", params={"brand_id": str(scan_brand)}, headers=auth)
    for model in (AutomationGovernanceScan, AutomationGovernanceIssue,
                  AutomationGovernanceIssueHistory):
        with SessionLocal() as db:
            after = int(db.scalar(select(func.count()).select_from(model)) or 0)
        assert after == counts[model.__tablename__]


def test_37_does_not_modify_rules(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 不改规则品牌")
    with SessionLocal() as db:
        rule = make_rule(
            db, b, trigger_event_type="immutable",
            trigger_conditions={"payload": {"x": {"equals": 1}}},
            with_snapshot=False,
        )
        before = db.get(GrowthAutomationRule, rule)
        snapshot_before = (
            before.status, before.current_version, before.action_type,
            dict(before.trigger_conditions), dict(before.action_params),
        )
        version_count_before = db.scalar(
            select(func.count()).select_from(GrowthAutomationRuleVersion).where(
                GrowthAutomationRuleVersion.rule_id == rule
            )
        )
    scan(client, auth, b)
    conflicts(client, auth, b)
    with SessionLocal() as db:
        row = db.scalars(
            select(AutomationGovernanceIssue).where(AutomationGovernanceIssue.brand_id == b)
        ).first()
        issue_id = row.id
        after = db.get(GrowthAutomationRule, rule)
        snapshot_after = (
            after.status, after.current_version, after.action_type,
            dict(after.trigger_conditions), dict(after.action_params),
        )
        version_count_after = db.scalar(
            select(func.count()).select_from(GrowthAutomationRuleVersion).where(
                GrowthAutomationRuleVersion.rule_id == rule
            )
        )
    assert snapshot_before == snapshot_after
    assert version_count_before == version_count_after
    # 治理决策也不修改规则
    client.post(
        f"{API}/issues/{issue_id}/review",
        json={"decision": "accept_risk", "note": "接受", "target_status": "acknowledged"},
        headers=auth,
    )
    with SessionLocal() as db:
        after2 = db.get(GrowthAutomationRule, rule)
        assert (after2.status, after2.current_version) == (snapshot_before[0], snapshot_before[1])


def test_38_does_not_auto_pause(client, admin):
    auth = admin[0]
    b = create_brand(auth, "M23 不自动暂停品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="pause", status="active")
        for idx in range(10):
            make_run(
                db, b, rule, status="manual_review",
                created_at=NOW - timedelta(days=2) + timedelta(minutes=idx),
            )
    resp = scan(client, auth, b)
    assert_status(resp, 200)
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRule, rule)
        assert row.status == "active"
        assert row.current_version == 1
    resp = client.get(f"{API}/overview", params={"brand_id": str(b)}, headers=auth).json()
    assert resp["rules"]["active"] == 1
    assert resp["rules"]["paused"] == 0


# ============================================================
# 39. M14-M22 关键回归
# ============================================================


def test_39_m14_m22_regression(client, admin, brand):
    """治理路由注册后 M14-M22 关键接口仍正常（不因本阶段引入回归）。"""
    auth = admin[0]
    b = create_brand(auth, "M23 回归品牌")
    with SessionLocal() as db:
        rule = make_rule(db, b, trigger_event_type="regression")
    checks = [
        (f"{RULES_API}", {"brand_id": str(b)}),
        (f"{RULES_API}/{rule}/versions", {}),
        ("/api/v1/growth-automation/overview", {"brand_id": str(b)}),
        ("/api/v1/growth-automation/simulations", {"brand_id": str(b)}),
        ("/api/v1/growth-automation/analytics/overview", {"brand_id": str(b)}),
        ("/api/v1/growth-automation/analytics/conversions/overview",
         {"brand_id": str(b), "attribution_model": "last_touch"}),
        ("/api/v1/growth-automation/diagnostics/overview", {"brand_id": str(b)}),
        ("/api/v1/growth-automation/diagnostics/implementations", {"brand_id": str(b)}),
        (f"{API}/overview", {"brand_id": str(b)}),
    ]
    for path, params in checks:
        resp = client.get(path, params=params, headers=auth)
        assert resp.status_code in (200, 422), f"{path} -> {resp.status_code}: {resp.text}"
        assert resp.status_code != 500
    # OpenAPI 中治理路由全部注册
    schema = client.get("/openapi.json").json()
    paths = [p for p in schema["paths"] if "/growth-automation/governance" in p]
    assert len(paths) >= 10
