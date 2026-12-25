"""P4-M33 治理建议实施追踪与效果复验真实 PostgreSQL + FastAPI 测试。

覆盖：accepted 建议门槛、跨品牌隔离、M31 版本存在性/品牌归属/发布审计校验、
窗口边界与 insufficient_data、cohort 可比性、误报分母、不可变快照、重复复验、
更正历史、职责分离、身份不可伪造、幂等并发、并发审核、审计失败回滚、
M31 语义不变与 M28-M32 关键回归。
"""
from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.session import SessionLocal, get_db
from app.growth_experiment_monitoring import implementation_tracking as tracking_service
from app.main import app
from app.models import (
    GrowthExperiment,
    GrowthExperimentAnomaly,
    GrowthExperimentInspectionRun,
    GrowthExperimentMonitoringGovernanceFeedback,
    GrowthExperimentMonitoringGovernanceImplementation,
    GrowthExperimentMonitoringGovernanceImplementationAudit,
    GrowthExperimentMonitoringGovernanceRecommendation,
    GrowthExperimentMonitoringGovernanceRecommendationReview,
    GrowthExperimentMonitoringGovernanceVerification,
    GrowthExperimentMonitoringGovernanceVerificationReview,
    GrowthExperimentMonitoringPolicy,
    GrowthExperimentMonitoringPolicyAudit,
    GrowthExperimentMonitoringPolicyVersion,
    GrowthExperimentVariant,
    UserBrandPermission,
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
from tests.test_p4_m32_monitoring_governance_effectiveness import (
    _idem,
    _join_org,
    _publish_version,
    _seed_anomaly,
    _seed_run,
    NOW,
    START,
    API as GOVERNANCE_API,
    MONITOR_API,
    POLICY_API,
)

API = "/api/v1/growth-experiment-monitoring/implementation-verification"
EFF = NOW - timedelta(days=3, hours=12)
BEFORE_START = START
BEFORE_END = EFF - timedelta(minutes=1)
AFTER_START = EFF + timedelta(minutes=1)
AFTER_END = NOW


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
    return register(client, env, "M33创建者A")


@pytest.fixture(scope="module")
def approver(client, env, admin):
    return _join_org(client, env, "M33审批人C", "org_admin", admin[0])


@pytest.fixture(scope="module")
def editor(client, env, admin):
    return _join_org(client, env, "M33编辑者E", "content_editor", admin[0])


@pytest.fixture(scope="module")
def reviewer(client, env, admin):
    return _join_org(client, env, "M33复核人R", "org_admin", admin[0])


@pytest.fixture(scope="module")
def viewer(client, env, admin):
    return _join_org(client, env, "M33只读者V", "viewer", admin[0])


@pytest.fixture(scope="module")
def creator_approver(client, env, admin):
    return _join_org(client, env, "M33创建审批者CA", "org_admin", admin[0])


@pytest.fixture(scope="module")
def executor_approver(client, env, admin):
    return _join_org(client, env, "M33复验审批者EA", "org_admin", admin[0])


@pytest.fixture(scope="module")
def outsider(client, env):
    return register(client, env, "M33外部组织用户")


def _new_brand(admin, approver, editor, reviewer, viewer, label="M33品牌", *, creator_approver=None, executor_approver=None):
    brand_id = create_brand(admin[0], f"{label}-{uuid.uuid4().hex[:8]}")
    pairs_input = [
        (admin[1], "owner"),
        (approver[1], "admin"),
        (editor[1], "content_editor"),
        (reviewer[1], "admin"),
        (viewer[1], "viewer"),
    ]
    if creator_approver is not None:
        pairs_input.append((creator_approver[1], "admin"))
    if executor_approver is not None:
        pairs_input.append((executor_approver[1], "admin"))
    pairs: dict[str, str] = {}
    for user_id, role_code in pairs_input:
        pairs.setdefault(user_id, role_code)
    with SessionLocal() as db:
        for user_id, role_code in pairs.items():
            db.add(UserBrandPermission(brand_id=brand_id, user_id=uuid.UUID(user_id), role_code=role_code))
        db.commit()
    return brand_id


@pytest.fixture
def brand(admin, approver, editor, reviewer, viewer, creator_approver, executor_approver):
    return _new_brand(admin, approver, editor, reviewer, viewer, creator_approver=creator_approver, executor_approver=executor_approver)


def _headers(auth) -> dict[str, str]:
    return dict(auth)


def _assert_code(resp, status: int, code: str):
    assert_status(resp, status)
    body = resp.json()
    actual = body.get("code") if isinstance(body, dict) else ""
    assert actual == code, f"expected {code}, got {body}"


def _create_recommendation(brand_id, *, status="accepted", strategy_id="strategy-m33", version=1) -> uuid.UUID:
    rec_id = uuid.uuid4()
    with SessionLocal() as db:
        db.add(
            GrowthExperimentMonitoringGovernanceRecommendation(
                id=rec_id,
                brand_id=brand_id,
                recommendation_type="high_false_positive",
                strategy_id=strategy_id,
                strategy_version=version,
                anomaly_type="exposure",
                title="M33实施追踪测试建议",
                rationale="人工接受用于 M33 实施追踪",
                evidence={"source": "m33-test"},
                data_sufficiency="limited",
                risks_and_limits="观察性证据",
                status=status,
                evidence_fingerprint=f"m33-{uuid.uuid4().hex}",
                created_by="admin",
            )
        )
        db.commit()
    return rec_id


def _create_implementation(client, auth, brand_id, rec_id, code=None) -> dict:
    resp = client.post(
        f"{API}/implementations",
        headers={**_headers(auth), "Idempotency-Key": _idem()},
        json={
            "brand_id": str(brand_id),
            "recommendation_id": str(rec_id),
            "implementation_code": code or f"IMPL-{uuid.uuid4().hex[:10]}",
            "description": "按 M31 既有流程发布新版本并复验",
        },
    )
    assert_status(resp, 200)
    return resp.json()


def _seed_feedback(brand_id, anomaly_id, experiment_id, feedback_type, created_at) -> uuid.UUID:
    fid = uuid.uuid4()
    with SessionLocal() as db:
        db.add(
            GrowthExperimentMonitoringGovernanceFeedback(
                id=fid,
                brand_id=brand_id,
                anomaly_id=anomaly_id,
                experiment_id=experiment_id,
                feedback_type=feedback_type,
                note="m33 test feedback",
                actor="reviewer",
                payload={},
                idempotency_key=f"m33-fb-{uuid.uuid4().hex}",
                created_at=created_at,
            )
        )
        db.commit()
    return fid


def _seed_experiments(brand_id, count=2):
    ids = []
    with SessionLocal() as db:
        for i in range(count):
            exp = GrowthExperiment(
                brand_id=brand_id,
                name=f"M33实验{i}-{uuid.uuid4().hex[:6]}",
                status="running",
                salt=f"m33-{uuid.uuid4().hex}",
                created_by="admin",
            )
            db.add(exp)
            db.flush()
            db.add(GrowthExperimentVariant(experiment_id=exp.id, brand_id=brand_id, name="control", traffic_weight=50, is_control=True))
            db.add(GrowthExperimentVariant(experiment_id=exp.id, brand_id=brand_id, name="treatment", traffic_weight=50, is_control=False))
            ids.append(exp.id)
        db.commit()
    return ids


def _create_policy(client, creator, brand_id):
    resp = client.post(
        POLICY_API,
        headers={**_headers(creator), "Idempotency-Key": _idem()},
        json={"brand_id": str(brand_id), "name": "M33监控策略", "config": {}, "change_reason": "创建初始版本"},
    )
    assert_status(resp, 200)
    return resp.json()["policy"]["id"], resp.json()["version"]


def _publish_v1(client, creator, approver_auth, policy_id, v1):
    for action, who, body in (
        ("submit", creator, {"note": "提交 v1"}),
        ("approve", approver_auth, {"note": "审批 v1"}),
        ("publish", approver_auth, {"note": "发布 v1", "effective_from": (START - timedelta(hours=1)).isoformat()}),
    ):
        resp = client.post(
            f"{POLICY_API}/{policy_id}/versions/{v1['id']}/{action}",
            headers={**_headers(who), "Idempotency-Key": _idem()},
            json=body,
        )
        assert_status(resp, 200)
    detail = client.get(f"{POLICY_API}/{policy_id}", headers=_headers(creator))
    assert_status(detail, 200)
    return detail.json()["active_version"]


def _link(client, auth, impl_id, policy_id, before, after, effective_from=None):
    return client.post(
        f"{API}/implementations/{impl_id}/policy-link",
        headers={**_headers(auth), "Idempotency-Key": _idem()},
        json={
            "policy_id": str(policy_id),
            "before_policy_version_id": str(before["id"]),
            "after_policy_version_id": str(after["id"]),
            "effective_from": effective_from.isoformat() if effective_from else None,
            "note": "只读关联 M31 已发布版本",
        },
    )


def _transition(client, auth, impl_id, status):
    return client.post(
        f"{API}/implementations/{impl_id}/status",
        headers={**_headers(auth), "Idempotency-Key": _idem()},
        json={"status": status, "note": f"人工转为 {status}"},
    )


def _verify(client, auth, impl_id, *, before_start=BEFORE_START, before_end=BEFORE_END, after_start=AFTER_START, after_end=AFTER_END, anomaly_type=None, key=None):
    return client.post(
        f"{API}/implementations/{impl_id}/verifications",
        headers={**_headers(auth), "Idempotency-Key": key or _idem()},
        json={
            "before_window_start": before_start.isoformat(),
            "before_window_end": before_end.isoformat(),
            "after_window_start": after_start.isoformat(),
            "after_window_end": after_end.isoformat(),
            "anomaly_type": anomaly_type,
        },
    )


def _seed_comparable_data(brand_id, exps, strategy_id, after_version, *, before_runs=4, after_runs=4):
    for i in range(before_runs):
        _seed_run(
            brand_id, exps[i % len(exps)],
            created_at=BEFORE_START + timedelta(hours=2 + i),
            status="failed" if i == 0 else "succeeded",
            strategy_id=strategy_id, strategy_version=1,
        )
    for i in range(after_runs):
        _seed_run(
            brand_id, exps[i % len(exps)],
            created_at=AFTER_START + timedelta(hours=2 + i),
            status="succeeded",
            strategy_id=strategy_id, strategy_version=after_version,
        )
    high = _seed_anomaly(
        brand_id, exps[0], severity="high", anomaly_type="exposure",
        first_detected_at=BEFORE_START + timedelta(hours=3),
        status="resolved", resolved_at=BEFORE_START + timedelta(hours=4),
        strategy_id=strategy_id, strategy_version=1,
    )
    low = _seed_anomaly(
        brand_id, exps[1 % len(exps)], severity="low", anomaly_type="exposure",
        first_detected_at=BEFORE_START + timedelta(hours=5),
        status="resolved", resolved_at=BEFORE_START + timedelta(hours=6),
        strategy_id=strategy_id, strategy_version=1,
    )
    _seed_feedback(brand_id, high, exps[0], "false_positive", BEFORE_START + timedelta(hours=3, minutes=10))
    _seed_feedback(brand_id, low, exps[1 % len(exps)], "confirmed", BEFORE_START + timedelta(hours=5, minutes=10))
    after_low = _seed_anomaly(
        brand_id, exps[0], severity="low", anomaly_type="exposure",
        first_detected_at=AFTER_START + timedelta(hours=3),
        status="resolved", resolved_at=AFTER_START + timedelta(hours=4),
        strategy_id=strategy_id, strategy_version=after_version,
    )
    _seed_feedback(brand_id, after_low, exps[0], "confirmed", AFTER_START + timedelta(hours=3, minutes=10))


def _setup_ready_implementation(client, creator, approver_auth, brand_id, *, seed_data=True, experiments=None, before_runs=4, after_runs=4):
    rec_id = _create_recommendation(brand_id)
    policy_id, v1 = _create_policy(client, creator, brand_id)
    _publish_v1(client, creator, approver_auth, policy_id, v1)
    v2 = _publish_version(client, creator, approver_auth, policy_id, v1["id"], v1["config"], effective_from=EFF)
    impl = _create_implementation(client, creator, brand_id, rec_id)
    assert_status(_link(client, creator, impl["id"], policy_id, v1, v2), 200)
    assert_status(_transition(client, creator, impl["id"], "awaiting_verification"), 200)
    if seed_data:
        exps = experiments or _seed_experiments(brand_id, 2)
        _seed_comparable_data(brand_id, exps, v1["strategy_id"], v2["version"], before_runs=before_runs, after_runs=after_runs)
    return {"recommendation_id": rec_id, "policy_id": policy_id, "v1": v1, "v2": v2, "implementation": impl}


def test_only_accepted_recommendation_can_create_implementation(client, admin, brand):
    pending = _create_recommendation(brand, status="pending_review")
    rejected = _create_recommendation(brand, status="rejected")
    accepted = _create_recommendation(brand, status="accepted")
    for rec_id in (pending, rejected):
        resp = client.post(
            f"{API}/implementations",
            headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
            json={"brand_id": str(brand), "recommendation_id": str(rec_id), "implementation_code": f"IMPL-{uuid.uuid4().hex[:8]}", "description": "测试拒绝"},
        )
        _assert_code(resp, 400, "RECOMMENDATION_NOT_ACCEPTED")
    ok = _create_implementation(client, admin[0], brand, accepted)
    assert ok["status"] == "planned"
    assert ok["evidence_status"] == "incomplete"
    assert ok["owner_actor"] == ok["created_by"]
    forged = client.post(
        f"{API}/implementations",
        headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
        json={"brand_id": str(brand), "recommendation_id": str(accepted), "implementation_code": f"IMPL-{uuid.uuid4().hex[:8]}", "description": "伪造实施人", "owner_actor": "someone-else"},
    )
    assert_status(forged, 422)


def test_cross_brand_implementation_access_denied(client, admin, approver, outsider, brand):
    other_brand = _new_brand(admin, approver, admin, approver, admin, "M33其他品牌")
    impl = _create_implementation(client, admin[0], brand, _create_recommendation(brand))
    outsider_hdrs = _headers(outsider[0])
    for url in (f"{API}/implementations/{impl['id']}", f"{API}/implementations/{impl['id']}/evidence-check", f"{API}/implementations/{impl['id']}/history"):
        assert_status(client.get(url, headers=outsider_hdrs), 403)
    assert_status(client.get(f"{API}/implementations?brand_id={brand}", headers=outsider_hdrs), 403)
    # 另一个品牌的管理员也不能读取该实施记录
    with SessionLocal() as db:
        assert not list(db.scalars(select(GrowthExperimentMonitoringGovernanceImplementation).where(
            GrowthExperimentMonitoringGovernanceImplementation.brand_id == other_brand
        )).all())


def test_nonexistent_and_cross_brand_policy_version_link_rejected(client, admin, approver, brand):
    impl = _create_implementation(client, admin[0], brand, _create_recommendation(brand))
    policy_id, v1 = _create_policy(client, admin[0], brand)
    _publish_v1(client, admin[0], approver[0], policy_id, v1)
    other_brand = _new_brand(admin, approver, admin, approver, admin, "M33策略他牌")
    other_policy, other_v1 = _create_policy(client, admin[0], other_brand)
    _publish_v1(client, admin[0], approver[0], other_policy, other_v1)
    missing = _link(client, admin[0], impl["id"], policy_id, v1, {"id": str(uuid.uuid4())})
    _assert_code(missing, 400, "AFTER_POLICY_VERSION_NOT_FOUND")
    cross = _link(client, admin[0], impl["id"], other_policy, other_v1, other_v1)
    assert_status(cross, 400)
    assert error_code(cross) in ("CROSS_BRAND_POLICY_VERSION", "AFTER_VERSION_CROSS_POLICY_OR_BRAND", "POLICY_VERSION_NOT_PUBLISHED", "INVALID_VERSION_SEQUENCE")
    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl["id"]))
        assert row.status == "planned" and row.after_policy_version_id is None


