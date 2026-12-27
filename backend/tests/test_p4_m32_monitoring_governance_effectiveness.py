"""P4-M32 实验监控治理成效分析与策略优化建议专项测试（真实 PostgreSQL + 真实 FastAPI）。

覆盖：品牌隔离、窗口口径、零异常与无数据区别、insufficient_data、策略版本效果对比与
cohort/窗口边界、反馈创建/更正/审计与幂等、未反馈排除误报分母、建议生成审核状态流转、
报告快照历史一致性、权限拒绝及 M28/M29/M30/M31 语义回归。
"""
from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError

from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    GrowthDecision,
    GrowthExecutionPlan,
    GrowthExperimentAnomaly,
    GrowthExperimentAnomalyHistory,
    GrowthExperimentInspectionRun,
    GrowthExperimentMonitoringGovernanceFeedback,
    GrowthExperimentMonitoringGovernanceRecommendation,
    GrowthExperimentMonitoringGovernanceRecommendationReview,
    GrowthExperimentMonitoringGovernanceReport,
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
    run_inspection,
    variants_of,
)

API = "/api/v1/growth-experiment-monitoring/governance"
POLICY_API = "/api/v1/growth-experiment-monitoring/policies"
MONITOR_API = "/api/v1/growth-experiment-monitoring"

NOW = datetime.now(UTC)
START = NOW - timedelta(days=7)
# 窗口 end 加缓冲，覆盖测试运行期间服务端创建的记录（server_default=func.now() 为创建瞬间，
# 若 end 恰好等于模块 import 时刻，创建瞬间 > end 会被窗口过滤）。生产里 now 与窗口自洽，无此问题。
END = NOW + timedelta(hours=1)


@pytest.fixture(scope="module")
def env():
    return {"orgs": {}, "users": {}}


@pytest.fixture(scope="module")
def client(env):
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _join_org(client, env, name: str, role_code: str, owner_auth):
    auth, user_id = register(client, env, name)
    org_id = env["orgs"][owner_auth["Authorization"].split()[1]]
    with SessionLocal() as db:
        for table in (UserOrgMember, TeamMember):
            for row in db.scalars(select(table).where(table.user_id == uuid.UUID(user_id))).all():
                db.delete(row)
        db.flush()
        db.add(UserOrgMember(org_id=org_id, user_id=uuid.UUID(user_id), role_code=role_code))
        db.commit()
    env["orgs"][auth["Authorization"].split()[1]] = org_id
    return auth, user_id


@pytest.fixture(scope="module")
def admin(client, env):
    return register(client, env, "M32创建者A")


@pytest.fixture(scope="module")
def approver(client, env, admin):
    return _join_org(client, env, "M32审批人C", "org_admin", admin[0])


@pytest.fixture(scope="module")
def editor(client, env, admin):
    return _join_org(client, env, "M32编辑者E", "content_editor", admin[0])


@pytest.fixture(scope="module")
def viewer(client, env, admin):
    return _join_org(client, env, "M32只读者V", "viewer", admin[0])


@pytest.fixture(scope="module")
def outsider(client, env):
    return register(client, env, "M32外部组织用户")


@pytest.fixture(scope="module")
def brand_a(admin):
    return create_brand(admin[0], "M32品牌A")


@pytest.fixture(scope="module")
def brand_b(admin):
    return create_brand(admin[0], "M32品牌B")


def _idem() -> str:
    return f"m32-{uuid.uuid4().hex}"


def _grant_brand_role(user_id: str, brand_id, role_code: str) -> None:
    with SessionLocal() as db:
        db.add(
            UserBrandPermission(
                brand_id=brand_id,
                user_id=uuid.UUID(user_id),
                role_code=role_code,
            )
        )
        db.commit()


def _params(brand_id, *, start=None, end=None, **extra):
    return {
        "brand_id": str(brand_id),
        "window_start": (start or START).isoformat(),
        "window_end": (end or END).isoformat(),
        **extra,
    }


def _create_policy(client, auth, brand_id, config=None):
    resp = client.post(
        POLICY_API,
        headers={**auth, "Idempotency-Key": _idem()},
        json={"brand_id": str(brand_id), "name": "M32监控策略", "config": config or {}, "change_reason": "创建默认策略"},
    )
    assert_status(resp, 200)
    return resp.json()["policy"]["id"], resp.json()["version"]


def _publish_version(client, creator, approver_auth, policy_id, version_id, config, effective_from=None):
    r = client.post(
        f"{POLICY_API}/{policy_id}/versions",
        headers={**creator, "Idempotency-Key": _idem()},
        json={"config": config, "change_reason": "发布新版本"},
    )
    assert_status(r, 200)
    new_ver = r.json()["version"]
    for action, who, body in (
        ("submit", creator, {"note": "提交审批"}),
        ("approve", approver_auth, {"note": "审批通过"}),
        ("publish", approver_auth, {"note": "发布", "effective_from": effective_from.isoformat() if effective_from else None}),
    ):
        resp = client.post(
            f"{POLICY_API}/{policy_id}/versions/{new_ver['id']}/{action}",
            headers={**who, "Idempotency-Key": _idem()},
            json=body,
        )
        assert_status(resp, 200)
    return new_ver


