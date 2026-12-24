"""P4-M30 增长实验运行监控与异常治理专项测试（真实 PostgreSQL + 真实 FastAPI）。

覆盖：健康度、SRM 统计口径、流量/指标/延迟异常、异常去重与生命周期、
并发巡检、幂等通知、Worker 失败恢复、权限与品牌隔离、人工决策边界。
"""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.auth.jwt import decode_token
from app.db.session import SessionLocal, get_db
from app.growth_experiment_monitoring import anomalies as anomaly_service
from app.growth_experiment_monitoring import health as health_service
from app.growth_experiment_monitoring import inspection as inspection_service
from app.growth_experiment_monitoring.rules import chi_square_sf, srm_check
from app.main import app
from app.models import (
    AutomationGovernanceNotification,
    Brand,
    GrowthExperiment,
    GrowthExperimentAnomaly,
    GrowthExperimentAnomalyHistory,
    GrowthExperimentAssignment,
    GrowthExperimentEvent,
    GrowthExperimentHealthCheck,
    GrowthExperimentInspectionRun,
    GrowthExperimentResultSnapshot,
    GrowthExperimentVariant,
    UserOrgMember,
)
from app.models.rbac import TeamMember, UserBrandPermission

API = "/api/v1/growth-experiment-monitoring"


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


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def error_code(resp) -> str:
    body = resp.json()
    return body.get("code") or body.get("detail", {}).get("code", "")


def register(client: TestClient, env, name: str):
    email = f"p4m30-{uuid.uuid4().hex[:12]}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M30 {name} Org {uuid.uuid4().hex[:8]}",
        },
    )
    assert_status(resp, 200)
    token = resp.json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    user_id = uuid.UUID(client.get("/api/v1/auth/me", headers=auth).json()["user"]["id"])
    with SessionLocal() as db:
        org_id = db.scalar(select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id))
    env["orgs"][token] = org_id
    env["users"][token] = user_id
    return auth, str(user_id)


@pytest.fixture(scope="module")
def admin(client, env):
    return register(client, env, "主账号")