def test_unpublished_policy_version_cannot_be_evidence(client, admin, approver, brand):
    impl = _create_implementation(client, admin[0], brand, _create_recommendation(brand))
    policy_id, v1 = _create_policy(client, admin[0], brand)
    _publish_v1(client, admin[0], approver[0], policy_id, v1)
    draft_resp = client.post(
        f"{POLICY_API}/{policy_id}/versions",
        headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
        json={"config": {}, "change_reason": "未发布草稿"},
    )
    assert_status(draft_resp, 200)
    draft = draft_resp.json()["version"]
    _assert_code(_link(client, admin[0], impl["id"], policy_id, v1, draft), 400, "POLICY_VERSION_NOT_PUBLISHED")
    assert_status(client.post(f"{POLICY_API}/{policy_id}/versions/{draft['id']}/submit", headers={**_headers(admin[0]), "Idempotency-Key": _idem()}, json={"note": "提交"}), 200)
    assert_status(client.post(f"{POLICY_API}/{policy_id}/versions/{draft['id']}/approve", headers={**_headers(approver[0]), "Idempotency-Key": _idem()}, json={"note": "审批"}), 200)
    _assert_code(_link(client, admin[0], impl["id"], policy_id, v1, draft), 400, "POLICY_VERSION_NOT_PUBLISHED")