def _seed_run(
    brand_id,
    experiment_id=None,
    *,
    created_at=NOW - timedelta(hours=2),
    status="succeeded",
    strategy_id=None,
    strategy_version=None,
    policy_version_id=None,
    policy_source=None,
):
    with SessionLocal() as db:
        run = GrowthExperimentInspectionRun(
            brand_id=brand_id,
            experiment_id=experiment_id,
            slot_at=created_at,
            created_at=created_at,
            updated_at=created_at,
            idempotency_key=f"m32-seed-{uuid.uuid4().hex}",
            trigger="scheduled",
            status=status,
            attempts=1 if status in ("succeeded", "succeeded_with_anomalies", "insufficient_data", "failed") else 0,
            requested_by="system",
            rule_version="M30-R1",
            strategy_id=strategy_id,
            strategy_version=strategy_version,
            policy_version_id=policy_version_id,
            policy_source=policy_source,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return run.id


def _seed_anomaly(
    brand_id,
    experiment_id,
    variant_id=None,
    *,
    first_detected_at=NOW - timedelta(hours=6),
    last_detected_at=None,
    resolved_at=None,
    status="open",
    severity="high",
    anomaly_type="exposure",
    anomaly_code="EXPOSURE_MISSING",
    strategy_id=None,
    strategy_version=None,
    history_action="detected",
    history_at=None,
):
    with SessionLocal() as db:
        row = GrowthExperimentAnomaly(
            brand_id=brand_id,
            experiment_id=experiment_id,
            variant_id=variant_id,
            anomaly_type=anomaly_type,
            severity=severity,
            anomaly_code=anomaly_code,
            dedup_key=f"m32-{uuid.uuid4().hex}",
            status=status,
            first_detected_at=first_detected_at,
            last_detected_at=last_detected_at or first_detected_at,
            resolved_at=resolved_at,
            strategy_id=strategy_id,
            strategy_version=strategy_version,
            description="M32 测试异常",
            evidence={"source": "test"},
            occurrence_count=1,
        )
        db.add(row)
        db.flush()
        db.add(
            GrowthExperimentAnomalyHistory(
                brand_id=brand_id,
                anomaly_id=row.id,
                action=history_action,
                from_status=None,
                to_status=status,
                actor="system",
                note="seed",
                payload={},
                created_at=history_at or first_detected_at,
            )
        )
        db.commit()
        db.refresh(row)
        return row.id


def _add_history(brand_id, anomaly_id, action, created_at, *, to_status=None):
    with SessionLocal() as db:
        db.add(
            GrowthExperimentAnomalyHistory(
                brand_id=brand_id,
                anomaly_id=anomaly_id,
                action=action,
                from_status="open",
                to_status=to_status,
                actor="system",
                note="seed",
                payload={},
                created_at=created_at,
            )
        )
        db.commit()


def _create_feedback(client, auth, brand_id, anomaly_id, feedback_type="confirmed", note="人工确认", key=None, **extra):
    return client.post(
        API + "/feedback",
        headers={**auth, "Idempotency-Key": key or _idem()},
        json={
            "brand_id": str(brand_id),
            "anomaly_id": str(anomaly_id),
            "feedback_type": feedback_type,
            "note": note,
            **extra,
        },
    )


# ============================================================
# 1. 无巡检 vs 数据不足 vs 零异常（含口径定义）
# ============================================================
def test_overview_no_inspection_insufficient_and_zero_anomalies(client, admin, brand_a):
    auth, _ = admin
    empty_brand = create_brand(auth, "M32空品牌-无巡检")
    resp = client.get(API + "/overview", headers=auth, params=_params(empty_brand))
    assert_status(resp, 200)
    body = resp.json()
    assert body["data_status"] == "no_inspection"
    assert body["anomaly_observation"] == "no_observation"
    assert body["inspection"]["total"] == 0
    assert body["inspection"]["failure_rate"] is None
    assert body["inspection"]["failure_rate_status"] == "insufficient_data"
    assert body["feedback_distribution"]["false_positive_ratio"] is None
    assert body["definitions"]["inspection_failure_rate"]["numerator"]
    assert body["definitions"]["inspection_failure_rate"]["missing_data_handling"]
    assert body["definitions"]["false_positive_rate"]["denominator"]

    _seed_run(empty_brand, status="succeeded")
    insufficient = client.get(API + "/overview", headers=auth, params=_params(empty_brand)).json()
    assert insufficient["data_status"] == "insufficient_data"
    assert insufficient["inspection"]["failure_rate"] is None

    for _ in range(3):
        _seed_run(empty_brand, status="succeeded")
    zero = client.get(API + "/overview", headers=auth, params=_params(empty_brand)).json()
    assert zero["data_status"] == "ok"
    assert zero["anomaly_observation"] == "zero_anomalies"
    assert zero["anomaly_lifecycle"]["created"] == 0
    assert zero["inspection"]["failure_rate"] == 0.0
    assert zero["feedback_distribution"]["false_positive_ratio"] is None
    assert zero["duration"]["data_status"] == "insufficient_data"


# ============================================================
# 2. 不同时间窗口、巡检与异常统计口径、趋势
# ============================================================
def test_window_statistics_lifecycle_duration_and_trends(client, admin, brand_a):
    auth, _ = admin
    brand = create_brand(auth, "M32窗口统计")
    exp = create_experiment(client, auth, brand)
    exp_id = uuid.UUID(exp["id"])
    vmap = variants_of(exp_id)
    balanced_seed(exp_id, brand, per_variant=60)
    control_variant = vmap["对照组"]

    # 窗口内：4 终态巡检（1 failed, 1 insufficient_data, 2 succeeded）
    _seed_run(brand, exp_id, created_at=START + timedelta(hours=1), status="succeeded")
    _seed_run(brand, exp_id, created_at=START + timedelta(hours=2), status="failed")
    _seed_run(brand, exp_id, created_at=START + timedelta(hours=3), status="insufficient_data")
    _seed_run(brand, exp_id, created_at=START + timedelta(hours=4), status="succeeded_with_anomalies")
    _seed_run(brand, exp_id, created_at=END + timedelta(hours=1), status="failed")  # 窗口外

    # 窗口内创建 3 条异常：1 已恢复(耗时2h)、1 长期未恢复(>24h)、1 已更新并重新打开
    a1 = _seed_anomaly(
        brand, exp_id, control_variant,
        first_detected_at=START + timedelta(hours=2),
        resolved_at=START + timedelta(hours=4),
        status="resolved", severity="critical", anomaly_type="exposure",
    )
    a2 = _seed_anomaly(
        brand, exp_id, None,
        first_detected_at=START + timedelta(hours=3),
        status="open", severity="medium", anomaly_type="metric_deviation",
    )
    a3 = _seed_anomaly(
        brand, exp_id, control_variant,
        first_detected_at=START + timedelta(hours=5),
        status="reopened", severity="high", anomaly_type="exposure",
    )
    _add_history(brand, a3, "persisted", START + timedelta(hours=6))
    _add_history(brand, a3, "reopened", START + timedelta(hours=7), to_status="reopened")
    _add_history(brand, a1, "auto_resolved", START + timedelta(hours=4), to_status="resolved")
    # 窗口外异常，不得计入窗口内
    _seed_anomaly(brand, exp_id, first_detected_at=END + timedelta(hours=2), severity="low")

    resp = client.get(API + "/overview", headers=auth, params=_params(brand))
    assert_status(resp, 200)
    body = resp.json()
    assert body["inspection"]["total"] == 4
    assert body["inspection"]["terminal"] == 4
    assert body["inspection"]["failed"] == 1
    assert body["inspection"]["insufficient_data"] == 1
    assert body["inspection"]["failure_rate"] == 0.25
    assert body["inspection"]["data_unavailable_rate"] == 0.5
    assert body["anomaly_lifecycle"]["created"] == 3
    assert body["anomaly_lifecycle"]["updated"] == 1
    assert body["anomaly_lifecycle"]["recovered"] == 1
    assert body["anomaly_lifecycle"]["reopened"] == 1
    assert {x["anomaly_type"]: x["count"] for x in body["anomaly_type_distribution"]} == {"exposure": 2, "metric_deviation": 1}
    assert {x["severity"]: x["count"] for x in body["severity_distribution"]} == {"critical": 1, "high": 1, "medium": 1}
    assert body["duration"]["resolved_sample_count"] == 1
    assert body["duration"]["median_seconds"] == 7200
    assert body["duration"]["buckets"]["1-6h"] == 1
    assert body["long_unresolved"]["count"] == 2  # a2, a3 截至 window_end 均 >24h
    assert len(body["experiment_risk"]) == 1
    assert body["experiment_risk"][0]["anomaly_count"] == 3
    assert {x["variant_name"] for x in body["variant_risk"]} == {"对照组", "unassigned"}

    # 另一个窗口（仅最后 1 天）统计应不同
    narrow = client.get(
        API + "/overview",
        headers=auth,
        params=_params(brand, start=END - timedelta(hours=24), end=END),
    ).json()
    assert narrow["inspection"]["total"] == 0
    assert narrow["data_status"] == "no_inspection"

    trends = client.get(API + "/trends", headers=auth, params=_params(brand)).json()
    assert sum(b["inspection_total"] for b in trends["buckets"]) == 4
    assert sum(b["anomalies_created"] for b in trends["buckets"]) == 3
    assert sum(b["anomalies_updated"] for b in trends["buckets"]) == 1
    assert sum(b["anomalies_recovered"] for b in trends["buckets"]) == 1
    assert sum(b["anomalies_reopened"] for b in trends["buckets"]) == 1


# ============================================================
# 3. 策略版本覆盖、异常版本分布与版本筛选
# ============================================================
def test_strategy_version_coverage_and_filters(client, admin, approver, brand_a):
    auth, _ = admin
    brand = create_brand(auth, "M32版本覆盖")
    exp = create_experiment(client, auth, brand)
    exp_id = uuid.UUID(exp["id"])
    balanced_seed(exp_id, brand)
    policy_id, v1 = _create_policy(client, auth, brand)
    v2 = _publish_version(client, auth, approver[0], policy_id, v1["id"], v1["config"])

    _seed_run(brand, exp_id, status="succeeded", strategy_id=v1["strategy_id"], strategy_version=1, policy_version_id=v1["id"], policy_source="active")
    _seed_run(brand, exp_id, status="succeeded", strategy_id=v1["strategy_id"], strategy_version=1, policy_version_id=v1["id"], policy_source="active")
    _seed_run(brand, exp_id, status="failed", strategy_id=v2["strategy_id"], strategy_version=2, policy_version_id=v2["id"], policy_source="active")
    _seed_run(brand, exp_id, status="succeeded")  # fallback_default

    _seed_anomaly(brand, exp_id, strategy_id=v1["strategy_id"], strategy_version=1, anomaly_type="exposure", severity="critical")
    _seed_anomaly(brand, exp_id, strategy_id=v2["strategy_id"], strategy_version=2, anomaly_type="data_delay", severity="low")

    overview = client.get(API + "/overview", headers=auth, params=_params(brand)).json()
    by_label = {x["label"]: x for x in overview["inspection"]["coverage_by_strategy_version"]}
    assert by_label[f"{v1['strategy_id']}@v1"]["inspection_runs"] == 2
    assert by_label[f"{v2['strategy_id']}@v2"]["inspection_runs"] == 1
    assert by_label["fallback_default（无 active 策略）"]["inspection_runs"] == 1
    ver_anom = {x["label"]: x["anomaly_count"] for x in overview["strategy_version_anomalies"]}
    assert ver_anom[f"{v1['strategy_id']}@v1"] == 1
    assert ver_anom[f"{v2['strategy_id']}@v2"] == 1

    filtered = client.get(
        API + "/overview",
        headers=auth,
        params=_params(brand, strategy_version=1, anomaly_type="exposure"),
    ).json()
    assert filtered["inspection"]["total"] == 2
    assert filtered["anomaly_lifecycle"]["created"] == 1

    trends_filtered = client.get(
        API + "/trends", headers=auth,
        params=_params(brand, strategy_version=2, anomaly_type="data_delay"),
    ).json()
    assert sum(b["inspection_total"] for b in trends_filtered["buckets"]) == 1
    assert sum(b["anomalies_created"] for b in trends_filtered["buckets"]) == 1


# ============================================================
# 4. 策略版本效果对比（校验 cohort/窗口/样本/非因果）
# ============================================================
def test_strategy_effectiveness_observational_and_validation(client, admin, approver, brand_a):
    auth, _ = admin
    brand = create_brand(auth, "M32效果对比")
    exp1 = create_experiment(client, auth, brand)
    exp2 = create_experiment(client, auth, brand)
    policy_id, v1 = _create_policy(client, auth, brand)
    effective_from = START + timedelta(days=3)
    v2 = _publish_version(client, auth, approver[0], policy_id, v1["id"], v1["config"], effective_from=effective_from)

    # v1/v2 共同 cohort（exp1, exp2），窗口覆盖充分
    for ts in (START + timedelta(hours=1), START + timedelta(hours=2), START + timedelta(hours=3)):
        _seed_run(brand, uuid.UUID(exp1["id"]), created_at=ts, status="succeeded", strategy_id=v1["strategy_id"], strategy_version=1, policy_version_id=v1["id"], policy_source="active")
    for ts in (effective_from + timedelta(hours=1), effective_from + timedelta(hours=2), effective_from + timedelta(hours=3)):
        _seed_run(brand, uuid.UUID(exp1["id"]), created_at=ts, status="succeeded", strategy_id=v2["strategy_id"], strategy_version=2, policy_version_id=v2["id"], policy_source="active")
    _seed_run(brand, uuid.UUID(exp2["id"]), created_at=START + timedelta(hours=4), status="succeeded", strategy_id=v1["strategy_id"], strategy_version=1, policy_version_id=v1["id"], policy_source="active")
    _seed_run(brand, uuid.UUID(exp2["id"]), created_at=effective_from + timedelta(hours=4), status="succeeded", strategy_id=v2["strategy_id"], strategy_version=2, policy_version_id=v2["id"], policy_source="active")

    _seed_anomaly(brand, uuid.UUID(exp1["id"]), first_detected_at=START + timedelta(hours=2), strategy_id=v1["strategy_id"], strategy_version=1, severity="critical", anomaly_type="exposure")
    _seed_anomaly(brand, uuid.UUID(exp1["id"]), first_detected_at=effective_from + timedelta(hours=2), strategy_id=v2["strategy_id"], strategy_version=2, severity="low", anomaly_type="data_delay")
    _seed_anomaly(brand, uuid.UUID(exp1["id"]), first_detected_at=effective_from + timedelta(hours=3), strategy_id=v2["strategy_id"], strategy_version=2, severity="low", anomaly_type="data_delay")

    resp = client.get(API + "/strategy-effectiveness", headers=auth, params=_params(brand))
    assert_status(resp, 200)
    body = resp.json()
    assert body["validation"]["comparison_status"] == "comparable_observational"
    assert body["validation"]["cohort_comparable"] is True
    assert body["observed_changes"]["observed_anomaly_count_delta"] == 1
    assert any(x["anomaly_type"] == "exposure" and x["delta"] == -1 for x in body["observed_changes"]["observed_anomaly_type_deltas"])
    assert body["publish_before_after_trend"] is not None
    assert body["publish_before_after_trend"]["status"] == "comparable_observational"
    assert body["publish_before_after_trend"]["effective_from"] == effective_from.isoformat()
    assert "不能证明" in body["causality_disclaimer"]
    assert "不能证明" in body["observed_changes"]["interpretation"] or "不得解释" in body["observed_changes"]["interpretation"]

    # 显式 compare_version 与版本边界（窗口切分：仅看发布后 2 天）
    after = client.get(
        API + "/strategy-effectiveness",
        headers=auth,
        params=_params(brand, start=effective_from, compare_version=1, strategy_id=v1["strategy_id"]),
    )
    assert_status(after, 200)
    assert after.json()["current"]["strategy_version"] == 2
    assert after.json()["baseline"]["strategy_version"] == 1
    assert after.json()["validation"]["comparison_status"] == "insufficient_data"

    # cohort 不重叠场景
    disjoint_brand = create_brand(auth, "M32 cohort 不重叠")
    e1 = create_experiment(client, auth, disjoint_brand)
    e2 = create_experiment(client, auth, disjoint_brand)
    pid, pv1 = _create_policy(client, auth, disjoint_brand)
    pv2 = _publish_version(client, auth, approver[0], pid, pv1["id"], pv1["config"])
    for _ in range(2):
        _seed_run(disjoint_brand, uuid.UUID(e1["id"]), status="succeeded", strategy_id=pv1["strategy_id"], strategy_version=1)
        _seed_run(disjoint_brand, uuid.UUID(e2["id"]), status="succeeded", strategy_id=pv2["strategy_id"], strategy_version=2)
    disjoint = client.get(API + "/strategy-effectiveness", headers=auth, params=_params(disjoint_brand)).json()
    assert disjoint["validation"]["cohort_comparable"] is False
    assert disjoint["validation"]["comparison_status"] == "insufficient_data"


# ============================================================
# 5. 人工反馈：创建、幂等、更正、审计、权限与品牌隔离
# ============================================================
def test_feedback_lifecycle_idempotency_correction_and_audit(client, admin, approver, editor, viewer, outsider, brand_a, brand_b):
    auth, admin_id = admin
    brand = create_brand(auth, "M32反馈闭环")
    _grant_brand_role(editor[1], brand, "content_editor")
    _grant_brand_role(viewer[1], brand, "viewer")
    exp = create_experiment(client, auth, brand)
    exp_id = uuid.UUID(exp["id"])
    a1 = _seed_anomaly(brand, exp_id, anomaly_type="exposure")
    a2 = _seed_anomaly(brand, exp_id, anomaly_type="exposure")
    other_exp = create_experiment(client, auth, brand_b)
    other_anomaly = _seed_anomaly(brand_b, uuid.UUID(other_exp["id"]))

    # 缺少幂等键拒绝
    r = client.post(
        API + "/feedback",
        headers=editor[0],
        json={"brand_id": str(brand), "anomaly_id": str(a1), "feedback_type": "false_positive", "note": "误报"},
    )
    assert_status(r, 400)
    assert error_code(r) == "IDEMPOTENCY_KEY_REQUIRED"

    # 客户端不得伪造 actor
    r = _create_feedback(client, editor[0], brand, a1, "false_positive", "误报", actor="fake-actor")
    assert_status(r, 422)

    key = _idem()
    created = _create_feedback(client, editor[0], brand, a1, "false_positive", "初次判定误报", key=key)
    assert_status(created, 200)
    fb1 = created.json()["feedback"]
    assert fb1["actor"] == editor[1]
    assert fb1["anomaly_id"] == str(a1)
    assert created.json()["idempotent_replay"] is False

    replay = _create_feedback(client, editor[0], brand, a1, "false_positive", "初次判定误报", key=key)
    assert_status(replay, 200)
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["feedback"]["id"] == fb1["id"]

    conflict = _create_feedback(client, editor[0], brand, a1, "confirmed", "不同参数", key=key)
    assert_status(conflict, 409)
    assert error_code(conflict) == "IDEMPOTENCY_CONFLICT"

    corrected = _create_feedback(
        client, approver[0], brand, a1, "confirmed", "复核后确认为有效异常",
        correction_of_id=fb1["id"],
    )
    assert_status(corrected, 200)
    fb2 = corrected.json()["feedback"]
    assert fb2["correction_of_id"] == fb1["id"]
    assert fb2["actor"] == approver[1]
    assert fb2["id"] != fb1["id"]

    with SessionLocal() as db:
        rows = list(db.scalars(
            select(GrowthExperimentMonitoringGovernanceFeedback).where(
                GrowthExperimentMonitoringGovernanceFeedback.anomaly_id == a1
            )
        ).all())
        assert len(rows) == 2
        # 数据库级追加约束：不可覆盖或删除审计记录
        rows[0].note = "篡改"
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        db.delete(rows[0])
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    listed = client.get(API + "/feedback", headers=auth, params={"brand_id": str(brand)}).json()
    assert listed["total"] == 2
    assert listed["summary"]["effective_feedback_anomalies"] == 1
    assert listed["summary"]["effective_by_type"]["confirmed"] == 1

    # 权限不足（viewer 只读）
    assert_status(_create_feedback(client, viewer[0], brand, a2), 403)
    # 跨品牌访问拒绝
    assert_status(_create_feedback(client, auth, brand, other_anomaly), 403)
    assert_status(_create_feedback(client, outsider[0], brand, a1), 403)
    assert_status(client.get(API + "/feedback", headers=outsider[0], params={"brand_id": str(brand)}), 403)
    # 更正必须关联同一异常
    assert_status(
        _create_feedback(client, approver[0], brand, a2, "confirmed", "跨异常更正", correction_of_id=fb1["id"]),
        400,
    )


# ============================================================
# 6. 未反馈异常不进入误报率分母
# ============================================================
def test_unfed_anomalies_excluded_from_false_positive_denominator(client, admin, editor, brand_a):
    auth, _ = admin
    brand = create_brand(auth, "M32未反馈排除")
    _grant_brand_role(editor[1], brand, "content_editor")
    exp = create_experiment(client, auth, brand)
    exp_id = uuid.UUID(exp["id"])
    for _ in range(3):
        _seed_run(brand, exp_id, status="succeeded")
    anomalies = [_seed_anomaly(brand, exp_id) for _ in range(3)]
    assert_status(_create_feedback(client, editor[0], brand, anomalies[0], "false_positive", "误报"), 200)
    assert_status(_create_feedback(client, editor[0], brand, anomalies[1], "confirmed", "有效"), 200)
    # anomalies[2] 未反馈

    overview = client.get(API + "/overview", headers=auth, params=_params(brand)).json()
    fb = overview["feedback_distribution"]
    assert fb["false_positive_denominator"] == 2
    assert fb["false_positive_ratio"] == 0.5
    assert fb["excluded_unfed_anomaly_count"] == 1

    listed = client.get(API + "/feedback", headers=auth, params={"brand_id": str(brand)}).json()
    assert listed["summary"]["false_positive_denominator"] == 2
    assert listed["summary"]["excluded_unfed_anomaly_count"] == 1


# ============================================================
# 7. 策略优化建议生成与人工审核状态流转
# ============================================================
def test_recommendations_generation_review_and_idempotency(client, admin, approver, editor, outsider, brand_a, brand_b):
    auth, _ = admin
    brand = create_brand(auth, "M32建议闭环")
    _grant_brand_role(editor[1], brand, "content_editor")
    exp = create_experiment(client, auth, brand)
    exp_id = uuid.UUID(exp["id"])
    for _ in range(3):
        _seed_run(brand, exp_id, status="insufficient_data")

    anomalies = [_seed_anomaly(brand, exp_id, anomaly_type="exposure", severity="high") for _ in range(3)]
    assert_status(_create_feedback(client, editor[0], brand, anomalies[0], "false_positive", "误报1"), 200)
    assert_status(_create_feedback(client, editor[0], brand, anomalies[1], "false_positive", "误报2"), 200)
    assert_status(_create_feedback(client, editor[0], brand, anomalies[2], "needs_investigation", "需调查"), 200)

    key = _idem()
    resp = client.post(API + "/recommendations", headers={**editor[0], "Idempotency-Key": key}, json=_params(brand))
    assert_status(resp, 200)
    body = resp.json()
    assert body["idempotent_replay"] is False
    assert body["total"] >= 3
    types = {x["recommendation_type"] for x in body["items"]}
    assert "high_false_positive" in types
    assert "severity_review" in types
    assert "data_unavailable_by_version" in types
    for item in body["items"]:
        assert item["status"] == "pending_review"
        assert item["evidence"]["window"]["window_start"] == START.isoformat()
        assert item["data_sufficiency"] in ("sufficient", "limited", "insufficient_data")
        assert item["risks_and_limits"]
        assert "不会自动修改" in item["non_binding_notice"]

    replay = client.post(API + "/recommendations", headers={**editor[0], "Idempotency-Key": key}, json=_params(brand))
    assert_status(replay, 200)
    assert replay.json()["idempotent_replay"] is True
    assert {x["id"] for x in replay.json()["items"]} == {x["id"] for x in body["items"]}

    conflict = client.post(
        API + "/recommendations",
        headers={**editor[0], "Idempotency-Key": key},
        json=_params(brand, start=START + timedelta(days=1)),
    )
    assert_status(conflict, 409)

    rec_id = next(x["id"] for x in body["items"] if x["recommendation_type"] == "high_false_positive")
    # 无审批权限拒绝
    assert_status(
        client.post(API + f"/recommendations/{rec_id}/review", headers={**editor[0], "Idempotency-Key": _idem()}, json={"status": "accepted", "note": "接受"}),
        403,
    )
    # 审核状态流转 pending_review -> accepted -> implemented
    r1 = client.post(
        API + f"/recommendations/{rec_id}/review",
        headers={**approver[0], "Idempotency-Key": _idem()},
        json={"status": "accepted", "note": "接受并进入人工复核"},
    )
    assert_status(r1, 200)
    assert r1.json()["recommendation"]["status"] == "accepted"
    assert r1.json()["review"]["actor"] == approver[1]

    # 非法流转
    illegal = client.post(
        API + f"/recommendations/{rec_id}/review",
        headers={**approver[0], "Idempotency-Key": _idem()},
        json={"status": "pending_review", "note": "非法回退"},
    )
    assert_status(illegal, 400)

    r2 = client.post(
        API + f"/recommendations/{rec_id}/review",
        headers={**approver[0], "Idempotency-Key": _idem()},
        json={"status": "implemented", "note": "人工按 M31 流程实施"},
    )
    assert_status(r2, 200)
    detail = client.get(API + f"/recommendations/{rec_id}", headers=auth).json()
    assert detail["status"] == "implemented"
    assert [x["to_status"] for x in detail["review_history"]] == ["accepted", "implemented"]

    # 审核幂等同键/异参
    review_key = _idem()
    rec2_id = next(x["id"] for x in body["items"] if x["recommendation_type"] == "severity_review")
    a1 = client.post(API + f"/recommendations/{rec2_id}/review", headers={**approver[0], "Idempotency-Key": review_key}, json={"status": "accepted", "note": "接受"})
    a2 = client.post(API + f"/recommendations/{rec2_id}/review", headers={**approver[0], "Idempotency-Key": review_key}, json={"status": "accepted", "note": "接受"})
    assert_status(a1, 200)
    assert_status(a2, 200)
    assert a2.json()["idempotent_replay"] is True
    assert_status(
        client.post(API + f"/recommendations/{rec2_id}/review", headers={**approver[0], "Idempotency-Key": review_key}, json={"status": "rejected", "note": "异参"}),
        409,
    )

    # 数据库级证据不可改写/不可删除
    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringGovernanceRecommendation, uuid.UUID(rec_id))
        row.title = "篡改标题"
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        db.delete(row)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    # 跨品牌建议访问拒绝
    other_brand = create_brand(auth, "M32建议跨品牌")
    other_exp = create_experiment(client, auth, other_brand)
    _seed_run(other_brand, uuid.UUID(other_exp["id"]), status="succeeded")
    assert_status(
        client.get(API + f"/recommendations/{rec_id}", headers=outsider[0]),
        403,
    )
    assert_status(client.get(API + "/recommendations", headers=outsider[0], params={"brand_id": str(brand_b)}), 403)


