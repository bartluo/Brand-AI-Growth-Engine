"""P4-M31-R1 修复专项测试：巡检重试策略版本固定与审批自审隔离（真实 PostgreSQL + 真实 FastAPI）。"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.session import SessionLocal, get_db
from app.growth_experiment_monitoring import inspection as inspection_service
from app.growth_experiment_monitoring.anomalies import MonitoringError
from app.main import app
from app.models import (
    GrowthExperimentAnomaly,
    GrowthExperimentHealthCheck,
    GrowthExperimentInspectionRun,
    GrowthExperimentMonitoringPolicyVersion,
    TeamMember,
    UserBrandPermission,
    UserOrgMember,
)
from tests.test_p4_m30_experiment_runtime_monitoring import (
    assert_status,
    balanced_seed,
    create_brand,
    create_experiment,
    error_code,
    override_get_db,
    register,
)

API = "/api/v1/growth-experiment-monitoring/policies"
MONITOR_API = "/api/v1/growth-experiment-monitoring"


@pytest.fixture(scope="module")
def env():
    return {"orgs": {}, "users": {}}


@pytest.fixture(scope="module")
def client(env):
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _join_org(client, env, name: str, role_code: str, org_owner_auth):
    auth, user_id = register(client, env, name)
    org_id = env["orgs"][org_owner_auth["Authorization"].split()[1]]
    with SessionLocal() as db:
        for table in (UserOrgMember, TeamMember):
            for row in db.scalars(
                select(table).where(table.user_id == uuid.UUID(user_id))
            ).all():
                db.delete(row)
        db.flush()
        db.add(UserOrgMember(org_id=org_id, user_id=uuid.UUID(user_id), role_code=role_code))
        db.commit()
    env["orgs"][auth["Authorization"].split()[1]] = org_id
    return auth, user_id


@pytest.fixture(scope="module")
def admin(client, env):
    """A：版本创建者，org_admin。"""
    return register(client, env, "M31R1创建者A")


@pytest.fixture(scope="module")
def submitter(client, env, admin):
    """B：实际提交者，org_admin（具备审批权限）。"""
    return _join_org(client, env, "M31R1提交者B", "org_admin", admin[0])


@pytest.fixture(scope="module")
def approver(client, env, admin):
    """C：独立审批人，org_admin。"""
    return _join_org(client, env, "M31R1审批人C", "org_admin", admin[0])


@pytest.fixture(scope="module")
def editor(client, env, admin):
    """E：仅编辑权限，无审批权限。"""
    return _join_org(client, env, "M31R1编辑者E", "content_editor", admin[0])


def _create_policy(client, auth, brand_id, config=None):
    resp = client.post(
        API,
        headers={**auth, "Idempotency-Key": uuid.uuid4().hex},
        json={"brand_id": str(brand_id), "name": "R1监控策略", "config": config or {}, "change_reason": "创建默认策略"},
    )
    assert_status(resp, 200)
    return resp.json()["policy"]["id"], resp.json()["version"]


def _create_version(client, auth, policy_id, config, reason="调整阈值"):
    resp = client.post(
        f"{API}/{policy_id}/versions",
        headers={**auth, "Idempotency-Key": uuid.uuid4().hex},
        json={"config": config, "change_reason": reason},
    )
    assert_status(resp, 200)
    return resp.json()["version"]


def _act(client, auth, policy_id, version_id, action, body=None):
    return client.post(
        f"{API}/{policy_id}/versions/{version_id}/{action}",
        headers={**auth, "Idempotency-Key": uuid.uuid4().hex},
        json=body if body is not None else {},
    )


def _publish_flow(client, creator, approver_auth, policy_id, version_id):
    assert_status(_act(client, creator, policy_id, version_id, "submit", {"note": "提交审批"}), 200)
    assert_status(_act(client, approver_auth, policy_id, version_id, "approve", {"note": "审批通过"}), 200)
    assert_status(_act(client, approver_auth, policy_id, version_id, "publish", {"note": "发布"}), 200)


def _active_version(brand_id):
    with SessionLocal() as db:
        return db.scalar(
            select(GrowthExperimentMonitoringPolicyVersion).where(
                GrowthExperimentMonitoringPolicyVersion.brand_id == brand_id,
                GrowthExperimentMonitoringPolicyVersion.status == "active",
            )
        )


def _insert_pending_run(brand_id, experiment_id, *, key=None, requested_by="system"):
    now = datetime.now(UTC)
    with SessionLocal() as db:
        run = GrowthExperimentInspectionRun(
            brand_id=brand_id,
            experiment_id=experiment_id,
            requested_by=requested_by,
            status="pending",
            trigger="scheduled",
            slot_at=now,
            idempotency_key=key or f"m31r1-{uuid.uuid4().hex}",
            rule_version="M30-R1",
        )
        db.add(run)
        db.commit()
        return run.id


def _checks_and_anomalies(run_id):
    with SessionLocal() as db:
        checks = list(
            db.scalars(
                select(GrowthExperimentHealthCheck).where(
                    GrowthExperimentHealthCheck.inspection_run_id == run_id
                )
            ).all()
        )
        anomalies = list(
            db.scalars(
                select(GrowthExperimentAnomaly).where(
                    GrowthExperimentAnomaly.last_check_id.in_(
                        select(GrowthExperimentHealthCheck.id).where(
                            GrowthExperimentHealthCheck.inspection_run_id == run_id
                        )
                    )
                )
            ).all()
        )
        return checks, anomalies


# ============================================================
# 问题一：巡检重试不得改变已固定的策略版本
# ============================================================
def test_retry_keeps_originally_pinned_v1_and_new_run_uses_v2(client, admin, approver):
    brand = create_brand(admin[0], "M31R1重试品牌")
    policy_id, v1 = _create_policy(client, admin[0], brand, {"srm_min_assignments": 200})
    _publish_flow(client, admin[0], approver[0], policy_id, v1["id"])
    exp = create_experiment(client, admin[0], brand)
    # 零曝光以产生真实异常证据，便于核对异常上的策略版本
    balanced_seed(uuid.UUID(exp["id"]), brand, per_variant=60, exposure_ratio=0.0)

    run_id = _insert_pending_run(brand, uuid.UUID(exp["id"]), requested_by="system")
    now = datetime.now(UTC)
    with SessionLocal() as db:
        claimed = inspection_service.claim_runs(db, now=now, worker_id="worker-1", run_ids=[run_id])
        assert run_id in claimed
        row = db.get(GrowthExperimentInspectionRun, run_id)
        assert row.attempts == 1
        assert row.worker_id == "worker-1"
        assert row.strategy_id == v1["strategy_id"]
        assert row.strategy_version == 1
        assert row.policy_version_id == uuid.UUID(v1["id"])
        assert row.policy_source == "active"
        token_1 = row.lease_token

    # 发布 v2 后，原任务租约过期由另一个 Worker 重新领取
    v2 = _create_version(client, admin[0], policy_id, {"srm_min_assignments": 500}, "发布 v2")
    _publish_flow(client, admin[0], approver[0], policy_id, v2["id"])
    assert _active_version(brand).id == uuid.UUID(v2["id"])

    with SessionLocal() as db:
        row = db.get(GrowthExperimentInspectionRun, run_id)
        row.lease_expires_at = now - timedelta(seconds=1)
        db.commit()
    with SessionLocal() as db:
        claimed = inspection_service.claim_runs(db, now=now, worker_id="worker-2", run_ids=[run_id])
        assert run_id in claimed
        row = db.get(GrowthExperimentInspectionRun, run_id)
        assert row.attempts == 2
        assert row.worker_id == "worker-2"
        assert row.lease_token != token_1
        assert row.strategy_id == v1["strategy_id"]
        assert row.strategy_version == 1
        assert row.policy_version_id == uuid.UUID(v1["id"])
        assert row.policy_source == "active"
        execution = inspection_service.execute_run(db, run_id, worker_id="worker-2", now=now)
        db.commit()

    policy = execution["result_summary"]["policy"]
    assert policy["strategy_id"] == v1["strategy_id"]
    assert policy["strategy_version"] == 1
    assert policy["policy_version_id"] == v1["id"]
    assert policy["source"] == "active"
    with SessionLocal() as db:
        row = db.get(GrowthExperimentInspectionRun, run_id)
        assert row.strategy_version == 1
        assert row.policy_version_id == uuid.UUID(v1["id"])
    checks, anomalies = _checks_and_anomalies(run_id)
    assert checks and all(c.strategy_id == v1["strategy_id"] and c.strategy_version == 1 for c in checks)
    assert anomalies and all(a.strategy_id == v1["strategy_id"] and a.strategy_version == 1 for a in anomalies)

    # 新建巡检任务使用 v2
    new_run_id = _insert_pending_run(brand, uuid.UUID(exp["id"]), requested_by="system")
    with SessionLocal() as db:
        inspection_service.claim_runs(db, now=now, worker_id="worker-3", run_ids=[new_run_id])
        new_row = db.get(GrowthExperimentInspectionRun, new_run_id)
        assert new_row.strategy_version == 2
        assert new_row.policy_version_id == uuid.UUID(v2["id"])
        assert new_row.policy_source == "active"
        db.commit()


def test_fallback_pinned_on_first_claim_survives_retry_after_policy_publish(client, admin, approver):
    brand = create_brand(admin[0], "M31R1Fallback品牌")
    exp = create_experiment(client, admin[0], brand)
    balanced_seed(uuid.UUID(exp["id"]), brand, per_variant=40, exposure_ratio=0.0)
    run_id = _insert_pending_run(brand, uuid.UUID(exp["id"]), requested_by="system")
    now = datetime.now(UTC)

    with SessionLocal() as db:
        assert run_id in inspection_service.claim_runs(db, now=now, worker_id="worker-1", run_ids=[run_id])
        row = db.get(GrowthExperimentInspectionRun, run_id)
        assert row.attempts == 1
        assert row.policy_source == "fallback_default"
        assert row.strategy_id is None and row.strategy_version is None and row.policy_version_id is None
        token_1 = row.lease_token

    # 首次领取固定 fallback 之后，品牌才发布 active 策略；重试不得改读新策略
    policy_id, v1 = _create_policy(client, admin[0], brand, {"srm_min_assignments": 200})
    _publish_flow(client, admin[0], approver[0], policy_id, v1["id"])
    with SessionLocal() as db:
        row = db.get(GrowthExperimentInspectionRun, run_id)
        row.lease_expires_at = now - timedelta(seconds=1)
        db.commit()
    with SessionLocal() as db:
        assert run_id in inspection_service.claim_runs(db, now=now, worker_id="worker-2", run_ids=[run_id])
        row = db.get(GrowthExperimentInspectionRun, run_id)
        assert row.attempts == 2 and row.worker_id == "worker-2" and row.lease_token != token_1
        assert row.policy_source == "fallback_default"
        assert row.strategy_id is None and row.strategy_version is None and row.policy_version_id is None
        execution = inspection_service.execute_run(db, run_id, worker_id="worker-2", now=now)
        db.commit()

    assert execution["result_summary"]["policy"] == {
        "strategy_id": None,
        "strategy_version": None,
        "policy_version_id": None,
        "source": "fallback_default",
    }
    checks, anomalies = _checks_and_anomalies(run_id)
    assert checks and all(c.strategy_id is None and c.strategy_version is None for c in checks)
    assert anomalies and all(a.strategy_id is None and a.strategy_version is None for a in anomalies)
    assert _active_version(brand).id == uuid.UUID(v1["id"])


def test_pinned_version_unreadable_fails_explicitly_without_silent_fallback(client, admin, approver):
    brand = create_brand(admin[0], "M31R1版本缺失品牌")
    policy_id, v1 = _create_policy(client, admin[0], brand)
    _publish_flow(client, admin[0], approver[0], policy_id, v1["id"])
    other_brand = create_brand(admin[0], "M31R1跨品牌版本")
    other_policy_id, other_v1 = _create_policy(client, admin[0], other_brand)
    _publish_flow(client, admin[0], approver[0], other_policy_id, other_v1["id"])
    exp = create_experiment(client, admin[0], brand)
    balanced_seed(uuid.UUID(exp["id"]), brand, per_variant=40)
    run_id = _insert_pending_run(brand, uuid.UUID(exp["id"]), requested_by="system")
    now = datetime.now(UTC)
    with SessionLocal() as db:
        inspection_service.claim_runs(db, now=now, worker_id="worker-1", run_ids=[run_id])
        row = db.get(GrowthExperimentInspectionRun, run_id)
        # 模拟已固定的版本对当前品牌不可读（FK 有效但品牌不匹配），禁止静默降级
        row.policy_version_id = uuid.UUID(other_v1["id"])
        db.commit()

    with SessionLocal() as db:
        with pytest.raises(MonitoringError) as exc_info:
            inspection_service.execute_run(db, run_id, worker_id="worker-1", now=now)
        assert exc_info.value.code == "PINNED_POLICY_VERSION_MISSING"
    with SessionLocal() as db:
        row = db.get(GrowthExperimentInspectionRun, run_id)
        assert row.status == "failed"
        assert row.error_code == "PINNED_POLICY_VERSION_MISSING"
        assert row.policy_source == "active"
    checks, anomalies = _checks_and_anomalies(run_id)
    assert checks == [] and anomalies == []


# ============================================================
# 问题二：审批必须校验实际提交人，不能自审
# ============================================================
def _pending_version_for_review(client, admin, brand_name, submitter):
    brand = create_brand(admin[0], brand_name)
    policy_id, v1 = _create_policy(client, admin[0], brand, {"srm_min_assignments": 200})
    draft = _create_version(client, admin[0], policy_id, {"srm_min_assignments": 240}, "待审批版本")
    r = _act(client, submitter[0], policy_id, draft["id"], "submit", {"note": "提交审批"})
    assert_status(r, 200)
    submitted = r.json()["version"]
    assert submitted["created_by"] == admin[1]
    assert submitted["submitted_by"] == submitter[1]
    return brand, policy_id, submitted


def test_a_submits_a_cannot_approve(client, admin, approver):
    brand, policy_id, version = _pending_version_for_review(client, admin, "M31R1自审A", admin)
    assert version["submitted_by"] == admin[1]
    r = _act(client, admin[0], policy_id, version["id"], "approve", {"note": "自审"})
    assert_status(r, 403)
    assert error_code(r) == "SELF_APPROVAL_FORBIDDEN"
    r = _act(client, approver[0], policy_id, version["id"], "approve", {"note": "独立审批"})
    assert_status(r, 200)
    assert r.json()["version"]["reviewer_id"] == approver[1]


def test_a_creates_b_submits_b_cannot_approve_or_reject(client, admin, submitter, approver):
    brand, policy_id, version = _pending_version_for_review(
        client, admin, "M31R1自审B", submitter
    )
    assert version["created_by"] == admin[1]
    assert version["submitted_by"] == submitter[1]
    r = _act(client, submitter[0], policy_id, version["id"], "approve", {"note": "提交者自审"})
    assert_status(r, 403)
    assert error_code(r) == "SELF_APPROVAL_FORBIDDEN"
    r = _act(client, submitter[0], policy_id, version["id"], "reject", {"note": "提交者自拒"})
    assert_status(r, 403)
    assert error_code(r) == "SELF_APPROVAL_FORBIDDEN"
    r = _act(client, approver[0], policy_id, version["id"], "approve", {"note": "独立审批"})
    assert_status(r, 200)


def test_a_creates_b_submits_a_cannot_approve_or_reject(client, admin, submitter, approver):
    brand, policy_id, version = _pending_version_for_review(
        client, admin, "M31R1自审A创建者", submitter
    )
    r = _act(client, admin[0], policy_id, version["id"], "approve", {"note": "创建者自审"})
    assert_status(r, 403)
    assert error_code(r) == "SELF_APPROVAL_FORBIDDEN"
    r = _act(client, admin[0], policy_id, version["id"], "reject", {"note": "创建者自拒"})
    assert_status(r, 403)
    assert error_code(r) == "SELF_APPROVAL_FORBIDDEN"
    r = _act(client, approver[0], policy_id, version["id"], "approve", {"note": "独立审批"})
    assert_status(r, 200)


def test_a_creates_b_submits_c_approves_and_publishes(client, admin, submitter, approver):
    brand, policy_id, version = _pending_version_for_review(
        client, admin, "M31R1独立审批", submitter
    )
    r = _act(client, approver[0], policy_id, version["id"], "approve", {"note": "审批通过"})
    assert_status(r, 200)
    approved = r.json()["version"]
    assert approved["created_by"] == admin[1]
    assert approved["submitted_by"] == submitter[1]
    assert approved["reviewer_id"] == approver[1]
    assert approved["review_decision"] == "approved"
    r = _act(client, approver[0], policy_id, version["id"], "publish", {"note": "发布"})
    assert_status(r, 200)
    assert r.json()["version"]["status"] == "active"
    assert _active_version(brand).id == uuid.UUID(version["id"])


def test_unauthorized_approver_and_client_forged_identity_fields_rejected(
    client, admin, submitter, approver, editor
):
    brand, policy_id, version = _pending_version_for_review(
        client, admin, "M31R1权限与伪造", submitter
    )
    # 仅编辑角色绑定该品牌：有品牌访问与编辑权限，但无审批权限
    with SessionLocal() as db:
        db.add(
            UserBrandPermission(
                user_id=uuid.UUID(editor[1]), brand_id=brand, role_code="content_editor"
            )
        )
        db.commit()
    r = _act(client, editor[0], policy_id, version["id"], "approve", {"note": "无权限"})
    assert_status(r, 403)
    assert "monitoring_policy_approve" in r.text or (
        r.json().get("code") == "POLICY_APPROVE_FORBIDDEN"
    )
    with SessionLocal() as db:
        untouched = db.get(GrowthExperimentMonitoringPolicyVersion, uuid.UUID(version["id"]))
        assert untouched.review_decision is None and untouched.reviewer_id is None
    forged = {
        "note": "试图伪造审批身份",
        "reviewer_id": editor[1],
        "created_by": editor[1],
        "submitted_by": editor[1],
        "review_decision": "approved",
    }
    r = _act(client, approver[0], policy_id, version["id"], "approve", forged)
    assert_status(r, 422)
    assert error_code(r) == "VALIDATION_ERROR"
    r = _act(client, approver[0], policy_id, version["id"], "reject", forged)
    assert_status(r, 422)
    assert error_code(r) == "VALIDATION_ERROR"
    r = _act(client, approver[0], policy_id, version["id"], "approve", {"note": "服务端身份审批"})
    assert_status(r, 200)
    assert r.json()["version"]["reviewer_id"] == approver[1]
    assert r.json()["version"]["review_decision"] == "approved"


# ============================================================
# R1 回归：不可变、单 active、回滚审批与只读预览
# ============================================================
def test_r1_regression_immutability_rollback_and_preview_no_side_effects(client, admin, submitter, approver):
    brand = create_brand(admin[0], "M31R1回归品牌")
    policy_id, v1 = _create_policy(client, admin[0], brand)
    _publish_flow(client, admin[0], approver[0], policy_id, v1["id"])
    exp = create_experiment(client, admin[0], brand)
    balanced_seed(uuid.UUID(exp["id"]), brand, per_variant=40)
    with SessionLocal() as db:
        before_runs = db.scalar(select(func.count()).select_from(GrowthExperimentInspectionRun))
        before_anomalies = db.scalar(select(func.count()).select_from(GrowthExperimentAnomaly))

    # 已发布版本不可修改，且每品牌仅一个 active
    r = client.patch(
        f"{API}/{policy_id}/versions/{v1['id']}",
        headers=admin[0],
        json={"change_reason": "试图修改已发布版本"},
    )
    assert_status(r, 409)
    assert error_code(r) == "POLICY_VERSION_IMMUTABLE"

    # 预览不产生真实巡检/异常
    r = client.post(
        f"{API}/{policy_id}/versions/{v1['id']}/preview",
        headers=admin[0],
        json={"window_minutes": 60, "limit": 10},
    )
    assert_status(r, 200)
    assert r.json()["is_simulation"] is True
    assert r.json()["side_effects"] == "none"
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(GrowthExperimentInspectionRun)) == before_runs
        assert db.scalar(select(func.count()).select_from(GrowthExperimentAnomaly)) == before_anomalies

    # 回滚创建新版本，必须审批通过后才能发布
    v2 = _create_version(client, admin[0], policy_id, {"srm_min_assignments": 300}, "v2")
    _publish_flow(client, admin[0], approver[0], policy_id, v2["id"])
    r = client.post(
        f"{API}/{policy_id}/rollback",
        headers={**admin[0], "Idempotency-Key": uuid.uuid4().hex},
        json={"target_version_id": v1["id"], "reason": "回滚到 v1"},
    )
    assert_status(r, 200)
    rollback_version = r.json()["version"]
    assert rollback_version["status"] == "draft"
    assert rollback_version["rollback_to_version_id"] == v1["id"]
    r = _act(client, approver[0], policy_id, rollback_version["id"], "publish", {"note": "未经审批发布"})
    assert_status(r, 409)
    assert error_code(r) == "POLICY_NOT_APPROVED"
    assert_status(_act(client, submitter[0], policy_id, rollback_version["id"], "submit", {"note": "提交回滚"}), 200)
    assert_status(_act(client, approver[0], policy_id, rollback_version["id"], "approve", {"note": "审批回滚"}), 200)
    assert_status(_act(client, approver[0], policy_id, rollback_version["id"], "publish", {"note": "发布回滚"}), 200)
    with SessionLocal() as db:
        active = list(
            db.scalars(
                select(GrowthExperimentMonitoringPolicyVersion).where(
                    GrowthExperimentMonitoringPolicyVersion.brand_id == brand,
                    GrowthExperimentMonitoringPolicyVersion.status == "active",
                )
            ).all()
        )
        assert len(active) == 1 and active[0].id == uuid.UUID(rollback_version["id"])