def test_normal_m31_published_version_links_correctly(client, admin, approver, viewer, brand):
    rec_id = _create_recommendation(brand)
    policy_id, v1 = _create_policy(client, admin[0], brand)
    _publish_v1(client, admin[0], approver[0], policy_id, v1)
    v2 = _publish_version(client, admin[0], approver[0], policy_id, v1["id"], v1["config"], effective_from=EFF)
    impl = _create_implementation(client, admin[0], brand, rec_id)
    resp = _link(client, admin[0], impl["id"], policy_id, v1, v2)
    assert_status(resp, 200)
    body = resp.json()
    assert body["status"] == "awaiting_policy_release"
    assert body["evidence_status"] == "complete"
    assert body["before_version"] == 1 and body["after_version"] == 2
    assert body["publish_audit_id"] is not None
    check = client.get(f"{API}/implementations/{impl['id']}/evidence-check", headers=_headers(viewer[0]))
    assert_status(check, 200)
    assert check.json()["evidence_complete"] is True
    assert all(check.json()["checks"].values())
    with SessionLocal() as db:
        audit = db.get(GrowthExperimentMonitoringPolicyAudit, uuid.UUID(body["publish_audit_id"]))
        assert audit is not None and audit.action == "publish"
        assert str(audit.version_id) == v2["id"]
        assert audit.payload["effective_from"] == EFF.isoformat()
        assert audit.payload["previous_version_id"] == v1["id"]
        assert db.get(GrowthExperimentMonitoringPolicyVersion, uuid.UUID(v2["id"])).status == "active"
        assert db.get(GrowthExperimentMonitoringGovernanceRecommendation, rec_id).status == "accepted"
    _assert_code(_transition(client, admin[0], impl["id"], "verified"), 400, "INVALID_IMPLEMENTATION_TRANSITION")