# ============================================================
# 8. 治理报告快照：范围/口径/证据引用与历史一致性
# ============================================================
def test_report_snapshot_immutability_and_evidence(client, admin, approver, brand_a):
    auth, _ = admin
    brand = create_brand(auth, "M32报告快照")
    exp = create_experiment(client, auth, brand)
    exp_id = uuid.UUID(exp["id"])
    policy_id, v1 = _create_policy(client, auth, brand)
    _publish_version(client, auth, approver[0], policy_id, v1["id"], v1["config"])
    for _ in range(3):
        _seed_run(brand, exp_id, status="succeeded", strategy_id=v1["strategy_id"], strategy_version=1)
    a1 = _seed_anomaly(brand, exp_id, strategy_id=v1["strategy_id"], strategy_version=1)
    _seed_anomaly(brand, exp_id, strategy_id=v1["strategy_id"], strategy_version=1)

    key = _idem()
    resp = client.post(
        API + "/reports",
        headers={**auth, "Idempotency-Key": key},
        json=_params(brand),
    )
    assert_status(resp, 200)
    report = resp.json()
    assert report["idempotent_replay"] is False
    assert report["data_scope"]["brand_id"] == str(brand)
    assert report["generated_at"]
    assert report["definitions"]["inspection_failure_rate"]["denominator"]
    snap = report["snapshot"]
    assert snap["inspection_operation"]["total"] == 3
    assert snap["anomaly_discovery_and_recovery"]["lifecycle"]["created"] == 2
    assert snap["evidence_refs"]["anomaly_ids"]
    assert "不能证明" in snap["causality_disclaimer"]
    assert snap["attention_directions"]

    replay = client.post(API + "/reports", headers={**auth, "Idempotency-Key": key}, json=_params(brand))
    assert_status(replay, 200)
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["id"] == report["id"]

    conflict = client.post(
        API + "/reports",
        headers={**auth, "Idempotency-Key": key},
        json=_params(brand, start=START + timedelta(days=1)),
    )
    assert_status(conflict, 409)

    # 历史数据变化后，报告快照保持原样
    for _ in range(4):
        _seed_run(brand, exp_id, status="failed")
    _seed_anomaly(brand, exp_id, severity="critical")
    assert_status(_create_feedback(client, auth, brand, a1, "false_positive", "误报"), 200)
    fetched = client.get(API + f"/reports/{report['id']}", headers=auth).json()
    assert fetched["snapshot"] == snap
    assert fetched["data_scope"] == report["data_scope"]
    assert fetched["immutable_snapshot"] is True

    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringGovernanceReport, uuid.UUID(report["id"]))
        row.snapshot = {}
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        db.delete(row)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    listed = client.get(API + "/reports", headers=auth, params={"brand_id": str(brand)}).json()
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == report["id"]


