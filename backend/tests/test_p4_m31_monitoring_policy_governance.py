"""P4-M31 实验监控规则配置与策略版本治理专项测试（真实 PostgreSQL + 真实 FastAPI）。

覆盖验收门禁 22 项：默认策略、品牌隔离、配置校验、草稿编辑、不可变版本、
审批与发布、并发单 active、回滚审批与审计、M30 巡检策略固定与历史保真、
fallback 行为、定时/手动巡检、幂等租约不退化及 M28/M29 语义不变。
"""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db.session import SessionLocal, get_db
from app.growth_experiment_monitoring import inspection as inspection_service
from app.growth_experiment_monitoring.policy_rules import DEFAULT_CONFIG
from app.main import app
from app.models import (
    GrowthDecision,
    GrowthExecutionPlan,
    GrowthExperimentAnomaly,
    GrowthExperimentHealthCheck,
    GrowthExperimentInspectionRun,
    GrowthExperimentMonitoringPolicy,
    GrowthExperimentMonitoringPolicyAudit,
    GrowthExperimentMonitoringPolicyVersion,
    GrowthExperimentResultSnapshot,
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
    run_inspection,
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


@pytest.fixture(scope="module")
def admin(client, env):
    return register(client, env, "M31治理主账号")


@pytest.fixture(scope="module")
def approver(client, env, admin):
    """同组织另一名 org_admin，具备品牌策略审批权限且非创建者。"""
    auth, user_id = register(client, env, "M31审批人")
    org_id = env["orgs"][admin[0]["Authorization"].split()[1]]
    with SessionLocal() as db:
        exists = db.scalar(
            select(UserOrgMember).where(
                UserOrgMember.user_id == uuid.UUID(user_id), UserOrgMember.org_id == org_id
            )
        )
        if exists is None:
            db.add(UserOrgMember(org_id=org_id, user_id=uuid.UUID(user_id), role_code="org_admin"))
            db.commit()
    env["orgs"][auth["Authorization"].split()[1]] = org_id
    return auth, user_id


@pytest.fixture(scope="module")
def editor(client, env, admin):
    """同组织 content_editor：可编辑但不能审批。"""
    auth, user_id = register(client, env, "M31编辑者")
    org_id = env["orgs"][admin[0]["Authorization"].split()[1]]
    with SessionLocal() as db:
        for table in (UserOrgMember,):
            row = db.scalar(
                select(table).where(table.user_id == uuid.UUID(user_id), table.org_id == org_id)
            )
            if row is not None:
                db.delete(row)
        db.add(UserOrgMember(org_id=org_id, user_id=uuid.UUID(user_id), role_code="content_editor"))
        db.commit()
    return auth, user_id


@pytest.fixture(scope="module")
def brand_a(admin):
    return create_brand(admin[0], "M31品牌A")


@pytest.fixture(scope="module")
def brand_b(admin):
    return create_brand(admin[0], "M31品牌B")


def create_policy(client, auth, brand_id, config=None, name="默认监控策略", key=None):
    resp = client.post(
        API,
        headers={**auth, **({"Idempotency-Key": key} if key else {})},
        json={"brand_id": str(brand_id), "name": name, "config": config or {}, "change_reason": "创建默认策略"},
    )
    assert_status(resp, 200)
    return resp.json()


def create_version(client, auth, policy_id, config, reason="调整阈值", key=None):
    resp = client.post(
        f"{API}/{policy_id}/versions",
        headers={**auth, **({"Idempotency-Key": key} if key else {})},
        json={"config": config, "change_reason": reason},
    )
    assert_status(resp, 200)
    return resp.json()["version"]


def act(client, auth, policy_id, version_id, action, body=None, key=None):
    resp = client.post(
        f"{API}/{policy_id}/versions/{version_id}/{action}",
        headers={**auth, **({"Idempotency-Key": key} if key else {})},
        json=body if body is not None else {},
    )
    return resp


def publish_flow(client, creator, approver_auth, policy_id, version_id, note="审批通过"):
    r = act(client, creator[0], policy_id, version_id, "submit", {"note": "提交审批"})
    assert_status(r, 200)
    r = act(client, approver_auth, policy_id, version_id, "approve", {"note": note})
    assert_status(r, 200)
    r = act(client, approver_auth, policy_id, version_id, "publish", {"note": "发布生效"})
    assert_status(r, 200)
    return r.json()["version"]


def db_active(brand_id):
    with SessionLocal() as db:
        return db.scalar(
            select(GrowthExperimentMonitoringPolicyVersion).where(
                GrowthExperimentMonitoringPolicyVersion.brand_id == brand_id,
                GrowthExperimentMonitoringPolicyVersion.status == "active",
            )
        )


def db_version(version_id):
    with SessionLocal() as db:
        return db.get(GrowthExperimentMonitoringPolicyVersion, uuid.UUID(str(version_id)))


# ============================================================
# 1. 创建品牌默认策略 / 默认配置与 M30 一致
# ============================================================
def test_create_brand_default_policy(client, admin, brand_a):
    result = create_policy(client, admin[0], brand_a, config={}, key="m31-create-default-a")
    policy, version = result["policy"], result["version"]
    assert version["version"] == 1
    assert version["status"] == "draft"
    assert version["config"]["srm_alpha"] == DEFAULT_CONFIG["srm_alpha"]
    assert version["config"]["ratio_deviation_warning"] == DEFAULT_CONFIG["ratio_deviation_warning"]
    assert version["config"]["ingestion_delay_critical_minutes"] == DEFAULT_CONFIG["ingestion_delay_critical_minutes"]
    assert version["config"]["enabled_rules"]["data_collection"] is True
    assert version["config"]["enabled_rules"]["data_integrity"] is True
    # 幂等重放：相同键不产生新策略
    replay = create_policy(client, admin[0], brand_a, config={}, key="m31-create-default-a")
    assert replay["idempotent_replay"] is True
    assert replay["policy"]["id"] == policy["id"]
    with SessionLocal() as db:
        assert db.scalar(
            select(func.count()).select_from(GrowthExperimentMonitoringPolicy).where(
                GrowthExperimentMonitoringPolicy.brand_id == brand_a
            )
        ) == 1


# ============================================================
# 2. 非法配置拒绝 / 阈值范围校验 / 关键完整性保护
# ============================================================
@pytest.mark.parametrize("config", [
    {"srm_alpha": 0},
    {"ratio_deviation_warning": 0.9},
    {"srm_critical_alpha": 0.01},
    {"ratio_deviation_critical": 0.02, "ratio_deviation_warning": 0.05},
    {"freshness_critical_minutes": 10, "freshness_warning_minutes": 60},
    {"ingestion_delay_critical_minutes": 5, "ingestion_delay_warning_minutes": 30},
    {"enabled_rules": {"data_collection": False}},
    {"enabled_rules": {"data_integrity": False}},
    {"severity_mapping": {"COLLECTION_MISSING": "low"}},
    {"severity_mapping": {"SRM_CHI_SQUARE": "medium"}},
    {"unknown_threshold": 1},
    {"severity_mapping": {"NON_EXISTENT": "high"}},
])
def test_invalid_config_rejected(client, admin, brand_a, config):
    r = client.post(f"{API}/validate", headers=admin[0], json={"config": config})
    assert_status(r, 200)
    assert r.json()["valid"] is False
    assert r.json()["errors"]
    # 通过创建新版本验证 API 拒绝非法阈值
    detail = client.get(f"{API}", headers=admin[0], params={"brand_id": str(brand_a)})
    policy_id = detail.json()["items"][0]["id"]
    resp = client.post(
        f"{API}/{policy_id}/versions",
        headers=admin[0],
        json={"config": config, "change_reason": "非法配置"},
    )
    assert_status(resp, 422)
    assert error_code(resp) in ("INVALID_POLICY_CONFIG", "VALIDATION_ERROR")


def test_threshold_range_validation(client, admin):
    for field, value in (("srm_min_assignments", 1), ("srm_min_assignments", 999999), ("window_minutes", 0), ("event_spike_factor", 0.5)):
        r = client.post(f"{API}/validate", headers=admin[0], json={"config": {field: value}})
        assert_status(r, 200)
        assert r.json()["valid"] is False
        assert any(field in e for e in r.json()["errors"])
    r = client.post(f"{API}/validate", headers=admin[0], json={"config": {"srm_alpha": 0.01}})
    assert_status(r, 200)
    assert r.json()["valid"] is True
    assert "srm_alpha" not in r.json()["defaults_applied"]


# ============================================================
# 3. 草稿编辑 / 已发布版本不可修改
# ============================================================
def test_draft_edit_and_immutable_after_publish(client, admin, approver, brand_b):
    created = create_policy(client, admin[0], brand_b, config={"srm_min_assignments": 200})
    policy_id, v1 = created["policy"]["id"], created["version"]
    r = client.patch(
        f"{API}/{policy_id}/versions/{v1['id']}",
        headers=admin[0],
        json={"config": {"srm_min_assignments": 250}, "change_reason": "提高 SRM 最小样本"},
    )
    assert_status(r, 200)
    assert r.json()["version"]["config"]["srm_min_assignments"] == 250
    assert r.json()["version"]["config_hash"] != v1["config_hash"]

    published = publish_flow(client, admin, approver[0], policy_id, v1["id"])
    assert published["status"] == "active"

    r = client.patch(
        f"{API}/{policy_id}/versions/{v1['id']}",
        headers=admin[0],
        json={"config": {"srm_min_assignments": 999}},
    )
    assert_status(r, 409)
    assert error_code(r) == "POLICY_VERSION_IMMUTABLE"

    # 数据库触发器二次保护：直接 SQL 修改已发布配置必须失败
    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringPolicyVersion, uuid.UUID(v1["id"]))
        row.config = {**row.config, "srm_min_assignments": 777}
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# ============================================================
# 4. 提交审批 / 创建者不能自批 / 无权限不能审批
# ============================================================
def test_submit_self_approval_and_permission_gate(client, admin, approver, editor, brand_a):
    detail = client.get(f"{API}", headers=admin[0], params={"brand_id": str(brand_a)})
    policy_id = detail.json()["items"][0]["id"]
    v2 = create_version(client, admin[0], policy_id, {"srm_min_assignments": 210}, "调整样本")

    r = act(client, admin[0], policy_id, v2["id"], "submit", {"note": "提交审批"})
    assert_status(r, 200)
    assert r.json()["version"]["status"] == "pending_review"
    # 重复提交幂等
    r = act(client, admin[0], policy_id, v2["id"], "submit", {"note": "提交审批"})
    assert_status(r, 200)
    assert r.json()["version"]["status"] == "pending_review"

    # 创建者不能审批自己
    r = act(client, admin[0], policy_id, v2["id"], "approve", {"note": "自批"})
    assert_status(r, 403)
    assert error_code(r) == "SELF_APPROVAL_FORBIDDEN"

    # content_editor 无审批权限（且不能通过请求体伪造 reviewer_id）
    r = act(client, editor[0], policy_id, v2["id"], "approve", {"note": "越权审批", "reviewer_id": "someone"})
    assert_status(r, 422)
    assert error_code(r) == "VALIDATION_ERROR"
    r = act(client, editor[0], policy_id, v2["id"], "approve", {"note": "越权审批"})
    assert_status(r, 403)
    r = act(client, editor[0], policy_id, v2["id"], "publish", {})
    assert_status(r, 403)

    # 未经审批不能发布
    r = act(client, approver[0], policy_id, v2["id"], "publish", {})
    assert_status(r, 409)
    assert error_code(r) == "POLICY_NOT_APPROVED"

    # 审批通过（审批意见与时间由服务端记录）
    r = act(client, approver[0], policy_id, v2["id"], "approve", {"note": "人工复核通过"})
    assert_status(r, 200)
    assert r.json()["version"]["review_decision"] == "approved"
    assert r.json()["version"]["reviewer_id"] == approver[1]
    assert r.json()["version"]["reviewed_at"] is not None
    assert r.json()["version"]["review_note"] == "人工复核通过"

    r = act(client, approver[0], policy_id, v2["id"], "publish", {})
    assert_status(r, 200)
    assert r.json()["version"]["status"] == "active"