def test_window_boundaries_effective_from_enforced(client, admin, approver, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand, seed_data=False)
    impl_id = ctx["implementation"]["id"]
    _assert_code(_verify(client, admin[0], impl_id, before_end=EFF + timedelta(minutes=1)), 400, "INVALID_VERIFICATION_WINDOW")
    _assert_code(_verify(client, admin[0], impl_id, after_start=EFF - timedelta(minutes=1)), 400, "INVALID_VERIFICATION_WINDOW")
    exps = _seed_experiments(brand, 2)
    _seed_comparable_data(brand, exps, ctx["v1"]["strategy_id"], ctx["v2"]["version"])
    ok = _verify(client, admin[0], impl_id, before_end=EFF, after_start=EFF)
    assert_status(ok, 200)
    assert ok.json()["data_scope"]["boundary_comparable"] is True
    assert ok.json()["comparison_status"] == "comparable_observational"
    assert ok.json()["conclusion"] == "observed_improvement"


def test_insufficient_data_when_samples_not_comparable(client, admin, approver, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand, seed_data=False)
    exps = _seed_experiments(brand, 2)
    for i in range(4):
        _seed_run(brand, exps[i % 2], created_at=BEFORE_START + timedelta(hours=2 + i), status="succeeded", strategy_id=ctx["v1"]["strategy_id"], strategy_version=1)
    resp = _verify(client, admin[0], ctx["implementation"]["id"])
    assert_status(resp, 200)
    body = resp.json()
    assert body["conclusion"] == "insufficient_data"
    assert body["data_sufficiency"] == "insufficient_data"
    assert body["comparison_status"] == "insufficient_data"
    assert "INSUFFICIENT_TERMINAL_INSPECTION_SAMPLES" in body["missing_evidence"]
    assert body["is_final_conclusion"] is False
    assert body["numerator_denominator"]["inspection_failure_rate"]["after"]["value"] is None


def test_cohort_insufficient_no_effectiveness_conclusion(client, admin, approver, brand):
    before_exps = _seed_experiments(brand, 2)
    after_exps = _seed_experiments(brand, 2)
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand, seed_data=False, experiments=before_exps)
    for i in range(4):
        _seed_run(brand, before_exps[i % 2], created_at=BEFORE_START + timedelta(hours=2 + i), status="succeeded", strategy_id=ctx["v1"]["strategy_id"], strategy_version=1)
        _seed_run(brand, after_exps[i % 2], created_at=AFTER_START + timedelta(hours=2 + i), status="succeeded", strategy_id=ctx["v1"]["strategy_id"], strategy_version=2)
    resp = _verify(client, admin[0], ctx["implementation"]["id"])
    assert_status(resp, 200)
    body = resp.json()
    assert body["cohort_info"]["jaccard_overlap"] == 0
    assert body["cohort_info"]["cohort_comparable"] is False
    assert body["conclusion"] == "insufficient_data"
    assert "INSUFFICIENT_COHORT_OVERLAP" in body["missing_evidence"]