# ============================================================
# 9. M28/M29/M30/M31 回归与治理边界
# ============================================================
def test_regression_boundaries_and_no_auto_mutation(client, admin, approver, editor, brand_a):
    auth, _ = admin
    brand = create_brand(auth, "M32回归边界")
    _grant_brand_role(editor[1], brand, "content_editor")
    exp = create_experiment(client, auth, brand)
    exp_id = uuid.UUID(exp["id"])
    balanced_seed(exp_id, brand, per_variant=120)
    policy_id, v1 = _create_policy(client, auth, brand)
    v2 = _publish_version(client, auth, approver[0], policy_id, v1["id"], v1["config"])

    with SessionLocal() as db:
        decisions_before = db.scalar(select(GrowthDecision.id).where(GrowthDecision.brand_id == brand).limit(1))
        plans_before = db.scalar(select(GrowthExecutionPlan.id).where(GrowthExecutionPlan.brand_id == brand).limit(1))
        version_rows_before = len(list(db.scalars(select(GrowthExperimentMonitoringPolicyVersion).where(GrowthExperimentMonitoringPolicyVersion.brand_id == brand)).all()))

    # M30 巡检真实运行并固定 v1
    result = run_inspection(client, auth, brand, exp_id)
    assert result["status"] in ("succeeded", "succeeded_with_anomalies", "insufficient_data")
    runs = client.get(
        "/api/v1/growth-experiment-monitoring/inspection-runs",
        headers=auth,
        params={"brand_id": str(brand)},
    ).json()["items"]
    assert runs[0]["strategy_id"] == v2["strategy_id"]
    assert runs[0]["strategy_version"] == 2
    assert runs[0]["policy_version_id"] == v2["id"]
    assert runs[0]["policy_source"] == "active"

    # 治理操作（报告 + 建议生成 + 反馈）不得改动策略版本或创建 M29 决策/执行计划
    assert_status(client.post(API + "/reports", headers={**editor[0], "Idempotency-Key": _idem()}, json={"brand_id": str(brand)}), 200)
    assert_status(client.post(API + "/recommendations", headers={**editor[0], "Idempotency-Key": _idem()}, json={"brand_id": str(brand)}), 200)
    overview = client.get(API + "/overview", headers=auth, params={"brand_id": str(brand)}).json()
    assert overview["definitions"]["causality"]

    with SessionLocal() as db:
        assert db.scalar(select(GrowthDecision.id).where(GrowthDecision.brand_id == brand).limit(1)) == decisions_before
        assert db.scalar(select(GrowthExecutionPlan.id).where(GrowthExecutionPlan.brand_id == brand).limit(1)) == plans_before
        assert len(list(db.scalars(select(GrowthExperimentMonitoringPolicyVersion).where(GrowthExperimentMonitoringPolicyVersion.brand_id == brand)).all())) == version_rows_before
    assert_status(client.get(f"{POLICY_API}/{policy_id}/history", headers=auth), 200)


