"""P4-M16 增长执行编排与任务闭环专项测试。

覆盖：
1  只有已批准决策可创建正式执行计划        2  跨品牌决策引用拒绝
3  跨品牌活动引用拒绝                      4  跨品牌内容引用拒绝
5  跨品牌 SEO 优化任务引用拒绝             6  计划创建/编辑与决策快照只读
7  任务创建与编辑                          8  任务分派与领取
9  任务状态机合法转换                      10 非法状态转换拒绝
11 取消必须填写原因                        12 已完成任务不可普通编辑重开
13 状态历史完整                            14 逾期筛选
15 未分派统计                              16 计划进度计算
17 内容版本关联正确                        18 M13 优化任务联动
19 M09 平台版本联动                        20 M10 排期联动
21 M07 发布结果读取                        22 决策证据快照只读
23 用户权限隔离                            24 品牌隔离
25 M07-M15 关键回归

所有业务数据都通过真实接口或真实表结构写入，不 mock 业务计算。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text

from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    Brand,
    ContentAsset,
    ContentPlatformVariant,
    ContentVersion,
    GrowthCampaign,
    PublishingRecord,
    SEOOptimizationTask,
    TeamMember,
    UserBrandPermission,
    UserOrgMember,
)
from app.models.content_schedule import ContentSchedule

NOW = datetime.now(timezone.utc)
API = "/api/v1/growth-execution"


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


def register(client: TestClient, env, name: str):
    email = f"p4m16-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M16 {name} Org",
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


@pytest.fixture(scope="module")
def admin(client, env):
    return register(client, env, "执行主账号")


@pytest.fixture(scope="module")
def analyst(client, env, admin):
    """同品牌只读角色（仅保留 analyst 角色），用于权限隔离验证。"""
    auth_user, user_id = register(client, env, "只读分析员")
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        # 注册默认授予 org_admin（含 content.edit）；清掉其他角色来源后统一降为 analyst
        db.execute(delete(TeamMember).where(TeamMember.user_id == uid))
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uid))
        for membership in db.execute(
            select(UserOrgMember).where(UserOrgMember.user_id == uid)
        ).scalars().all():
            membership.role_code = "analyst"
        db.commit()
    return auth_user, user_id


def create_brand(env, auth: dict, name: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=f"p4m16-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][auth["Authorization"].split()[1]],
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_campaign(brand_id: uuid.UUID, name: str = "执行活动") -> uuid.UUID:
    with SessionLocal() as db:
        row = GrowthCampaign(
            brand_id=brand_id,
            name=name,
            campaign_type="content",
            objective="测试目标",
            start_at=NOW,
            end_at=NOW + timedelta(days=30),
            status="active",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def make_asset(brand_id: uuid.UUID, title: str = "执行内容") -> tuple[uuid.UUID, uuid.UUID]:
    with SessionLocal() as db:
        asset = ContentAsset(
            brand_id=brand_id,
            title=title,
            content_type="blog",
            body="正文",
            status="approved",
            current_version=1,
        )
        db.add(asset)
        db.flush()
        version = ContentVersion(
            asset_id=asset.id,
            version=1,
            title=title,
            body="正文",
            status="approved",
            created_by="test",
        )
        db.add(version)
        db.commit()
        db.refresh(asset)
        db.refresh(version)
        return asset.id, version.id


def make_seo_task(brand_id: uuid.UUID, asset_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        row = SEOOptimizationTask(
            brand_id=brand_id,
            content_asset_id=asset_id,
            opportunity_type="low_ctr",
            priority="high",
            task_status="approved",
            recommendation="优化标题与摘要",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def make_variant(brand_id: uuid.UUID, asset_id: uuid.UUID, platform: str = "wechat") -> uuid.UUID:
    with SessionLocal() as db:
        row = ContentPlatformVariant(
            asset_id=asset_id,
            brand_id=brand_id,
            platform=platform,
            current_version=1,
            review_status="approved",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def make_schedule(
    brand_id: uuid.UUID, asset_id: uuid.UUID, version_id: uuid.UUID
) -> uuid.UUID:
    with SessionLocal() as db:
        row = ContentSchedule(
            brand_id=brand_id,
            content_asset_id=asset_id,
            content_version=1,
            content_version_id=version_id,
            platform="wordpress",
            scheduled_at=NOW + timedelta(days=1),
            schedule_status="scheduled",
            publish_mode="publish",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def make_publish_record(
    brand_id: uuid.UUID, asset_id: uuid.UUID, version_id: uuid.UUID
) -> uuid.UUID:
    with SessionLocal() as db:
        row = PublishingRecord(
            brand_id=brand_id,
            content_asset_id=asset_id,
            content_version_id=version_id,
            platform="wordpress",
            publish_mode="publish",
            publish_status="failed",
            idempotency_key=f"p4m16-{uuid.uuid4().hex}",
            last_error_code="WP_TIMEOUT",
            last_error_message="站点响应超时",
            attempts=2,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def make_decision(
    client: TestClient, auth: dict, brand_id: uuid.UUID, decision_type: str = "increase_investment"
) -> dict:
    resp = client.post(
        "/api/v1/growth-performance/decisions",
        json={
            "brand_id": str(brand_id),
            "decision_type": decision_type,
            "target_type": "brand",
            "recommendation": "按真实数据建议继续投入内容生产。",
            "reasoning": "转化价值稳定，样本量充足。",
            "evidence_snapshot": {"conversions": 5, "conversion_value": 500, "spend": 300},
            "confidence": "sufficient",
        },
        headers=auth,
    )
    assert_status(resp, 200)
    return resp.json()


def approve_decision(client: TestClient, auth: dict, decision_id: str) -> dict:
    assert_status(client.post(f"/api/v1/growth-performance/decisions/{decision_id}/submit", headers=auth), 200)
    resp = client.post(f"/api/v1/growth-performance/decisions/{decision_id}/approve", headers=auth)
    assert_status(resp, 200)
    return resp.json()


def approved_decision(
    client: TestClient, auth: dict, brand_id: uuid.UUID, decision_type: str = "increase_investment"
) -> dict:
    decision = make_decision(client, auth, brand_id, decision_type)
    return approve_decision(client, auth, decision["id"])


def create_plan(
    client: TestClient,
    auth: dict,
    brand_id: uuid.UUID,
    decision_id: str,
    name: str = "执行计划",
    **overrides,
) -> dict:
    body = {
        "brand_id": str(brand_id),
        "decision_id": decision_id,
        "plan_name": name,
        "objective": "把已批准决策转化为执行任务",
        "execution_scope": "content",
        "priority": "high",
        **overrides,
    }
    resp = client.post(f"{API}/plans", json=body, headers=auth)
    assert_status(resp, 200)
    return resp.json()


def create_task(client: TestClient, auth: dict, brand_id: uuid.UUID, plan_id: str, **overrides) -> dict:
    body = {
        "brand_id": str(brand_id),
        "execution_plan_id": plan_id,
        "task_type": "content_create",
        "title": "执行任务",
        **overrides,
    }
    resp = client.post(f"{API}/tasks", json=body, headers=auth)
    assert_status(resp, 200)
    return resp.json()


# ============================================================
# 1 / 22. 只有已批准决策可创建计划 + 证据快照只读
# ============================================================

def test_only_approved_decision_can_create_plan(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "批准校验品牌")
    decision = make_decision(client, auth, brand)

    draft_resp = client.post(
        f"{API}/plans",
        json={
            "brand_id": str(brand),
            "decision_id": decision["id"],
            "plan_name": "草稿决策计划",
        },
        headers=auth,
    )
    assert_status(draft_resp, 409)
    assert draft_resp.json()["code"] == "DECISION_NOT_APPROVED"

    assert_status(
        client.post(f"/api/v1/growth-performance/decisions/{decision['id']}/submit", headers=auth), 200
    )
    pending_resp = client.post(
        f"{API}/plans",
        json={"brand_id": str(brand), "decision_id": decision["id"], "plan_name": "待审决策计划"},
        headers=auth,
    )
    assert_status(pending_resp, 409)

    approve_resp = client.post(
        f"/api/v1/growth-performance/decisions/{decision['id']}/approve", headers=auth
    )
    assert_status(approve_resp, 200)
    approved = approve_resp.json()
    created = create_plan(client, auth, brand, approved["id"], name="已批准执行计划")
    assert created["plan"]["status"] == "draft"
    assert created["plan"]["decision_id"] == approved["id"]
    snapshot = created["plan"]["decision_snapshot"]
    assert snapshot["evidence_snapshot"] == approved["evidence_snapshot"]
    assert snapshot["decision_type"] == "increase_investment"

    # 决策完成后不得重复执行
    assert_status(
        client.post(f"/api/v1/growth-performance/decisions/{approved['id']}/complete", headers=auth), 200
    )
    completed_resp = client.post(
        f"{API}/plans",
        json={"brand_id": str(brand), "decision_id": approved["id"], "plan_name": "完成后重复计划"},
        headers=auth,
    )
    assert_status(completed_resp, 409)
    assert completed_resp.json()["code"] == "DECISION_ALREADY_COMPLETED"


def test_decision_snapshot_readonly(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "快照只读品牌")
    decision = approved_decision(client, auth, brand)
    created = create_plan(client, auth, brand, decision["id"], name="快照计划")
    plan_id = created["plan"]["id"]

    # 修改证据快照：schema 直接拒绝未知字段
    tampered = client.patch(
        f"{API}/plans/{plan_id}",
        json={"decision_snapshot": {"evidence_snapshot": {"conversions": 999}}},
        headers=auth,
    )
    assert_status(tampered, 422)

    # 正常编辑不影响快照
    edited = client.patch(
        f"{API}/plans/{plan_id}",
        json={"plan_name": "快照计划-改名", "priority": "low"},
        headers=auth,
    )
    assert_status(edited, 200)
    assert edited.json()["plan_name"] == "快照计划-改名"
    assert edited.json()["priority"] == "low"
    assert edited.json()["decision_snapshot"]["evidence_snapshot"] == decision["evidence_snapshot"]
    assert edited.json()["decision_id"] == decision["id"]

    # M15 侧证据同样不可篡改
    m15_patch = client.patch(
        f"/api/v1/growth-performance/decisions/{decision['id']}",
        json={"evidence_snapshot": {"conversions": 1}},
        headers=auth,
    )
    assert_status(m15_patch, 409)
    detail = client.get(f"{API}/plans/{plan_id}", headers=auth)
    assert detail.json()["decision_snapshot"]["evidence_snapshot"] == decision["evidence_snapshot"]


# ============================================================
# 2 / 3. 跨品牌决策与活动引用拒绝
# ============================================================

def test_cross_brand_decision_rejected(client: TestClient, env, admin):
    auth, _ = admin
    brand_a = create_brand(env, auth, "跨品牌A")
    brand_b = create_brand(env, auth, "跨品牌B")
    decision_b = approved_decision(client, auth, brand_b, "investigate_data")
    resp = client.post(
        f"{API}/plans",
        json={"brand_id": str(brand_a), "decision_id": decision_b["id"], "plan_name": "跨品牌计划"},
        headers=auth,
    )
    assert_status(resp, 409)
    assert resp.json()["code"] == "CROSS_BRAND_DECISION"

    other_auth, _ = register(client, env, "跨品牌外部账号")
    denied = client.get(f"{API}/plans", params={"brand_id": str(brand_a)}, headers=other_auth)
    assert denied.status_code in (403, 404)


def test_cross_brand_campaign_rejected(client: TestClient, env, admin):
    auth, _ = admin
    brand_a = create_brand(env, auth, "活动校验A")
    brand_b = create_brand(env, auth, "活动校验B")
    campaign_b = make_campaign(brand_b, "他品牌活动")
    decision_a = approved_decision(client, auth, brand_a)
    resp = client.post(
        f"{API}/plans",
        json={
            "brand_id": str(brand_a),
            "decision_id": decision_a["id"],
            "plan_name": "跨品牌活动计划",
            "campaign_id": str(campaign_b),
        },
        headers=auth,
    )
    assert_status(resp, 409)
    assert resp.json()["code"] == "CROSS_BRAND_CAMPAIGN"

    own_campaign = make_campaign(brand_a, "本品牌活动")
    ok = create_plan(
        client, auth, brand_a, decision_a["id"], name="同品牌活动计划", campaign_id=str(own_campaign)
    )
    assert ok["plan"]["campaign_id"] == str(own_campaign)
    assert ok["plan"]["campaign_name"] == "本品牌活动"


# ============================================================
# 6. 计划创建/编辑 + 重复计划阻断
# ============================================================

def test_plan_create_edit_and_duplicate(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "计划编辑品牌")
    decision = approved_decision(client, auth, brand, "produce_more_content")
    created = create_plan(
        client,
        auth,
        brand,
        decision["id"],
        name="内容执行计划",
        start_at=NOW.isoformat(),
        due_at=(NOW + timedelta(days=30)).isoformat(),
    )
    plan = created["plan"]
    assert plan["status"] == "draft"
    assert plan["status_label"] == "草稿"
    assert plan["unassigned"] is True
    # 模板生成建议任务（produce_more_content = 6 条）
    assert created["template_applied"] is True
    assert len(created["tasks"]) == 6
    assert {item["status"] for item in created["tasks"]} == {"pending"}
    assert all(item["owner_user_id"] is None for item in created["tasks"])

    duplicate = client.post(
        f"{API}/plans",
        json={"brand_id": str(brand), "decision_id": decision["id"], "plan_name": "内容执行计划"},
        headers=auth,
    )
    assert_status(duplicate, 409)
    assert duplicate.json()["code"] == "DUPLICATE_PLAN"

    # 同一决策允许创建不同名称的多个计划
    second = create_plan(
        client, auth, brand, decision["id"], name="第二执行计划", apply_template=False
    )
    assert second["plan"]["id"] != plan["id"]
    assert second["tasks"] == []

    # 计划提交 → 启动 → 完成（受权限码约束的显式状态流转）
    submitted = client.post(f"{API}/plans/{plan['id']}/submit", headers=auth)
    assert_status(submitted, 200)
    assert submitted.json()["status"] == "pending_review"
    started = client.post(f"{API}/plans/{plan['id']}/start", headers=auth)
    assert_status(started, 200)
    assert started.json()["status"] == "in_progress"
    assert started.json()["approved_by"]
    completed = client.post(f"{API}/plans/{plan['id']}/complete", headers=auth)
    assert_status(completed, 200)
    assert completed.json()["status"] == "completed"

    history = client.get(f"{API}/plans/{plan['id']}", headers=auth).json()["history"]
    actions = [item["action"] for item in history]
    assert actions[0] == "created"
    assert {"submit", "start", "complete"} <= set(actions)
    assert all(item["actor"] for item in history)


# ============================================================
# 4 / 5 / 17 / 19. 任务创建、跨品牌引用与版本/平台版本校验
# ============================================================

def test_task_create_edit_and_cross_brand_refs(client: TestClient, env, admin):
    auth, _ = admin
    brand_a = create_brand(env, auth, "任务引用A")
    brand_b = create_brand(env, auth, "任务引用B")
    decision_a = approved_decision(client, auth, brand_a, "optimize_existing_content")
    plan_a = create_plan(client, auth, brand_a, decision_a["id"], name="引用校验计划")["plan"]

    asset_a, version_a = make_asset(brand_a, "本品牌内容")
    asset_b, version_b = make_asset(brand_b, "他品牌内容")
    campaign_b = make_campaign(brand_b, "他品牌活动")
    seo_b = make_seo_task(brand_b, asset_b)
    variant_b = make_variant(brand_b, asset_b)

    def post(body: dict):
        return client.post(f"{API}/tasks", json={"brand_id": str(brand_a), "execution_plan_id": plan_a["id"], **body}, headers=auth)

    cross_asset = post({"task_type": "content_revise", "title": "跨品牌内容", "content_asset_id": str(asset_b)})
    assert_status(cross_asset, 409)
    assert cross_asset.json()["code"] == "CROSS_BRAND_CONTENT"

    cross_campaign = post({"task_type": "content_create", "title": "跨品牌活动", "campaign_id": str(campaign_b)})
    assert_status(cross_campaign, 409)
    assert cross_campaign.json()["code"] == "CROSS_BRAND_CAMPAIGN"

    cross_seo = post({"task_type": "seo_optimize", "title": "跨品牌优化", "seo_optimization_task_id": str(seo_b)})
    assert_status(cross_seo, 409)
    assert cross_seo.json()["code"] == "CROSS_BRAND_SEO_TASK"

    cross_variant = post({"task_type": "platform_adapt", "title": "跨品牌平台版本", "platform_variant_id": str(variant_b)})
    assert_status(cross_variant, 409)
    assert cross_variant.json()["code"] == "CROSS_BRAND_PLATFORM_VARIANT"

    mismatch = post(
        {
            "task_type": "content_revise",
            "title": "版本与资产不匹配",
            "content_asset_id": str(asset_a),
            "content_version_id": str(version_b),
        }
    )
    assert mismatch.status_code in (409, 422)
    assert mismatch.json()["code"] in ("CROSS_BRAND_CONTENT", "VERSION_ASSET_MISMATCH")

    seo_a = make_seo_task(brand_a, asset_a)
    variant_a = make_variant(brand_a, asset_a)
    valid = post(
        {
            "task_type": "content_revise",
            "title": "本品牌内容修改",
            "content_asset_id": str(asset_a),
            "content_version_id": str(version_a),
            "seo_optimization_task_id": str(seo_a),
            "platform_variant_id": str(variant_a),
            "due_at": (NOW + timedelta(days=5)).isoformat(),
        }
    )
    assert_status(valid, 200)
    task = valid.json()
    assert task["status"] == "pending"
    assert task["unassigned"] is True
    assert task["content_asset_title"] == "本品牌内容"
    assert task["seo_task"]["id"] == str(seo_a)
    assert task["platform_variant_id"] == str(variant_a)

    edited = client.patch(
        f"{API}/tasks/{task['id']}",
        json={"title": "本品牌内容修改-调整", "description": "补充修改说明", "priority": "low"},
        headers=auth,
    )
    assert_status(edited, 200)
    assert edited.json()["title"] == "本品牌内容修改-调整"
    assert edited.json()["priority"] == "low"

    # 状态不能通过普通编辑变更
    bad_status = client.patch(
        f"{API}/tasks/{task['id']}", json={"status": "in_progress"}, headers=auth
    )
    assert_status(bad_status, 422)


# ============================================================
# 8 / 9 / 10 / 11 / 12 / 13. 任务状态机与历史
# ============================================================

def test_task_lifecycle_history_and_locks(client: TestClient, env, admin):
    auth, user_id = admin
    brand = create_brand(env, auth, "任务状态品牌")
    decision = approved_decision(client, auth, brand, "investigate_data")
    plan = create_plan(
        client, auth, brand, decision["id"], name="状态机计划", apply_template=False
    )["plan"]
    task = create_task(client, auth, brand, plan["id"], title="状态机任务")
    task_id = task["id"]
    assert task["status"] == "pending"
    assert task["unassigned"] is True

    claimed = client.post(f"{API}/tasks/{task_id}/claim", headers=auth)
    assert_status(claimed, 200)
    assert claimed.json()["status"] == "assigned"
    assert claimed.json()["owner_user_id"] == user_id
    again = client.post(f"{API}/tasks/{task_id}/claim", headers=auth)
    assert_status(again, 409)
    assert again.json()["code"] == "TASK_ALREADY_CLAIMED"

    started = client.post(f"{API}/tasks/{task_id}/start", headers=auth)
    assert_status(started, 200)
    assert started.json()["status"] == "in_progress"
    assert started.json()["started_at"] is not None

    no_reason = client.post(f"{API}/tasks/{task_id}/block", json={"note": ""}, headers=auth)
    assert_status(no_reason, 422)
    assert no_reason.json()["code"] == "BLOCK_REASON_REQUIRED"

    blocked = client.post(
        f"{API}/tasks/{task_id}/block",
        json={"note": "等待客户提供数据", "hold_status": "blocked"},
        headers=auth,
    )
    assert_status(blocked, 200)
    assert blocked.json()["status"] == "blocked"
    assert blocked.json()["blocked_reason"] == "等待客户提供数据"

    review_resume = client.post(f"{API}/tasks/{task_id}/resume", headers=auth)
    assert_status(review_resume, 200)
    assert review_resume.json()["status"] == "in_progress"

    review = client.post(
        f"{API}/tasks/{task_id}/block",
        json={"note": "提交内容审核", "hold_status": "review_required"},
        headers=auth,
    )
    assert_status(review, 200)
    assert review.json()["status"] == "review_required"

    resumed = client.post(f"{API}/tasks/{task_id}/resume", headers=auth)
    assert_status(resumed, 200)
    assert resumed.json()["status"] == "in_progress"

    completed = client.post(
        f"{API}/tasks/{task_id}/complete",
        json={"completion_note": "已完成核查", "result_summary": "GA4 与第一方差异来自归因窗口"},
        headers=auth,
    )
    assert_status(completed, 200)
    assert completed.json()["status"] == "completed"
    assert completed.json()["completed_by"]
    assert completed.json()["result_summary"].startswith("GA4")

    # 已完成任务不可被普通编辑或重开
    locked = client.patch(f"{API}/tasks/{task_id}", json={"title": "尝试改标题"}, headers=auth)
    assert_status(locked, 409)
    assert locked.json()["code"] == "TASK_LOCKED"
    restart = client.post(f"{API}/tasks/{task_id}/start", headers=auth)
    assert_status(restart, 409)
    assert restart.json()["code"] == "INVALID_TASK_TRANSITION"
    replay = client.post(f"{API}/tasks/{task_id}/complete", headers=auth)
    assert_status(replay, 409)

    history = client.get(f"{API}/tasks/{task_id}/history", headers=auth)
    assert_status(history, 200)
    items = history.json()["items"]
    actions = [item["action"] for item in items]
    assert actions[0] == "created"
    assert {"claim", "start", "block", "resume", "complete"} <= set(actions)
    transitions = [(item["from_status"], item["to_status"]) for item in items]
    assert ("in_progress", "completed") in transitions
    assert all(item["actor"].startswith("user:") for item in items)
    assert any(item["note"] == "等待客户提供数据" for item in items)

    # 非法转换：待分派任务不能直接完成
    pending_task = create_task(client, auth, brand, plan["id"], title="未开始任务")
    direct_complete = client.post(f"{API}/tasks/{pending_task['id']}/complete", headers=auth)
    assert_status(direct_complete, 409)
    assert direct_complete.json()["code"] == "INVALID_TASK_TRANSITION"


def test_task_assign_and_cancel_reason(client: TestClient, env, admin):
    auth, user_id = admin
    brand = create_brand(env, auth, "分派取消品牌")
    decision = approved_decision(client, auth, brand, "pause_and_observe")
    plan = create_plan(client, auth, brand, decision["id"], name="分派计划", apply_template=False)["plan"]
    task = create_task(client, auth, brand, plan["id"], title="分派任务")

    assigned = client.post(
        f"{API}/tasks/{task['id']}/assign", json={"owner_user_id": user_id, "note": "指派给负责人"}, headers=auth
    )
    assert_status(assigned, 200)
    assert assigned.json()["status"] == "assigned"
    assert assigned.json()["owner_name"]

    cancel_without_reason = client.post(f"{API}/tasks/{task['id']}/cancel", json={}, headers=auth)
    assert_status(cancel_without_reason, 422)
    assert cancel_without_reason.json()["code"] == "CANCEL_REASON_REQUIRED"

    cancelled = client.post(
        f"{API}/tasks/{task['id']}/cancel", json={"note": "决策调整，任务取消"}, headers=auth
    )
    assert_status(cancelled, 200)
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancel_reason"] == "决策调整，任务取消"

    # 删除建议任务：转为已取消并保留历史
    removable = create_task(client, auth, brand, plan["id"], title="待删除建议任务")
    removed = client.request("DELETE", f"{API}/tasks/{removable['id']}", headers=auth)
    assert_status(removed, 200)
    assert removed.json()["status"] == "cancelled"
    hist = client.get(f"{API}/tasks/{removable['id']}/history", headers=auth).json()["items"]
    assert hist[-1]["action"] == "cancel"
    assert hist[-1]["note"]


# ============================================================
# 14 / 15 / 16. 逾期筛选、未分派统计、进度计算
# ============================================================

def test_overdue_unassigned_and_progress(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "逾期进度品牌")
    decision = approved_decision(client, auth, brand, "increase_investment")
    created = create_plan(client, auth, brand, decision["id"], name="进度计划")
    plan = created["plan"]
    assert len(created["tasks"]) == 7

    overview = client.get(f"{API}/overview", params={"brand_id": str(brand)}, headers=auth)
    assert_status(overview, 200)
    data = overview.json()
    assert data["plans"]["total"] == 1
    assert data["plans"]["draft"] == 1
    assert data["plans"]["pending_start"] == 1
    assert data["tasks"]["unassigned"] >= 7
    assert data["linked_decision_count"] == 1

    overdue_task = create_task(
        client,
        auth,
        brand,
        plan["id"],
        title="逾期任务",
        due_at=(NOW - timedelta(days=2)).isoformat(),
    )
    overdue_list = client.get(
        f"{API}/tasks", params={"brand_id": str(brand), "overdue": "true"}, headers=auth
    )
    assert_status(overdue_list, 200)
    assert [item["id"] for item in overdue_list.json()["items"]] == [overdue_task["id"]]
    assert overdue_list.json()["items"][0]["overdue"] is True

    unassigned_list = client.get(
        f"{API}/tasks", params={"brand_id": str(brand), "owner": "unassigned"}, headers=auth
    )
    assert_status(unassigned_list, 200)
    assert all(item["owner_user_id"] is None for item in unassigned_list.json()["items"])
    assert unassigned_list.json()["total"] == 8

    # 进度：8 个任务（7 模板 + 1 逾期），完成 1 个 → 1/8
    target = created["tasks"][0]
    assert_status(client.post(f"{API}/tasks/{target['id']}/claim", headers=auth), 200)
    assert_status(client.post(f"{API}/tasks/{target['id']}/start", headers=auth), 200)
    assert_status(client.post(f"{API}/tasks/{target['id']}/complete", headers=auth), 200)

    detail = client.get(f"{API}/plans/{plan['id']}", headers=auth).json()
    assert detail["task_counts"]["total"] == 8
    assert detail["task_counts"]["completed"] == 1
    assert detail["progress"] == pytest.approx(0.125)

    overview_after = client.get(f"{API}/overview", params={"brand_id": str(brand)}, headers=auth).json()
    assert overview_after["tasks"]["overdue"] >= 1
    assert overview_after["tasks"]["completed"] == 1


# ============================================================
# 18 / 19 / 20 / 21. 跨模块联动（M13/M09/M10/M07）
# ============================================================

def test_cross_module_links(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "联动品牌")
    decision = approved_decision(client, auth, brand, "optimize_existing_content")
    plan = create_plan(client, auth, brand, decision["id"], name="联动计划", apply_template=False)["plan"]
    asset, version = make_asset(brand, "联动内容")
    seo_task = make_seo_task(brand, asset)
    variant = make_variant(brand, asset)
    schedule = make_schedule(brand, asset, version)
    record = make_publish_record(brand, asset, version)

    task = create_task(
        client,
        auth,
        brand,
        plan["id"],
        task_type="publish_prepare",
        title="联动任务",
        content_asset_id=str(asset),
        content_version_id=str(version),
        seo_optimization_task_id=str(seo_task),
        platform_variant_id=str(variant),
    )

    links = client.get(f"{API}/tasks/{task['id']}/links", headers=auth)
    assert_status(links, 200)
    data = links.json()
    assert data["content_asset"]["id"] == str(asset)
    assert data["content_version"]["id"] == str(version)
    assert data["content_version"]["version"] == 1
    assert data["seo_task"]["id"] == str(seo_task)
    assert data["platform_variant"]["id"] == str(variant)
    assert data["platform_variant"]["review_status"] == "approved"
    assert [item["id"] for item in data["schedules"]] == [str(schedule)]
    assert data["schedules"][0]["schedule_status"] == "scheduled"
    assert [item["id"] for item in data["publishing_records"]] == [str(record)]
    assert data["publishing_records"][0]["publish_status"] == "failed"
    assert data["publishing_records"][0]["last_error_code"] == "WP_TIMEOUT"
    assert data["decision"]["id"] == decision["id"]
    assert data["decision"]["evidence_snapshot"] == decision["evidence_snapshot"]

    # 完成执行任务不得改写 M13 优化任务状态
    assert_status(client.post(f"{API}/tasks/{task['id']}/claim", headers=auth), 200)
    assert_status(client.post(f"{API}/tasks/{task['id']}/start", headers=auth), 200)
    assert_status(client.post(f"{API}/tasks/{task['id']}/complete", headers=auth), 200)
    with SessionLocal() as db:
        seo_row = db.get(SEOOptimizationTask, seo_task)
        assert seo_row is not None
        assert seo_row.task_status == "approved"
        record_row = db.get(PublishingRecord, record)
        assert record_row is not None
        assert record_row.publish_status == "failed"
        schedule_row = db.get(ContentSchedule, schedule)
        assert schedule_row is not None
        assert schedule_row.schedule_status == "scheduled"


# ============================================================
# 23. 用户权限隔离
# ============================================================

def test_permission_isolation(client: TestClient, env, admin, analyst):
    auth, _ = admin
    auth_readonly, readonly_id = analyst
    brand = create_brand(env, auth, "权限隔离品牌")
    decision = approved_decision(client, auth, brand, "maintain_investment")
    plan = create_plan(client, auth, brand, decision["id"], name="权限计划", apply_template=False)["plan"]
    task = create_task(client, auth, brand, plan["id"], title="权限任务")

    grant = client.post(
        f"/api/v1/rbac/brands/{brand}/members",
        json={"brand_id": str(brand), "user_id": readonly_id, "role_code": "analyst"},
        headers=auth,
    )
    assert_status(grant, 200)

    # 只读角色可以看，不可以写
    assert_status(client.get(f"{API}/overview", params={"brand_id": str(brand)}, headers=auth_readonly), 200)
    assert_status(client.get(f"{API}/plans", params={"brand_id": str(brand)}, headers=auth_readonly), 200)
    denied_create = client.post(
        f"{API}/tasks",
        json={
            "brand_id": str(brand),
            "execution_plan_id": plan["id"],
            "task_type": "other",
            "title": "越权任务",
        },
        headers=auth_readonly,
    )
    assert_status(denied_create, 403)
    denied_patch = client.patch(
        f"{API}/tasks/{task['id']}", json={"title": "越权修改"}, headers=auth_readonly
    )
    assert_status(denied_patch, 403)
    denied_plan = client.post(
        f"{API}/plans/{plan['id']}/submit", json={"note": "越权提交"}, headers=auth_readonly
    )
    assert_status(denied_plan, 403)

    # 外部组织账号无法访问该品牌数据
    outsider, _ = register(client, env, "权限外部账号")
    for path, params in (
        (f"{API}/overview", {"brand_id": str(brand)}),
        (f"{API}/plans", {"brand_id": str(brand)}),
        (f"{API}/tasks", {"brand_id": str(brand)}),
    ):
        resp = client.get(path, params=params, headers=outsider)
        assert resp.status_code in (403, 404), resp.text
    assert client.get(f"{API}/tasks/{task['id']}", headers=outsider).status_code in (403, 404)
    assert client.get(f"{API}/plans/{plan['id']}", headers=outsider).status_code in (403, 404)
    assert client.get(f"{API}/tasks/{task['id']}/links", headers=outsider).status_code in (403, 404)


# ============================================================
# 24. 品牌隔离（列表不混合）
# ============================================================

def test_brand_isolation_in_lists(client: TestClient, env, admin):
    auth, _ = admin
    brand_a = create_brand(env, auth, "列表隔离A")
    brand_b = create_brand(env, auth, "列表隔离B")
    decision_a = approved_decision(client, auth, brand_a)
    decision_b = approved_decision(client, auth, brand_b, "reduce_investment")
    plan_a = create_plan(client, auth, brand_a, decision_a["id"], name="A 计划")["plan"]
    plan_b = create_plan(client, auth, brand_b, decision_b["id"], name="B 计划")["plan"]
    task_a = create_task(client, auth, brand_a, plan_a["id"], title="A 任务")
    task_b = create_task(client, auth, brand_b, plan_b["id"], title="B 任务")

    plans_a = client.get(f"{API}/plans", params={"brand_id": str(brand_a)}, headers=auth).json()
    ids_a = {item["id"] for item in plans_a["items"]}
    assert plan_a["id"] in ids_a and plan_b["id"] not in ids_a

    tasks_a = client.get(f"{API}/tasks", params={"brand_id": str(brand_a)}, headers=auth).json()
    task_ids = {item["id"] for item in tasks_a["items"]}
    assert task_a["id"] in task_ids and task_b["id"] not in task_ids

    decision_link = client.get(f"{API}/decisions/{decision_a['id']}/plans", headers=auth)
    assert_status(decision_link, 200)
    assert decision_link.json()["total"] == 1
    # 决策仍为已批准状态，允许继续追加新的执行计划
    assert decision_link.json()["can_create_plan"] is True
    assert decision_link.json()["items"][0]["id"] == plan_a["id"]

    # 建议任务模板：只读预览，不写入任何任务
    suggested = client.get(f"{API}/decisions/{decision_a['id']}/suggested-tasks", headers=auth)
    assert_status(suggested, 200)
    assert len(suggested.json()["items"]) > 0
    assert all(item["task_type"] for item in suggested.json()["items"])


# ============================================================
# 25. M07-M15 关键回归
# ============================================================

def test_m07_m15_regression(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "回归品牌")
    asset, version = make_asset(brand, "回归内容")
    make_schedule(brand, asset, version)
    make_publish_record(brand, asset, version)
    make_seo_task(brand, asset)
    make_campaign(brand, "回归活动")

    assert_status(client.get("/api/v1/campaigns", params={"brand_id": str(brand)}, headers=auth), 200)
    assert_status(
        client.get("/api/v1/seo-optimization/tasks", params={"brand_id": str(brand)}, headers=auth), 200
    )
    assert_status(
        client.get("/api/v1/growth-performance/overview", params={"brand_id": str(brand)}, headers=auth), 200
    )
    assert_status(
        client.get("/api/v1/content/calendar", params={"brand_id": str(brand)}, headers=auth), 200
    )
    assert_status(client.get("/api/v1/publishing/records", params={"brand_id": str(brand)}, headers=auth), 200)


# ============================================================
# P4-M16-R1. 任务分派状态历史完整性
# ============================================================

def _r1_task(client: TestClient, env, admin, name: str):
    auth, user_id = admin
    brand = create_brand(env, auth, name)
    decision = approved_decision(client, auth, brand, "investigate_data")
    plan = create_plan(
        client, auth, brand, decision["id"], name=f"{name}计划", apply_template=False
    )["plan"]
    task = create_task(client, auth, brand, plan["id"], title=f"{name}任务")
    return auth, user_id, brand, task


def _task_history_items(client: TestClient, auth: dict, task_id: str) -> list[dict]:
    resp = client.get(f"{API}/tasks/{task_id}/history", headers=auth)
    assert_status(resp, 200)
    return resp.json()["items"]


def test_r1_patch_assign_owner_records_pending_to_assigned(client: TestClient, env, admin):
    auth, user_id, _, task = _r1_task(client, env, admin, "R1分派历史品牌")
    assert task["status"] == "pending"
    assert task["unassigned"] is True

    resp = client.patch(
        f"{API}/tasks/{task['id']}",
        json={"owner_user_id": user_id, "note": "PATCH 分派负责人"},
        headers=auth,
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "assigned"
    assert resp.json()["owner_user_id"] == user_id

    latest = _task_history_items(client, auth, task["id"])[-1]
    assert latest["action"] == "assign"
    assert latest["from_status"] == "pending"
    assert latest["to_status"] == "assigned"
    assert latest["actor"].startswith("user:")
    assert latest["note"] == "PATCH 分派负责人"
    assert latest["created_at"]
    assert latest["payload"]["owner_before"] is None
    assert latest["payload"]["owner_after"] == user_id
    assert latest["payload"]["before"]["status"] == "pending"
    assert latest["payload"]["after"]["status"] == "assigned"


def test_r1_patch_clear_owner_records_assigned_to_pending(client: TestClient, env, admin):
    auth, user_id, brand, base_task = _r1_task(client, env, admin, "R1撤销分派品牌")
    task = create_task(
        client,
        auth,
        brand,
        base_task["execution_plan_id"],
        title="R1撤销分派任务",
        owner_user_id=user_id,
    )
    assert task["status"] == "assigned"

    resp = client.patch(
        f"{API}/tasks/{task['id']}",
        json={"owner_user_id": None, "note": "PATCH 清空负责人"},
        headers=auth,
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "pending"
    assert resp.json()["unassigned"] is True

    latest = _task_history_items(client, auth, task["id"])[-1]
    assert latest["action"] == "unassign"
    assert latest["from_status"] == "assigned"
    assert latest["to_status"] == "pending"
    assert latest["note"] == "PATCH 清空负责人"
    assert latest["payload"]["owner_before"] == user_id
    assert latest["payload"]["owner_after"] is None
    assert latest["payload"]["before"]["status"] == "assigned"
    assert latest["payload"]["after"]["status"] == "pending"


def test_r1_patch_normal_fields_do_not_create_fake_transition(client: TestClient, env, admin):
    auth, _, _, task = _r1_task(client, env, admin, "R1普通字段品牌")

    resp = client.patch(
        f"{API}/tasks/{task['id']}",
        json={"title": "更新后的标题", "description": "更新后的描述", "priority": "low", "note": "仅改字段"},
        headers=auth,
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "pending"
    assert resp.json()["title"] == "更新后的标题"

    items = _task_history_items(client, auth, task["id"])
    assert len(items) == 2
    latest = items[-1]
    assert latest["action"] == "updated"
    assert latest["from_status"] == "pending"
    assert latest["to_status"] == "pending"
    assert latest["note"] == "仅改字段"
    assert latest["payload"]["owner_before"] is None
    assert latest["payload"]["owner_after"] is None
    assert latest["payload"]["before"]["status"] == "pending"
    assert latest["payload"]["after"]["status"] == "pending"


def test_r1_patch_owner_change_without_status_change_keeps_owner_snapshot(
    client: TestClient, env, admin
):
    auth, user_id, brand, base_task = _r1_task(client, env, admin, "R1换负责人品牌")
    _, other_user_id = register(client, env, "R1备用负责人")
    task = create_task(
        client,
        auth,
        brand,
        base_task["execution_plan_id"],
        title="R1换负责人任务",
        owner_user_id=user_id,
    )
    assert task["status"] == "assigned"

    resp = client.patch(
        f"{API}/tasks/{task['id']}",
        json={"owner_user_id": other_user_id, "note": "换负责人但不改状态"},
        headers=auth,
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "assigned"
    assert resp.json()["owner_user_id"] == other_user_id

    latest = _task_history_items(client, auth, task["id"])[-1]
    assert latest["action"] == "owner_updated"
    assert latest["from_status"] == "assigned"
    assert latest["to_status"] == "assigned"
    assert latest["note"] == "换负责人但不改状态"
    assert latest["payload"]["owner_before"] == user_id
    assert latest["payload"]["owner_after"] == other_user_id
    assert latest["payload"]["before"]["owner_user_id"] == user_id
    assert latest["payload"]["after"]["owner_user_id"] == other_user_id


def test_r1_assign_endpoint_still_records_owner_and_status(client: TestClient, env, admin):
    auth, user_id, _, task = _r1_task(client, env, admin, "R1专用分派品牌")

    resp = client.post(
        f"{API}/tasks/{task['id']}/assign",
        json={"owner_user_id": user_id, "note": "专用接口分派"},
        headers=auth,
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "assigned"

    latest = _task_history_items(client, auth, task["id"])[-1]
    assert latest["action"] == "assign"
    assert latest["from_status"] == "pending"
    assert latest["to_status"] == "assigned"
    assert latest["note"] == "专用接口分派"
    assert latest["payload"]["owner_before"] is None
    assert latest["payload"]["owner_after"] == user_id


def test_r1_claim_endpoint_still_records_owner_and_status(client: TestClient, env, admin):
    auth, user_id, _, task = _r1_task(client, env, admin, "R1领取品牌")

    resp = client.post(
        f"{API}/tasks/{task['id']}/claim", json={"note": "专用接口领取"}, headers=auth
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "assigned"
    assert resp.json()["owner_user_id"] == user_id

    latest = _task_history_items(client, auth, task["id"])[-1]
    assert latest["action"] == "claim"
    assert latest["from_status"] == "pending"
    assert latest["to_status"] == "assigned"
    assert latest["note"] == "专用接口领取"
    assert latest["payload"]["owner_before"] is None
    assert latest["payload"]["owner_after"] == user_id


def test_r1_failed_patch_does_not_persist_partial_history(client: TestClient, env, admin):
    auth, user_id, _, task = _r1_task(client, env, admin, "R1回滚品牌")
    other_brand = create_brand(env, auth, "R1回滚外部品牌")
    asset, _ = make_asset(other_brand, "R1外部内容")
    foreign_variant = make_variant(other_brand, asset, "wechat")
    history_before = _task_history_items(client, auth, task["id"])

    resp = client.patch(
        f"{API}/tasks/{task['id']}",
        json={
            "owner_user_id": user_id,
            "platform_variant_id": str(foreign_variant),
            "note": "失败的分派修改",
        },
        headers=auth,
    )
    assert_status(resp, 409)
    assert resp.json()["code"] == "CROSS_BRAND_PLATFORM_VARIANT"

    detail = client.get(f"{API}/tasks/{task['id']}", headers=auth)
    assert_status(detail, 200)
    assert detail.json()["status"] == "pending"
    assert detail.json()["unassigned"] is True
    assert _task_history_items(client, auth, task["id"]) == history_before


def test_r1_completed_task_still_locked_from_patch(client: TestClient, env, admin):
    auth, user_id, _, task = _r1_task(client, env, admin, "R1锁定品牌")
    assert_status(client.post(f"{API}/tasks/{task['id']}/claim", headers=auth), 200)
    assert_status(client.post(f"{API}/tasks/{task['id']}/start", headers=auth), 200)
    assert_status(client.post(f"{API}/tasks/{task['id']}/complete", headers=auth), 200)
    history_before = _task_history_items(client, auth, task["id"])

    resp = client.patch(
        f"{API}/tasks/{task['id']}",
        json={"owner_user_id": user_id, "title": "完成后修改", "note": "尝试重开"},
        headers=auth,
    )
    assert_status(resp, 409)
    assert resp.json()["code"] == "TASK_LOCKED"
    assert _task_history_items(client, auth, task["id"]) == history_before