def test_unfed_anomalies_excluded_from_false_positive_denominator(client, admin, approver, brand):
    exps = _seed_experiments(brand, 2)
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand, seed_data=False, experiments=exps)
    sid = ctx["v1"]["strategy_id"]
    for i in range(4):
        _seed_run(brand, exps[i % 2], created_at=BEFORE_START + timedelta(hours=2 + i), status="succeeded", strategy_id=sid, strategy_version=1)
        _seed_run(brand, exps[i % 2], created_at=AFTER_START + timedelta(hours=2 + i), status="succeeded", strategy_id=sid, strategy_version=2)
    for i in range(5):
        aid = _seed_anomaly(brand, exps[i % 2], severity="low", anomaly_type="exposure", first_detected_at=BEFORE_START + timedelta(hours=3 + i), strategy_id=sid, strategy_version=1)
        if i < 2:
            _seed_feedback(brand, aid, exps[i % 2], "false_positive" if i == 0 else "confirmed", BEFORE_START + timedelta(hours=4 + i))
    resp = _verify(client, admin[0], ctx["implementation"]["id"])
    assert_status(resp, 200)
    body = resp.json()
    nd = body["numerator_denominator"]["false_positive_ratio"]["before"]
    assert nd["numerator"] == 1 and nd["denominator"] == 2 and nd["value"] == 0.5
    assert body["sample_sizes"]["before"]["excluded_unfed_anomalies"] == 3
    assert body["conclusion"] != "observed_improvement"
    assert body["comparison_status"] == "limited_observational"


def test_verification_snapshot_immutable_under_later_data_changes(client, admin, approver, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    first = _verify(client, admin[0], ctx["implementation"]["id"])
    assert_status(first, 200)
    snapshot = first.json()
    exps = _seed_experiments(brand, 2)
    for i in range(5):
        _seed_run(brand, exps[i % 2], created_at=AFTER_START + timedelta(hours=10 + i), status="failed", strategy_id=ctx["v1"]["strategy_id"], strategy_version=ctx["v2"]["version"])
    again = client.get(f"{API}/verifications/{snapshot['id']}", headers=_headers(admin[0]))
    assert_status(again, 200)
    current = again.json()
    assert current["evidence_hash"] == snapshot["evidence_hash"]
    assert current["metrics"] == snapshot["metrics"]
    assert current["sample_sizes"] == snapshot["sample_sizes"]
    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringGovernanceVerification, uuid.UUID(snapshot["id"]))
        row.conclusion = "observed_regression"
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        with pytest.raises(IntegrityError):
            db.delete(row)
            db.flush()
        db.rollback()


def test_repeat_verification_creates_new_snapshot(client, admin, approver, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    impl_id = ctx["implementation"]["id"]
    first = _verify(client, admin[0], impl_id, key=_idem())
    second = _verify(client, admin[0], impl_id, key=_idem())
    assert_status(first, 200)
    assert_status(second, 200)
    assert first.json()["id"] != second.json()["id"]
    history = client.get(f"{API}/implementations/{impl_id}/verifications", headers=_headers(admin[0]))
    assert_status(history, 200)
    assert history.json()["total"] == 2
    assert {item["id"] for item in history.json()["items"]} == {first.json()["id"], second.json()["id"]}
    assert _verify(client, admin[0], impl_id, key="m33-repeat-same-key").json()["idempotent_replay"] is False
    assert _verify(client, admin[0], impl_id, key="m33-repeat-same-key").json()["idempotent_replay"] is True


def test_implementation_correction_preserves_history(client, admin, approver, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    impl_id = ctx["implementation"]["id"]
    before_detail = client.get(f"{API}/implementations/{impl_id}", headers=_headers(admin[0])).json()
    resp = client.post(
        f"{API}/implementations/{impl_id}/corrections",
        headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
        json={"note": "人工补充说明更正"},
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "awaiting_verification"
    assert resp.json()["evidence_status"] == "complete"
    after_detail = client.get(f"{API}/implementations/{impl_id}", headers=_headers(admin[0])).json()
    assert len(after_detail["audit_history"]) == len(before_detail["audit_history"]) + 1
    assert after_detail["audit_history"][-1]["action"] == "correction"
    assert after_detail["description"] == before_detail["description"]
    assert after_detail["after_policy_version_id"] == before_detail["after_policy_version_id"]
    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl_id))
        row.description = "静默篡改"
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_human_review_separation_of_duties_and_non_binding(client, admin, approver, editor, reviewer, viewer, creator_approver, executor_approver, brand):
    ctx = _setup_ready_implementation(client, creator_approver[0], approver[0], brand)
    impl_id = ctx["implementation"]["id"]
    verification = _verify(client, editor[0], impl_id).json()
    ver_id = verification["id"]
    assert verification["is_final_conclusion"] is False
    assert verification["final_conclusion"] is None
    review_url = f"{API}/verifications/{ver_id}/review"
    _assert_code(client.post(review_url, headers={**_headers(creator_approver[0]), "Idempotency-Key": _idem()}, json={"decision": "confirm", "note": "创建者自审"}), 403, "SEPARATION_OF_DUTIES_VIOLATION")
    assert_status(client.post(review_url, headers={**_headers(editor[0]), "Idempotency-Key": _idem()}, json={"decision": "confirm", "note": "无权审核"}), 403)
    assert_status(client.post(review_url, headers={**_headers(viewer[0]), "Idempotency-Key": _idem()}, json={"decision": "confirm", "note": "无权审核"}), 403)

    # 复验执行者同样不得审核自己的结论（在确认前创建第二条复验）
    ver2 = _verify(client, executor_approver[0], impl_id).json()
    _assert_code(
        client.post(f"{API}/verifications/{ver2['id']}/review", headers={**_headers(executor_approver[0]), "Idempotency-Key": _idem()}, json={"decision": "confirm", "note": "复验执行者自审"}),
        403,
        "SEPARATION_OF_DUTIES_VIOLATION",
    )

    ok = client.post(review_url, headers={**_headers(reviewer[0]), "Idempotency-Key": _idem()}, json={"decision": "confirm", "note": "独立人工复核确认"})
    assert_status(ok, 200)
    assert ok.json()["is_final_conclusion"] is True
    assert ok.json()["reviewer"] == reviewer[1]
    assert ok.json()["implementation_status"] == "verified"
    with SessionLocal() as db:
        assert db.get(GrowthExperimentMonitoringGovernanceRecommendation, ctx["recommendation_id"]).status == "accepted"
        assert db.get(GrowthExperimentMonitoringPolicyVersion, uuid.UUID(ctx["v2"]["id"])).status == "active"
        assert db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl_id)).status == "verified"