# ============================================================
# 9. P4-M32-R1：建议审核状态流转并发竞争（真实 PostgreSQL 行锁）
# ============================================================
def _pending_recommendation(client, admin, approver_auth, brand_name):
    auth, _ = admin
    brand = create_brand(auth, brand_name)
    exp = create_experiment(client, auth, brand)
    for _ in range(3):
        _seed_run(brand, uuid.UUID(exp["id"]), status="insufficient_data")
    resp = client.post(
        API + "/recommendations",
        headers={**approver_auth, "Idempotency-Key": _idem()},
        json=_params(brand),
    )
    assert_status(resp, 200)
    items = resp.json()["items"]
    assert items
    return uuid.UUID(items[0]["id"])


def _review_history(rec_id):
    with SessionLocal() as db:
        return list(
            db.scalars(
                select(GrowthExperimentMonitoringGovernanceRecommendationReview)
                .where(
                    GrowthExperimentMonitoringGovernanceRecommendationReview.recommendation_id == rec_id,
                    GrowthExperimentMonitoringGovernanceRecommendationReview.action == "review",
                )
                .order_by(
                    GrowthExperimentMonitoringGovernanceRecommendationReview.created_at,
                    GrowthExperimentMonitoringGovernanceRecommendationReview.id,
                )
            ).all()
        )


