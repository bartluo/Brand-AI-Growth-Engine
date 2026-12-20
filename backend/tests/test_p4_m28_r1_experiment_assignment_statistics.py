# P4-M28-R1 实验分流与统计口径定点修复专项测试。
#
# 覆盖（真实 PostgreSQL + 真实 RBAC）：
#   1. 未分配访客曝光被拒绝；2. 未分配访客转化被拒绝；3. 提交错误 variant_id 被拒绝；
#   4. 访客不能通过事件接口更改实验组；5. 正确分配访客曝光成功；
#   6. 正确分配访客跨会话转化成功；7. 跨品牌事件被拒绝；8. traffic_fraction 稳定准入/排除；
#   9. 相同访客重复准入结果一致；10. 不同实验独立准入；11. 已有分配不因比例调整改变；
#   12. 零转化率 0.0 / 无曝光率 None；13. 转化分子只统计有效分配且有效曝光访客；
#   14. 异常检测区分真实零转化与转化数据源缺失。
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.db.session import SessionLocal, get_db
from app.growth_experiments.analytics import analyze_experiment
from app.growth_experiments.assignment import traffic_admitted
from app.main import app
from app.models import (
    Brand,
    GrowthExperiment,
    GrowthExperimentAssignment,
    GrowthExperimentEvent,
    GrowthExperimentVariant,
    TrackingProperty,
    UserBrandPermission,
    UserOrgMember,
)
from fastapi.testclient import TestClient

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
    # 本文件的每个测试都通过 register() 新建独立组织与品牌（org_name 带随机后缀），
    # 天然与其它测试文件隔离，因此不对共享表做 TRUNCATE，避免清掉 conftest 的全局测试品牌。
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def error_code(resp) -> str:
    body = resp.json()
    return body.get("code") or body.get("error") or (body.get("detail") or {}).get("code")


def register(client: TestClient, env, name: str):
    email = f"p4m28r1-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M28-R1 {name} Org {uuid.uuid4().hex[:8]}",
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
    return register(client, env, "R1 主账号")