def test_cannot_forge_review_actor(client, admin, approver, editor, reviewer, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    ver = _verify(client, editor[0], ctx["implementation"]["id"]).json()
    forged = client.post(
        f"{API}/verifications/{ver['id']}/review",
        headers={**_headers(reviewer[0]), "Idempotency-Key": _idem()},
        json={"decision": "confirm", "note": "伪造复核人", "actor": "someone-else"},
    )
    assert_status(forged, 422)
    forged_impl = client.post(
        f"{API}/implementations",
        headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
        json={"brand_id": str(brand), "recommendation_id": str(ctx["recommendation_id"]), "implementation_code": f"IMPL-{uuid.uuid4().hex[:8]}", "description": "伪造创建人", "created_by": "fake"},
    )
    assert_status(forged_impl, 422)


def test_idempotent_concurrent_create_no_duplicate(client, admin, brand, monkeypatch):
    rec_id = _create_recommendation(brand)
    key = f"m33-concurrent-create-{uuid.uuid4().hex}"
    payload = {"brand_id": str(brand), "recommendation_id": str(rec_id), "implementation_code": f"IMPL-{uuid.uuid4().hex[:8]}", "description": "并发幂等创建"}
    barrier = threading.Barrier(2, timeout=15)
    original = tracking_service.create_implementation

    def gated(*args, **kwargs):
        barrier.wait(timeout=15)
        return original(*args, **kwargs)

    monkeypatch.setattr(tracking_service, "create_implementation", gated)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(client.post, f"{API}/implementations", headers={**_headers(admin[0]), "Idempotency-Key": key}, json=payload)
            for _ in range(2)
        ]
        responses = [f.result() for f in futures]
    assert sorted(r.status_code for r in responses) == [200, 200], [r.text for r in responses]
    assert responses[0].json()["id"] == responses[1].json()["id"]
    with SessionLocal() as db:
        audits = list(db.scalars(select(GrowthExperimentMonitoringGovernanceImplementationAudit).where(
            GrowthExperimentMonitoringGovernanceImplementationAudit.brand_id == brand,
            GrowthExperimentMonitoringGovernanceImplementationAudit.action == "create",
            GrowthExperimentMonitoringGovernanceImplementationAudit.idempotency_key == key,
        )).all())
        assert len(audits) == 1


def test_concurrent_reviews_no_status_overwrite(client, admin, approver, editor, reviewer, brand, monkeypatch):
    from app.routers import growth_experiment_monitoring_implementation_verification as router

    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    ver = _verify(client, editor[0], ctx["implementation"]["id"]).json()
    ver_id = ver["id"]
    barrier = threading.Barrier(2, timeout=15)
    original = router.verification_service.review_verification

    def gated(*args, **kwargs):
        barrier.wait(timeout=15)
        return original(*args, **kwargs)

    monkeypatch.setattr(router.verification_service, "review_verification", gated)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(client.post, f"{API}/verifications/{ver_id}/review", headers={**_headers(reviewer[0]), "Idempotency-Key": _idem()}, json={"decision": "confirm", "note": "并发确认"}),
            pool.submit(client.post, f"{API}/verifications/{ver_id}/review", headers={**_headers(reviewer[0]), "Idempotency-Key": _idem()}, json={"decision": "reject", "note": "并发驳回"}),
        ]
        responses = [f.result() for f in futures]
    assert sorted(r.status_code for r in responses) == [200, 409]
    with SessionLocal() as db:
        reviews = list(db.scalars(select(GrowthExperimentMonitoringGovernanceVerificationReview).where(
            GrowthExperimentMonitoringGovernanceVerificationReview.verification_id == uuid.UUID(ver_id)
        )).all())
        assert len(reviews) == 1
        impl = db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(ctx["implementation"]["id"]))
        assert (impl.status == "verified") == (reviews[0].to_human_review_status == "confirmed")


def test_audit_write_failure_rolls_back_status(client, admin, approver, brand, monkeypatch):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    impl_id = ctx["implementation"]["id"]
    with SessionLocal() as db:
        before = len(list(db.scalars(select(GrowthExperimentMonitoringGovernanceImplementationAudit).where(
            GrowthExperimentMonitoringGovernanceImplementationAudit.implementation_id == uuid.UUID(impl_id),
            GrowthExperimentMonitoringGovernanceImplementationAudit.action == "status_transition",
        )).all()))
    monkeypatch.setattr(tracking_service, "_append_audit_with_state", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("audit write failed")))
    with pytest.raises(RuntimeError, match="audit write failed"):
        _transition(client, admin[0], impl_id, "insufficient_evidence")
    with SessionLocal() as db:
        assert db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl_id)).status == "awaiting_verification"
        after = len(list(db.scalars(select(GrowthExperimentMonitoringGovernanceImplementationAudit).where(
            GrowthExperimentMonitoringGovernanceImplementationAudit.implementation_id == uuid.UUID(impl_id),
            GrowthExperimentMonitoringGovernanceImplementationAudit.action == "status_transition",
        )).all()))
        assert after == before


