"""P4-M29 实验结果采纳与增长执行闭环专项测试（真实 PostgreSQL + 真实 FastAPI）。

覆盖用户要求的 18 类场景：
1. 正常实验复核并创建 GrowthDecision；
2. 同一复核请求重复提交不重复创建决策（幂等）；
3. 不同品牌不能引用对方实验快照；
4. 已复核快照不能被后续实验数据修改；
5. unverified 结果不能创建胜出型执行计划；
6. no_exposure 不能创建胜出型执行计划；
7. inconclusive 只能进入调查或补充观察流程；
8. reject 不生成执行任务；
9. adopt 创建的计划正确关联原始决策和快照；
10. 重复创建计划请求不产生重复计划；
11. 并发请求不产生重复任务/证据；
12. 非法状态转换被拒绝；
13. 跨品牌执行任务访问被拒绝；
14. 任务执行历史完整且不可被普通更新覆盖；
15. 执行效果缺少数据时返回明确不可计算状态；
16. 执行前后指标使用一致口径；
17. 快照、决策、计划、任务之间的关联完整；
18. 权限与前端契约（只读角色不可写、候选列表只返回本品牌实验决策）。

边界：不修改 M28 分流/统计/门禁，不修改迁移 0036，不新增自动投放/发布能力。
"""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.auth.context import AuthContext
from app.db.session import SessionLocal, get_db
from app.growth_experiment_effect import service as effect_service
from app.main import app
from app.models import (
    Brand,
    GrowthDecision,
    GrowthExecutionEffectReview,
    GrowthExecutionEvidence,
    GrowthExecutionPlan,
    GrowthExecutionPlanHistory,
    GrowthExecutionTask,
    GrowthExecutionTaskHistory,
    GrowthExperiment,
    GrowthExperimentAssignment,
    GrowthExperimentEvent,
    GrowthExperimentResultSnapshot,
    GrowthExperimentReview,
    GrowthExperimentVariant,
    UserBrandPermission,
    UserOrgMember,
)

API = "/api/v1/growth-experiment-effect"
T0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)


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
    # 每个测试新建独立组织/品牌，不做 TRUNCATE，避免影响其他模块的全局测试品牌。
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def error_code(resp) -> str:
    body = resp.json()
    return body.get("code") or body.get("error") or (body.get("detail") or {}).get("code")


def register(client: TestClient, env, name: str):
    email = f"p4m29-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M29 {name} Org {uuid.uuid4().hex[:8]}",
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
    from app.models import TeamMember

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
    return register(client, env, "闭环主账号")


@pytest.fixture(scope="module")
def other_admin(client, env):
    return register(client, env, "闭环另一组织账号")


@pytest.fixture(scope="module")
def viewer(client, env):
    auth, user_id = register(client, env, "闭环只读账号")
    _downgrade_role(user_id, "viewer")
    return auth, user_id


def _auth_context(user_id: str) -> AuthContext:
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        brand_ids = set(
            db.execute(
                select(UserBrandPermission.brand_id).where(UserBrandPermission.user_id == uid)
            ).scalars().all()
        )
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == uid)
        ).scalars().first()
    return AuthContext(auth_type="user", user_id=uid, org_id=org_id, brand_ids=brand_ids)