# ============================================================
# 5. 并发发布不产生两个 active 版本
# ============================================================
def test_concurrent_publish_single_active(client, admin, approver, brand_a):
    detail = client.get(f"{API}", headers=admin[0], params={"brand_id": str(brand_a)})
    policy_id = detail.json()["items"][0]["id"]
    v3 = create_version(client, admin[0], policy_id, {"srm_min_assignments": 220}, "并发发布A")
    v4 = create_version(client, admin[0], policy_id, {"srm_min_assignments": 230}, "并发发布B")
    for v in (v3, v4):
        assert_status(act(client, admin[0], policy_id, v["id"], "submit", {}), 200)
        assert_status(act(client, approver[0], policy_id, v["id"], "approve", {}), 200)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(act, client, approver[0], policy_id, v["id"], "publish", {})
            for v in (v3, v4)
        ]
        results = [f.result() for f in futures]
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count()).select_from(GrowthExperimentMonitoringPolicyVersion).where(
                GrowthExperimentMonitoringPolicyVersion.brand_id == brand_a,
                GrowthExperimentMonitoringPolicyVersion.status == "active",
            )
        )
    assert count == 1


# ============================================================
# 6. 回滚创建新版本、审批与审计
# ============================================================
def test_rollback_new_version_approval_and_audit(client, admin, approver, editor, brand_b):
    detail = client.get(f"{API}", headers=admin[0], params={"brand_id": str(brand_b)})
    policy_id = detail.json()["items"][0]["id"]
    versions = client.get(f"{API}/{policy_id}", headers=admin[0]).json()["versions"]
    v1 = next(v for v in versions if v["version"] == 1)
    active_before = db_active(brand_b)

    r = client.post(
        f"{API}/{policy_id}/rollback",
        headers=admin[0],
        json={"target_version_id": v1["id"], "reason": "新阈值误报增多，回滚"},
    )
    assert_status(r, 200)
    rollback_v = r.json()["version"]
    assert rollback_v["version"] > active_before.version
    assert rollback_v["status"] == "draft"
    assert rollback_v["rollback_to_version_id"] == v1["id"]
    assert rollback_v["rollback_from_version_id"] == str(active_before.id)
    assert rollback_v["config"] == v1["config"]
    assert db_version(v1["id"]).status == "active"  # 历史版本未被修改

    # 回滚仍需人工审批
    r = act(client, approver[0], policy_id, rollback_v["id"], "publish", {})
    assert_status(r, 409)
    assert_status(act(client, admin[0], policy_id, rollback_v["id"], "submit", {}), 200)
    assert_status(act(client, approver[0], policy_id, rollback_v["id"], "approve", {"note": "同意回滚"}), 200)
    assert_status(act(client, approver[0], policy_id, rollback_v["id"], "publish", {}), 200)
    assert db_active(brand_b).id == uuid.UUID(rollback_v["id"])
    assert db_version(active_before.id).status == "archived"

    hist = client.get(f"{API}/{policy_id}/history", headers=admin[0]).json()["items"]
    actions = [h["action"] for h in hist]
    assert "rollback" in actions and "approve" in actions and "publish" in actions
    rollback_audit = next(h for h in hist if h["action"] == "rollback")
    assert rollback_audit["actor"] == admin[1]
    assert rollback_audit["payload"]["target_version_id"] == v1["id"]