def create_brand(auth: dict, name: str) -> uuid.UUID:
    user_id = uuid.UUID(decode_token(auth["Authorization"].split()[1])["sub"])
    with SessionLocal() as db:
        org_id = db.scalar(select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id))
        brand = Brand(
            name=name,
            slug=f"p4m30-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def create_experiment(client, auth, brand_id: uuid.UUID, **overrides) -> dict:
    payload = {
        "brand_id": str(brand_id),
        "name": f"M30实验-{uuid.uuid4().hex[:8]}",
        "description": "",
        "objective": "监控验证",
        "hypothesis": "假设",
        "experiment_type": "ab_test",
        "target_metrics": ["conversion_rate"],
        "guardrail_metrics": [],
        "target_sample_size": 100,
        "traffic_fraction": 1.0,
        "observation_window_minutes": 10080,
    }
    payload.update(overrides)
    resp = client.post("/api/v1/experiments", headers=auth, json=payload)
    assert_status(resp, 201)
    exp_id = resp.json()["id"]
    for name, is_control, weight in (("对照组", True, 50), ("实验组", False, 50)):
        r = client.post(
            f"/api/v1/experiments/{exp_id}/variants",
            headers=auth,
            json={"name": name, "description": "", "is_control": is_control, "traffic_weight": weight},
        )
        assert_status(r, 201)
    assert_status(client.post(f"/api/v1/experiments/{exp_id}/start", headers=auth, json={}), 200)
    return resp.json()


def variants_of(experiment_id: uuid.UUID) -> dict[str, uuid.UUID]:
    with SessionLocal() as db:
        rows = db.scalars(
            select(GrowthExperimentVariant).where(
                GrowthExperimentVariant.experiment_id == experiment_id
            )
        ).all()
        return {r.name: r.id for r in rows}


def seed_data(
    experiment_id: uuid.UUID,
    brand_id: uuid.UUID,
    *,
    assignments: list[tuple[str, uuid.UUID]],
    exposures: list[tuple[str, uuid.UUID, datetime, datetime | None, int]],
    conversions: list[tuple[str, uuid.UUID, datetime, datetime | None]] | None = None,
) -> None:
    """写入真实 assignment/event 记录；exposures 项含重复次数以验证去重。"""
    with SessionLocal() as db:
        for idx, (visitor, variant_id) in enumerate(assignments):
            db.add(
                GrowthExperimentAssignment(
                    experiment_id=experiment_id,
                    variant_id=variant_id,
                    brand_id=brand_id,
                    visitor_id=visitor,
                    assignment_key=uuid.uuid4().hex[:32],
                    source="manual",
                    assigned_at=datetime.now(UTC) - timedelta(hours=1),
                )
            )
        for idx, (visitor, variant_id, event_time, received_at, repeat) in enumerate(exposures):
            for dup in range(repeat):
                db.add(
                    GrowthExperimentEvent(
                        experiment_id=experiment_id,
                        variant_id=variant_id,
                        brand_id=brand_id,
                        event_type="experiment_exposure",
                        visitor_id=visitor,
                        event_id=f"exp-{uuid.uuid4().hex[:12]}-{idx}-{dup}",
                        event_time=event_time,
                        received_at=received_at or event_time,
                        source="manual",
                    )
                )
        for idx, (visitor, variant_id, event_time, received_at) in enumerate(conversions or []):
            db.add(
                GrowthExperimentEvent(
                    experiment_id=experiment_id,
                    variant_id=variant_id,
                    brand_id=brand_id,
                    event_type="experiment_conversion",
                    visitor_id=visitor,
                    event_id=f"cnv-{uuid.uuid4().hex[:12]}-{idx}",
                    event_time=event_time,
                    received_at=received_at or event_time,
                    source="manual",
                )
            )
        db.commit()


def balanced_seed(experiment_id: uuid.UUID, brand_id: uuid.UUID, *, per_variant: int = 120, exposure_ratio: float = 0.5, conversion_ratio: float = 0.2) -> None:
    vmap = variants_of(experiment_id)
    now = datetime.now(UTC)
    assignments, exposures, conversions = [], [], []
    for name, vid in vmap.items():
        for i in range(per_variant):
            visitor = f"{experiment_id.hex[:8]}-{name}-{i}"
            assignments.append((visitor, vid))
            if i < int(per_variant * exposure_ratio):
                t = now
                exposures.append((visitor, vid, t, t, 1))
                if i < int(per_variant * conversion_ratio):
                    conversions.append((visitor, vid, t, t))
    seed_data(experiment_id, brand_id, assignments=assignments, exposures=exposures, conversions=conversions)


def anomaly_rows(experiment_id: uuid.UUID) -> list[GrowthExperimentAnomaly]:
    with SessionLocal() as db:
        return list(
            db.scalars(
                select(GrowthExperimentAnomaly).where(
                    GrowthExperimentAnomaly.experiment_id == experiment_id
                )
            ).all()
        )


def run_inspection(client, auth, brand_id: uuid.UUID, experiment_id: uuid.UUID | None = None, *, idempotency_key: str | None = None):
    """每次调用代表一次新的用户操作，携带独立幂等键。"""
    resp = client.post(
        f"{API}/inspections",
        headers={**auth, "Idempotency-Key": idempotency_key or uuid.uuid4().hex},
        json={"brand_id": str(brand_id), "experiment_id": str(experiment_id) if experiment_id else None},
    )
    assert_status(resp, 200)
    return resp.json()




# ============================================================
# M30 专项测试（24 项要求）
# ============================================================


def test_m30_01_healthy_experiment(client, admin, env):
    """1. 正常实验健康度计算。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-01 健康度")
    exp = create_experiment(client, auth, brand_id)
    balanced_seed(uuid.UUID(exp["id"]), brand_id, per_variant=130, exposure_ratio=0.5, conversion_ratio=0.2)
    resp = client.get(f"{API}/experiments/{exp['id']}/health", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["srm"]["applicable"] is True
    assert body["srm"]["anomaly"] is False
    assert body["metrics"]["conversion"]["state"] == "observed"
    assert body["metrics"]["conversion"]["conversion_rate"] is not None
    assert body["definitions"]["rule_version"] == body["rule_version"] == "M30-R1"
    assert body["metrics"]["brand_id"] == str(brand_id)
    assert body["metrics"]["experiment_id"] == exp["id"]
    assert body["unresolved_anomaly_count"] == 0


def test_m30_02_no_exposure_unavailable(client, admin):
    """2. 没有曝光时的数据不可用状态。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-02 无曝光")
    exp = create_experiment(client, auth, brand_id)
    vmap = variants_of(uuid.UUID(exp["id"]))
    seed_data(
        uuid.UUID(exp["id"]), brand_id,
        assignments=[("u1", vmap["对照组"]), ("u2", vmap["实验组"])],
        exposures=[],
    )
    resp = client.get(f"{API}/experiments/{exp['id']}/health", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    assert body["status"] == "unavailable"
    assert body["metrics"]["conversion"]["conversion_rate"] is None
    assert body["metrics"]["conversion"]["state"] == "missing_collection"
    assert body["metrics"]["exposure"]["event_count"] == 0


def test_m30_03_zero_conversion_distinguished_from_missing(client, admin):
    """3. 零转化与数据缺失的区别。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-03 零转化")
    exp = create_experiment(client, auth, brand_id)
    balanced_seed(uuid.UUID(exp["id"]), brand_id, per_variant=120, exposure_ratio=0.6, conversion_ratio=0.0)
    body = client.get(f"{API}/experiments/{exp['id']}/health", headers=auth).json()
    assert body["metrics"]["conversion"]["state"] == "unverified"
    assert body["metrics"]["conversion"]["conversion_rate"] == 0.0
    assert "CONVERSION_ZERO_UNVERIFIED" in body["detected_codes"]
    assert body["metrics"]["data_quality"]["collection_state"] == "available"
    # 零转化不等于采集失败：无 critical 采集异常
    assert "COLLECTION_MISSING" not in body["detected_codes"]


def test_m30_04_srm_insufficient_sample_not_reported(client, admin):
    """4. 样本不足时不误报 SRM。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-04 样本不足")
    exp = create_experiment(client, auth, brand_id)
    vmap = variants_of(uuid.UUID(exp["id"]))
    now = datetime.now(UTC) - timedelta(minutes=5)
    seed_data(
        uuid.UUID(exp["id"]), brand_id,
        assignments=[(f"u{i}", vmap["对照组"] if i < 9 else vmap["实验组"]) for i in range(10)],
        exposures=[(f"u{i}", vmap["对照组"] if i < 9 else vmap["实验组"], now, now, 1) for i in range(10)],
    )
    body = client.get(f"{API}/experiments/{exp['id']}/health", headers=auth).json()
    assert body["srm"]["sufficient"] is False
    assert body["srm"]["anomaly"] is False
    assert body["srm"]["total_assignments"] == 10
    assert body["srm"]["min_assignments"] == 200
    assert "SRM_CHI_SQUARE" not in body["detected_codes"]
    assert body["status"] == "insufficient_data"


def test_m30_05_normal_ratio_no_anomaly(client, admin):
    """5. 正常分流比例不产生异常。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-05 正常比例")
    exp = create_experiment(client, auth, brand_id)
    balanced_seed(uuid.UUID(exp["id"]), brand_id, per_variant=130, exposure_ratio=0.6, conversion_ratio=0.2)
    body = client.get(f"{API}/experiments/{exp['id']}/traffic", headers=auth).json()
    assert body["srm"]["anomaly"] is False
    assert body["traffic_anomalies"] == []
    for item in body["variants"]:
        assert abs(item["actual_ratio"] - item["expected_ratio"]) < 0.05


def test_m30_06_abnormal_ratio_detected(client, admin):
    """6. 异常分流比例能被识别（含 SRM 卡方检验与流量偏差）。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-06 异常比例")
    exp = create_experiment(client, auth, brand_id)
    vmap = variants_of(uuid.UUID(exp["id"]))
    now = datetime.now(UTC) - timedelta(minutes=5)
    assignments = [(f"u{i}", vmap["对照组"] if i < 245 else vmap["实验组"]) for i in range(250)]
    exposures = [(v, vid, now, now, 1) for v, vid in assignments]
    seed_data(
        uuid.UUID(exp["id"]), brand_id,
        assignments=assignments, exposures=exposures,
        conversions=[(v, vid, now, now) for v, vid in assignments[:40]],
    )
    body = client.get(f"{API}/experiments/{exp['id']}/traffic", headers=auth).json()
    assert body["srm"]["applicable"] is True
    assert body["srm"]["anomaly"] is True
    assert body["srm"]["chi_square"] > 0
    assert body["srm"]["df"] == 1
    assert body["srm"]["p_value"] < body["srm"]["alpha"]
    codes = {a["anomaly_code"] for a in body["traffic_anomalies"]}
    assert "SRM_CHI_SQUARE" in codes
    assert "TRAFFIC_RATIO_DEVIATION" in codes
    assert "不直接判定实验无效" in next(a["description"] for a in body["traffic_anomalies"] if a["anomaly_code"] == "SRM_CHI_SQUARE")


def test_m30_07_duplicate_events_no_visitor_inflation(client, admin):
    """7. 重复事件不会错误放大去重访客数。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-07 重复事件")
    exp = create_experiment(client, auth, brand_id)
    vmap = variants_of(uuid.UUID(exp["id"]))
    now = datetime.now(UTC) - timedelta(minutes=5)
    seed_data(
        uuid.UUID(exp["id"]), brand_id,
        assignments=[(f"u{i}", vmap["对照组"] if i % 2 == 0 else vmap["实验组"]) for i in range(60)],
        exposures=[
            (f"u{i}", vmap["对照组"] if i % 2 == 0 else vmap["实验组"], now, now, 3)
            for i in range(60)
        ],
        conversions=[(f"u{i}", (vmap["对照组"] if i % 2 == 0 else vmap["实验组"]), now, now) for i in range(0, 60, 2)],
    )
    body = client.get(f"{API}/experiments/{exp['id']}/metrics", headers=auth).json()
    assert body["exposure"]["event_count"] == 180
    assert body["exposure"]["valid_distinct_visitors"] == 60
    assert body["exposure"]["repeat_event_ratio"] == pytest.approx(2 / 3, rel=1e-3)
    assert body["conversion"]["distinct_visitors"] == 30
    assert body["conversion"]["conversion_rate"] == pytest.approx(0.5, rel=1e-6)


def test_m30_08_ingestion_delay_detected(client, admin):
    """8. 数据延迟能够正确识别。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-08 延迟")
    exp = create_experiment(client, auth, brand_id)
    vmap = variants_of(uuid.UUID(exp["id"]))
    now = datetime.now(UTC)
    event_time = now - timedelta(minutes=20)
    received_at = now + timedelta(minutes=200)
    assignments = [(f"u{i}", vmap["对照组"] if i % 2 == 0 else vmap["实验组"]) for i in range(20)]
    seed_data(
        uuid.UUID(exp["id"]), brand_id,
        assignments=assignments,
        exposures=[(v, vid, event_time, received_at, 1) for v, vid in assignments],
    )
    body = client.get(f"{API}/experiments/{exp['id']}/health", headers=auth).json()
    assert "INGESTION_DELAY" in body["detected_codes"]
    assert body["metrics"]["data_quality"]["max_ingestion_lag_minutes"] >= 200
    assert body["status"] == "critical"


def test_m30_09_cross_brand_access_denied(client, admin, env):
    """9. 跨品牌访问被拒绝。"""
    auth, _ = admin
    brand_a = create_brand(auth, "M30-09-A")
    brand_b = create_brand(auth, "M30-09-B")
    exp_a = create_experiment(client, auth, brand_a)
    # 注册第二个组织用户，仅属自己组织；对 A 品牌资源一律 403
    other_auth, _ = register(client, env, "外部用户")
    for path in (
        f"{API}/experiments/{exp_a['id']}/health",
        f"{API}/experiments/{exp_a['id']}/metrics",
        f"{API}/experiments/{exp_a['id']}/traffic",
        f"{API}/anomalies?brand_id={brand_a}",
        f"{API}/inspection-runs?brand_id={brand_a}",
    ):
        assert_status(client.get(path, headers=other_auth), 403)
    assert_status(
        client.post(f"{API}/inspections", headers=other_auth, json={"brand_id": str(brand_a)}), 403
    )
    assert brand_b != brand_a


def test_m30_10_unauthorized_user_cannot_handle_anomaly(client, admin, env):
    """10. 越权用户不能处理异常。"""
    auth, owner_id = admin
    brand_id = create_brand(auth, "M30-10 权限")
    exp = create_experiment(client, auth, brand_id)
    run = run_inspection(client, auth, brand_id, uuid.UUID(exp["id"]))
    assert run["status"] == "succeeded_with_anomalies"
    anomaly = anomaly_rows(uuid.UUID(exp["id"]))[0]

    # 创建同组织只读用户：无任何 content.edit
    other = register(client, env, "只读用户")[0]
    other_uid = decode_token(other["Authorization"].split()[1])["sub"]
    with SessionLocal() as db:
        db.execute(
            TeamMember.__table__.update()
            .where(TeamMember.user_id == uuid.UUID(other_uid))
            .values(role_code="viewer")
        )
        db.execute(
            UserOrgMember.__table__.update()
            .where(UserOrgMember.user_id == uuid.UUID(other_uid))
            .values(role_code="viewer")
        )
        db.add(UserBrandPermission(user_id=uuid.UUID(other_uid), brand_id=brand_id, role_code="viewer"))
        db.commit()
    resp = client.post(
        f"{API}/anomalies/{anomaly.id}/acknowledge", headers=other, json={"note": "越权操作"}
    )
    assert_status(resp, 403)
    assert owner_id


def test_m30_11_12_repeated_inspection_dedup_and_update(client, admin):
    """11/12. 相同异常重复巡检不重复创建，持续存在时更新原记录。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-11 去重")
    exp = create_experiment(client, auth, brand_id)
    balanced_seed(uuid.UUID(exp["id"]), brand_id, per_variant=120, exposure_ratio=0.6, conversion_ratio=0.0)
    run1 = run_inspection(client, auth, brand_id, uuid.UUID(exp["id"]))
    run2 = run_inspection(client, auth, brand_id, uuid.UUID(exp["id"]))
    assert run1["status"] == run2["status"] == "succeeded_with_anomalies"
    rows = anomaly_rows(uuid.UUID(exp["id"]))
    zero = [r for r in rows if r.anomaly_code == "CONVERSION_ZERO_UNVERIFIED"]
    assert len(zero) == 2
    assert all(r.occurrence_count == 2 for r in zero)
    with SessionLocal() as db:
        history = list(
            db.scalars(
                select(GrowthExperimentAnomalyHistory)
                .where(GrowthExperimentAnomalyHistory.anomaly_id == zero[0].id)
                .order_by(GrowthExperimentAnomalyHistory.created_at)
            ).all()
        )
    assert [h.action for h in history] == ["detected", "persisted"]


def test_m30_13_recovery_resolves_anomaly(client, admin):
    """13. 异常恢复后能够关闭或解决。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-13 恢复")
    exp = create_experiment(client, auth, brand_id)
    vmap = variants_of(uuid.UUID(exp["id"]))
    now = datetime.now(UTC) - timedelta(minutes=5)
    exp_id = uuid.UUID(exp["id"])
    seed_data(
        exp_id, brand_id,
        assignments=[(f"u{i}", vmap["对照组"] if i < 15 else vmap["实验组"]) for i in range(20)],
        exposures=[(f"u{i}", vmap["对照组"], now, now, 1) for i in range(15)],
        conversions=[(f"u{i}", vmap["对照组"], now, now) for i in range(5)],
    )
    run_inspection(client, auth, brand_id, exp_id)
    rows = [r for r in anomaly_rows(exp_id) if r.anomaly_code == "EXPOSURE_MISSING"]
    assert len(rows) == 1
    assert rows[0].status == "open"

    # 补齐实验组曝光与转化后再次巡检 → 自动恢复解决
    with SessionLocal() as db:
        for i in range(15, 20):
            db.add(
                GrowthExperimentEvent(
                    experiment_id=exp_id, variant_id=vmap["实验组"], brand_id=brand_id,
                    event_type="experiment_exposure", visitor_id=f"u{i}",
                    event_id=f"recover-exp-{i}", event_time=now, received_at=now, source="manual",
                )
            )
            db.add(
                GrowthExperimentEvent(
                    experiment_id=exp_id, variant_id=vmap["实验组"], brand_id=brand_id,
                    event_type="experiment_conversion", visitor_id=f"u{i}",
                    event_id=f"recover-cnv-{i}", event_time=now, received_at=now, source="manual",
                )
            )
        db.commit()
    run_inspection(client, auth, brand_id, exp_id)
    with SessionLocal() as db:
        updated = db.get(GrowthExperimentAnomaly, rows[0].id)
        assert updated.status == "resolved"
        assert updated.resolved_at is not None
        history = list(
            db.scalars(
                select(GrowthExperimentAnomalyHistory).where(
                    GrowthExperimentAnomalyHistory.anomaly_id == rows[0].id
                )
            ).all()
        )
        assert any(h.action == "auto_resolved" for h in history)


def test_m30_14_reappearance_reopens(client, admin):
    """14. 异常再次出现能够正确重新打开。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-14 重现")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])
    balanced_seed(exp_id, brand_id, per_variant=40, exposure_ratio=0.6, conversion_ratio=0.0)
    run_inspection(client, auth, brand_id, exp_id)
    row = next(r for r in anomaly_rows(exp_id) if r.anomaly_code == "CONVERSION_ZERO_UNVERIFIED")
    assert row.status == "open"
    assert_status(client.post(f"{API}/anomalies/{row.id}/resolve", headers=auth, json={"note": "人工解决"}), 200)
    # 补齐该变体转化 → 恢复验证自动关闭
    with SessionLocal() as db:
        now = datetime.now(UTC)
        exposed = list(
            db.scalars(
                select(GrowthExperimentEvent.visitor_id).where(
                    GrowthExperimentEvent.experiment_id == exp_id,
                    GrowthExperimentEvent.variant_id == row.variant_id,
                    GrowthExperimentEvent.event_type == "experiment_exposure",
                ).distinct()
            ).all()
        )
        for i, visitor in enumerate(exposed):
            db.add(
                GrowthExperimentEvent(
                    experiment_id=exp_id, variant_id=row.variant_id, brand_id=brand_id,
                    event_type="experiment_conversion", visitor_id=visitor,
                    event_id=f"reappear-recover-{i}", event_time=now, received_at=now, source="manual",
                )
            )
        db.commit()
    run_inspection(client, auth, brand_id, exp_id)
    with SessionLocal() as db:
        obj = db.get(GrowthExperimentAnomaly, row.id)
        assert obj.status == "resolved"
        # 再次丢失该变体全部转化事件 → 异常重新出现并重新打开
        db.execute(
            GrowthExperimentEvent.__table__.delete().where(
                GrowthExperimentEvent.experiment_id == exp_id,
                GrowthExperimentEvent.variant_id == row.variant_id,
                GrowthExperimentEvent.event_type == "experiment_conversion",
            )
        )
        db.commit()
    run_inspection(client, auth, brand_id, exp_id)
    with SessionLocal() as db:
        obj = db.get(GrowthExperimentAnomaly, row.id)
        assert obj.status == "reopened"
        assert obj.reopen_count == 1
        assert obj.resolved_at is None


def test_m30_15_concurrent_inspection_no_duplicate(client, admin):
    """15. 并发巡检不会创建重复异常（真实数据库唯一约束 + 行锁）。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-15 并发")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])
    balanced_seed(exp_id, brand_id, per_variant=120, exposure_ratio=0.6, conversion_ratio=0.0)
    with SessionLocal() as db:
        eval_result = health_service.evaluate_health(
            db, db.get(GrowthExperiment, exp_id), window_minutes=60, actor="test"
        )

    def worker(_):
        with SessionLocal() as db:
            anomaly_service.reconcile_anomalies(db, eval_result, actor="test", experiment_name="并发实验")
            db.commit()

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(worker, range(6)))
    rows = [r for r in anomaly_rows(exp_id) if r.anomaly_code == "CONVERSION_ZERO_UNVERIFIED"]
    assert len(rows) == 2
    assert sum(r.occurrence_count for r in rows) == 12


def db_get_experiment(experiment_id: uuid.UUID) -> GrowthExperiment:
    with SessionLocal() as db:
        return db.get(GrowthExperiment, experiment_id)


def test_m30_16_notification_idempotent(client, admin, env):
    """16. 通知具有幂等保护（同一异常重复巡检不重复发送）。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-16 通知")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])
    balanced_seed(exp_id, brand_id, per_variant=120, exposure_ratio=0.6, conversion_ratio=0.0)
    run_inspection(client, auth, brand_id, exp_id)
    run_inspection(client, auth, brand_id, exp_id)
    anomaly_ids = {
        str(r.id) for r in anomaly_rows(exp_id) if r.anomaly_code == "CONVERSION_ZERO_UNVERIFIED"
    }
    assert len(anomaly_ids) == 2
    with SessionLocal() as db:
        rows = list(
            db.scalars(
                select(AutomationGovernanceNotification).where(
                    AutomationGovernanceNotification.brand_id == brand_id,
                    AutomationGovernanceNotification.notification_type == "experiment_anomaly",
                )
            ).all()
        )
        assert len(rows) == 2
        assert {r.payload.get("anomaly_id") for r in rows} == anomaly_ids


def test_m30_17_worker_failure_recoverable(client, admin, monkeypatch):
    """17. Worker 失败后可恢复（失败不写健康结论，重试后成功）。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-17 失败恢复")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])
    balanced_seed(exp_id, brand_id, per_variant=120, exposure_ratio=0.6, conversion_ratio=0.2)
    with SessionLocal() as db:
        run = GrowthExperimentInspectionRun(
            brand_id=brand_id, experiment_id=exp_id,
            slot_at=datetime.now(UTC), idempotency_key="test-fail-recovery",
            status="pending", requested_by="test", rule_version="M30-R1",
        )
        db.add(run)
        db.commit()
        run_id = run.id
    claimed = inspection_service.claim_runs(SessionLocal(), run_ids=[run_id], worker_id="w1")
    assert claimed == [run_id]

    def boom(*args, **kwargs):
        raise RuntimeError("模拟 Worker 执行异常")

    monkeypatch.setattr("app.growth_experiment_monitoring.inspection.evaluate_health", boom)
    with SessionLocal() as db, pytest.raises(RuntimeError, match="模拟 Worker 执行异常"):
        inspection_service.execute_run(db, run_id, worker_id="w1")
    with SessionLocal() as db:
        failed = db.get(GrowthExperimentInspectionRun, run_id)
        assert failed.status == "failed"
        assert failed.error_code == "INSPECTION_EXECUTION_FAILED"
        assert db.scalar(
            select(func.count(GrowthExperimentHealthCheck.id)).where(
                GrowthExperimentHealthCheck.inspection_run_id == run_id
            )
        ) == 0
    monkeypatch.undo()
    # 恢复：重置为 pending，由 Worker 重新领取执行
    with SessionLocal() as db:
        obj = db.get(GrowthExperimentInspectionRun, run_id)
        obj.status = "pending"
        obj.attempts = 0
        db.commit()
    inspection_service.claim_runs(SessionLocal(), run_ids=[run_id], worker_id="w2")
    with SessionLocal() as db:
        result = inspection_service.execute_run(db, run_id, worker_id="w2")
    assert result["status"] in ("succeeded", "succeeded_with_anomalies")


def test_m30_18_multi_worker_state_consistent(client, admin):
    """18. 多 Worker 并发下状态一致（租约 + SKIP LOCKED）。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-18 多 Worker")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])
    balanced_seed(exp_id, brand_id, per_variant=120, exposure_ratio=0.6, conversion_ratio=0.0)
    with SessionLocal() as db:
        runs = [
            GrowthExperimentInspectionRun(
                brand_id=brand_id, experiment_id=exp_id, slot_at=datetime.now(UTC),
                idempotency_key=f"multi-worker-{i}", status="pending", requested_by="test",
                rule_version="M30-R1",
            )
            for i in range(3)
        ]
        db.add_all(runs)
        db.commit()
        ids = [r.id for r in runs]

    def claim(worker_id: str):
        with SessionLocal() as db:
            return inspection_service.claim_runs(db, worker_id=worker_id, limit=3, run_ids=ids)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(claim, ["w-a", "w-b", "w-c"]))
    claimed_ids = [rid for group in results for rid in group]
    assert len(claimed_ids) == len(set(claimed_ids)) == 3
    with SessionLocal() as db:
        rows = list(
            db.scalars(
                select(GrowthExperimentInspectionRun).where(
                    GrowthExperimentInspectionRun.id.in_(ids)
                )
            ).all()
        )
        assert all(r.status == "running" and r.lease_token for r in rows)
        # 新 Worker 不能重复领取未过期的租约
        assert inspection_service.claim_runs(db, worker_id="w-d", limit=3, run_ids=ids) == []
        for r in rows:
            inspection_service.execute_run(db, r.id, worker_id=r.worker_id)
    with SessionLocal() as db:
        final = list(
            db.scalars(
                select(GrowthExperimentInspectionRun).where(
                    GrowthExperimentInspectionRun.id.in_(ids)
                )
            ).all()
        )
        assert all(r.status == "succeeded_with_anomalies" and r.finished_at for r in final)
    assert len([r for r in anomaly_rows(exp_id) if r.anomaly_code == "CONVERSION_ZERO_UNVERIFIED"]) == 2


def test_m30_19_illegal_transition_rejected(client, admin):
    """19. 非法异常状态转换被拒绝且保留拒绝历史。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-19 状态机")
    exp = create_experiment(client, auth, brand_id)
    run_inspection(client, auth, brand_id, uuid.UUID(exp["id"]))
    anomaly = anomaly_rows(uuid.UUID(exp["id"]))[0]
    assert anomaly.status == "open"
    assert_status(client.post(f"{API}/anomalies/{anomaly.id}/resolve", headers=auth, json={"note": "解决"}), 200)
    resp = client.post(f"{API}/anomalies/{anomaly.id}/acknowledge", headers=auth, json={"note": "非法"})
    assert_status(resp, 409)
    assert error_code(resp) == "INVALID_ANOMALY_TRANSITION"
    with SessionLocal() as db:
        assert db.scalar(
            select(func.count(GrowthExperimentAnomalyHistory.id)).where(
                GrowthExperimentAnomalyHistory.anomaly_id == anomaly.id,
                GrowthExperimentAnomalyHistory.action == "rejected_acknowledge",
            )
        ) == 1


def test_m30_20_audit_history_all_actions(client, admin):
    """20. 所有异常操作均有审计历史。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-20 历史")
    exp = create_experiment(client, auth, brand_id)
    run_inspection(client, auth, brand_id, uuid.UUID(exp["id"]))
    anomaly = anomaly_rows(uuid.UUID(exp["id"]))[0]
    for action in ("acknowledge", "investigate", "resolve"):
        assert_status(
            client.post(f"{API}/anomalies/{anomaly.id}/{action}", headers=auth, json={"note": f"{action} 说明"}),
            200,
        )
    resp = client.get(f"{API}/anomalies/{anomaly.id}/history", headers=auth)
    assert_status(resp, 200)
    items = resp.json()["items"]
    assert [i["action"] for i in items] == ["detected", "acknowledge", "investigate", "resolve"]
    assert all(i["actor"] and i["created_at"] for i in items)
    assert items[1]["to_status"] == "acknowledged"
    assert items[3]["to_status"] == "resolved"
    assert "解决" not in items[1]["note"]


def test_m30_21_manual_inspection_permission(client, admin, env):
    """21. 手动巡检受权限控制。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-21 巡检权限")
    exp = create_experiment(client, auth, brand_id)
    viewer, _ = register(client, env, "巡检只读")
    viewer_uid = decode_token(viewer["Authorization"].split()[1])["sub"]
    with SessionLocal() as db:
        db.execute(
            TeamMember.__table__.update()
            .where(TeamMember.user_id == uuid.UUID(viewer_uid))
            .values(role_code="viewer")
        )
        db.execute(
            UserOrgMember.__table__.update()
            .where(UserOrgMember.user_id == uuid.UUID(viewer_uid))
            .values(role_code="viewer")
        )
        db.add(UserBrandPermission(user_id=uuid.UUID(viewer_uid), brand_id=brand_id, role_code="viewer"))
        db.commit()
    resp = client.post(
        f"{API}/inspections",
        headers=viewer,
        json={"brand_id": str(brand_id), "experiment_id": exp["id"]},
    )
    assert_status(resp, 403)
    assert run_inspection(client, auth, brand_id, uuid.UUID(exp["id"]))["id"]


def test_m30_22_monitoring_does_not_bypass_human_flow(client, admin):
    """22. 监控系统不能绕过人工实验管理流程。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-22 人工边界")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])
    balanced_seed(exp_id, brand_id, per_variant=130, exposure_ratio=0.6, conversion_ratio=0.2)
    run = run_inspection(client, auth, brand_id, exp_id)
    assert run["status"] in ("succeeded", "succeeded_with_anomalies")
    with SessionLocal() as db:
        assert db.get(GrowthExperiment, exp_id).status == "running"
        assert db.scalar(
            select(func.count(GrowthExperimentResultSnapshot.id)).where(
                GrowthExperimentResultSnapshot.experiment_id == exp_id
            )
        ) == 0
    # 未通过人工 complete / review 流程，不存在任何结果快照或决策捷径


def test_m30_23_m28_semantics_intact(client, admin):
    """23. M28 分流、分组、结果快照语义不退化。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-23 M28回归")
    exp = create_experiment(client, auth, brand_id)
    balanced_seed(uuid.UUID(exp["id"]), brand_id, per_variant=130, exposure_ratio=0.6, conversion_ratio=0.2)
    analytics = client.get(f"/api/v1/experiments/{exp['id']}/analytics", headers=auth)
    assert_status(analytics, 200)
    assert analytics.json()["conversion_health"]["state"] == "observed"
    assert_status(client.post(f"/api/v1/experiments/{exp['id']}/complete", headers=auth, json={}), 200)
    results = client.get(f"/api/v1/experiments/{exp['id']}/results", headers=auth)
    assert_status(results, 200)
    assert results.json()["items"][0]["analytics"]["conversion_health"]["state"] == "observed"
    # 巡检不写回 M28 快照
    before = results.json()["items"][0]["created_at"]
    run_inspection(client, auth, brand_id, uuid.UUID(exp["id"]))
    after = client.get(f"/api/v1/experiments/{exp['id']}/results", headers=auth).json()["items"][0]["created_at"]
    assert before == after


def test_m30_24_srm_math_and_m29_semantics(client, admin):
    """24. 卡方统计边界 + M29 决策执行闭环语义不退化。"""
    auth, _ = admin
    check = srm_check({"a": 100, "b": 100}, {"a": 50, "b": 50})
    assert check["applicable"] is True and check["anomaly"] is False
    assert check["chi_square"] == 0.0 and check["p_value"] == 1.0
    assert chi_square_sf(0.0, 1) == 1.0
    skewed = srm_check({"a": 150, "b": 50}, {"a": 50, "b": 50})
    assert skewed["anomaly"] is True and skewed["p_value"] < 0.001
    assert skewed["severity"] == "critical"
    # M29 接口仍可用，且不受 M30 巡检影响
    brand_id = create_brand(auth, "M30-24 M29边界")
    resp = client.get(f"/api/v1/growth-experiment-effect/candidates?brand_id={brand_id}", headers=auth)
    assert_status(resp, 200)
    assert isinstance(resp.json()["items"], list)