def create_brand(auth: dict, name: str) -> uuid.UUID:
    from app.auth.jwt import decode_token

    user_id = uuid.UUID(decode_token(auth["Authorization"].split()[1])["sub"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
        brand = Brand(
            name=name,
            slug=f"p4m29-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def exp_payload(brand_id: uuid.UUID, **overrides) -> dict:
    for key in ("start_at", "end_at"):
        if key in overrides and isinstance(overrides[key], datetime):
            overrides[key] = overrides[key].isoformat()
    payload = {
        "brand_id": str(brand_id),
        "name": f"实验-{uuid.uuid4().hex[:8]}",
        "description": "",
        "objective": "测试目标",
        "hypothesis": "测试假设",
        "experiment_type": "ab_test",
        "target_metrics": ["conversion_rate"],
        "guardrail_metrics": [],
        "target_sample_size": 1000,
        "traffic_fraction": 1.0,
        "observation_window_minutes": 10080,
    }
    payload.update(overrides)
    return payload


def api_build_experiment(client, auth, brand_id: uuid.UUID, **overrides) -> dict:
    resp = client.post("/api/v1/experiments", headers=auth, json=exp_payload(brand_id, **overrides))
    assert_status(resp, 201)
    experiment = resp.json()
    for name, is_control in (("对照组", True), ("实验组", False)):
        r = client.post(
            f"/api/v1/experiments/{experiment['id']}/variants",
            headers=auth,
            json={"name": name, "description": "", "is_control": is_control, "traffic_weight": 50},
        )
        assert_status(r, 201)
    return experiment


def api_start(client, auth, experiment_id) -> dict:
    resp = client.post(f"/api/v1/experiments/{experiment_id}/start", headers=auth, json={})
    assert_status(resp, 200)
    return resp.json()


def api_complete(client, auth, experiment_id) -> dict:
    resp = client.post(f"/api/v1/experiments/{experiment_id}/complete", headers=auth, json={})
    assert_status(resp, 200)
    return resp.json()


def api_review(client, auth, experiment_id, **payload):
    body = {"decision": "adopt", "note": "", "create_growth_decision": True}
    body.update(payload)
    return client.post(f"/api/v1/experiments/{experiment_id}/review", headers=auth, json=body)


def db_variants(experiment_id: uuid.UUID) -> dict[str, GrowthExperimentVariant]:
    with SessionLocal() as db:
        rows = list(
            db.scalars(
                select(GrowthExperimentVariant).where(
                    GrowthExperimentVariant.experiment_id == experiment_id
                )
            ).all()
        )
        return {row.name: row for row in rows}


def db_assign(db, experiment_id, variant_id, brand_id, visitor_id, assigned_at):
    db.add(
        GrowthExperimentAssignment(
            experiment_id=experiment_id,
            variant_id=variant_id,
            brand_id=brand_id,
            visitor_id=visitor_id,
            session_id=None,
            assignment_key="test",
            source="test",
            assigned_at=assigned_at,
        )
    )
    db.commit()


def db_event(db, experiment_id, variant_id, brand_id, visitor_id, event_type, event_id, event_time):
    db.add(
        GrowthExperimentEvent(
            experiment_id=experiment_id,
            variant_id=variant_id,
            brand_id=brand_id,
            event_type=event_type,
            visitor_id=visitor_id,
            session_id=None,
            event_id=event_id,
            config_version=1,
            source="test",
            context={},
            consent_state="granted",
            event_time=event_time,
        )
    )
    db.commit()


def _seed_observed(
    experiment_id: uuid.UUID,
    brand_id: uuid.UUID,
    *,
    control_exposed: int,
    control_converted: int,
    treatment_exposed: int,
    treatment_converted: int,
    offset: str = "a",
) -> datetime:
    """写入可计算统计的曝光/转化数据（observed 状态）。返回事件时间。"""
    variants = db_variants(experiment_id)
    with SessionLocal() as db:
        started_at = db.scalar(select(GrowthExperiment.started_at).where(GrowthExperiment.id == experiment_id))
        started_at = started_at or T0
        for idx in range(control_exposed):
            visitor = f"v-{offset}-c-{idx}"
            db_assign(db, experiment_id, variants["对照组"].id, brand_id, visitor, started_at)
            db_event(
                db, experiment_id, variants["对照组"].id, brand_id,
                visitor, "experiment_exposure", f"e-{offset}-ce-{idx}", started_at,
            )
            if idx < control_converted:
                db_event(
                    db, experiment_id, variants["对照组"].id, brand_id,
                    visitor, "experiment_conversion", f"e-{offset}-cc-{idx}",
                    started_at + timedelta(minutes=5),
                )
        for idx in range(treatment_exposed):
            visitor = f"v-{offset}-t-{idx}"
            db_assign(db, experiment_id, variants["实验组"].id, brand_id, visitor, started_at)
            db_event(
                db, experiment_id, variants["实验组"].id, brand_id,
                visitor, "experiment_exposure", f"e-{offset}-te-{idx}", started_at,
            )
            if idx < treatment_converted:
                db_event(
                    db, experiment_id, variants["实验组"].id, brand_id,
                    visitor, "experiment_conversion", f"e-{offset}-tc-{idx}",
                    started_at + timedelta(minutes=5),
                )
    return started_at


def _evidence_only(experiment_id: uuid.UUID, brand_id: uuid.UUID, *, offset: str = "x") -> datetime:
    """只写曝光（零转化）→ unverified。"""
    variants = db_variants(experiment_id)
    with SessionLocal() as db:
        started_at = db.scalar(select(GrowthExperiment.started_at).where(GrowthExperiment.id == experiment_id)) or T0
        for group_name, group_key in (("对照组", "c"), ("实验组", "t")):
            for idx in range(4):
                visitor = f"v-{offset}-{group_key}-{idx}"
                db_assign(db, experiment_id, variants[group_name].id, brand_id, visitor, started_at)
                db_event(
                    db, experiment_id, variants[group_name].id, brand_id,
                    visitor, "experiment_exposure", f"e-{offset}-{group_key}-{idx}", started_at,
                )
    return started_at


def _latest_snapshot(experiment_id: uuid.UUID) -> GrowthExperimentResultSnapshot:
    with SessionLocal() as db:
        return db.scalar(
            select(GrowthExperimentResultSnapshot)
            .where(GrowthExperimentResultSnapshot.experiment_id == experiment_id)
            .order_by(GrowthExperimentResultSnapshot.version.desc())
        )


def _approve_decision(client, auth, decision_id: str) -> dict:
    assert_status(client.post(f"/api/v1/growth-performance/decisions/{decision_id}/submit", headers=auth), 200)
    resp = client.post(f"/api/v1/growth-performance/decisions/{decision_id}/approve", headers=auth)
    assert_status(resp, 200)
    return resp.json()


def _plan_body(**overrides) -> dict:
    body = {
        "plan_name": f"M29 执行计划-{uuid.uuid4().hex[:6]}",
        "objective": "把已复核采纳的实验结论转化为执行任务",
        "execution_scope": "content",
        "priority": "high",
        "expected_result": "实验组转化率提升 2 个百分点",
        "verification_metrics": ["conversion_rate"],
    }
    body.update(overrides)
    return body


# ============================================================
# 场景 1 / 9：正常复核并创建决策，adopt 可建计划且关联完整
# ============================================================


def test_review_creates_decision_bound_to_snapshot(client, admin):
    auth, user_id = admin
    brand_id = create_brand(auth, "M29 品牌-复核绑定")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    _seed_observed(
        uuid.UUID(experiment["id"]), brand_id,
        control_exposed=600, control_converted=30, treatment_exposed=600, treatment_converted=60,
    )
    api_complete(client, auth, experiment["id"])
    snapshot = _latest_snapshot(uuid.UUID(experiment["id"]))
    assert snapshot.metric_results["conversion_health"]["state"] == "observed"
    assert snapshot.metric_results["evidence"]["sufficient"] is True

    resp = api_review(
        client, auth, experiment["id"], decision="adopt",
        note="实验组显著优于对照组", idempotency_key="review-1",
    )
    assert_status(resp, 200)
    body = resp.json()
    assert body["idempotent"] is False
    assert body["evidence_sufficient"] is True
    assert body["conversion_state"] == "observed"
    decision_id = body["growth_decision_id"]
    assert decision_id

    with SessionLocal() as db:
        decision = db.get(GrowthDecision, uuid.UUID(decision_id))
        ev = decision.evidence_snapshot
        # M29-1：决策证据必须绑定真实快照及全部复核字段
        assert ev["result_snapshot_id"] == str(snapshot.id)
        assert ev["experiment_id"] == experiment["id"]
        assert ev["result_version"] == snapshot.version
        assert ev["reviewed_by"]
        assert ev["reviewed_at"]
        assert ev["review_decision"] == "adopt"
        assert ev["evidence_sufficient"] is True
        assert ev["idempotency_key"] == "review-1"
        assert decision.target_type == "experiment"

    # adopt 决策可创建待审批计划（scenario 9）
    _approve_decision(client, auth, decision_id)
    resp = client.post(f"{API}/decisions/{decision_id}/plan", headers=auth, json=_plan_body())
    assert_status(resp, 200)
    plan_body = resp.json()["plan"]
    assert plan_body["status"] == "draft"
    assert plan_body["decision_id"] == decision_id
    with SessionLocal() as db:
        plan = db.get(GrowthExecutionPlan, uuid.UUID(plan_body["id"]))
        linked = plan.decision_snapshot["closed_loop"]
        assert linked["result_snapshot_id"] == str(snapshot.id)
        assert linked["experiment_id"] == experiment["id"]
        assert linked["review_decision"] == "adopt"
        assert linked["evidence_state"] == "sufficient"
        # 计划历史中必须有实验关联记录
        histories = list(
            db.scalars(
                select(GrowthExecutionPlanHistory).where(
                    GrowthExecutionPlanHistory.plan_id == plan.id
                )
            ).all()
        )
        assert any(item.action == "linked_experiment" for item in histories)
        # 计划默认草稿，不绕过审批：状态机中不存在直接完成
        assert plan.status == "draft"

    # 任务证据追溯：关联快照必须由服务端校验
    tasks = client.get(
        f"/api/v1/growth-execution/tasks?brand_id={brand_id}&execution_plan_id={plan_body['id']}",
        headers=auth,
    )
    assert_status(tasks, 200)
    task_items = tasks.json().get("items") or tasks.json()
    assert isinstance(task_items, list)
    if task_items:
        task_id = task_items[0]["id"]
        resp = client.post(
            f"{API}/tasks/{task_id}/evidence",
            headers=auth,
            json={"result_snapshot_id": str(snapshot.id)},
        )
        assert_status(resp, 200)
        evidence_body = resp.json()
        assert evidence_body["idempotent"] is False
        assert evidence_body["experiment_id"] == experiment["id"]
        assert evidence_body["growth_decision_id"] == decision_id
        assert evidence_body["snapshot_version"] == snapshot.version
        assert evidence_body["evidence_state"] == "sufficient"


# ============================================================
# 场景 2：同一复核请求重复提交 → 幂等，不重复创建决策
# ============================================================


def test_review_idempotent_same_snapshot(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-复核幂等")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    _evidence_only(uuid.UUID(experiment["id"]), brand_id)
    api_complete(client, auth, experiment["id"])

    first = api_review(
        client, auth, experiment["id"], decision="continue",
        note="继续观察", idempotency_key="idem-1",
    )
    assert_status(first, 200)
    decision_id = first.json()["growth_decision_id"]

    second = api_review(
        client, auth, experiment["id"], decision="continue",
        note="继续观察", idempotency_key="idem-1",
    )
    assert_status(second, 200)
    assert second.json()["idempotent"] is True
    assert second.json()["growth_decision_id"] == decision_id

    # 同一快照不同结论 → 拒绝
    third = api_review(
        client, auth, experiment["id"], decision="adopt",
        note="改为采纳", idempotency_key="idem-2",
    )
    assert_status(third, 409)
    assert error_code(third) == "REVIEW_ALREADY_DECIDED"

    with SessionLocal() as db:
        decision_count = db.scalar(
            select(func.count())
            .select_from(GrowthDecision)
            .where(GrowthDecision.target_id == uuid.UUID(experiment["id"]))
        )
        assert decision_count == 1
        review_count = db.scalar(
            select(func.count())
            .select_from(GrowthExperimentReview)
            .where(GrowthExperimentReview.experiment_id == uuid.UUID(experiment["id"]))
        )
        assert review_count == 1


# ============================================================
# 场景 3 / 4：跨品牌快照、复核快照不可被后续数据修改
# ============================================================


def test_cross_brand_snapshot_rejected(client, admin, other_admin):
    auth, _ = admin
    other_auth, _ = other_admin
    brand_a = create_brand(auth, "M29 品牌-A")
    brand_b = create_brand(other_auth, "M29 品牌-B")

    experiment_b = api_build_experiment(client, other_auth, brand_b)
    api_start(client, other_auth, experiment_b["id"])
    _evidence_only(uuid.UUID(experiment_b["id"]), brand_b, offset="b")
    api_complete(client, other_auth, experiment_b["id"])
    snapshot_b = _latest_snapshot(uuid.UUID(experiment_b["id"]))

    experiment_a = api_build_experiment(client, auth, brand_a)
    api_start(client, auth, experiment_a["id"])
    api_complete(client, auth, experiment_a["id"])

    # 用品牌 A 的实验去复核品牌 B 的快照 → 404（不属于该实验）
    resp = api_review(client, auth, experiment_a["id"], result_id=str(snapshot_b.id))
    assert_status(resp, 404)

    # 跨组织决策评估：品牌 B 的决策对品牌 A 账号不可见
    experiment_b2 = api_build_experiment(client, other_auth, brand_b)
    api_start(client, other_auth, experiment_b2["id"])
    _evidence_only(uuid.UUID(experiment_b2["id"]), brand_b, offset="b2")
    api_complete(client, other_auth, experiment_b2["id"])
    rev = api_review(client, other_auth, experiment_b2["id"], decision="adopt")
    assert_status(rev, 200)
    decision_b = rev.json()["growth_decision_id"]
    _approve_decision(client, other_auth, decision_b)

    forbidden = client.get(f"{API}/decisions/{decision_b}/eligibility", headers=auth)
    assert_status(forbidden, 404)

    with SessionLocal() as db:
        # 没有跨品牌引用产生
        assert db.scalar(
            select(func.count())
            .select_from(GrowthDecision)
            .where(GrowthDecision.brand_id == brand_a, GrowthDecision.id == uuid.UUID(decision_b))
        ) == 0


def test_reviewed_snapshot_not_mutated_by_later_data(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-快照不可变")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    _seed_observed(
        uuid.UUID(experiment["id"]), brand_id,
        control_exposed=600, control_converted=30, treatment_exposed=600, treatment_converted=60,
        offset="imm",
    )
    api_complete(client, auth, experiment["id"])
    snapshot_before = _latest_snapshot(uuid.UUID(experiment["id"]))
    before_evidence = dict(snapshot_before.metric_results["evidence"])
    before_observed = {
        "exposed": snapshot_before.metric_results["overall"]["exposed_visitors"],
        "converted": snapshot_before.metric_results["overall"]["converted_visitors"],
    }

    resp = api_review(client, auth, experiment["id"], decision="adopt", note="采纳")
    assert_status(resp, 200)

    # 后续新数据进入同一实验（模拟采集继续），不得改写已复核快照
    _seed_observed(
        uuid.UUID(experiment["id"]), brand_id,
        control_exposed=10, control_converted=0, treatment_exposed=10, treatment_converted=10,
        offset="later",
    )

    snapshot_after = _latest_snapshot(uuid.UUID(experiment["id"]))
    assert snapshot_after.id == snapshot_before.id
    assert snapshot_after.version == snapshot_before.version
    assert snapshot_after.metric_results["evidence"] == before_evidence
    assert snapshot_after.metric_results["overall"]["exposed_visitors"] == before_observed["exposed"]
    assert snapshot_after.metric_results["overall"]["converted_visitors"] == before_observed["converted"]


# ============================================================
# 场景 5 / 6 / 7 / 8：证据门禁
# ============================================================


def _adopted_decision(client, auth, brand_id, *, seed) -> tuple[str, str]:
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    seed(uuid.UUID(experiment["id"]), brand_id)
    api_complete(client, auth, experiment["id"])
    resp = api_review(client, auth, experiment["id"], decision="adopt", note="采纳")
    assert_status(resp, 200)
    decision_id = resp.json()["growth_decision_id"]
    _approve_decision(client, auth, decision_id)
    return experiment["id"], decision_id


def test_unverified_cannot_create_winning_plan(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-unverified 门禁")
    experiment_id, decision_id = _adopted_decision(
        client, auth, brand_id, seed=lambda e, b: _evidence_only(e, b, offset="unv")
    )
    snapshot = _latest_snapshot(uuid.UUID(experiment_id))
    assert snapshot.metric_results["conversion_health"]["state"] == "unverified"
    assert snapshot.metric_results["evidence"]["sufficient"] is False
    assert snapshot.metric_results["evidence"]["winner"] is None

    eligibility = client.get(f"{API}/decisions/{decision_id}/eligibility", headers=auth)
    assert_status(eligibility, 200)
    body = eligibility.json()
    assert body["eligibility"] == "evidence_insufficient"
    assert body["can_create_plan"] is False

    resp = client.post(f"{API}/decisions/{decision_id}/plan", headers=auth, json=_plan_body())
    assert_status(resp, 409)
    assert error_code(resp) == "EVIDENCE_INSUFFICIENT"
    with SessionLocal() as db:
        assert db.scalar(
            select(func.count())
            .select_from(GrowthExecutionPlan)
            .where(GrowthExecutionPlan.decision_id == uuid.UUID(decision_id))
        ) == 0


def test_no_exposure_cannot_create_winning_plan(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-no_exposure 门禁")

    def seed_none(experiment_id, _brand_id):
        # 不写任何事件 → no_exposure
        return None

    experiment_id, decision_id = _adopted_decision(client, auth, brand_id, seed=seed_none)
    snapshot = _latest_snapshot(uuid.UUID(experiment_id))
    assert snapshot.metric_results["conversion_health"]["state"] == "no_exposure"

    eligibility = client.get(f"{API}/decisions/{decision_id}/eligibility", headers=auth).json()
    assert eligibility["eligibility"] == "evidence_insufficient"
    assert eligibility["can_create_plan"] is False

    resp = client.post(f"{API}/decisions/{decision_id}/plan", headers=auth, json=_plan_body())
    assert_status(resp, 409)
    assert error_code(resp) == "EVIDENCE_INSUFFICIENT"


def test_inconclusive_and_continue_cannot_create_plan(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-inconclusive/continue")

    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    _evidence_only(uuid.UUID(experiment["id"]), brand_id, offset="inc")
    api_complete(client, auth, experiment["id"])
    resp = api_review(client, auth, experiment["id"], decision="inconclusive", note="需调查")
    assert_status(resp, 200)
    decision_inconclusive = resp.json()["growth_decision_id"]
    _approve_decision(client, auth, decision_inconclusive)

    eligibility = client.get(
        f"{API}/decisions/{decision_inconclusive}/eligibility", headers=auth
    ).json()
    assert eligibility["eligibility"] == "investigate"
    assert eligibility["can_create_plan"] is False
    plan_resp = client.post(
        f"{API}/decisions/{decision_inconclusive}/plan", headers=auth, json=_plan_body()
    )
    assert_status(plan_resp, 409)
    assert error_code(plan_resp) == "DECISION_NEEDS_MORE_OBSERVATION"

    experiment2 = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment2["id"])
    _evidence_only(uuid.UUID(experiment2["id"]), brand_id, offset="con")
    api_complete(client, auth, experiment2["id"])
    resp = api_review(client, auth, experiment2["id"], decision="continue", note="延长观察")
    assert_status(resp, 200)
    decision_continue = resp.json()["growth_decision_id"]
    _approve_decision(client, auth, decision_continue)
    eligibility = client.get(f"{API}/decisions/{decision_continue}/eligibility", headers=auth).json()
    assert eligibility["eligibility"] == "observe"
    plan_resp = client.post(
        f"{API}/decisions/{decision_continue}/plan", headers=auth, json=_plan_body()
    )
    assert_status(plan_resp, 409)
    assert error_code(plan_resp) == "DECISION_NEEDS_MORE_OBSERVATION"


def test_reject_creates_no_plan_or_task(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-reject")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    _seed_observed(
        uuid.UUID(experiment["id"]), brand_id,
        control_exposed=600, control_converted=30, treatment_exposed=600, treatment_converted=60,
        offset="rej",
    )
    api_complete(client, auth, experiment["id"])
    resp = api_review(client, auth, experiment["id"], decision="reject", note="业务不接受")
    assert_status(resp, 200)
    decision_id = resp.json()["growth_decision_id"]
    _approve_decision(client, auth, decision_id)

    eligibility = client.get(f"{API}/decisions/{decision_id}/eligibility", headers=auth).json()
    assert eligibility["eligibility"] == "not_adopted"

    plan_resp = client.post(f"{API}/decisions/{decision_id}/plan", headers=auth, json=_plan_body())
    assert_status(plan_resp, 409)
    assert error_code(plan_resp) == "DECISION_NOT_ADOPTED"
    with SessionLocal() as db:
        assert db.scalar(
            select(func.count())
            .select_from(GrowthExecutionPlan)
            .where(GrowthExecutionPlan.decision_id == uuid.UUID(decision_id))
        ) == 0
        assert db.scalar(
            select(func.count())
            .select_from(GrowthExecutionTask)
            .where(GrowthExecutionTask.brand_id == brand_id)
        ) == 0


# ============================================================
# 场景 10 / 11：重复与并发
# ============================================================


def _adopt_ready(client, auth, brand_id) -> str:
    experiment_id, decision_id = _adopted_decision(
        client, auth, brand_id,
        seed=lambda e, b: _seed_observed(
            e, b, control_exposed=600, control_converted=30,
            treatment_exposed=600, treatment_converted=60, offset=uuid.uuid4().hex[:4],
        ),
    )
    return decision_id


def test_duplicate_plan_request_not_duplicated(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-重复计划")
    decision_id = _adopt_ready(client, auth, brand_id)
    body = _plan_body(plan_name="唯一计划名")
    first = client.post(f"{API}/decisions/{decision_id}/plan", headers=auth, json=body)
    assert_status(first, 200)
    second = client.post(f"{API}/decisions/{decision_id}/plan", headers=auth, json=body)
    assert second.status_code in (200, 409), second.text
    if second.status_code == 200:
        assert second.json()["plan"]["id"] == first.json()["plan"]["id"]
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count())
            .select_from(GrowthExecutionPlan)
            .where(GrowthExecutionPlan.decision_id == uuid.UUID(decision_id))
        )
        assert count == 1


def test_concurrent_evidence_link_is_idempotent(client, admin):
    auth, user_id = admin
    brand_id = create_brand(auth, "M29 品牌-并发证据")
    decision_id = _adopt_ready(client, auth, brand_id)
    plan = client.post(
        f"{API}/decisions/{decision_id}/plan", headers=auth, json=_plan_body()
    ).json()["plan"]
    tasks = client.get(
        f"/api/v1/growth-execution/tasks?brand_id={brand_id}&execution_plan_id={plan['id']}",
        headers=auth,
    ).json()
    task_items = tasks.get("items") or tasks
    assert task_items, "计划必须生成任务"
    task_id = task_items[0]["id"]
    with SessionLocal() as db:
        decision = db.get(GrowthDecision, uuid.UUID(decision_id))
        snapshot_id = uuid.UUID(decision.evidence_snapshot["result_snapshot_id"])

    # 并发请求使用独立会话，授权上下文必须来自数据库授权表（与 HTTP 链路一致）
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.add(UserBrandPermission(user_id=uid, brand_id=brand_id, role_code="viewer"))
        db.commit()

    ctx = _auth_context(user_id)
    assert ctx.can_access_brand(brand_id)

    def _call(_idx: int):
        with SessionLocal() as db:
            try:
                return effect_service.link_task_evidence(
                    db, ctx, uuid.UUID(task_id), {"result_snapshot_id": str(snapshot_id)}
                )
            except Exception as exc:  # 并发唯一约束冲突由服务内部兜底，不应抛出
                db.rollback()
                probe = db.execute(
                    select(func.count())
                    .select_from(GrowthExecutionTask)
                    .where(GrowthExecutionTask.id == uuid.UUID(task_id))
                ).scalar()
                return {
                    "error": f"{type(exc).__name__}: {exc}",
                    "visible_tasks": probe,
                    "brand_ok": ctx.can_access_brand(brand_id),
                }

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_call, range(6)))
    ids = {item.get("id") for item in results if item.get("id")}
    assert len(ids) == 1, results
    assert all("error" not in item for item in results), results
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count())
            .select_from(GrowthExecutionEvidence)
            .where(GrowthExecutionEvidence.task_id == uuid.UUID(task_id))
        )
        assert count == 1


# ============================================================
# 场景 12 / 13 / 14：状态机、跨品牌任务、历史不可覆盖
# ============================================================


def test_invalid_task_state_transition_rejected(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-非法转换")
    decision_id = _adopt_ready(client, auth, brand_id)
    plan = client.post(
        f"{API}/decisions/{decision_id}/plan", headers=auth, json=_plan_body()
    ).json()["plan"]
    tasks = client.get(
        f"/api/v1/growth-execution/tasks?brand_id={brand_id}&execution_plan_id={plan['id']}",
        headers=auth,
    ).json()
    task_items = tasks.get("items") or tasks
    task_id = task_items[0]["id"]
    # 从 pending 直接 complete → 应被拒绝（状态机校验）
    resp = client.post(f"/api/v1/growth-execution/tasks/{task_id}/complete", headers=auth, json={})
    assert resp.status_code in (409, 422), resp.text


def test_cross_brand_task_access_denied(client, admin, other_admin):
    auth, _ = admin
    other_auth, _ = other_admin
    brand_id = create_brand(auth, "M29 品牌-任务隔离")
    decision_id = _adopt_ready(client, auth, brand_id)
    plan = client.post(
        f"{API}/decisions/{decision_id}/plan", headers=auth, json=_plan_body()
    ).json()["plan"]
    tasks = client.get(
        f"/api/v1/growth-execution/tasks?brand_id={brand_id}&execution_plan_id={plan['id']}",
        headers=auth,
    ).json()
    task_id = (tasks.get("items") or tasks)[0]["id"]
    with SessionLocal() as db:
        decision = db.get(GrowthDecision, uuid.UUID(decision_id))
        snapshot_id = decision.evidence_snapshot["result_snapshot_id"]

    # 其他组织账号访问 → 404（既有 M16 语义）
    forbidden = client.post(
        f"{API}/tasks/{task_id}/evidence",
        headers=other_auth,
        json={"result_snapshot_id": snapshot_id},
    )
    assert_status(forbidden, 404)

    # 用其他品牌快照去关联本品牌任务 → 403
    other_brand = create_brand(other_auth, "M29 品牌-他人快照")
    other_exp = api_build_experiment(client, other_auth, other_brand)
    api_start(client, other_auth, other_exp["id"])
    api_complete(client, other_auth, other_exp["id"])
    other_snapshot = _latest_snapshot(uuid.UUID(other_exp["id"]))
    resp = client.post(
        f"{API}/tasks/{task_id}/evidence",
        headers=auth,
        json={"result_snapshot_id": str(other_snapshot.id)},
    )
    assert_status(resp, 403)
    assert error_code(resp) == "CROSS_BRAND_SNAPSHOT"


def test_task_history_complete_and_immutable(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-任务历史")
    decision_id = _adopt_ready(client, auth, brand_id)
    plan = client.post(
        f"{API}/decisions/{decision_id}/plan", headers=auth, json=_plan_body()
    ).json()["plan"]
    tasks = client.get(
        f"/api/v1/growth-execution/tasks?brand_id={brand_id}&execution_plan_id={plan['id']}",
        headers=auth,
    ).json()
    task_id = (tasks.get("items") or tasks)[0]["id"]

    # 走正常生命周期：pending → in_progress → completed
    assert_status(
        client.post(f"/api/v1/growth-execution/tasks/{task_id}/start", headers=auth, json={}), 200
    )
    assert_status(
        client.post(
            f"/api/v1/growth-execution/tasks/{task_id}/complete",
            headers=auth,
            json={"note": "执行完成"},
        ),
        200,
    )
    with SessionLocal() as db:
        histories = list(
            db.scalars(
                select(GrowthExecutionTaskHistory)
                .where(GrowthExecutionTaskHistory.task_id == uuid.UUID(task_id))
                .order_by(GrowthExecutionTaskHistory.created_at.asc())
            ).all()
        )
        assert len(histories) >= 2
        actions = [item.action for item in histories]
        assert "created" in actions
        assert any(a in ("start", "complete", "status_changed") for a in actions)

    # 普通 PATCH 不得改写已完成任务的终态
    patch = client.patch(
        f"/api/v1/growth-execution/tasks/{task_id}",
        headers=auth,
        json={"title": "被尝试覆盖的标题"},
    )
    assert patch.status_code in (409, 423, 422), patch.text
    with SessionLocal() as db:
        task = db.get(GrowthExecutionTask, uuid.UUID(task_id))
        assert task.status == "completed"
        # 历史未被删除
        count = db.scalar(
            select(func.count())
            .select_from(GrowthExecutionTaskHistory)
            .where(GrowthExecutionTaskHistory.task_id == uuid.UUID(task_id))
        )
        assert count >= 2


# ============================================================
# 场景 15 / 16 / 17：效果复盘
# ============================================================


def _completed_task_with_evidence(client, auth, brand_id) -> tuple[str, str, str]:
    decision_id = _adopt_ready(client, auth, brand_id)
    plan = client.post(
        f"{API}/decisions/{decision_id}/plan", headers=auth, json=_plan_body()
    ).json()["plan"]
    tasks = client.get(
        f"/api/v1/growth-execution/tasks?brand_id={brand_id}&execution_plan_id={plan['id']}",
        headers=auth,
    ).json()
    task_id = (tasks.get("items") or tasks)[0]["id"]
    with SessionLocal() as db:
        decision = db.get(GrowthDecision, uuid.UUID(decision_id))
        snapshot_id = decision.evidence_snapshot["result_snapshot_id"]
    resp = client.post(
        f"{API}/tasks/{task_id}/evidence",
        headers=auth,
        json={"result_snapshot_id": snapshot_id},
    )
    assert_status(resp, 200)
    return task_id, decision_id, snapshot_id


def _finish_task(client, auth, task_id):
    assert_status(
        client.post(f"/api/v1/growth-execution/tasks/{task_id}/start", headers=auth, json={}), 200
    )
    assert_status(
        client.post(f"/api/v1/growth-execution/tasks/{task_id}/complete", headers=auth, json={}), 200
    )


def _task_completed_at(task_id: str) -> datetime:
    with SessionLocal() as db:
        task = db.get(GrowthExecutionTask, uuid.UUID(task_id))
        assert task is not None and task.completed_at is not None
        return task.completed_at


def _review_snapshot(snapshot_id: str) -> GrowthExperimentResultSnapshot:
    with SessionLocal() as db:
        snapshot = db.get(GrowthExperimentResultSnapshot, uuid.UUID(snapshot_id))
        assert snapshot is not None
        return snapshot


def test_effect_review_requires_completed_task(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-复盘状态")
    task_id, _, _ = _completed_task_with_evidence(client, auth, brand_id)
    resp = client.post(f"{API}/tasks/{task_id}/effect-review", headers=auth, json={"window_days": 7})
    assert_status(resp, 409)
    assert error_code(resp) == "TASK_NOT_COMPLETED"


def test_effect_review_unavailable_without_data(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-复盘不可用")
    task_id, decision_id, snapshot_id = _completed_task_with_evidence(client, auth, brand_id)
    _finish_task(client, auth, task_id)
    completed_at = _task_completed_at(task_id)

    # 任务完成后没有新增事件 → unavailable
    resp = client.post(
        f"{API}/tasks/{task_id}/effect-review",
        headers=auth,
        json={"window_days": 1},
    )
    assert_status(resp, 200)
    body = resp.json()
    assert body["idempotent"] is False
    assert body["status"] == "unavailable"
    assert body["outcome"] == "insufficient_evidence"
    assert body["observed_metrics"]["exposed_visitors"] == 0
    assert body["observed_metrics"]["conversion_rate"] is None
    assert body["observed_metrics"]["task_completed_at"] == completed_at.isoformat()
    assert body["observation_window_start"] == completed_at.isoformat()
    assert body["observation_window_end"] == (completed_at + timedelta(days=1)).isoformat()
    assert any("没有有效曝光" in item for item in body["limitations"])
    assert "不构成因果证明" in body["causality_boundary"]
    assert body["result_snapshot_id"] == snapshot_id
    assert body["growth_decision_id"] == decision_id

    # 重复请求 → 幂等
    again = client.post(
        f"{API}/tasks/{task_id}/effect-review", headers=auth, json={"window_days": 1}
    )
    assert_status(again, 200)
    assert again.json()["idempotent"] is True
    assert again.json()["id"] == body["id"]


def test_effect_review_same_basis_and_outcome(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-复盘口径")
    decision_id = _adopt_ready(client, auth, brand_id)
    plan = client.post(
        f"{API}/decisions/{decision_id}/plan", headers=auth, json=_plan_body()
    ).json()["plan"]
    task_id = (
        client.get(
            f"/api/v1/growth-execution/tasks?brand_id={brand_id}&execution_plan_id={plan['id']}",
            headers=auth,
        ).json().get("items")
    )[0]["id"]
    with SessionLocal() as db:
        decision = db.get(GrowthDecision, uuid.UUID(decision_id))
        snapshot_id = decision.evidence_snapshot["result_snapshot_id"]
        snapshot = db.get(GrowthExperimentResultSnapshot, uuid.UUID(snapshot_id))
        baseline_overall = snapshot.metric_results["overall"]
        experiment_id = snapshot.experiment_id
    assert_status(
        client.post(
            f"{API}/tasks/{task_id}/evidence",
            headers=auth,
            json={"result_snapshot_id": snapshot_id},
        ),
        200,
    )
    _finish_task(client, auth, task_id)
    completed_at = _task_completed_at(task_id)

    # 任务完成之后追加新事件，属于观测窗口（任务完成时间后 7 天）
    later = completed_at + timedelta(hours=1)
    variants = db_variants(experiment_id)
    with SessionLocal() as db:
        for idx in range(200):
            visitor = f"v-post-{idx}"
            db_assign(db, experiment_id, variants["实验组"].id, brand_id, visitor, later)
            db_event(
                db, experiment_id, variants["实验组"].id, brand_id,
                visitor, "experiment_exposure", f"e-post-{idx}", later,
            )
            if idx < 60:
                db_event(
                    db, experiment_id, variants["实验组"].id, brand_id,
                    visitor, "experiment_conversion", f"e-postc-{idx}",
                    later + timedelta(minutes=5),
                )

    resp = client.post(f"{API}/tasks/{task_id}/effect-review", headers=auth, json={"window_days": 7})
    assert_status(resp, 200)
    body = resp.json()
    assert body["status"] == "computed"
    assert body["outcome"] in ("success", "failure", "no_significant_change")
    # 口径一致性：基线来自不可变快照，观测按同一口径（去重访客/曝光）
    assert body["baseline_metrics"]["exposed_visitors"] == baseline_overall["exposed_visitors"]
    assert body["baseline_metrics"]["converted_visitors"] == baseline_overall["converted_visitors"]
    assert body["observed_metrics"]["exposed_visitors"] == 200
    assert body["observed_metrics"]["converted_visitors"] == 60
    assert body["observed_metrics"]["conversion_rate"] == pytest.approx(0.3, rel=1e-6)
    # 窗口与口径定义存在
    assert body["observation_window_start"] == completed_at.isoformat()
    assert body["observation_window_end"] == (completed_at + timedelta(days=7)).isoformat()
    assert body["observed_metrics"]["task_completed_at"] == completed_at.isoformat()
    assert body["metric_definitions"]
    assert "不构成因果证明" in body["causality_boundary"]
    # 完整追溯链
    with SessionLocal() as db:
        review = db.get(GrowthExecutionEffectReview, uuid.UUID(body["id"]))
        assert review.task_id == uuid.UUID(task_id)
        assert review.execution_plan_id == uuid.UUID(plan["id"])
        assert review.growth_decision_id == uuid.UUID(decision_id)
        assert review.result_snapshot_id == uuid.UUID(snapshot_id)


def test_effect_review_insufficient_when_exposure_without_conversion(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-复盘不充分")
    task_id, _, snapshot_id = _completed_task_with_evidence(client, auth, brand_id)
    _finish_task(client, auth, task_id)
    completed_at = _task_completed_at(task_id)
    with SessionLocal() as db:
        snapshot = db.get(GrowthExperimentResultSnapshot, uuid.UUID(snapshot_id))
        experiment_id = snapshot.experiment_id
        later = completed_at + timedelta(hours=1)
    variants = db_variants(experiment_id)
    with SessionLocal() as db:
        for idx in range(20):
            visitor = f"v-no-conv-{idx}"
            db_assign(db, experiment_id, variants["实验组"].id, brand_id, visitor, later)
            db_event(
                db, experiment_id, variants["实验组"].id, brand_id,
                visitor, "experiment_exposure", f"e-nc-{idx}", later,
            )
    resp = client.post(f"{API}/tasks/{task_id}/effect-review", headers=auth, json={"window_days": 7})
    assert_status(resp, 200)
    body = resp.json()
    assert body["status"] == "insufficient"
    assert body["outcome"] == "insufficient_evidence"
    assert body["observed_metrics"]["conversion_rate"] == 0.0
    assert any("零转化" in item for item in body["limitations"])


# ============================================================
# 场景 18：权限与候选列表
# ============================================================


def test_viewer_cannot_write(client, viewer, admin):
    auth_admin, _ = admin
    viewer_auth, _ = viewer
    brand_id = create_brand(auth_admin, "M29 品牌-只读")
    decision_id = _adopt_ready(client, auth_admin, brand_id)
    # 只读账号对该品牌无权限 → 评估接口 404
    resp = client.get(f"{API}/decisions/{decision_id}/eligibility", headers=viewer_auth)
    assert resp.status_code in (403, 404)
    # 写接口 → 403
    resp = client.post(
        f"{API}/decisions/{decision_id}/plan", headers=viewer_auth, json=_plan_body()
    )
    assert resp.status_code in (403, 404)


def test_candidates_only_return_brand_experiment_decisions(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-候选列表")
    _adopt_ready(client, auth, brand_id)
    resp = client.get(f"{API}/candidates?brand_id={brand_id}", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    assert body["total"] >= 1
    for item in body["items"]:
        assert item["result_snapshot_id"]
        assert item["review_decision"] in ("adopt", "reject", "continue", "inconclusive")


def test_eligibility_unknown_decision_404(client, admin):
    auth, _ = admin
    resp = client.get(f"{API}/decisions/{uuid.uuid4()}/eligibility", headers=auth)
    assert_status(resp, 404)


def test_effect_review_repeated_request_is_idempotent(client, admin):
    """同一任务重复提交复盘：返回既有复盘，不产生第二条记录。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M29 品牌-复盘幂等")
    task_id, _, _ = _completed_task_with_evidence(client, auth, brand_id)
    _finish_task(client, auth, task_id)

    first = client.post(f"{API}/tasks/{task_id}/effect-review", headers=auth, json={"window_days": 7})
    assert_status(first, 200)
    second = client.post(f"{API}/tasks/{task_id}/effect-review", headers=auth, json={"window_days": 7})
    assert_status(second, 200)
    assert second.json()["id"] == first.json()["id"]

    listed = client.get(f"{API}/effect-reviews?brand_id={brand_id}&task_id={task_id}", headers=auth)
    assert_status(listed, 200)
    body = listed.json()
    items = body.get("items") or body
    assert len(items) == 1
    with SessionLocal() as db:
        assert db.scalar(
            select(func.count())
            .select_from(GrowthExecutionEffectReview)
            .where(GrowthExecutionEffectReview.task_id == uuid.UUID(task_id))
        ) == 1


# ============================================================
# P4-M29-R1：观测窗口起点 = 任务实际完成时间（真实 PostgreSQL + FastAPI）
# ============================================================


def _seed_events(
    experiment_id: uuid.UUID,
    brand_id: uuid.UUID,
    *,
    variant_name: str,
    prefix: str,
    event_time: datetime,
    exposed: int,
    converted: int,
    exposure_count_per_visitor: int = 1,
    conversion_count_per_visitor: int = 1,
) -> None:
    """在指定时间写入带去重访客的曝光/转化事件。"""
    variant = db_variants(experiment_id)[variant_name]
    with SessionLocal() as db:
        for idx in range(exposed):
            visitor = f"v-{prefix}-{idx}"
            db_assign(db, experiment_id, variant.id, brand_id, visitor, event_time)
            for dup in range(exposure_count_per_visitor):
                db_event(
                    db, experiment_id, variant.id, brand_id, visitor,
                    "experiment_exposure", f"e-{prefix}-{idx}-{dup}", event_time,
                )
            if idx < converted:
                for dup in range(conversion_count_per_visitor):
                    db_event(
                        db, experiment_id, variant.id, brand_id, visitor,
                        "experiment_conversion", f"e-{prefix}-c-{idx}-{dup}",
                        event_time,
                    )


def test_r1_effect_review_excludes_events_before_task_completion(client, admin):
    """快照创建后、任务完成前的曝光与转化不得计入执行后观测。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M29-R1 品牌-执行前事件排除")
    task_id, _, snapshot_id = _completed_task_with_evidence(client, auth, brand_id)
    snapshot = _review_snapshot(snapshot_id)
    experiment_id = snapshot.experiment_id

    # 快照创建后、任务完成前：50 曝光 / 25 转化
    pre_time = snapshot.created_at + timedelta(milliseconds=1)
    _seed_events(
        experiment_id, brand_id, variant_name="实验组", prefix="r1-pre",
        event_time=pre_time, exposed=50, converted=25,
    )
    _finish_task(client, auth, task_id)
    completed_at = _task_completed_at(task_id)
    assert snapshot.created_at < pre_time < completed_at

    # 任务完成之后：100 曝光 / 20 转化；同一访客重复曝光与转化用于验证去重
    post_time = completed_at + timedelta(minutes=1)
    _seed_events(
        experiment_id, brand_id, variant_name="实验组", prefix="r1-post",
        event_time=post_time, exposed=100, converted=20,
        exposure_count_per_visitor=2, conversion_count_per_visitor=2,
    )

    resp = client.post(f"{API}/tasks/{task_id}/effect-review", headers=auth, json={"window_days": 7})
    assert_status(resp, 200)
    body = resp.json()
    assert body["status"] == "computed"
    assert body["observation_window_start"] == completed_at.isoformat()
    assert body["observation_window_end"] == (completed_at + timedelta(days=7)).isoformat()
    assert body["observed_metrics"]["task_completed_at"] == completed_at.isoformat()
    # 基线仍是执行前冻结快照，未被重算
    assert body["baseline_metrics"]["exposed_visitors"] == snapshot.metric_results["overall"]["exposed_visitors"]
    assert body["baseline_metrics"]["converted_visitors"] == snapshot.metric_results["overall"]["converted_visitors"]
    # 仅统计完成时间之后的事件，且按访客去重
    assert body["observed_metrics"]["exposed_visitors"] == 100
    assert body["observed_metrics"]["converted_visitors"] == 20
    assert body["observed_metrics"]["conversion_rate"] == pytest.approx(0.2, rel=1e-6)
    assert any("快照创建到任务完成之间" in item for item in body["limitations"])


def test_r1_effect_review_task_completion_boundary(client, admin):
    """event_time == completed_at 计入；早于 completed_at 不计入。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M29-R1 品牌-完成时间边界")
    task_id, _, snapshot_id = _completed_task_with_evidence(client, auth, brand_id)
    experiment_id = _review_snapshot(snapshot_id).experiment_id
    _finish_task(client, auth, task_id)
    completed_at = _task_completed_at(task_id)

    # 早于完成时间 1 微秒的曝光与转化 → 排除
    _seed_events(
        experiment_id, brand_id, variant_name="实验组", prefix="r1-before",
        event_time=completed_at - timedelta(microseconds=1), exposed=10, converted=10,
    )
    # 恰好等于完成时间的曝光与转化 → 计入
    _seed_events(
        experiment_id, brand_id, variant_name="实验组", prefix="r1-exact",
        event_time=completed_at, exposed=3, converted=3,
    )

    resp = client.post(f"{API}/tasks/{task_id}/effect-review", headers=auth, json={"window_days": 1})
    assert_status(resp, 200)
    body = resp.json()
    assert body["status"] == "computed"
    assert body["observed_metrics"]["exposed_visitors"] == 3
    assert body["observed_metrics"]["converted_visitors"] == 3
    assert body["observed_metrics"]["conversion_rate"] == pytest.approx(1.0, rel=1e-6)
    assert body["observation_window_start"] == completed_at.isoformat()


def test_r1_effect_review_window_end_boundary(client, admin):
    """event_time == window_end 不计入；window_end 之前 1 微秒计入。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M29-R1 品牌-窗口结束边界")
    task_id, _, snapshot_id = _completed_task_with_evidence(client, auth, brand_id)
    experiment_id = _review_snapshot(snapshot_id).experiment_id
    _finish_task(client, auth, task_id)
    completed_at = _task_completed_at(task_id)
    window_days = 2
    window_end = completed_at + timedelta(days=window_days)

    _seed_events(
        experiment_id, brand_id, variant_name="实验组", prefix="r1-inside",
        event_time=window_end - timedelta(microseconds=1), exposed=4, converted=2,
    )
    _seed_events(
        experiment_id, brand_id, variant_name="实验组", prefix="r1-end",
        event_time=window_end, exposed=9, converted=9,
    )

    resp = client.post(
        f"{API}/tasks/{task_id}/effect-review", headers=auth, json={"window_days": window_days}
    )
    assert_status(resp, 200)
    body = resp.json()
    assert body["status"] == "computed"
    assert body["observation_window_start"] == completed_at.isoformat()
    assert body["observation_window_end"] == window_end.isoformat()
    assert body["observed_metrics"]["exposed_visitors"] == 4
    assert body["observed_metrics"]["converted_visitors"] == 2
    assert body["observed_metrics"]["conversion_rate"] == pytest.approx(0.5, rel=1e-6)


def test_r1_effect_review_rejects_missing_completed_at(client, admin):
    """completed 任务缺少 completed_at：明确拒绝，不得退回 snapshot.created_at 或 _now()。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M29-R1 品牌-缺少完成时间")
    task_id, _, snapshot_id = _completed_task_with_evidence(client, auth, brand_id)
    experiment_id = _review_snapshot(snapshot_id).experiment_id
    _finish_task(client, auth, task_id)
    with SessionLocal() as db:
        task = db.get(GrowthExecutionTask, uuid.UUID(task_id))
        assert task is not None and task.completed_at is not None
        task.completed_at = None
        db.commit()

    # 即使快照之后存在事件，也必须先拒绝
    _seed_events(
        experiment_id, brand_id, variant_name="实验组", prefix="r1-missing",
        event_time=datetime.now(timezone.utc) - timedelta(minutes=5), exposed=5, converted=5,
    )
    resp = client.post(f"{API}/tasks/{task_id}/effect-review", headers=auth, json={"window_days": 7})
    assert_status(resp, 409)
    assert error_code(resp) == "TASK_COMPLETED_AT_MISSING"
    assert "缺少实际完成时间" in resp.json()["message"]
    with SessionLocal() as db:
        assert db.scalar(
            select(func.count())
            .select_from(GrowthExecutionEffectReview)
            .where(GrowthExecutionEffectReview.task_id == uuid.UUID(task_id))
        ) == 0