# ============================================================
# 7. 只读预览、版本差异与模拟边界
# ============================================================
def test_preview_and_diff_read_only_simulation(client, admin, approver, brand_b):
    detail = client.get(f"{API}", headers=admin[0], params={"brand_id": str(brand_b)})
    policy_id = detail.json()["items"][0]["id"]
    v = create_version(
        client, admin[0], policy_id,
        {"ratio_deviation_warning": 0.001, "severity_mapping": {"INGESTION_DELAY": "critical"}},
        "提高灵敏度用于预览",
    )
    exp = create_experiment(client, admin[0], brand_b)
    balanced_seed(uuid.UUID(exp["id"]), brand_b, per_variant=60)
    # 制造接收延迟，使候选策略的 INGESTION_DELAY 严重程度映射产生差异
    from tests.test_p4_m30_experiment_runtime_monitoring import seed_data, variants_of
    vmap = variants_of(uuid.UUID(exp["id"]))
    now = datetime.now(UTC)
    seed_data(
        uuid.UUID(exp["id"]), brand_b,
        assignments=[("m31-delay-visitor", vmap["对照组"])],
        exposures=[("m31-delay-visitor", vmap["对照组"], now - timedelta(hours=1), now, 1)],
    )
    with SessionLocal() as db:
        runs_before = db.scalar(
            select(func.count()).select_from(GrowthExperimentInspectionRun).where(
                GrowthExperimentInspectionRun.brand_id == brand_b
            )
        )
        anomalies_before = db.scalar(
            select(func.count()).select_from(GrowthExperimentAnomaly).where(
                GrowthExperimentAnomaly.brand_id == brand_b
            )
        )

    r = client.post(f"{API}/{policy_id}/versions/{v['id']}/preview", headers=admin[0], json={})
    assert_status(r, 200)
    preview = r.json()
    assert preview["simulated"] is True and preview["is_simulation"] is True
    assert "模拟" in preview["warning"]
    assert preview["side_effects"] == "none"
    assert preview["config_validation"]["valid"] is True
    assert preview["data_scope"]["brand_id"] == str(brand_b)
    assert str(exp["id"]) in preview["data_scope"]["inspected_experiment_ids"]
    assert preview["affected_experiments"] >= 1

    diff = client.get(f"{API}/{policy_id}/versions/{v['id']}/diff", headers=admin[0])
    assert_status(diff, 200)
    assert any(c["field"] == "ratio_deviation_warning" for c in diff.json()["changes"])

    with SessionLocal() as db:
        assert db.scalar(
            select(func.count()).select_from(GrowthExperimentInspectionRun).where(
                GrowthExperimentInspectionRun.brand_id == brand_b
            )
        ) == runs_before
        assert db.scalar(
            select(func.count()).select_from(GrowthExperimentAnomaly).where(
                GrowthExperimentAnomaly.brand_id == brand_b
            )
        ) == anomalies_before
        assert db.scalar(
            select(func.count()).select_from(GrowthDecision).where(
                GrowthDecision.brand_id == brand_b
            )
        ) == 0
        assert db.scalar(
            select(func.count()).select_from(GrowthExecutionPlan).where(
                GrowthExecutionPlan.brand_id == brand_b
            )
        ) == 0