def test_m31_policy_approval_publish_semantics_unchanged(client, admin, approver, brand):
    policy_id, v1 = _create_policy(client, admin[0], brand)
    _publish_v1(client, admin[0], approver[0], policy_id, v1)
    v3 = _publish_version(client, admin[0], approver[0], policy_id, v1["id"], v1["config"], effective_from=EFF)
    rollback = client.post(
        f"{POLICY_API}/{policy_id}/rollback",
        headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
        json={"target_version_id": v1["id"], "reason": "回滚到 v1"},
    )
    assert_status(rollback, 200)
    rollback_v = rollback.json()["version"]
    for action, who in (("submit", admin[0]), ("approve", approver[0]), ("publish", approver[0])):
        assert_status(client.post(
            f"{POLICY_API}/{policy_id}/versions/{rollback_v['id']}/{action}",
            headers={**_headers(who), "Idempotency-Key": _idem()},
            json={"note": f"回滚 {action}"},
        ), 200)
    with SessionLocal() as db:
        active = list(db.scalars(select(GrowthExperimentMonitoringPolicyVersion).where(
            GrowthExperimentMonitoringPolicyVersion.brand_id == brand,
            GrowthExperimentMonitoringPolicyVersion.status == "active",
        )).all())
        assert len(active) == 1
        assert active[0].rollback_to_version_id == uuid.UUID(v1["id"])
        assert active[0].version > v3["version"]


def test_m28_m29_m30_m31_m32_key_regression(client, admin, approver, brand):
    """M28-M32 关键语义回归：分组/曝光、巡检、策略审批、治理建议审核不变。"""
    exp = create_experiment(client, admin[0], brand)
    balanced_seed(uuid.UUID(exp["id"]), brand)
    overview = client.get(
        f"{GOVERNANCE_API}/overview",
        params={"brand_id": str(brand), "window_start": START.isoformat(), "window_end": NOW.isoformat()},
        headers=_headers(admin[0]),
    )
    assert_status(overview, 200)
    assert "causality" in overview.json()["definitions"]
    rec_id = _create_recommendation(brand, status="pending_review")
    reviewed = client.post(
        f"{GOVERNANCE_API}/recommendations/{rec_id}/review",
        headers={**_headers(approver[0]), "Idempotency-Key": _idem()},
        json={"status": "accepted", "note": "M32 状态机不变"},
    )
    assert_status(reviewed, 200)
    assert reviewed.json()["recommendation"]["status"] == "accepted"
    assert_status(client.post(
        f"{GOVERNANCE_API}/recommendations/{rec_id}/review",
        headers={**_headers(approver[0]), "Idempotency-Key": _idem()},
        json={"status": "implemented", "note": "M32 accepted→implemented"},
    ), 200)
    assert_status(client.post(
        f"{GOVERNANCE_API}/recommendations/{rec_id}/review",
        headers={**_headers(approver[0]), "Idempotency-Key": _idem()},
        json={"status": "rejected", "note": "终态不可再变"},
    ), 400)
    with SessionLocal() as db:
        audits = list(db.scalars(select(GrowthExperimentMonitoringGovernanceRecommendationReview).where(
            GrowthExperimentMonitoringGovernanceRecommendationReview.recommendation_id == rec_id
        )).all())
        assert len(audits) == 2


# ── P4-M33-R1：更正接口绕过状态机与人工复核门槛的定点回归 ──────────────────────────


def test_r1_corrections_cannot_bypass_human_review_to_verified(client, admin, approver, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    impl_id = ctx["implementation"]["id"]
    assert_status(_verify(client, admin[0], impl_id), 200)
    resp = client.post(
        f"{API}/implementations/{impl_id}/corrections",
        headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
        json={"note": "试图跳过人工复核", "status": "verified"},
    )
    assert_status(resp, 422)
    _assert_code(_transition(client, admin[0], impl_id, "verified"), 400, "HUMAN_REVIEW_REQUIRED")
    with SessionLocal() as db:
        assert db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl_id)).status == "awaiting_verification"


def test_r1_no_confirmed_review_never_reaches_verified_by_any_status_path(client, admin, approver, reviewer, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    impl_id = ctx["implementation"]["id"]
    verification = _verify(client, admin[0], impl_id).json()
    rejected = client.post(
        f"{API}/verifications/{verification['id']}/review",
        headers={**_headers(reviewer[0]), "Idempotency-Key": _idem()},
        json={"decision": "reject", "note": "人工驳回该复验结论"},
    )
    assert_status(rejected, 200)
    assert rejected.json()["is_final_conclusion"] is False
    _assert_code(_transition(client, admin[0], impl_id, "verified"), 400, "HUMAN_REVIEW_REQUIRED")
    assert_status(
        client.post(
            f"{API}/implementations/{impl_id}/corrections",
            headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
            json={"note": "伪造已验证", "status": "verified", "evidence_status": "complete"},
        ),
        422,
    )
    with SessionLocal() as db:
        assert db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl_id)).status == "awaiting_verification"


def test_r1_corrections_cannot_forge_evidence_status_complete(client, admin, approver, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    impl_id = ctx["implementation"]["id"]
    resp = client.post(
        f"{API}/implementations/{impl_id}/corrections",
        headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
        json={"note": "伪造证据完整", "evidence_status": "complete"},
    )
    assert_status(resp, 422)
    resp2 = client.post(
        f"{API}/implementations/{impl_id}/corrections",
        headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
        json={"note": "同时伪造待复验与证据完整", "status": "awaiting_verification", "evidence_status": "complete"},
    )
    assert_status(resp2, 422)
    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl_id))
        assert row.status == "awaiting_verification"
        assert row.evidence_status == "complete"
        assert "伪造" not in (row.notes or "")