def create_brand(auth: dict, name: str) -> uuid.UUID:
    from app.auth.jwt import decode_token

    user_id = uuid.UUID(decode_token(auth["Authorization"].split()[1])["sub"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
        brand = Brand(
            name=name,
            slug=f"p4m28r1-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def create_tracking_property(db, brand_id: uuid.UUID, key: str, *, require_consent: bool = False) -> uuid.UUID:
    prop = TrackingProperty(
        brand_id=brand_id,
        property_name=f"t-{key}",
        public_tracking_key=key,
        tracking_status="active",
        allowed_domains=[],
        configuration={"require_consent": require_consent},
    )
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return prop.id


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


def api_create_experiment(client, auth, brand_id: uuid.UUID, **overrides) -> dict:
    resp = client.post("/api/v1/experiments", headers=auth, json=exp_payload(brand_id, **overrides))
    assert_status(resp, 201)
    return resp.json()


def api_add_variant(client, auth, experiment_id, name: str, *, is_control: bool, weight: int) -> dict:
    resp = client.post(
        f"/api/v1/experiments/{experiment_id}/variants",
        headers=auth,
        json={"name": name, "description": "", "is_control": is_control, "traffic_weight": weight},
    )
    assert_status(resp, 201)
    return resp.json()


def api_build_experiment(client, auth, brand_id: uuid.UUID, **overrides) -> dict:
    experiment = api_create_experiment(client, auth, brand_id, **overrides)
    api_add_variant(client, auth, experiment["id"], "对照组", is_control=True, weight=50)
    api_add_variant(client, auth, experiment["id"], "实验组", is_control=False, weight=50)
    return experiment


def api_start(client, auth, experiment_id, expected: int = 200) -> dict:
    resp = client.post(f"/api/v1/experiments/{experiment_id}/start", headers=auth, json={})
    assert_status(resp, expected)
    return resp.json()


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


def db_assign(
    db,
    experiment_id: uuid.UUID,
    variant_id: uuid.UUID,
    brand_id: uuid.UUID,
    visitor_id: str,
    assigned_at: datetime,
    session_id: str | None = None,
):
    db.add(
        GrowthExperimentAssignment(
            experiment_id=experiment_id,
            variant_id=variant_id,
            brand_id=brand_id,
            visitor_id=visitor_id,
            session_id=session_id,
            assignment_key="test",
            source="test",
            assigned_at=assigned_at,
        )
    )
    db.commit()


def db_event(
    db,
    experiment_id: uuid.UUID,
    variant_id: uuid.UUID,
    brand_id: uuid.UUID,
    visitor_id: str,
    event_type: str,
    event_id: str,
    event_time: datetime,
    session_id: str | None = None,
):
    db.add(
        GrowthExperimentEvent(
            experiment_id=experiment_id,
            variant_id=variant_id,
            brand_id=brand_id,
            event_type=event_type,
            visitor_id=visitor_id,
            session_id=session_id,
            event_id=event_id,
            config_version=1,
            source="test",
            context={},
            consent_state="granted",
            event_time=event_time,
        )
    )
    db.commit()


def experiment_salt(experiment_id: uuid.UUID) -> str:
    with SessionLocal() as db:
        return db.scalar(select(GrowthExperiment.salt).where(GrowthExperiment.id == experiment_id))


def assignment_count(experiment_id: uuid.UUID, visitor_id: str | None = None) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(GrowthExperimentAssignment).where(
            GrowthExperimentAssignment.experiment_id == experiment_id
        )
        if visitor_id is not None:
            stmt = stmt.where(GrowthExperimentAssignment.visitor_id == visitor_id)
        return db.scalar(stmt) or 0


def _event_payload(key: str, experiment_id: str, variant_id, visitor_id: str, event_id: str, event_type: str):
    return {
        "tracking_key": key,
        "events": [
            {
                "event_type": event_type,
                "experiment_id": experiment_id,
                "variant_id": str(variant_id) if variant_id else None,
                "visitor_id": visitor_id,
                "event_id": event_id,
                "consent": "granted",
            }
        ],
    }


def _running_experiment_with_data(client, auth, brand_id, *, fraction: float = 1.0, **overrides):
    """创建一个已启动实验，返回 (experiment, variants)。

    默认把观察窗口显式设为 [T0-1h, T0+1h]，使所有以 T0 为时间戳的事件落入转化窗口；
    可通过 **overrides 覆盖 start_at / end_at / target_sample_size 等创建参数。
    """
    window = {
        "start_at": T0 - timedelta(hours=1),
        "end_at": T0 + timedelta(hours=1),
    }
    window.update(overrides)
    experiment = api_build_experiment(
        client, auth, brand_id, traffic_fraction=fraction, **window
    )
    api_start(client, auth, experiment["id"])
    variants = db_variants(uuid.UUID(experiment["id"]))
    return experiment, variants


# ============================================================
# 1. 未分配访客曝光被拒绝
# ============================================================


def test_r1_unassigned_visitor_exposure_rejected(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-未分配曝光")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key)
    experiment, variants = _running_experiment_with_data(client, auth, brand_id)
    payload = _event_payload(key, experiment["id"], variants["对照组"].id, "visitor-nope", "e-1", "experiment_exposure")
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    body = resp.json()
    assert body["rejected"] == 1
    assert body["accepted"] == 0
    assert body["results"][0]["reason"] == "assignment_not_found"
    # 不静默计入分析：无任何事件行
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count()).select_from(GrowthExperimentEvent).where(
                GrowthExperimentEvent.experiment_id == uuid.UUID(experiment["id"])
            )
        )
        assert count == 0


# ============================================================
# 2. 未分配访客转化被拒绝
# ============================================================


def test_r1_unassigned_visitor_conversion_rejected(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-未分配转化")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key)
    experiment, variants = _running_experiment_with_data(client, auth, brand_id)
    payload = _event_payload(key, experiment["id"], variants["对照组"].id, "visitor-nope-c", "e-1", "experiment_conversion")
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    body = resp.json()
    assert body["rejected"] == 1
    assert body["accepted"] == 0
    assert body["results"][0]["reason"] == "assignment_not_found"


# ============================================================
# 3. 访客提交错误 variant_id 被拒绝
# ============================================================


def test_r1_wrong_variant_id_rejected(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-错误变体")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key)
    experiment, variants = _running_experiment_with_data(client, auth, brand_id)
    control, treatment = variants["对照组"], variants["实验组"]
    # 分配访客到对照组
    with SessionLocal() as db:
        db_assign(db, uuid.UUID(experiment["id"]), control.id, brand_id, "visitor-w", T0)
    # 提交实验组（错误变体）
    payload = _event_payload(key, experiment["id"], treatment.id, "visitor-w", "e-1", "experiment_exposure")
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    body = resp.json()
    assert body["rejected"] == 1
    assert body["accepted"] == 0
    assert body["results"][0]["reason"] == "variant_mismatch"


# ============================================================
# 4. 访客不能通过事件接口更改实验组
# ============================================================


def test_r1_cannot_change_group_via_event(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-不能改实验组")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key)
    experiment, variants = _running_experiment_with_data(client, auth, brand_id)
    control, treatment = variants["对照组"], variants["实验组"]
    # 访客真实分配到对照组
    with SessionLocal() as db:
        db_assign(db, uuid.UUID(experiment["id"]), control.id, brand_id, "visitor-g", T0)
    # 通过事件接口尝试提交实验组，试图改写访客实验组身份
    payload = _event_payload(key, experiment["id"], treatment.id, "visitor-g", "e-g", "experiment_conversion")
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    body = resp.json()
    assert body["rejected"] == 1
    assert body["results"][0]["reason"] == "variant_mismatch"
    # 分配记录仍指向对照组，未被改写
    with SessionLocal() as db:
        row = db.scalar(
            select(GrowthExperimentAssignment).where(
                GrowthExperimentAssignment.experiment_id == uuid.UUID(experiment["id"]),
                GrowthExperimentAssignment.visitor_id == "visitor-g",
            )
        )
        assert row.variant_id == control.id


# ============================================================
# 5. 正确分配访客曝光成功
# ============================================================


def test_r1_assigned_visitor_exposure_accepted(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-正确曝光")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key)
    experiment, variants = _running_experiment_with_data(client, auth, brand_id)
    control = variants["对照组"]
    with SessionLocal() as db:
        db_assign(db, uuid.UUID(experiment["id"]), control.id, brand_id, "visitor-ok", T0)
    payload = _event_payload(key, experiment["id"], control.id, "visitor-ok", "e-1", "experiment_exposure")
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    body = resp.json()
    assert body["accepted"] == 1
    assert body["rejected"] == 0
    with SessionLocal() as db:
        row = db.scalar(
            select(GrowthExperimentEvent).where(
                GrowthExperimentEvent.experiment_id == uuid.UUID(experiment["id"]),
                GrowthExperimentEvent.visitor_id == "visitor-ok",
            )
        )
        assert row is not None
        assert row.event_type == "experiment_exposure"


# ============================================================
# 6. 正确分配访客跨会话转化成功
# ============================================================


def test_r1_assigned_visitor_cross_session_conversion_accepted(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-跨会话转化")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key)
    experiment, variants = _running_experiment_with_data(client, auth, brand_id)
    control = variants["对照组"]
    with SessionLocal() as db:
        db_assign(db, uuid.UUID(experiment["id"]), control.id, brand_id, "visitor-cs", T0)
    # 同一访客在不同 session 分别提交曝光与转化
    payload = {
        "tracking_key": key,
        "events": [
            {
                "event_type": "experiment_exposure",
                "experiment_id": experiment["id"],
                "variant_id": str(control.id),
                "visitor_id": "visitor-cs",
                "session_id": "sess-a",
                "event_id": "e-expo",
                "consent": "granted",
            },
            {
                "event_type": "experiment_conversion",
                "experiment_id": experiment["id"],
                "variant_id": str(control.id),
                "visitor_id": "visitor-cs",
                "session_id": "sess-b",
                "event_id": "e-conv",
                "consent": "granted",
            },
        ],
    }
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    body = resp.json()
    assert body["accepted"] == 2
    with SessionLocal() as db:
        conv = db.scalar(
            select(GrowthExperimentEvent).where(
                GrowthExperimentEvent.experiment_id == uuid.UUID(experiment["id"]),
                GrowthExperimentEvent.event_type == "experiment_conversion",
                GrowthExperimentEvent.visitor_id == "visitor-cs",
            )
        )
        assert conv is not None
        assert conv.session_id == "sess-b"


# ============================================================
# 7. 跨品牌事件被拒绝
# ============================================================


def test_r1_cross_brand_event_rejected(client, admin):
    auth, _ = admin
    brand_a = create_brand(auth, "R1-品牌A")
    brand_b = create_brand(auth, "R1-品牌B")
    # 品牌 A 的 tracking key 与实验
    key_a = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_a, key_a)
    exp_a, variants_a = _running_experiment_with_data(client, auth, brand_a)
    # 品牌 B 的实验（不同实验对象）
    exp_b, _ = _running_experiment_with_data(client, auth, brand_b)
    # 访客在品牌 A 的实验有分配，但用品牌 A 的 key 提交品牌 B 的实验事件
    with SessionLocal() as db:
        db_assign(db, uuid.UUID(exp_a["id"]), variants_a["对照组"].id, brand_a, "visitor-xb", T0)
    payload = {
        "tracking_key": key_a,
        "events": [
            {
                "event_type": "experiment_exposure",
                "experiment_id": exp_b["id"],  # 品牌 B 实验，与 key_a 品牌 A 不匹配
                "variant_id": str(variants_a["对照组"].id),
                "visitor_id": "visitor-xb",
                "event_id": "e-xb",
                "consent": "granted",
            }
        ],
    }
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    body = resp.json()
    assert body["rejected"] == 1
    assert body["results"][0]["reason"] == "experiment_not_found"


# ============================================================
# 8. traffic_fraction=0.5 时稳定准入与排除
# ============================================================


def test_r1_traffic_fraction_half_stable_admission_and_exclusion(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-流量半开")
    experiment, variants = _running_experiment_with_data(client, auth, brand_id, fraction=0.5)
    salt = experiment_salt(uuid.UUID(experiment["id"]))
    admitted_visitors = []
    excluded_visitors = []
    # 扫描出一组确定性的准入/排除访客
    for i in range(200):
        visitor = f"visitor-frac-{i}"
        if traffic_admitted(salt, visitor, 0.5):
            admitted_visitors.append(visitor)
        else:
            excluded_visitors.append(visitor)
        if admitted_visitors and excluded_visitors:
            break
    assert admitted_visitors and excluded_visitors, "应同时存在准入与排除访客"

    for visitor in admitted_visitors:
        resp = client.post(
            f"/api/v1/experiments/{experiment['id']}/assign",
            headers=auth,
            json={"visitor_id": visitor},
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["status"] == "assigned"
        assert body["created"] is True
        assert body["variant_id"] is not None
    for visitor in excluded_visitors:
        resp = client.post(
            f"/api/v1/experiments/{experiment['id']}/assign",
            headers=auth,
            json={"visitor_id": visitor},
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["status"] == "excluded"
        assert body["reason"] == "not_in_experiment"
        assert body["variant_id"] is None
        # 未创建分配记录
        assert assignment_count(uuid.UUID(experiment["id"]), visitor) == 0


# ============================================================
# 9. 相同访客重复准入结果一致
# ============================================================


def test_r1_same_visitor_repeated_admission_consistent(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-重复准入")
    experiment, _ = _running_experiment_with_data(client, auth, brand_id, fraction=0.5)
    salt = experiment_salt(uuid.UUID(experiment["id"]))
    # 找一个准入访客与一个排除访客
    admitted = next(v for v in (f"visitor-rep-{i}" for i in range(200)) if traffic_admitted(salt, v, 0.5))
    excluded = next(v for v in (f"visitor-rep-x-{i}" for i in range(200)) if not traffic_admitted(salt, v, 0.5))

    r1 = client.post(f"/api/v1/experiments/{experiment['id']}/assign", headers=auth, json={"visitor_id": admitted}).json()
    r2 = client.post(f"/api/v1/experiments/{experiment['id']}/assign", headers=auth, json={"visitor_id": admitted}).json()
    assert r1["status"] == "assigned" and r2["status"] == "assigned"
    assert r1["variant_id"] == r2["variant_id"]
    assert r2["created"] is False

    x1 = client.post(f"/api/v1/experiments/{experiment['id']}/assign", headers=auth, json={"visitor_id": excluded}).json()
    x2 = client.post(f"/api/v1/experiments/{experiment['id']}/assign", headers=auth, json={"visitor_id": excluded}).json()
    assert x1["status"] == "excluded" and x2["status"] == "excluded"
    assert x1["reason"] == "not_in_experiment" and x2["reason"] == "not_in_experiment"
    assert assignment_count(uuid.UUID(experiment["id"]), excluded) == 0


# ============================================================
# 10. 不同实验独立准入
# ============================================================


def test_r1_different_experiments_independent_admission(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-独立准入")
    exp_a, _ = _running_experiment_with_data(client, auth, brand_id, fraction=0.5)
    exp_b, _ = _running_experiment_with_data(client, auth, brand_id, fraction=0.5)
    salt_a = experiment_salt(uuid.UUID(exp_a["id"]))
    salt_b = experiment_salt(uuid.UUID(exp_b["id"]))
    assert salt_a != salt_b

    # 找一个在两个实验中准入结果不同的访客（证明准入独立，盐值不同则判定相互独立）
    diff_visitor = None
    for i in range(500):
        v = f"visitor-ind-{i}"
        if traffic_admitted(salt_a, v, 0.5) != traffic_admitted(salt_b, v, 0.5):
            diff_visitor = v
            break
    assert diff_visitor is not None, "不同实验（不同盐值）应存在准入结果不同的访客"

    ra = client.post(f"/api/v1/experiments/{exp_a['id']}/assign", headers=auth, json={"visitor_id": diff_visitor}).json()
    rb = client.post(f"/api/v1/experiments/{exp_b['id']}/assign", headers=auth, json={"visitor_id": diff_visitor}).json()
    # 每个实验的准入结果与其自身盐值判定一致
    assert (ra["status"] == "assigned") == traffic_admitted(salt_a, diff_visitor, 0.5)
    assert (rb["status"] == "assigned") == traffic_admitted(salt_b, diff_visitor, 0.5)
    assert ra["status"] != rb["status"]


# ============================================================
# 11. 已有分配不会因比例调整而改变
# ============================================================


def test_r1_existing_assignment_unchanged_on_fraction_change(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-比例调整")
    # 初始全量，访客必被分配
    experiment, _ = _running_experiment_with_data(client, auth, brand_id, fraction=1.0)
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-adj"},
    )
    assert_status(resp, 200)
    original = resp.json()
    assert original["status"] == "assigned"
    original_variant = original["variant_id"]

    # 把 traffic_fraction 调整为 0（理论上应排除所有新访客）
    upd = client.put(
        f"/api/v1/experiments/{experiment['id']}",
        headers=auth,
        json={"traffic_fraction": 0.0},
    )
    assert_status(upd, 200)

    # 已分配访客重新请求：幂等返回原变体，不被重新排除或重新分组
    again = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-adj"},
    )
    assert_status(again, 200)
    body = again.json()
    assert body["status"] == "assigned"
    assert body["variant_id"] == original_variant
    assert body["created"] is False

    # 一个新访客在 fraction=0 下应被排除
    new_visitor = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-new-0"},
    )
    assert_status(new_visitor, 200)
    assert new_visitor.json()["status"] == "excluded"


# ============================================================
# 12. 零转化率 0.0 / 无曝光率 None
# ============================================================


def test_r1_zero_conversion_rate_is_zero_and_no_exposure_is_none(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-零转化口径")
    experiment, variants = _running_experiment_with_data(client, auth, brand_id)
    eid = uuid.UUID(experiment["id"])
    control, treatment = variants["对照组"], variants["实验组"]
    with SessionLocal() as db:
        # 对照组：有分配、有曝光、零转化 -> 转化率应为 0.0
        db_assign(db, eid, control.id, brand_id, "visitor-z-ctrl", T0)
        db_event(db, eid, control.id, brand_id, "visitor-z-ctrl", "experiment_exposure", "e-zc-e", T0)
        # 实验组：有分配但无曝光 -> 转化率应为 None
        db_assign(db, eid, treatment.id, brand_id, "visitor-z-trt", T0)

    result = analyze_experiment(db, db.scalar(select(GrowthExperiment).where(GrowthExperiment.id == eid)))
    by_variant = {item["name"]: item for item in result["variants"]}
    # 对照组：有效曝光 1、转化 0 -> 0.0（真实零转化，不是 None）
    assert by_variant["对照组"]["exposed_visitors"] == 1
    assert by_variant["对照组"]["converted_visitors"] == 0
    assert by_variant["对照组"]["conversion_rate"] == 0.0
    # 实验组：无有效曝光 -> None
    assert by_variant["实验组"]["exposed_visitors"] == 0
    assert by_variant["实验组"]["conversion_rate"] is None
    # 总体：有曝光但零转化 -> 0.0
    assert result["overall"]["exposed_visitors"] == 1
    assert result["overall"]["converted_visitors"] == 0
    assert result["overall"]["conversion_rate"] == 0.0
    # 无任何曝光时的总体口径（另建实验验证）
    exp2, _ = _running_experiment_with_data(client, auth, brand_id)
    eid2 = uuid.UUID(exp2["id"])
    result2 = analyze_experiment(db, db.scalar(select(GrowthExperiment).where(GrowthExperiment.id == eid2)))
    assert result2["overall"]["exposed_visitors"] == 0
    assert result2["overall"]["conversion_rate"] is None


# ============================================================
# 13. 转化分子只统计有效分配且有效曝光访客
# ============================================================


def test_r1_conversion_numerator_requires_assignment_and_exposure(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-转化分子归属")
    experiment, variants = _running_experiment_with_data(client, auth, brand_id)
    eid = uuid.UUID(experiment["id"])
    control, treatment = variants["对照组"], variants["实验组"]
    with SessionLocal() as db:
        # 访客A：分配对照组 + 曝光对照组 + 转化对照组 -> 计入对照组转化
        db_assign(db, eid, control.id, brand_id, "visitor-A", T0)
        db_event(db, eid, control.id, brand_id, "visitor-A", "experiment_exposure", "e-A-e", T0)
        db_event(db, eid, control.id, brand_id, "visitor-A", "experiment_conversion", "e-A-c", T0)
        # 访客B：分配对照组 + 曝光对照组，但转化事件提交实验组（变体不一致）-> 不应计入
        db_assign(db, eid, control.id, brand_id, "visitor-B", T0)
        db_event(db, eid, control.id, brand_id, "visitor-B", "experiment_exposure", "e-B-e", T0)
        db_event(db, eid, treatment.id, brand_id, "visitor-B", "experiment_conversion", "e-B-c", T0)
        # 访客C：分配实验组，有转化但无曝光 -> 不应计入转化分子
        db_assign(db, eid, treatment.id, brand_id, "visitor-C", T0)
        db_event(db, eid, treatment.id, brand_id, "visitor-C", "experiment_conversion", "e-C-c", T0)

    result = analyze_experiment(db, db.scalar(select(GrowthExperiment).where(GrowthExperiment.id == eid)))
    by_variant = {item["name"]: item for item in result["variants"]}
    # 对照组：曝光访客 {A, B}（B 曝光变体=分配=对照，有效），转化访客 {A}（B 转化变体不一致，排除）
    assert by_variant["对照组"]["exposed_visitors"] == 2
    assert by_variant["对照组"]["converted_visitors"] == 1
    assert by_variant["对照组"]["conversion_rate"] == 0.5
    # 实验组：曝光访客 0（C 无曝光），转化访客 0（C 无曝光不计入）
    assert by_variant["实验组"]["exposed_visitors"] == 0
    assert by_variant["实验组"]["converted_visitors"] == 0
    assert by_variant["实验组"]["conversion_rate"] is None


# ============================================================
# 14. 异常检测区分真实零转化与转化数据源缺失
# ============================================================


def test_r1_anomaly_distinguishes_zero_conversion_from_missing(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "R1-异常区分")
    # target_sample_size=10，且分配按权重 50/50 均分并全部曝光，避免 SAMPLE_BELOW_TARGET
    # 与 ASSIGNMENT_RATIO_DEVIATION 这两个真实降级信号，仅保留零转化提示。
    experiment, variants = _running_experiment_with_data(
        client, auth, brand_id, target_sample_size=10
    )
    eid = uuid.UUID(experiment["id"])
    control, treatment = variants["对照组"], variants["实验组"]
    with SessionLocal() as db:
        for i in range(5):
            db_assign(db, eid, control.id, brand_id, f"visitor-anom-c{i}", T0)
            db_event(db, eid, control.id, brand_id, f"visitor-anom-c{i}", "experiment_exposure", f"e-anom-c{i}", T0)
            db_assign(db, eid, treatment.id, brand_id, f"visitor-anom-t{i}", T0)
            db_event(db, eid, treatment.id, brand_id, f"visitor-anom-t{i}", "experiment_exposure", f"e-anom-t{i}", T0)

    result = analyze_experiment(db, db.scalar(select(GrowthExperiment).where(GrowthExperiment.id == eid)))
    # 有效曝光 10 = 目标样本量，且分配比例符合权重 -> 唯一异常为零转化提示
    assert result["overall"]["exposed_visitors"] == 10
    codes = [a["code"] for a in result["anomalies"]]
    assert "CONVERSION_ZERO_UNVERIFIED" in codes
    # 零转化提示不降级数据质量：既不断言真实零转化，也不臆断数据缺失
    assert result["data_quality"]["status"] == "sufficient"
    assert result["conversion_health"]["state"] == "unverified"
    # 对照组与实验组转化率均为真实 0.0
    by_variant = {item["name"]: item for item in result["variants"]}
    assert by_variant["对照组"]["conversion_rate"] == 0.0
    assert by_variant["实验组"]["conversion_rate"] == 0.0