# ============================================================
# 8. M30 巡检集成：固定策略、历史保真、fallback、定时/手动巡检
# ============================================================
def test_inspection_pins_strategy_and_preserves_history(client, admin, approver, brand_a):
    detail = client.get(f"{API}", headers=admin[0], params={"brand_id": str(brand_a)})
    policy_id = detail.json()["items"][0]["id"]
    active = db_active(brand_a)
    exp = create_experiment(client, admin[0], brand_a)
    balanced_seed(uuid.UUID(exp["id"]), brand_a, per_variant=60)

    # 创建一条处于 running 状态、已固定当前 active 版本的巡检运行
    now = datetime.now(UTC)
    with SessionLocal() as db:
        run = GrowthExperimentInspectionRun(
            brand_id=brand_a,
            experiment_id=uuid.UUID(exp["id"]),
            requested_by=admin[1],
            status="running",
            trigger="scheduled",
            slot_at=now,
            idempotency_key=f"m31-pin-{uuid.uuid4().hex}",
            attempts=1,
            lease_token="m31-pin-test-token",
            worker_id="test-worker",
            lease_expires_at=now + timedelta(minutes=15),
            started_at=now,
            rule_version="M30-R1",
            strategy_id=active.strategy_id,
            strategy_version=active.version,
            policy_version_id=active.id,
            policy_source="active",
        )
        db.add(run)
        db.commit()
        run_id = run.id

    # 巡检执行期间发布新策略，不应影响已开始巡检
    v_new = create_version(client, admin[0], policy_id, {"srm_min_assignments": 300}, "巡检期间发布新版本")
    publish_flow(client, admin, approver[0], policy_id, v_new["id"])
    with SessionLocal() as db:
        execution = inspection_service.execute_run(db, run_id, worker_id="test-worker")
        db.commit()
    assert execution["result_summary"]["policy"]["strategy_id"] == active.strategy_id
    assert execution["result_summary"]["policy"]["strategy_version"] == active.version
    assert execution["result_summary"]["policy"]["source"] == "active"
    assert db_active(brand_a).id == uuid.UUID(v_new["id"])

    with SessionLocal() as db:
        old = db.get(GrowthExperimentInspectionRun, run_id)
        assert old.strategy_version == active.version
        checks = db.scalars(
            select(GrowthExperimentHealthCheck).where(GrowthExperimentHealthCheck.inspection_run_id == run_id)
        ).all()
        assert checks and all(c.strategy_version == active.version for c in checks)
        anomalies = db.scalars(
            select(GrowthExperimentAnomaly).where(
                GrowthExperimentAnomaly.last_check_id.in_(
                    select(GrowthExperimentHealthCheck.id).where(
                        GrowthExperimentHealthCheck.inspection_run_id == run_id
                    )
                )
            )
        ).all()
        assert all(a.strategy_version == active.version for a in anomalies)

    # 新发布的策略不改写历史异常
    with SessionLocal() as db:
        for a in anomalies:
            assert a.strategy_version == active.version


