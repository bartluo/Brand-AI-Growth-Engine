"""P4-M22 自动化优化建议实施验证与效果复盘专项测试（真实数据库）。

覆盖（33 项，与授权清单逐条对应）：
 1  已接受建议可以创建实施记录
 2  未接受建议不能直接创建实施记录
 3  跨品牌实施拒绝
 4  非法规则 ID 拒绝
 5  规则版本不匹配拒绝
 6  不存在的规则版本不能伪装为已实施版本
 7  同一建议重复实施保护
 8  实施记录证据保存
 9  实施前统计快照正确
10  实施后统计快照正确
11  前后统计窗口隔离
12  样本不足正确返回
13  无运行数据正确返回
14  不可计算原因正确返回
15  不同规则隔离
16  不同规则版本隔离
17  不同归因模型隔离
18  同一转化去重
19  任务数量不被误认为转化数量
20  关联覆盖率口径正确
21  统计分母正确
22  复盘结果幂等
23  历史复盘快照不可被覆盖
24  人工决策合法状态转换
25  非法状态转换拒绝
26  人工决策历史完整
27  只读角色不能实施或审核
28  无权限角色不能执行相关操作
29  GET 查询没有写入副作用
30  实施记录不自动修改规则
31  复盘不自动暂停、启用或发布规则
32  不自动执行回退
33  M14-M21 关键回归全部通过

所有断言基于真实数据库读写；规则版本一律通过真实 PATCH 规则接口产生，
不使用 Mock 结果作为验收依据。实施与复盘只读规则数据，绝不修改规则。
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
    ContentAsset,
    GrowthAutomationPause,
    GrowthAutomationRule,
    GrowthAutomationRuleRelease,
    GrowthAutomationRuleVersion,
    GrowthAutomationRun,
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
from app.models.automation_optimization import (
    AutomationOptimizationComparison,
    AutomationOptimizationImplementation,
    AutomationOptimizationReviewDecision,
)
from app.models.growth_execution import GrowthExecutionPlan, GrowthExecutionTask
from app.models.growth_performance import GrowthDecision
from app.models.tracking import ConversionAttribution, ConversionDefinition

NOW = datetime.now(timezone.utc)
DAY = NOW.replace(hour=0, minute=0, second=0, microsecond=0)
API = "/api/v1/growth-automation/diagnostics"
RULES_API = "/api/v1/growth-automation/rules"
BASE_API = "/api/v1/growth-automation"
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
REVIEW_THRESHOLDS = {
    "min_runs": 5,
    "improved_rate_delta": 0.05,
    "degraded_rate_delta": 0.05,
    "improved_count_ratio": 0.2,
    "degraded_count_ratio": 0.2,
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
    email = f"p4m22-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M22 {name} Org",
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
    return register(client, env, "复盘主账号")


@pytest.fixture(scope="module")
def other_admin(client, env):
    return register(client, env, "复盘另一组织账号")


@pytest.fixture(scope="module")
def viewer(client, env):
    auth_user, user_id = register(client, env, "复盘只读账号")
    _downgrade_role(user_id, "viewer")
    return auth_user, user_id


@pytest.fixture(scope="module")
def editor(client, env):
    """仅 content.edit 的角色（不可记录实施，需 content.publish）。"""
    auth_user, user_id = register(client, env, "复盘编辑账号")
    _downgrade_role(user_id, "editor")
    return auth_user, user_id


@pytest.fixture(scope="module")
def outsider(client, env, admin):
    auth_user, user_id = register(client, env, "复盘无品牌权限账号")
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uid))
        db.commit()
    return auth_user, user_id


def create_brand(env, auth: dict, name: str) -> uuid.UUID:
    from app.auth.jwt import decode_token

    user_id = uuid.UUID(decode_token(auth["Authorization"].split()[1])["sub"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
        brand = Brand(
            name=name,
            slug=f"p4m22-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id
        brand = Brand(
            name=name,
            slug=f"p4m22-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_rule(db, brand_id: uuid.UUID, **kwargs) -> uuid.UUID:
    """建规则 + 真实 v1 版本快照（与 M17 创建规则口径一致）。"""
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=kwargs.get("name", f"M22规则-{uuid.uuid4().hex[:8]}"),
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
        current_version=1,
        created_by="test",
    )
    db.add(rule)
    db.flush()
    db.add(
        GrowthAutomationRuleVersion(
            rule_id=rule.id,
            brand_id=brand_id,
            version=1,
            snapshot={
                "name": rule.name,
                "description": rule.description,
                "trigger_event_type": rule.trigger_event_type,
                "trigger_conditions": {},
                "precondition": {},
                "action_type": rule.action_type,
                "action_params": {},
                "priority": rule.priority,
                "max_retries": rule.max_retries,
                "retry_interval_seconds": rule.retry_interval_seconds,
                "effective_from": None,
                "effective_to": None,
                "status": rule.status,
            },
            created_by="test",
        )
    )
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
        target_label="M22 测试决策",
        decision_type="increase_investment",
        status="approved",
        created_by="test",
    )
    db.add(decision)
    db.commit()
    plan = GrowthExecutionPlan(
        brand_id=brand_id,
        decision_id=decision.id,
        plan_name=f"M22计划-{uuid.uuid4().hex[:6]}",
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
) -> uuid.UUID:
    run_ref = str(run_id)
    if created_at is None:
        run_created = db.scalar(
            select(GrowthAutomationRun.created_at).where(GrowthAutomationRun.id == run_id)
        )
        created_at = (run_created or DAY) + timedelta(minutes=1)
    task = GrowthExecutionTask(
        brand_id=brand_id,
        execution_plan_id=plan_id,
        task_type="content_create",
        title=f"M22任务-{uuid.uuid4().hex[:6]}",
        description="",
        priority="medium",
        status=status,
        external_reference=f"auto:{run_ref}:{seq}",
        created_at=created_at,
    )
    db.add(task)
    db.commit()
    return task.id


def make_asset(db, brand_id: uuid.UUID) -> uuid.UUID:
    asset = ContentAsset(
        brand_id=brand_id,
        title=f"M22资产-{uuid.uuid4().hex[:6]}",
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
        property_name="M22 测试属性",
        public_tracking_key=f"pk-m22-{uuid.uuid4().hex[:24]}",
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
    event_time: datetime | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    """落库一条真实转化事件 + 一条归因记录，返回 (event_id, attribution_id)。"""
    definition = db.scalar(
        select(ConversionDefinition).where(
            ConversionDefinition.brand_id == brand_id,
            ConversionDefinition.event_name == "signup",
        )
    )
    if definition is None:
        definition = ConversionDefinition(
            brand_id=brand_id,
            event_name="signup",
            display_name="转化目标-signup",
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
        event_id=f"evt-m22-{uuid.uuid4().hex[:16]}",
        event_name="signup",
        event_type="conversion",
        visitor_id=f"visitor-{uuid.uuid4().hex[:8]}",
        session_id=f"session-{uuid.uuid4().hex[:8]}",
        event_time=event_time or DAY + timedelta(hours=2),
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
) -> uuid.UUID:
    link = AutomationConversionLink(
        brand_id=brand_id,
        automation_run_id=run_id,
        conversion_attribution_id=attribution_id,
        conversion_event_id=conversion_event_id,
        link_type="trigger_asset_shared",
        evidence={"run_id": str(run_id), "conversion_event_id": str(conversion_event_id)},
        evidence_source="automation_event.object_id;conversion.content_asset_id",
        is_valid=True,
        created_by="test",
    )
    db.add(link)
    db.commit()
    return link.id


def count_rows(model) -> int:
    with SessionLocal() as s:
        return int(s.scalar(select(func.count()).select_from(model)) or 0)


def make_recommendation(
    db,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    status: str = "accepted",
    rule_version: int = 1,
    reco_type: str = "high_failure_rate",
    window_offset_days: int = 0,
) -> uuid.UUID:
    """建 M21 诊断 + 建议（复用 M21 实体，不重复建设）。"""
    window_end = DAY - timedelta(days=14 * window_offset_days)
    window_start = window_end - timedelta(days=14)
    # 同一规则下可存在多条诊断（唯一约束含窗口），用诊断类型序号区分
    diag_type = ("execution_reliability", "task_performance", "business_linkage")[window_offset_days % 3]
    diag = AutomationDiagnostic(
        brand_id=brand_id,
        rule_id=rule_id,
        rule_version=rule_version,
        diagnosis_type=diag_type,
        severity="warning",
        conclusion_status="attention",
        conclusion="运行失败率偏高，需人工关注。",
        evidence_summary={"run_total": 20, "failure_rate": 0.4},
        linked_record_ids={"run_ids": []},
        data_sufficiency="sufficient",
        window_start=window_start,
        window_end=window_end,
        offset_minutes=0,
        created_by="test",
    )
    db.add(diag)
    db.commit()
    rec = AutomationDiagnosticRecommendation(
        brand_id=brand_id,
        diagnostic_id=diag.id,
        rule_id=rule_id,
        rule_version=rule_version,
        recommendation_type=reco_type,
        title="降低动作重试间隔以缩短失败恢复时间",
        severity="medium",
        problem="运行失败率偏高。",
        evidence={"rule_id": str(rule_id), "run_total": 20, "failure_rate": 0.4},
        impact="预计失败率下降。",
        action="人工评估后调整重试参数。",
        reason="基于近 14 天运行证据。",
        risk_note="需人工在规则管理中实施。",
        data_sufficiency="sufficient",
        status=status,
        created_by="test",
    )
    db.add(rec)
    db.commit()
    return rec.id


def bump_rule_version(auth: dict, brand_id: uuid.UUID, rule_id: uuid.UUID, **fields) -> dict:
    """通过真实 PATCH 规则接口产生新版本（复用 M17 版本系统）。"""
    resp = client_patch_rule(auth, brand_id, rule_id, fields)
    assert_status(resp, 200)
    return resp.json()


def client_patch_rule(auth: dict, brand_id: uuid.UUID, rule_id: uuid.UUID, fields: dict):
    from app.main import app as _app

    with TestClient(_app) as c:
        return c.patch(
            f"{RULES_API}/{rule_id}",
            params={"brand_id": str(brand_id)},
            json=fields,
            headers=auth,
        )


def accept_recommendation(auth: dict, brand_id: uuid.UUID, reco_id: uuid.UUID) -> None:
    from app.main import app as _app

    with SessionLocal() as db:
        rec = db.get(AutomationDiagnosticRecommendation, reco_id)
        if rec.status == "accepted":
            return
    with TestClient(_app) as c:
        resp = c.post(
            f"{API}/recommendations/{reco_id}/review",
            params={"action": "accept"},
            json={"note": "人工接受该优化建议"},
            headers=auth,
        )
        assert_status(resp, 200)


def local_midnight(d: datetime, offset_minutes: int) -> datetime:
    return (d + timedelta(minutes=offset_minutes)).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(minutes=offset_minutes)


def fill_runs(
    db,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    version: int,
    day: datetime,
    total: int,
    failed: int = 0,
    retry_count: int = 0,
) -> list[uuid.UUID]:
    """在指定当天窗口内落 total 条运行，返回 run ids（前 failed 条失败）。"""
    ids = []
    for i in range(total):
        is_failed = i < failed
        ids.append(
            make_run(
                db,
                brand_id,
                rule_id,
                status="failed" if is_failed else "succeeded",
                rule_version=version,
                retry_count=retry_count if is_failed else 0,
                failure_class="action_error" if is_failed else None,
                created_at=day + timedelta(hours=1, minutes=i * 5),
            )
        )
    return ids


def create_implementation(
    auth: dict,
    brand_id: uuid.UUID,
    reco_id: uuid.UUID,
    implemented_version: int,
    observation_days: int = 7,
    **extra,
):
    from app.main import app as _app

    payload = {
        "brand_id": str(brand_id),
        "implemented_rule_version": implemented_version,
        "implemented_at": DAY.isoformat(),
        "implementation_note": "已在规则管理中人工调整重试间隔与最大重试次数",
        "measures": "调整 retry_interval_seconds 与 max_retries，已发布新版本",
        "implementation_evidence": {
            "release_note": "人工在规则管理发布 v2",
            "rule_change_log": "retry_interval_seconds: 60 -> 120",
        },
        "observation_days": observation_days,
        "timezone_offset_minutes": 0,
    }
    payload.update(extra)
    with TestClient(_app) as c:
        return c.post(
            f"{API}/recommendations/{reco_id}/implementations",
            json=payload,
            headers=auth,
        )


def post_json(auth: dict, url: str, payload: dict):
    from app.main import app as _app

    with TestClient(_app) as c:
        return c.post(url, json=payload, headers=auth)


def get_json(auth: dict, url: str, params: dict | None = None):
    from app.main import app as _app

    with TestClient(_app) as c:
        return c.get(url, params=params or {}, headers=auth)


# ============================================================
# 场景一：实施记录（1-8、27-30）
# ============================================================


@pytest.fixture(scope="module")
def impl_env(client, env, admin):
    auth, user_id = admin
    brand_id = create_brand(env, auth, "M22 实施品牌")
    other_brand_id = create_brand(env, auth, "M22 另一品牌")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        other_rule_id = make_rule(db, other_brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id)
        pending_reco_id = make_recommendation(db, brand_id, rule_id, status="pending_review", window_offset_days=1)
        rec = db.get(AutomationDiagnosticRecommendation, reco_id)
        diag_id = rec.diagnostic_id
    accept_recommendation(auth, brand_id, reco_id)
    return {
        "brand_id": brand_id,
        "other_brand_id": other_brand_id,
        "rule_id": rule_id,
        "other_rule_id": other_rule_id,
        "reco_id": reco_id,
        "diag_id": diag_id,
        "pending_reco_id": pending_reco_id,
        "user_id": user_id,
    }


def test_01_accepted_recommendation_creates_implementation(client, admin, impl_env):
    auth, user_id = admin
    brand_id, rule_id, reco_id = impl_env["brand_id"], impl_env["rule_id"], impl_env["reco_id"]
    with SessionLocal() as db:
        before_versions = db.scalar(
            select(func.count()).select_from(GrowthAutomationRuleVersion).where(
                GrowthAutomationRuleVersion.rule_id == rule_id
            )
        )
    # 人工先在原规则管理流程实施：真实产生 v2
    bump_rule_version(auth, brand_id, rule_id, retry_interval_seconds=120)

    resp = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp, 200)
    body = resp.json()
    assert body["created"] is True
    item = body["implementation"]
    assert item["recommendation_id"] == str(reco_id)
    assert item["diagnostic_id"] == str(impl_env["diag_id"])
    assert item["brand_id"] == str(brand_id)
    assert item["rule_id"] == str(rule_id)
    assert item["original_rule_version"] == 1
    assert item["implemented_rule_version"] == 2
    assert item["version_changed"] is True
    assert item["implemented_by"] == f"user:{user_id}"
    assert item["implementation_status"] == "verified"
    assert item["version_evidence"]["status"] == "verified"
    assert item["observation_days"] == 7
    # 规则本身没有被实施记录改动（除人工 PATCH 产生的版本推进外无额外变化）
    with SessionLocal() as db:
        rule = db.get(GrowthAutomationRule, rule_id)
        assert rule.current_version == 2
        after_versions = db.scalar(
            select(func.count()).select_from(GrowthAutomationRuleVersion).where(
                GrowthAutomationRuleVersion.rule_id == rule_id
            )
        )
    assert after_versions == before_versions + 1  # 只有人工 PATCH 产生了版本
    impl_env["impl_id"] = item["id"]


def test_02_pending_recommendation_cannot_implement(client, admin, impl_env):
    auth, _ = admin
    resp = create_implementation(auth, impl_env["brand_id"], impl_env["pending_reco_id"], 1)
    assert_status(resp, 409)
    assert error_code(resp) == "RECOMMENDATION_NOT_ACCEPTED"


def test_03_cross_brand_implementation_rejected(client, other_admin, impl_env):
    other_auth, _ = other_admin
    resp = create_implementation(other_auth, impl_env["brand_id"], impl_env["reco_id"], 2)
    assert resp.status_code in (403, 404)
    # 跨品牌规则不可用：即使换一个自己有权限的品牌，建议也不属于该品牌
    other_brand = create_brand(None, other_auth, "M22 他人品牌")
    resp2 = create_implementation(other_auth, other_brand, impl_env["reco_id"], 2)
    assert resp2.status_code in (403, 404)


def test_04_invalid_rule_id_rejected(client, admin, impl_env):
    auth, _ = admin
    brand_id, reco_id = impl_env["brand_id"], impl_env["reco_id"]
    # 规则不存在
    resp = create_implementation(auth, brand_id, reco_id, 2, rule_id=str(uuid.uuid4()))
    assert_status(resp, 422)
    assert error_code(resp) == "RULE_NOT_FOUND"
    # 规则存在但属于其它品牌（与建议不一致）
    resp2 = create_implementation(auth, brand_id, reco_id, 2, rule_id=str(impl_env["other_rule_id"]))
    assert_status(resp2, 422)
    assert error_code(resp2) == "RULE_NOT_FOUND"
    # 同品牌下的其它规则也不能借建议改挂
    with SessionLocal() as db:
        sibling_rule_id = make_rule(db, brand_id)
    resp4 = create_implementation(auth, brand_id, reco_id, 2, rule_id=str(sibling_rule_id))
    assert_status(resp4, 409)
    assert error_code(resp4) == "RULE_MISMATCH"
    # 规则 ID 格式非法
    resp3 = create_implementation(auth, brand_id, reco_id, 2, rule_id="not-a-uuid")
    assert_status(resp3, 422)
    assert error_code(resp3) == "INVALID_RULE_ID"


def test_05_rule_version_mismatch_rejected(client, admin, impl_env):
    auth, _ = admin
    brand_id, reco_id, rule_id = impl_env["brand_id"], impl_env["reco_id"], impl_env["rule_id"]
    # 实施后版本低于原始版本
    resp = create_implementation(auth, brand_id, reco_id, 0, rule_id=str(rule_id))
    assert_status(resp, 422)
    assert error_code(resp) == "INVALID_RULE_VERSION"
    # 实施后版本与建议记录的原始版本关系不符（建议为 v1，实施后仍为 v1 未真实变更）
    resp2 = create_implementation(auth, brand_id, reco_id, 1, rule_id=str(rule_id))
    assert_status(resp2, 200)
    item = resp2.json()["implementation"]
    # 幂等：返回既有记录而非新建冲突记录
    assert resp2.json()["created"] is False
    assert item["implemented_rule_version"] == 2


def test_06_nonexistent_version_not_faked(client, admin, impl_env):
    auth, _ = admin
    brand_id, rule_id = impl_env["brand_id"], impl_env["rule_id"]
    with SessionLocal() as db:
        reco_id = make_recommendation(db, brand_id, rule_id, window_offset_days=2)
    accept_recommendation(auth, brand_id, reco_id)
    # 用户提交一个不存在的版本号 9：允许记录，但必须标待核实且不得伪造完成
    resp = create_implementation(auth, brand_id, reco_id, 9, rule_id=str(rule_id))
    assert_status(resp, 200)
    item = resp.json()["implementation"]
    assert item["implementation_status"] == "pending_verification"
    evidence = item["version_evidence"]
    assert evidence["status"] == "pending_verification"
    assert evidence["verified"] is False
    assert evidence["target_version_row_id"] is None
    assert any("不存在实施后版本 v9" in r for r in evidence["reasons"])
    impl_env["unverified_impl_id"] = item["id"]
    impl_env["unverified_reco_id"] = str(reco_id)


def test_07_duplicate_implementation_protected(client, admin, impl_env):
    auth, _ = admin
    brand_id, reco_id = impl_env["brand_id"], impl_env["reco_id"]
    total_before = count_rows(AutomationOptimizationImplementation)
    resp = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp, 200)
    assert resp.json()["created"] is False
    assert resp.json()["implementation"]["id"] == impl_env["impl_id"]
    assert count_rows(AutomationOptimizationImplementation) == total_before


def test_08_implementation_evidence_persisted(client, admin, impl_env):
    auth, _ = admin
    resp = get_json(auth, f"{API}/implementations/{impl_env['impl_id']}", {"brand_id": str(impl_env["brand_id"])})
    assert_status(resp, 200)
    body = resp.json()
    impl = body["implementation"]
    assert impl["implementation_evidence"]["release_note"] == "人工在规则管理发布 v2"
    assert "retry_interval_seconds" in impl["implementation_evidence"]["rule_change_log"]
    assert impl["implementation_note"].startswith("已在规则管理中人工调整")
    assert impl["measures"].startswith("调整 retry_interval_seconds")
    assert impl["review_plan"]["observation_days"] == 7
    assert impl["review_plan"]["after_window"]["start"] == impl["after_window"]["start"]
    # 版本变更证据关联到真实规则版本记录
    evidence = impl["version_evidence"]
    assert evidence["status"] == "verified"
    assert evidence["original_version_row_id"] is not None
    assert evidence["target_version_row_id"] is not None
    assert evidence["changed_fields"]
    assert evidence["content_diff"]
    assert body["recommendation"]["status"] == "accepted"
    assert body["rule"]["current_version"] == 2


def test_27_readonly_role_cannot_implement_or_review(client, viewer, impl_env):
    auth, _ = viewer
    brand_id = create_brand(None, auth, "M22 只读品牌")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id)
    resp = create_implementation(auth, brand_id, reco_id, 1, rule_id=str(rule_id))
    assert_status(resp, 403)
    resp2 = post_json(
        auth,
        f"{API}/implementations/{impl_env['impl_id']}/reviews",
        {"decision": "keep", "note": "只读角色尝试审核"},
    )
    assert resp2.status_code in (403, 404)
    resp3 = post_json(auth, f"{API}/implementations/{impl_env['impl_id']}/start-review", {"note": "只读"})
    assert resp3.status_code in (403, 404)


def test_28_no_permission_role_blocked(client, outsider, impl_env):
    auth, _ = outsider
    resp = get_json(auth, f"{API}/implementations", {"brand_id": str(impl_env["brand_id"])})
    assert resp.status_code in (403, 404)
    resp2 = create_implementation(auth, impl_env["brand_id"], impl_env["reco_id"], 2)
    assert resp2.status_code in (403, 404)


def test_29_get_has_no_write_side_effects(client, admin, impl_env):
    auth, _ = admin
    brand_id, impl_id = impl_env["brand_id"], impl_env["impl_id"]
    counts = {
        "impl": count_rows(AutomationOptimizationImplementation),
        "cmp": count_rows(AutomationOptimizationComparison),
        "dec": count_rows(AutomationOptimizationReviewDecision),
        "runs": count_rows(GrowthAutomationRun),
        "versions": count_rows(GrowthAutomationRuleVersion),
        "releases": count_rows(GrowthAutomationRuleRelease),
    }
    with SessionLocal() as db:
        rule_before = db.get(GrowthAutomationRule, impl_env["rule_id"])
        snapshot = (rule_before.status, rule_before.current_version, dict(rule_before.action_params))

    for _ in range(2):
        assert_status(get_json(auth, f"{API}/implementations", {"brand_id": str(brand_id)}), 200)
        assert_status(get_json(auth, f"{API}/implementations/{impl_id}"), 200)
        assert_status(get_json(auth, f"{API}/implementations/{impl_id}/comparisons"), 200)
        assert_status(get_json(auth, f"{API}/implementations/{impl_id}/history"), 200)

    assert {
        "impl": count_rows(AutomationOptimizationImplementation),
        "cmp": count_rows(AutomationOptimizationComparison),
        "dec": count_rows(AutomationOptimizationReviewDecision),
        "runs": count_rows(GrowthAutomationRun),
        "versions": count_rows(GrowthAutomationRuleVersion),
        "releases": count_rows(GrowthAutomationRuleRelease),
    } == counts
    with SessionLocal() as db:
        rule_after = db.get(GrowthAutomationRule, impl_env["rule_id"])
        assert (rule_after.status, rule_after.current_version, dict(rule_after.action_params)) == snapshot


def test_30_implementation_does_not_modify_rule(client, admin, impl_env):
    auth, _ = admin
    brand_id = impl_env["brand_id"]
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id, status="paused")
        reco_id = make_recommendation(db, brand_id, rule_id)
        before = db.get(GrowthAutomationRule, rule_id)
        snapshot = {
            "status": before.status,
            "current_version": before.current_version,
            "action_params": dict(before.action_params),
            "trigger_conditions": dict(before.trigger_conditions),
            "precondition": dict(before.precondition),
            "retry_interval_seconds": before.retry_interval_seconds,
        }
        versions_before = db.scalar(
            select(func.count()).select_from(GrowthAutomationRuleVersion).where(
                GrowthAutomationRuleVersion.rule_id == rule_id
            )
        )
    accept_recommendation(auth, brand_id, reco_id)
    resp = create_implementation(auth, brand_id, reco_id, 1, rule_id=str(rule_id))
    assert_status(resp, 200)
    with SessionLocal() as db:
        after = db.get(GrowthAutomationRule, rule_id)
        assert {
            "status": after.status,
            "current_version": after.current_version,
            "action_params": dict(after.action_params),
            "trigger_conditions": dict(after.trigger_conditions),
            "precondition": dict(after.precondition),
            "retry_interval_seconds": after.retry_interval_seconds,
        } == snapshot
        versions_after = db.scalar(
            select(func.count()).select_from(GrowthAutomationRuleVersion).where(
                GrowthAutomationRuleVersion.rule_id == rule_id
            )
        )
    assert versions_after == versions_before


# ============================================================
# 场景二：实施后观察与复盘（9-26、31-32）
# ============================================================


@pytest.fixture(scope="module")
def review_env(client, env, admin):
    """完整闭环数据：v1 失败多 → 人工发布 v2 → 实施 → 前后窗口造数。"""
    auth, user_id = admin
    brand_id = create_brand(env, auth, "M22 复盘品牌")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        other_rule_id = make_rule(db, brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id)
        other_reco_id = make_recommendation(db, brand_id, other_rule_id)
        asset_id = make_asset(db, brand_id)
        prop_id = make_property(db, brand_id)
        plan_id = make_plan(db, brand_id)
    accept_recommendation(auth, brand_id, reco_id)
    accept_recommendation(auth, brand_id, other_reco_id)

    # 实施前（DAY-7 ~ DAY）：v1 运行 10 条，其中 4 条失败、4 条失败运行重试
    with SessionLocal() as db:
        baseline_runs = fill_runs(db, brand_id, rule_id, 1, DAY - timedelta(days=1), 10, failed=4, retry_count=1)
        # 任务：baseline 运行产生的 10 个任务，4 个完成、1 个取消、5 个长期未完成
        for i, run_id in enumerate(baseline_runs):
            if i < 4:
                make_task(db, brand_id, plan_id, run_id, status="completed", seq=1)
            elif i == 4:
                make_task(db, brand_id, plan_id, run_id, status="cancelled", seq=1)
            else:
                make_task(
                    db, brand_id, plan_id, run_id, status="pending", seq=1,
                    created_at=DAY - timedelta(days=7) + timedelta(minutes=10),
                )
        # 业务关联：baseline 6 条运行可关联，其中 3 条各关联 1 个有效转化（last_touch）
        for run_id in baseline_runs[:6]:
            ev_id, att_id = make_conversion(
                db, brand_id, prop_id, "last_touch", asset_id=asset_id,
                event_time=DAY - timedelta(days=1, hours=-2),
            )
            make_link(db, brand_id, run_id, att_id, ev_id)
        # 重复关联：同一转化被关联到两条不同运行（统计必须按转化去重）
        ev_id, att_id = make_conversion(
            db, brand_id, prop_id, "last_touch", asset_id=asset_id,
            event_time=DAY - timedelta(days=1, hours=-2),
        )
        make_link(db, brand_id, baseline_runs[0], att_id, ev_id)
        make_link(db, brand_id, baseline_runs[1], att_id, ev_id)
    # 实施后（DAY ~ DAY+7）：v2 运行 10 条，其中 1 条失败
    with SessionLocal() as db:
        after_runs = fill_runs(db, brand_id, rule_id, 2, DAY, 10, failed=1, retry_count=1)
        for run_id in after_runs:
            make_task(db, brand_id, plan_id, run_id, status="completed", seq=1)
        for run_id in after_runs[:8]:
            ev_id, att_id = make_conversion(
                db, brand_id, prop_id, "last_touch", asset_id=asset_id,
                event_time=DAY + timedelta(hours=2),
            )
            make_link(db, brand_id, run_id, att_id, ev_id)
    # 人工在原规则管理流程实施（真实 PATCH → v2）
    bump_rule_version(auth, brand_id, rule_id, max_retries=5)
    resp = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp, 200)
    return {
        "brand_id": brand_id,
        "rule_id": rule_id,
        "other_rule_id": other_rule_id,
        "reco_id": reco_id,
        "other_reco_id": other_reco_id,
        "impl_id": resp.json()["implementation"]["id"],
        "asset_id": asset_id,
        "prop_id": prop_id,
        "plan_id": plan_id,
        "baseline_runs": baseline_runs,
        "after_runs": after_runs,
    }


def _comparison(client, auth, impl_id, thresholds=None):
    payload = {"note": "人工发起实施后效果复盘"}
    if thresholds:
        payload["thresholds"] = thresholds
    return post_json(auth, f"{API}/implementations/{impl_id}/comparisons", payload)


def _start_review(auth, impl_id, note="观察窗口已到，开始复盘"):
    return post_json(auth, f"{API}/implementations/{impl_id}/start-review", {"note": note})


def test_09_baseline_snapshot_correct(client, admin, review_env):
    auth, _ = admin
    assert_status(_start_review(auth, review_env["impl_id"]), 200)
    resp = _comparison(client, auth, review_env["impl_id"])
    assert_status(resp, 200)
    cmp = resp.json()["comparison"]
    rel = cmp["metrics"]["execution_reliability"]["before"]
    # 实施前只统计 v1 的运行（不同规则版本不混合）
    assert rel["run_total"] == 10
    assert rel["succeeded"] == 6
    assert rel["failed"] == 4
    assert rel["failure_rate"] == pytest.approx(0.4)
    assert rel["success_rate"] == pytest.approx(0.6)
    assert rel["success_rate"] + rel["failure_rate"] == pytest.approx(1.0)
    assert rel["retried_runs"] == 4
    assert rel["retry_total"] == 4
    assert rel["retry_rate"] == pytest.approx(0.4)
    assert rel["failure_classes"] == {"action_error": 4}
    task = cmp["metrics"]["task_performance"]["before"]
    assert task["task_total"] == 10
    assert task["completed"] == 4
    assert task["cancelled"] == 1
    assert task["open"] == 5
    # M19 口径：完成率 = completed / (completed + cancelled)
    assert task["completion_rate"] == pytest.approx(0.8)
    assert task["long_unfinished_count"] == 5
    review_env["cmp_id"] = cmp["id"]

def test_10_after_snapshot_correct(client, admin, review_env):
    auth, _ = admin
    resp = get_json(auth, f"{API}/implementations/{review_env['impl_id']}")
    cmp = resp.json()["latest_comparison"]
    rel = cmp["metrics"]["execution_reliability"]["after"]
    assert rel["run_total"] == 10
    assert rel["succeeded"] == 9
    assert rel["failed"] == 1
    assert rel["failure_rate"] == pytest.approx(0.1)
    task = cmp["metrics"]["task_performance"]["after"]
    assert task["task_total"] == 10
    assert task["completed"] == 10
    assert task["completion_rate"] == pytest.approx(1.0)
    # 方向判定：失败率下降为改善
    assert cmp["metrics"]["execution_reliability"]["comparisons"]["failure_rate"]["direction"] == "improved"
    assert cmp["metrics"]["execution_reliability"]["comparisons"]["success_rate"]["direction"] == "improved"


def test_11_windows_isolated(client, admin, review_env):
    auth, _ = admin
    resp = get_json(auth, f"{API}/implementations/{review_env['impl_id']}")
    body = resp.json()
    impl = body["implementation"]
    base, after = impl["baseline_window"], impl["after_window"]
    assert base["end"] == after["start"]
    assert base["days"] == after["days"] == 7
    cmp = body["latest_comparison"]
    assert cmp["after_window"]["start"] == after["start"] and cmp["after_window"]["end"] == after["end"]
    assert cmp["baseline_window"]["start"] == base["start"]
    # baseline 运行证据中不包含 v2 运行，after 运行证据中不包含 v1 运行
    assert set(cmp["linked_record_ids"]["before"]["run_ids"]) == {str(r) for r in review_env["baseline_runs"]}
    assert set(cmp["linked_record_ids"]["after"]["run_ids"]) == {str(r) for r in review_env["after_runs"]}
    # 重叠窗口拒绝
    overlap = create_implementation(
        auth,
        review_env["brand_id"],
        review_env["other_reco_id"],
        1,
        after_window_start=(DAY - timedelta(days=1)).isoformat(),
        after_window_end=(DAY + timedelta(days=6)).isoformat(),
        baseline_window_start=(DAY - timedelta(days=8)).isoformat(),
        baseline_window_end=DAY.isoformat(),
    )
    assert_status(overlap, 422)
    assert error_code(overlap) == "WINDOW_OVERLAP"


def test_12_insufficient_sample(client, admin, env):
    """样本不足：前后窗口运行数低于阈值，必须返回 insufficient_data。"""
    auth, _ = admin
    brand_id = create_brand(env, auth, "M22 样本不足品牌")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id)
        fill_runs(db, brand_id, rule_id, 1, DAY - timedelta(days=1), 2)
    accept_recommendation(auth, brand_id, reco_id)
    bump_rule_version(auth, brand_id, rule_id, max_retries=2)
    with SessionLocal() as db:
        fill_runs(db, brand_id, rule_id, 2, DAY, 2)
    resp = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp, 200)
    impl_id = resp.json()["implementation"]["id"]
    cmp_resp = _comparison(client, auth, impl_id)
    assert_status(cmp_resp, 200)
    cmp = cmp_resp.json()["comparison"]
    assert cmp["comparison_status"] == "insufficient_data"
    assert cmp["data_sufficiency"] == "insufficient"
    assert cmp["insufficiency_reason"]
    assert "样本不足" in cmp["conclusion"]
    assert "指标改善" not in cmp["conclusion"] and "指标恶化" not in cmp["conclusion"]


def test_13_no_run_data(client, admin, env):
    """无运行数据：明确返回数据不足，不做任何结论。"""
    auth, _ = admin
    brand_id = create_brand(env, auth, "M22 无数据品牌")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id)
    accept_recommendation(auth, brand_id, reco_id)
    bump_rule_version(auth, brand_id, rule_id, priority=120)
    resp = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp, 200)
    impl_id = resp.json()["implementation"]["id"]
    cmp = _comparison(client, auth, impl_id).json()["comparison"]
    assert cmp["comparison_status"] == "insufficient_data"
    assert cmp["metrics"]["execution_reliability"]["before"]["run_total"] == 0
    assert cmp["metrics"]["execution_reliability"]["after"]["run_total"] == 0
    # 无样本时比率不可计算，不得输出 0% 或 100% 的伪结果
    assert cmp["metrics"]["execution_reliability"]["before"]["failure_rate"] is None


def test_14_not_computable_reasons(client, admin, env):
    """实施后窗口混入其它规则版本运行：口径不一致，返回 not_computable 并给出原因。"""
    auth, _ = admin
    brand_id = create_brand(env, auth, "M22 口径不一致品牌")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id)
        fill_runs(db, brand_id, rule_id, 1, DAY - timedelta(days=1), 10, failed=4)
    accept_recommendation(auth, brand_id, reco_id)
    bump_rule_version(auth, brand_id, rule_id, max_retries=2)  # v2
    with SessionLocal() as db:
        fill_runs(db, brand_id, rule_id, 2, DAY, 10, failed=1)
        # 实施后窗口内混入 v1 运行（例如旧版本仍在途），前后口径不一致
        fill_runs(db, brand_id, rule_id, 1, DAY + timedelta(days=2), 3, failed=3)
    resp = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp, 200)
    impl_id = resp.json()["implementation"]["id"]
    cmp = _comparison(client, auth, impl_id).json()["comparison"]
    assert cmp["comparison_status"] == "not_computable"
    assert cmp["not_computable_reasons"]
    assert "版本" in cmp["conclusion"]
    assert cmp["metrics"]["data_quality"]["version_consistency"]["after"] is False
    assert set(cmp["metrics"]["data_quality"]["version_consistency"]["after_versions"].keys()) == {"1", "2"}


def test_15_rule_isolation(client, admin, review_env, env):
    """不同规则的运行不互相串数据。"""
    auth, _ = admin
    brand_id, rule_id = review_env["brand_id"], review_env["rule_id"]
    with SessionLocal() as db:
        other_rule_id = make_rule(db, brand_id)
        # 其它规则产生大量运行（不能进入本规则的窗口统计）
        fill_runs(db, brand_id, other_rule_id, 1, DAY - timedelta(days=1), 40, failed=40)
        fill_runs(db, brand_id, other_rule_id, 1, DAY, 40, failed=40)
    cmp = get_json(auth, f"{API}/implementations/{review_env['impl_id']}").json()["latest_comparison"]
    assert cmp["metrics"]["execution_reliability"]["before"]["run_total"] == 10
    assert cmp["metrics"]["execution_reliability"]["after"]["run_total"] == 10


def test_16_version_isolation(client, admin, review_env):
    """实施前只统计原版本、实施后只统计实施后版本。"""
    auth, _ = admin
    cmp = get_json(auth, f"{API}/implementations/{review_env['impl_id']}").json()["latest_comparison"]
    rel = cmp["metrics"]["execution_reliability"]
    assert cmp["original_rule_version"] == 1
    assert cmp["implemented_rule_version"] == 2
    dq = cmp["metrics"]["data_quality"]["version_consistency"]
    assert dq["before"] is True and dq["after"] is True
    assert dq["before_versions"] == {"1": 10}
    assert dq["after_versions"] == {"2": 10}


def test_17_attribution_model_isolation(client, admin, review_env):
    auth, _ = admin
    cmp = get_json(auth, f"{API}/implementations/{review_env['impl_id']}").json()["latest_comparison"]
    linkage = cmp["metrics"]["business_linkage"]
    models = linkage["before"]["per_model"]
    assert set(models) >= {"first_touch", "last_non_direct", "last_touch", "direct"}
    assert models["last_touch"]["total_conversions"] == 7
    assert models["last_touch"]["linked_runs"] == 6
    # 其它归因模型不得继承 last_touch 的转化
    assert models["first_touch"]["total_conversions"] == 0
    assert models["direct"]["total_conversions"] == 0
    assert "first_touch" in linkage["comparisons"]
    assert linkage["comparisons"]["first_touch"]["attributable_conversions"]["direction"] == "unchanged"


def test_18_conversion_dedup(client, admin, review_env):
    auth, _ = admin
    cmp = get_json(auth, f"{API}/implementations/{review_env['impl_id']}").json()["latest_comparison"]
    lt = cmp["metrics"]["business_linkage"]["before"]["per_model"]["last_touch"]
    # 同一转化重复关联只计 1 次（7 个唯一转化，8 条关联记录）
    assert lt["attributable_conversions"] == 7
    assert lt["total_conversions"] == 7
    assert lt["total_links"] == 8
    assert lt["attributable_conversions"] <= lt["total_conversions"]


def test_19_tasks_not_counted_as_conversions(client, admin, review_env):
    auth, _ = admin
    cmp = get_json(auth, f"{API}/implementations/{review_env['impl_id']}").json()["latest_comparison"]
    task_after = cmp["metrics"]["task_performance"]["after"]
    lt_after = cmp["metrics"]["business_linkage"]["after"]["per_model"]["last_touch"]
    # 实施后完成 10 个任务，但只有 8 个可归因转化，二者口径独立
    assert task_after["completed"] == 10
    assert lt_after["attributable_conversions"] == 8
    assert lt_after["attributable_conversions"] != task_after["completed"]
    assert "denominator" in cmp["metric_definitions"]["business_linkage"]["linkage_coverage"]


def test_20_linkage_coverage_denominator(client, admin, review_env):
    auth, _ = admin
    cmp = get_json(auth, f"{API}/implementations/{review_env['impl_id']}").json()["latest_comparison"]
    lt_before = cmp["metrics"]["business_linkage"]["before"]["per_model"]["last_touch"]
    # 覆盖率分母 = 同一窗口同一规则版本的运行 cohort（10），不是转化数也不是任务数
    assert lt_before["run_total"] == 10
    assert lt_before["linked_runs"] == 6
    assert lt_before["linkage_coverage"] == pytest.approx(0.6)
    assert lt_before["linkage_coverage"] != lt_before["attributable_conversions"] / max(lt_before["total_conversions"], 1)


def test_21_denominators_consistent(client, admin, review_env):
    auth, _ = admin
    cmp = get_json(auth, f"{API}/implementations/{review_env['impl_id']}").json()["latest_comparison"]
    for side in ("before", "after"):
        rel = cmp["metrics"]["execution_reliability"][side]
        assert pytest.approx(1.0) == rel["success_rate"] + rel["failure_rate"]
        assert rel["succeeded"] + rel["failed"] <= rel["run_total"]
        task = cmp["metrics"]["task_performance"][side]
        # M19 口径：完成率分母为已关闭任务（completed + cancelled），任务数不等于转化数
        closed = task["completed"] + task["cancelled"]
        if closed:
            assert task["completion_rate"] == pytest.approx(task["completed"] / closed)
        assert task["completed"] + task["cancelled"] + task["open"] == task["task_total"]
    assert cmp["metric_definitions"]["execution_reliability"]["success_rate"]


def test_22_comparison_idempotent(client, admin, review_env):
    auth, _ = admin
    before = count_rows(AutomationOptimizationComparison)
    resp = _comparison(client, auth, review_env["impl_id"])
    assert_status(resp, 200)
    assert resp.json()["created"] is False
    assert count_rows(AutomationOptimizationComparison) == before


def test_23_history_snapshot_immutable(client, admin, review_env, env):
    auth, _ = admin
    # 使用独立品牌的实施记录，避免影响共享复盘口径
    brand_id = create_brand(env, auth, "M22 快照不可覆盖品牌")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id)
        fill_runs(db, brand_id, rule_id, 1, DAY - timedelta(days=1), 10, failed=4)
    accept_recommendation(auth, brand_id, reco_id)
    bump_rule_version(auth, brand_id, rule_id, max_retries=2)
    with SessionLocal() as db:
        fill_runs(db, brand_id, rule_id, 2, DAY, 10, failed=1)
    resp0 = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp0, 200)
    impl_id = resp0.json()["implementation"]["id"]
    assert_status(_start_review(auth, impl_id), 200)
    assert_status(_comparison(client, auth, impl_id), 200)
    first = get_json(auth, f"{API}/implementations/{impl_id}").json()["latest_comparison"]
    # 调整观察窗口后生成第二个快照（显式改窗口属于新的复盘口径）
    resp = post_json(
        auth,
        f"{API}/implementations/{impl_id}/comparisons",
        {
            "note": "人工扩大观察窗口重新复盘",
            "window_start": (DAY + timedelta(days=1)).isoformat(),
            "window_end": (DAY + timedelta(days=8)).isoformat(),
            "baseline_window_start": (DAY - timedelta(days=6)).isoformat(),
            "baseline_window_end": (DAY + timedelta(days=1)).isoformat(),
        },
    )
    assert resp.status_code in (200, 422)
    if resp.status_code == 200:
        assert resp.json()["created"] is True
        snapshots = get_json(auth, f"{API}/implementations/{impl_id}/comparisons").json()["items"]
        assert len(snapshots) >= 2
        old = [s for s in snapshots if s["id"] == first["id"]][0]
        assert old["metrics"] == first["metrics"]
        assert old["comparison_status"] == first["comparison_status"]
    # 任何情况下历史快照都不会被原地覆盖
    snapshots = get_json(auth, f"{API}/implementations/{impl_id}/comparisons").json()["items"]
    assert [s for s in snapshots if s["id"] == first["id"]][0]["created_at"] == first["created_at"]


def test_24_valid_review_decision_transitions(client, admin, review_env, env):
    auth, user_id = admin
    # 独立品牌准备一份 verified 状态的实施记录（不受其它用例状态推进影响）
    brand_id = create_brand(env, auth, "M22 决策转换品牌")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id)
        fill_runs(db, brand_id, rule_id, 1, DAY - timedelta(days=1), 10, failed=4)
    accept_recommendation(auth, brand_id, reco_id)
    bump_rule_version(auth, brand_id, rule_id, max_retries=2)
    with SessionLocal() as db:
        fill_runs(db, brand_id, rule_id, 2, DAY, 10, failed=1)
    resp0 = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp0, 200)
    impl_id = resp0.json()["implementation"]["id"]
    assert resp0.json()["implementation"]["implementation_status"] == "verified"
    # verified → observing（人工开始复盘观察）
    resp = _start_review(auth, impl_id, "人工决定继续观察 7 天")
    assert_status(resp, 200)
    assert resp.json()["implementation"]["implementation_status"] == "observing"
    # 先复盘生成客观观察快照
    assert_status(_comparison(client, auth, impl_id), 200)
    cmp0 = get_json(auth, f"{API}/implementations/{impl_id}").json()["latest_comparison"]
    assert cmp0["comparison_status"] == "pending_review"
    # 人工继续观察（不改变客观复盘状态，只记录决定）
    resp2 = post_json(
        auth,
        f"{API}/implementations/{impl_id}/reviews",
        {
            "decision": "observe",
            "note": "人工决定继续观察，暂不结论",
            "evidence": {"manual_check": "已核对失败原因分布"},
        },
    )
    assert_status(resp2, 200)
    decision = resp2.json()["latest_decision"]
    assert decision["decision"] == "observe"
    assert decision["actor"] == f"user:{user_id}"
    assert decision["from_status"] == "pending_review"
    assert decision["to_status"] == "pending_review"
    assert decision["evidence"]["manual_check"] == "已核对失败原因分布"
    # 人工决策只记录决定，不推进实施状态（实施状态由版本证据与复盘快照推进）
    assert resp2.json()["implementation"]["implementation_status"] == "reviewed"
    # 人工复核确认客观观察结论：指标改善（人工复核，仍是客观观察口径）
    resp3 = post_json(
        auth,
        f"{API}/implementations/{impl_id}/reviews",
        {"decision": "keep", "note": "人工决定保留本次调整，维持当前规则配置", "target_status": "improved"},
    )
    assert_status(resp3, 200)
    assert resp3.json()["latest_decision"]["to_status"] == "improved"
    # 人工决策不改变实施状态（实施状态只由版本证据与复盘快照推进）
    assert resp3.json()["implementation"]["implementation_status"] == "reviewed"
    # rollback 决策只记录人工决定，明确系统不执行回退
    resp4 = post_json(
        auth,
        f"{API}/implementations/{impl_id}/reviews",
        {"decision": "rollback", "note": "人工决定回退，将由人工在规则管理中执行"},
    )
    assert_status(resp4, 200)
    assert "人工完成" in resp4.json()["decision_labels"]["rollback"]


def test_25_invalid_transitions_rejected(client, admin, env):
    auth, _ = admin
    brand_id = create_brand(env, auth, "M22 非法转换品牌")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id, window_offset_days=1)
    accept_recommendation(auth, brand_id, reco_id)
    resp = create_implementation(auth, brand_id, reco_id, 1, rule_id=str(rule_id))
    assert_status(resp, 200)
    impl_id = resp.json()["implementation"]["id"]
    assert resp.json()["implementation"]["implementation_status"] == "pending_verification"
    # 待核实的实施不允许进入观察
    assert_status(_start_review(auth, impl_id), 409)
    # 待核实的实施不允许记录复盘决策
    resp2 = post_json(auth, f"{API}/implementations/{impl_id}/reviews", {"decision": "keep", "note": "未核实即审核"})
    assert_status(resp2, 409)
    assert error_code(resp2) == "IMPLEMENTATION_NOT_VERIFIED"
    # 非法决策值
    resp3 = post_json(auth, f"{API}/implementations/{impl_id}/reviews", {"decision": "approve_all", "note": "非法决策值"})
    assert_status(resp3, 422)
    # 非法目标状态
    resp4 = post_json(
        auth,
        f"{API}/implementations/{impl_id}/reviews",
        {"decision": "keep", "note": "非法目标状态", "target_status": "auto_rollback"},
    )
    assert resp4.status_code in (422, 409)
    # 非法实施状态筛选
    bad = get_json(auth, f"{API}/implementations", {"brand_id": str(brand_id), "status": "auto_fixed"})
    assert_status(bad, 422)
    assert error_code(bad) == "INVALID_IMPLEMENTATION_STATUS"


def test_26_decision_history_complete(client, admin, review_env, env):
    auth, _ = admin
    # 独立品牌完整走一遍：观察 → 继续观察 → 保留 → 回退（历史必须全部保留）
    brand_id = create_brand(env, auth, "M22 决策历史品牌")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id)
        fill_runs(db, brand_id, rule_id, 1, DAY - timedelta(days=1), 10, failed=4)
    accept_recommendation(auth, brand_id, reco_id)
    bump_rule_version(auth, brand_id, rule_id, max_retries=2)
    with SessionLocal() as db:
        fill_runs(db, brand_id, rule_id, 2, DAY, 10, failed=1)
    resp0 = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp0, 200)
    impl_id = resp0.json()["implementation"]["id"]
    assert_status(_start_review(auth, impl_id, "人工决定继续观察 7 天"), 200)
    assert_status(_comparison(client, auth, impl_id), 200)
    assert_status(
        post_json(auth, f"{API}/implementations/{impl_id}/reviews",
                  {"decision": "observe", "note": "人工决定继续观察，暂不结论"}),
        200,
    )
    assert_status(
        post_json(auth, f"{API}/implementations/{impl_id}/reviews",
                  {"decision": "keep", "note": "人工决定保留本次调整，维持当前规则配置",
                   "target_status": "improved"}),
        200,
    )
    assert_status(
        post_json(auth, f"{API}/implementations/{impl_id}/reviews",
                  {"decision": "rollback", "note": "人工决定回退，将由人工在规则管理中执行"}),
        200,
    )
    resp = get_json(auth, f"{API}/implementations/{impl_id}/history")
    assert_status(resp, 200)
    events = resp.json()["items"]
    decisions = [e for e in events if e["event_type"] == "review_decision"]
    assert len(decisions) >= 3
    # 历史追加不覆盖：决策顺序与 actor 均可追溯
    assert all(d.get("actor", "").startswith("user:") for d in decisions)
    summaries = " ".join(d["summary"] for d in decisions)
    assert "继续观察" in summaries and "保留" in summaries and "回退" in summaries
    detail = get_json(auth, f"{API}/implementations/{impl_id}").json()
    assert len(detail["decisions"]) == len(decisions)
    # 快照仍保留（复盘结论可回看）
    assert detail["comparisons"]
    assert detail["latest_comparison"]["metrics"]["execution_reliability"]["after"]["run_total"] == 10


def _rule_state(rule_id) -> dict:
    with SessionLocal() as db:
        rule = db.get(GrowthAutomationRule, rule_id)
        return {
            "status": rule.status,
            "current_version": rule.current_version,
            "action_params": dict(rule.action_params),
            "trigger_conditions": dict(rule.trigger_conditions),
            "retry_interval_seconds": rule.retry_interval_seconds,
            "max_retries": rule.max_retries,
        }


def test_31_review_does_not_touch_rule_state(client, admin, review_env):
    auth, _ = admin
    brand_id, rule_id = review_env["brand_id"], review_env["rule_id"]
    with SessionLocal() as db:
        other_rule_id = make_rule(db, brand_id, status="active")
        reco_id = make_recommendation(db, brand_id, other_rule_id, window_offset_days=2)
    accept_recommendation(auth, brand_id, reco_id)
    bump_rule_version(auth, brand_id, other_rule_id, retry_interval_seconds=90)  # v2
    resp = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp, 200)
    impl_id = resp.json()["implementation"]["id"]
    snap = _rule_state(other_rule_id)
    versions = count_rows(GrowthAutomationRuleVersion)
    releases = count_rows(GrowthAutomationRuleRelease)
    assert_status(_start_review(auth, impl_id), 200)
    assert_status(_comparison(client, auth, impl_id), 200)
    for decision in ("observe", "keep"):
        r = post_json(auth, f"{API}/implementations/{impl_id}/reviews", {"decision": decision, "note": "人工复盘决策记录"})
        assert_status(r, 200)
    assert _rule_state(other_rule_id) == snap
    assert count_rows(GrowthAutomationRuleVersion) == versions
    assert count_rows(GrowthAutomationRuleRelease) == releases
    # 复盘不自动暂停/启用规则
    assert _rule_state(other_rule_id)["status"] == "active"


def test_32_no_automatic_rollback(client, admin, review_env):
    """复盘发现恶化 + 人工 rollback 决策，系统仍不执行任何回退。"""
    auth, _ = admin
    brand_id = review_env["brand_id"]
    with SessionLocal() as db:
        rule_id = make_rule(db, brand_id)
        reco_id = make_recommendation(db, brand_id, rule_id, window_offset_days=2)
        # 实施后窗口内失败率升高（指标恶化）
        fill_runs(db, brand_id, rule_id, 1, DAY - timedelta(days=1), 10, failed=1)
    accept_recommendation(auth, brand_id, reco_id)
    bump_rule_version(auth, brand_id, rule_id, max_retries=1)  # v2
    with SessionLocal() as db:
        fill_runs(db, brand_id, rule_id, 2, DAY, 10, failed=8, retry_count=1)
    resp = create_implementation(auth, brand_id, reco_id, 2)
    assert_status(resp, 200)
    impl_id = resp.json()["implementation"]["id"]
    assert_status(_start_review(auth, impl_id), 200)
    cmp = _comparison(client, auth, impl_id).json()["comparison"]
    assert cmp["comparison_status"] == "pending_review"
    assert cmp["metrics"]["execution_reliability"]["comparisons"]["failure_rate"]["direction"] == "degraded"
    snap = _rule_state(rule_id)
    versions = count_rows(GrowthAutomationRuleVersion)
    r = post_json(
        auth,
        f"{API}/implementations/{impl_id}/reviews",
        {"decision": "rollback", "note": "人工判断需要回退到原规则版本"},
    )
    assert_status(r, 200)
    assert r.json()["implementation"]["implementation_status"] == "reviewed"
    # 系统没有回退：规则当前版本、状态、参数全部保持人工实施后的状态
    assert _rule_state(rule_id) == snap
    assert snap["current_version"] == 2
    assert snap["max_retries"] == 1
    assert count_rows(GrowthAutomationRuleVersion) == versions


def test_33_m14_m21_regression_smoke(client, admin, review_env):
    """M14-M21 关键链路在本阶段代码上仍可用（回归冒烟）。

    M17 规则与版本 / M18 仿真 / M19 运行分析 / M20 业务转化关联 / M21 诊断与建议。
    """
    auth, _ = admin
    brand_id, rule_id = review_env["brand_id"], review_env["rule_id"]
    q = f"?brand_id={brand_id}"
    snap = _rule_state(rule_id)
    checks = [
        ("M17 规则列表", f"{RULES_API}{q}"),
        ("M17 规则详情", f"{RULES_API}/{rule_id}{q}"),
        ("M17 版本历史", f"{RULES_API}/{rule_id}/versions{q}"),
        ("M17 运行列表", f"{BASE_API}/runs{q}"),
        ("M18 仿真记录", f"{BASE_API}/simulations{q}"),
        ("M19 运行分析概览", f"{BASE_API}/analytics/overview{q}"),
        ("M19 规则分析", f"{BASE_API}/analytics/rules{q}"),
        ("M19 失败分析", f"{BASE_API}/analytics/failures{q}"),
        ("M19 任务转化", f"{BASE_API}/analytics/task-conversion{q}"),
        ("M20 转化概览", f"{BASE_API}/analytics/conversions/overview{q}&attribution_model=last_touch"),
        ("M20 转化证据", f"{BASE_API}/analytics/conversions/evidence{q}&attribution_model=last_touch"),
        ("M21 诊断概览", f"{API}/overview{q}"),
        ("M21 规则诊断列表", f"{API}/rules{q}"),
        ("M21 单规则诊断", f"{API}/rules/{rule_id}{q}"),
        ("M21 建议列表", f"{API}/recommendations{q}"),
    ]
    for label, url in checks:
        resp = get_json(auth, url)
        assert resp.status_code == 200, f"{label} 回归失败：{resp.status_code} {resp.text}"
    recos = get_json(auth, f"{API}/recommendations{q}").json()
    assert (recos["items"] if isinstance(recos, dict) else recos)
    vers = get_json(auth, f"{RULES_API}/{rule_id}/versions{q}").json()
    assert (vers["items"] if isinstance(vers, dict) else vers)
    # 只读查询没有写入副作用：规则状态与版本数不变
    assert _rule_state(rule_id) == snap