def test_r1_cannot_bypass_policy_link_by_corrections_or_status(client, admin, brand):
    rec_id = _create_recommendation(brand)
    impl = _create_implementation(client, admin[0], brand, rec_id)
    impl_id = impl["id"]
    assert_status(
        client.post(
            f"{API}/implementations/{impl_id}/corrections",
            headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
            json={"note": "无 M31 关联说明", "status": "awaiting_verification", "evidence_status": "complete"},
        ),
        422,
    )
    _assert_code(_transition(client, admin[0], impl_id, "awaiting_policy_release"), 400, "IMPLEMENTATION_EVIDENCE_INCOMPLETE")
    _assert_code(_transition(client, admin[0], impl_id, "awaiting_verification"), 400, "INVALID_IMPLEMENTATION_TRANSITION")
    _assert_code(_transition(client, admin[0], impl_id, "verified"), 400, "INVALID_IMPLEMENTATION_TRANSITION")
    detail = client.get(f"{API}/implementations/{impl_id}", headers=_headers(admin[0])).json()
    assert detail["status"] == "planned"
    assert detail["evidence_status"] == "incomplete"
    assert detail["policy_id"] is None


def test_r1_insufficient_evidence_cannot_be_flipped_to_complete(client, admin, brand):
    rec_id = _create_recommendation(brand)
    impl = _create_implementation(client, admin[0], brand, rec_id)
    impl_id = impl["id"]
    assert_status(_transition(client, admin[0], impl_id, "insufficient_evidence"), 200)
    assert_status(
        client.post(
            f"{API}/implementations/{impl_id}/corrections",
            headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
            json={"note": "试图伪装证据完整", "evidence_status": "complete"},
        ),
        422,
    )
    _assert_code(_transition(client, admin[0], impl_id, "awaiting_verification"), 400, "IMPLEMENTATION_EVIDENCE_INCOMPLETE")
    detail = client.get(f"{API}/implementations/{impl_id}", headers=_headers(admin[0])).json()
    assert detail["status"] == "insufficient_evidence"
    assert detail["evidence_status"] == "insufficient_evidence"


def test_r1_normal_correction_appends_note_and_audit_without_state_change(client, admin, approver, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    impl_id = ctx["implementation"]["id"]
    before = client.get(f"{API}/implementations/{impl_id}", headers=_headers(admin[0])).json()
    key = _idem()
    body = {"note": "补充说明：发布审计已人工核对"}
    first = client.post(
        f"{API}/implementations/{impl_id}/corrections",
        headers={**_headers(admin[0]), "Idempotency-Key": key},
        json=body,
    )
    assert_status(first, 200)
    replay = client.post(
        f"{API}/implementations/{impl_id}/corrections",
        headers={**_headers(admin[0]), "Idempotency-Key": key},
        json=body,
    )
    assert_status(replay, 200)
    assert replay.json()["idempotent_replay"] is True
    after = client.get(f"{API}/implementations/{impl_id}", headers=_headers(admin[0])).json()
    assert after["status"] == before["status"] == "awaiting_verification"
    assert after["evidence_status"] == before["evidence_status"] == "complete"
    assert after["notes"].endswith(body["note"])
    assert after["after_policy_version_id"] == before["after_policy_version_id"]
    assert after["publish_audit_id"] == before["publish_audit_id"]
    assert len(after["audit_history"]) == len(before["audit_history"]) + 1
    assert after["audit_history"][-1]["action"] == "correction"
    assert after["audit_history"][-1]["actor"] == admin[1]


def test_r1_normal_link_verify_and_independent_human_confirm_still_succeed(client, admin, approver, reviewer, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    impl_id = ctx["implementation"]["id"]
    verification = _verify(client, admin[0], impl_id)
    assert_status(verification, 200)
    assert verification.json()["is_final_conclusion"] is False
    reviewed = client.post(
        f"{API}/verifications/{verification.json()['id']}/review",
        headers={**_headers(reviewer[0]), "Idempotency-Key": _idem()},
        json={"decision": "confirm", "note": "R1 独立人工确认复验"},
    )
    assert_status(reviewed, 200)
    assert reviewed.json()["is_final_conclusion"] is True
    assert reviewed.json()["implementation_status"] == "verified"
    # 终态不允许通过更正接口恢复或覆盖
    assert_status(
        client.post(
            f"{API}/implementations/{impl_id}/corrections",
            headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
            json={"note": "终态后补充", "status": "awaiting_verification"},
        ),
        422,
    )
    _assert_code(_transition(client, admin[0], impl_id, "awaiting_verification"), 400, "INVALID_IMPLEMENTATION_TRANSITION")
    with SessionLocal() as db:
        assert db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl_id)).status == "verified"
        assert db.get(GrowthExperimentMonitoringGovernanceRecommendation, ctx["recommendation_id"]).status == "accepted"
        assert db.get(GrowthExperimentMonitoringPolicyVersion, uuid.UUID(ctx["v2"]["id"])).status == "active"


def test_r1_db_protects_core_evidence_fields_after_corrections(client, admin, approver, brand):
    ctx = _setup_ready_implementation(client, admin[0], approver[0], brand)
    impl_id = ctx["implementation"]["id"]
    assert_status(
        client.post(
            f"{API}/implementations/{impl_id}/corrections",
            headers={**_headers(admin[0]), "Idempotency-Key": _idem()},
            json={"note": "核对后追加说明"},
        ),
        200,
    )
    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl_id))
        row.effective_from = row.effective_from + timedelta(hours=1)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl_id))
        row.after_policy_version_id = uuid.uuid4()
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringGovernanceImplementation, uuid.UUID(impl_id))
        row.publish_audit_id = uuid.uuid4()
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