def test_manual_and_scheduled_inspection_use_active_policy(client, admin, approver, brand_a):
    detail = client.get(f"{API}", headers=admin[0], params={"brand_id": str(brand_a)})
    policy_id = detail.json()["items"][0]["id"]
    v_new = create_version(client, admin[0], policy_id, {"srm_min_assignments": 260}, "供巡检使用")
    published = publish_flow(client, admin, approver[0], policy_id, v_new["id"])
    exp = create_experiment(client, admin[0], brand_a)
    balanced_seed(uuid.UUID(exp["id"]), brand_a, per_variant=60)

    result = run_inspection(client, admin[0], brand_a, uuid.UUID(exp["id"]))
    run_id = uuid.UUID(result["id"])
    with SessionLocal() as db:
        row = db.get(GrowthExperimentInspectionRun, run_id)
        assert row.strategy_id == published["strategy_id"]
        assert row.strategy_version == published["version"]
        assert row.policy_version_id == uuid.UUID(published["id"])
        assert row.policy_source == "active"

    # 品牌级定时巡检领取时也解析当前 active 策略
    with SessionLocal() as db:
        due = GrowthExperimentInspectionRun(
            brand_id=brand_a,
            experiment_id=uuid.UUID(exp["id"]),
            requested_by="system",
            status="pending",
            trigger="scheduled",
            slot_at=datetime.now(UTC),
            idempotency_key=f"m31-sched-{uuid.uuid4().hex}",
            rule_version="M30-R1",
        )
        db.add(due)
        db.commit()
        due_id = due.id
        claimed = inspection_service.claim_runs(db, limit=50, run_ids=[due_id])
        assert due_id in claimed
        claimed_row = db.get(GrowthExperimentInspectionRun, due_id)
        assert claimed_row.strategy_id == published["strategy_id"]
        assert claimed_row.strategy_version == published["version"]
        assert claimed_row.policy_source == "active"
        assert claimed_row.lease_token
        db.rollback()