def _concurrent_reviews(client, rec_id, calls, approver_auth, monkeypatch):
    """用栅栏让多个真实 FastAPI 请求（独立 Session/事务）同时进入审核 Service。"""
    from app.routers import growth_experiment_monitoring_governance as router

    barrier = threading.Barrier(len(calls), timeout=15)
    original = router.recommendations_service.review_recommendation

    def gated(*args, **kwargs):
        barrier.wait(timeout=15)
        return original(*args, **kwargs)

    monkeypatch.setattr(router.recommendations_service, "review_recommendation", gated)
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures = [
            pool.submit(
                client.post,
                API + f"/recommendations/{rec_id}/review",
                headers={**approver_auth, "Idempotency-Key": key},
                json={"status": status, "note": note},
            )
            for key, status, note in calls
        ]
        return [future.result() for future in futures]


def test_concurrent_reviews_same_status_serialize_with_row_lock(client, admin, approver, monkeypatch):
    """场景 A：两个不同幂等键争抢同一 pending_review 状态，只有一个成功。"""
    rec_id = _pending_recommendation(client, admin, approver[0], "M32-R1并发争抢")
    key_a, key_b = _idem(), _idem()
    responses = _concurrent_reviews(
        client,
        rec_id,
        [
            (key_a, "accepted", "并发审核A"),
            (key_b, "accepted", "并发审核B"),
        ],
        approver[0],
        monkeypatch,
    )
    assert sorted(r.status_code for r in responses) == [200, 400]
    winner = next(r for r in responses if r.status_code == 200)
    loser = next(r for r in responses if r.status_code == 400)
    assert winner.json()["idempotent_replay"] is False
    assert error_code(loser) == "INVALID_RECOMMENDATION_TRANSITION"

    detail = client.get(API + f"/recommendations/{rec_id}", headers=admin[0]).json()
    assert detail["status"] == "accepted"
    reviews = _review_history(rec_id)
    assert len(reviews) == 1
    assert reviews[0].from_status == "pending_review"
    assert reviews[0].to_status == "accepted"
    assert reviews[0].idempotency_key == (
        key_a if winner.json()["review"]["idempotency_key"] == key_a else key_b
    )
    assert [r["from_status"] for r in detail["review_history"]] == ["pending_review"]
    assert [r["to_status"] for r in detail["review_history"]] == ["accepted"]