def test_fallback_without_active_policy(client, admin, brand_b):
    # 品牌 B 有 active 策略，因此新建独立无策略品牌
    no_policy_brand = create_brand(admin[0], "M31无策略品牌")
    exp = create_experiment(client, admin[0], no_policy_brand)
    balanced_seed(uuid.UUID(exp["id"]), no_policy_brand, per_variant=30)
    result = run_inspection(client, admin[0], no_policy_brand, uuid.UUID(exp["id"]))
    with SessionLocal() as db:
        row = db.get(GrowthExperimentInspectionRun, uuid.UUID(result["id"]))
        assert row.policy_source == "fallback_default"
        assert row.strategy_id is None and row.strategy_version is None
        assert row.policy_version_id is None
    health = client.get(
        f"{MONITOR_API}/experiments/{exp['id']}/health", headers=admin[0]
    )
    assert_status(health, 200)
    assert health.json()["active_strategy"]["source"] == "fallback_default"
    assert health.json()["rule_version"] == "M30-R1"


# ============================================================
# 9. 品牌隔离、跨品牌拒绝与边界不变量
# ============================================================
def test_brand_isolation_and_cross_brand_denial(client, admin, approver, editor, brand_a, brand_b):
    other_auth, _ = register(client, {"orgs": {}, "users": {}}, "M31外部用户")
    list_a = client.get(f"{API}", headers=admin[0], params={"brand_id": str(brand_a)}).json()
    list_b = client.get(f"{API}", headers=admin[0], params={"brand_id": str(brand_b)}).json()
    assert list_a["active_version"]["strategy_id"] != list_b["active_version"]["strategy_id"]

    policy_a = list_a["items"][0]["id"]
    version_a = list_a["active_version"]["id"]
    assert_status(client.get(f"{API}/{policy_a}", headers=other_auth), 403)
    assert_status(client.get(f"{API}/{policy_a}/history", headers=other_auth), 403)
    assert_status(client.post(f"{API}/{policy_a}/versions", headers=other_auth, json={"config": {}, "change_reason": "越权"}), 403)
    assert_status(act(client, other_auth, policy_a, version_a, "approve", {}), 403)
    assert_status(act(client, other_auth, policy_a, version_a, "publish", {}), 403)
    assert_status(client.post(f"{API}/{policy_a}/rollback", headers=other_auth, json={"target_version_id": version_a, "reason": "越权"}), 403)
    assert_status(client.post(f"{API}/{policy_a}/versions/{version_a}/preview", headers=other_auth, json={}), 403)
    assert_status(client.get(f"{API}/{policy_a}/versions/{version_a}/diff", headers=other_auth), 403)

    # 跨品牌版本 ID 混用被拒绝
    policy_b = list_b["items"][0]["id"]
    assert_status(
        client.patch(f"{API}/{policy_b}/versions/{version_a}", headers=admin[0], json={"change_reason": "跨品牌"}),
        404,
    )


def test_idempotency_audit_and_boundary_invariants(client, admin, approver, editor, brand_a):
    detail = client.get(f"{API}", headers=admin[0], params={"brand_id": str(brand_a)})
    policy_id = detail.json()["items"][0]["id"]
    key = f"m31-idempotent-{uuid.uuid4().hex}"
    body = {"config": {"srm_min_assignments": 275}, "change_reason": "幂等测试"}
    r1 = client.post(f"{API}/{policy_id}/versions", headers={**admin[0], "Idempotency-Key": key}, json=body)
    r2 = client.post(f"{API}/{policy_id}/versions", headers={**admin[0], "Idempotency-Key": key}, json=body)
    assert_status(r1, 200) and assert_status(r2, 200)
    assert r1.json()["version"]["id"] == r2.json()["version"]["id"]
    assert r2.json()["idempotent_replay"] is True
    r3 = client.post(
        f"{API}/{policy_id}/versions",
        headers={**admin[0], "Idempotency-Key": key},
        json={"config": {"srm_min_assignments": 290}, "change_reason": "不同请求"},
    )
    assert_status(r3, 409)
    assert error_code(r3) == "IDEMPOTENCY_KEY_CONFLICT"

    # 全部策略操作写入审计，操作者来自服务端 AuthContext
    history = client.get(f"{API}/{policy_id}/history", headers=admin[0]).json()["items"]
    assert history and all(h["actor"] in (admin[1], approver[1]) for h in history)
    assert all(h["brand_id"] == str(brand_a) for h in history)
    with SessionLocal() as db:
        assert db.scalar(
            select(func.count()).select_from(GrowthExperimentMonitoringPolicyAudit).where(
                GrowthExperimentMonitoringPolicyAudit.brand_id == brand_a
            )
        ) == len(history)

    # 配置不能把无曝光/零转化/未验证/样本不足混为同一状态（M30 语义保持）
    from app.growth_experiment_monitoring.metrics import compute_monitoring_metrics
    from app.models import GrowthExperiment
    exp = create_experiment(client, admin[0], brand_a)
    with SessionLocal() as db:
        metrics = compute_monitoring_metrics(db, db.get(GrowthExperiment, uuid.UUID(exp["id"])))
        assert metrics["conversion"]["state"] == "missing_collection"
    from app.growth_experiment_monitoring.rules import definitions
    distinct_states = ("observed", "unverified", "no_exposure", "missing_collection")
    ts = datetime.now(UTC)
    assert all(state in definitions(ts, ts)["conversion_state"] for state in distinct_states)
    # M28/M29 边界：策略操作未创建决策快照或执行计划
    with SessionLocal() as db:
        assert db.scalar(
            select(func.count()).select_from(GrowthExperimentResultSnapshot).where(
                GrowthExperimentResultSnapshot.brand_id == brand_a
            )
        ) == 0