def test_concurrent_same_idempotency_replay_creates_single_audit(client, admin, approver, monkeypatch):
    """场景 B：相同幂等键与相同参数并发重放，仅产生一条审核记录。"""
    rec_id = _pending_recommendation(client, admin, approver[0], "M32-R1并发幂等")
    key = _idem()
    responses = _concurrent_reviews(
        client,
        rec_id,
        [
            (key, "accepted", "并发同键审核"),
            (key, "accepted", "并发同键审核"),
        ],
        approver[0],
        monkeypatch,
    )
    assert [r.status_code for r in responses] == [200, 200]
    assert sorted(r.json()["idempotent_replay"] for r in responses) == [False, True]
    assert {r.json()["review"]["id"] for r in responses} == {responses[0].json()["review"]["id"]}
    detail = client.get(API + f"/recommendations/{rec_id}", headers=admin[0]).json()
    assert detail["status"] == "accepted"
    assert len(_review_history(rec_id)) == 1


def test_audit_write_failure_rolls_back_status(client, admin, approver):
    """场景 C：审核记录写入失败时，建议状态更新必须完整回滚。"""
    rec_id = _pending_recommendation(client, admin, approver[0], "M32-R1审计失败回滚")

    def fail_audit(mapper, connection, target):
        if target.recommendation_id == rec_id and target.action == "review":
            raise RuntimeError("模拟审核记录写入失败")

    event.listen(GrowthExperimentMonitoringGovernanceRecommendationReview, "before_insert", fail_audit)
    try:
        with pytest.raises(RuntimeError, match="模拟审核记录写入失败"):
            client.post(
                API + f"/recommendations/{rec_id}/review",
                headers={**approver[0], "Idempotency-Key": _idem()},
                json={"status": "accepted", "note": "写入失败应回滚"},
            )
    finally:
        event.remove(GrowthExperimentMonitoringGovernanceRecommendationReview, "before_insert", fail_audit)

    with SessionLocal() as db:
        row = db.get(GrowthExperimentMonitoringGovernanceRecommendation, rec_id)
        assert row.status == "pending_review"
        audits = list(
            db.scalars(
                select(GrowthExperimentMonitoringGovernanceRecommendationReview).where(
                    GrowthExperimentMonitoringGovernanceRecommendationReview.recommendation_id == rec_id,
                    GrowthExperimentMonitoringGovernanceRecommendationReview.action == "review",
                )
            ).all()
        )
        assert audits == []
