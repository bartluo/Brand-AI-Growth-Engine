"""P4-M28-R2 专项：实验流量分流独立性与转化数据完整性。

覆盖（真实 PostgreSQL + 真实 RBAC + 真实 API）：
  1. 准入哈希与变体分组哈希使用不同哈希域；
  2. 同一访客重复请求准入与分组结果稳定；
  3. 不同实验的准入与分组相互独立；
  4. traffic_fraction=0.1 下大规模准入后两个等权变体无明显系统性偏差；
  5. traffic_fraction=0.2/0.5/1.0 分配结果符合权重预期；
  6. 调整 traffic_fraction 不改变已有分配；
  7. 并发分配幂等；
  8. AssignmentRequest 不接受 variant_id，API 传入必须明确拒绝且不改变分组；
  9. 不传 variant_id 时服务端正常分组，重复分配返回原变体；
 10. traffic_fraction 未准入的访客仍不创建分配记录；
 11. 有曝光零转化 → 0.0 且标记 unverified（不臆断缺失）；
 12. 无有效曝光 → None 且标记 no_exposure；
 13. 有有效转化 → observed；
 14. 数据质量、异常提示、结果快照状态一致。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.auth.context import AuthContext
from app.db.session import SessionLocal, get_db
from app.growth_experiments.analytics import analyze_experiment
from app.growth_experiments.assignment import (
    ADMISSION_DOMAIN,
    VARIANT_DOMAIN,
    _digest,
    pick_variant,
    traffic_admitted,
)
from app.main import app
from app.models import (
    Brand,
    GrowthExperiment,
    GrowthExperimentAssignment,
    GrowthExperimentEvent,
    GrowthExperimentVariant,
    TrackingProperty,
    UserOrgMember,
)
from fastapi.testclient import TestClient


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
    # 每个测试通过 register() 新建独立组织与品牌（org_name 带随机后缀），天然隔离；
    # 不对共享表做 TRUNCATE，避免清掉 conftest 的全局测试品牌。
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def register(client: TestClient, env, name: str):
    email = f"p4m28r2-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M28-R2 {name} Org {uuid.uuid4().hex[:8]}",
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
    return register(client, env, "R2 主账号")


def create_brand(auth: dict, name: str) -> uuid.UUID:
    from app.auth.jwt import decode_token

    user_id = uuid.UUID(decode_token(auth["Authorization"].split()[1])["sub"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
        brand = Brand(
            name=name,
            slug=f"p4m28r2-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def create_tracking_property(db, brand_id: uuid.UUID, key: str) -> uuid.UUID:
    prop = TrackingProperty(
        brand_id=brand_id,
        property_name=f"t-{key}",
        public_tracking_key=key,
        tracking_status="active",
        allowed_domains=[],
        configuration={"require_consent": False},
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


def api_assign(client, auth, experiment_id, payload: dict):
    return client.post(f"/api/v1/experiments/{experiment_id}/assign", headers=auth, json=payload)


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


def db_assignment_count(experiment_id: uuid.UUID) -> int:
    with SessionLocal() as db:
        return db.scalar(
            select(func.count())
            .select_from(GrowthExperimentAssignment)
            .where(GrowthExperimentAssignment.experiment_id == experiment_id)
        ) or 0


def db_assign(
    db,
    experiment_id: uuid.UUID,
    variant_id: uuid.UUID,
    brand_id: uuid.UUID,
    visitor_id: str,
    assigned_at: datetime,
):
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


def _auth_context(auth: dict) -> AuthContext:
    """从登录 header 构造服务层 AuthContext（超管，绕开品牌授权但保留同一分配逻辑）。"""
    from app.auth.jwt import decode_token

    payload = decode_token(auth["Authorization"].split()[1])
    return AuthContext(
        auth_type="jwt",
        user_id=uuid.UUID(payload["sub"]),
        is_super_admin=True,
    )


def variants_name(variants: dict[str, GrowthExperimentVariant], variant_id) -> str:
    for name, variant in variants.items():
        if variant.id == variant_id:
            return name
    return ""


# ============================================================
# R2-1：准入与变体分组使用独立哈希域
# ============================================================


def test_admission_and_variant_use_distinct_hash_domains():
    """准入哈希域与变体哈希域必须不同，且同一 (salt, visitor) 在两个域得到不同摘要。"""
    assert ADMISSION_DOMAIN != VARIANT_DOMAIN
    salt = "salt-domain-separation"
    visitors = [f"v-domain-{i}" for i in range(200)]
    same = [v for v in visitors if _digest(salt, ADMISSION_DOMAIN, v) == _digest(salt, VARIANT_DOMAIN, v)]
    assert same == [], f"存在准入与分组摘要相同的访客：{same[:3]}"
    # 域内仍稳定：同一输入重复计算得到相同摘要
    assert _digest(salt, ADMISSION_DOMAIN, "v-stable") == _digest(salt, ADMISSION_DOMAIN, "v-stable")


def test_admission_is_stable_across_repeated_requests(client, admin):
    """同一实验同一访客重复请求准入结果稳定；变体结果同样稳定。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 稳定性")
    experiment = api_build_experiment(client, auth, brand_id, traffic_fraction=0.5)
    api_start(client, auth, experiment["id"])

    results = []
    for _ in range(3):
        resp = api_assign(client, auth, experiment["id"], {"visitor_id": "v-stable-admission"})
        assert_status(resp, 200)
        body = resp.json()
        results.append((body["status"], body["variant_id"]))
        # 每次重复请求都不应新建分配记录
        assert db_assignment_count(uuid.UUID(experiment["id"])) <= 1

    assert len(set(results)) == 1, f"重复请求结果不稳定：{results}"
    status, variant_id = results[0]
    if status == "assigned":
        assert variant_id is not None
    else:
        assert status == "excluded" and variant_id is None


def test_different_experiments_have_independent_admission_and_variants(client, admin):
    """不同实验 salt 不同，准入与分组互不相关（同一访客在不同实验可得到不同结果）。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 实验独立性")
    exp_a = api_build_experiment(client, auth, brand_id, traffic_fraction=0.5)
    exp_b = api_build_experiment(client, auth, brand_id, traffic_fraction=0.5)
    api_start(client, auth, exp_a["id"])
    api_start(client, auth, exp_b["id"])

    with SessionLocal() as db:
        salt_a = db.scalar(select(GrowthExperiment.salt).where(GrowthExperiment.id == uuid.UUID(exp_a["id"])))
        salt_b = db.scalar(select(GrowthExperiment.salt).where(GrowthExperiment.id == uuid.UUID(exp_b["id"])))
    assert salt_a != salt_b

    diverged = 0
    for i in range(60):
        visitor = f"v-independent-{i}"
        a = traffic_admitted(salt_a, visitor, 0.5)
        b = traffic_admitted(salt_b, visitor, 0.5)
        if a != b:
            diverged += 1
    # 两个独立 salt 的准入判定应出现明显分歧（若完全一致说明 salt 未生效）
    assert diverged > 5, f"不同实验准入未体现独立性，仅 {diverged}/60 分歧"


def test_low_traffic_fraction_variant_distribution_not_biased(client, admin):
    """traffic_fraction=0.1 时，大规模访客准入后两个等权变体分布无系统性偏差。

    分布检验必须使用足够大的确定性样本，并对统计容差给出合理阈值，
    不能用少数访客的弱断言代替。
    """
    auth, _ = admin
    brand_id = create_brand(auth, "R2 低流量分布")
    experiment = api_build_experiment(client, auth, brand_id, traffic_fraction=0.1)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])
    variants = db_variants(eid)

    with SessionLocal() as db:
        experiment_row = db.scalar(select(GrowthExperiment).where(GrowthExperiment.id == eid))
        salt = experiment_row.salt
        fraction = float(experiment_row.traffic_fraction)
        variant_rows = list(
            db.scalars(
                select(GrowthExperimentVariant)
                .where(GrowthExperimentVariant.experiment_id == eid)
                .order_by(GrowthExperimentVariant.created_at)
            ).all()
        )

    total_visitors = 20000
    admitted = 0
    counts = {name: 0 for name in variants}
    for i in range(total_visitors):
        visitor = f"v-dist-{i}"
        if not traffic_admitted(salt, visitor, fraction):
            continue
        admitted += 1
        picked = pick_variant(variant_rows, salt, visitor)
        counts[variants_name(variants, picked.id)] += 1

    # 准入比例应接近 0.1（大样本容差 0.01）
    ratio = admitted / total_visitors
    assert abs(ratio - 0.1) < 0.01, f"准入比例 {ratio:.4f} 偏离 0.1 过多"
    assert admitted > 1500, f"准入样本 {admitted} 不足以做分布检验"

    # 两个等权变体的实际占比应接近 50%，容差 3 个百分点
    for name, count in counts.items():
        share = count / admitted
        assert abs(share - 0.5) < 0.03, f"变体「{name}」占比 {share:.4f} 偏离 0.5 过多（准入 {admitted} 人）"


def test_weight_distribution_matches_expectation_across_fractions(client, admin):
    """traffic_fraction=0.2/0.5/1.0 下，分配结果符合权重预期。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 权重分布")
    for fraction in (0.2, 0.5, 1.0):
        experiment = api_create_experiment(client, auth, brand_id, traffic_fraction=fraction)
        api_add_variant(client, auth, experiment["id"], "对照组", is_control=True, weight=70)
        api_add_variant(client, auth, experiment["id"], "实验组", is_control=False, weight=30)
        api_start(client, auth, experiment["id"])
        eid = uuid.UUID(experiment["id"])

        with SessionLocal() as db:
            experiment_row = db.scalar(select(GrowthExperiment).where(GrowthExperiment.id == eid))
            salt = experiment_row.salt
            variant_rows = list(
                db.scalars(
                    select(GrowthExperimentVariant)
                    .where(GrowthExperimentVariant.experiment_id == eid)
                    .order_by(GrowthExperimentVariant.created_at)
                ).all()
            )
        weights = {str(row.id): row.traffic_weight for row in variant_rows}
        total_weight = sum(weights.values())

        admitted = 0
        counts = {str(row.id): 0 for row in variant_rows}
        for i in range(10000):
            visitor = f"v-weight-{fraction}-{i}"
            if not traffic_admitted(salt, visitor, fraction):
                continue
            admitted += 1
            picked = pick_variant(variant_rows, salt, visitor)
            counts[str(picked.id)] += 1

        assert admitted > 1500, f"fraction={fraction} 准入样本 {admitted} 不足"
        for vid, count in counts.items():
            expected = weights[vid] / total_weight
            actual = count / admitted
            assert abs(actual - expected) < 0.03, (
                f"fraction={fraction} 变体 {vid} 实际占比 {actual:.4f} 偏离预期 {expected:.4f}"
            )


def test_adjusting_traffic_fraction_keeps_existing_assignments(client, admin):
    """调整 traffic_fraction 不改变已有分配：已分配访客仍返回原变体。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 比例调整")
    experiment = api_build_experiment(client, auth, brand_id, traffic_fraction=1.0)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])

    original: dict[str, str] = {}
    for i in range(6):
        visitor = f"v-keep-{i}"
        resp = api_assign(client, auth, experiment["id"], {"visitor_id": visitor})
        assert_status(resp, 200)
        body = resp.json()
        assert body["status"] == "assigned"
        original[visitor] = body["variant_id"]

    # 把流量比例下调到极小值（已有分配不应被重新分组或排除）
    resp = client.put(
        f"/api/v1/experiments/{experiment['id']}",
        headers=auth,
        json={"traffic_fraction": 0.01},
    )
    assert_status(resp, 200)

    for visitor, variant_id in original.items():
        resp = api_assign(client, auth, experiment["id"], {"visitor_id": visitor})
        assert_status(resp, 200)
        body = resp.json()
        assert body["status"] == "assigned"
        assert body["variant_id"] == variant_id, f"访客 {visitor} 的实验组被比例调整改变"
        assert body["created"] is False

    assert db_assignment_count(eid) == len(original)


def test_concurrent_assignment_is_idempotent(client, admin):
    """并发分配仍然幂等：同一访客只产生一条分配记录，且变体一致。"""
    import threading

    auth, _ = admin
    brand_id = create_brand(auth, "R2 并发幂等")
    experiment = api_build_experiment(client, auth, brand_id, traffic_fraction=1.0)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])

    outcomes: list[str] = []
    errors: list[BaseException] = []

    def worker():
        try:
            with TestClient(app) as thread_client:
                resp = thread_client.post(
                    f"/api/v1/experiments/{experiment['id']}/assign",
                    headers=auth,
                    json={"visitor_id": "v-concurrent"},
                )
                if resp.status_code != 200:
                    raise AssertionError(f"{resp.status_code}: {resp.text}")
                outcomes.append(resp.json()["variant_id"])
        except BaseException as exc:  # noqa: BLE001 - 收集线程异常用于断言
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == [], f"并发分配出现异常：{errors}"
    assert len(set(outcomes)) == 1, f"并发分配变体不一致：{outcomes}"
    assert db_assignment_count(eid) == 1


# ============================================================
# R2-2：禁止调用方指定实验变体
# ============================================================


def test_assignment_request_rejects_variant_id(client, admin):
    """AssignmentRequest 不接受 variant_id：传入必须被明确拒绝（422），且不改变分组。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 拒绝指定变体")
    experiment = api_build_experiment(client, auth, brand_id, traffic_fraction=1.0)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])
    variants = db_variants(eid)
    target_variant = variants["实验组"].id

    resp = api_assign(
        client, auth, experiment["id"], {"visitor_id": "v-reject", "variant_id": str(target_variant)}
    )
    # 明确拒绝而非静默忽略
    assert_status(resp, 422)
    # 被拒绝的请求不得创建任何分配记录
    assert db_assignment_count(eid) == 0

    # 不传 variant_id 时正常完成服务端分组
    resp = api_assign(client, auth, experiment["id"], {"visitor_id": "v-reject"})
    assert_status(resp, 200)
    body = resp.json()
    assert body["status"] == "assigned"
    assert body["variant_id"] in {str(v.id) for v in variants.values()}
    assert db_assignment_count(eid) == 1


def test_variant_id_rejection_does_not_alter_existing_group(client, admin):
    """已分配访客再次携带 variant_id 请求时，仍必须被拒绝，且原分组保持不变。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 拒绝不改组")
    experiment = api_build_experiment(client, auth, brand_id, traffic_fraction=1.0)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])
    variants = db_variants(eid)

    resp = api_assign(client, auth, experiment["id"], {"visitor_id": "v-keep-group"})
    assert_status(resp, 200)
    original_variant = resp.json()["variant_id"]

    other_variant = next(
        str(v.id) for v in variants.values() if str(v.id) != original_variant
    )
    resp = api_assign(
        client, auth, experiment["id"], {"visitor_id": "v-keep-group", "variant_id": other_variant}
    )
    assert_status(resp, 422)

    with SessionLocal() as db:
        stored = db.scalar(
            select(GrowthExperimentAssignment).where(
                GrowthExperimentAssignment.experiment_id == eid,
                GrowthExperimentAssignment.visitor_id == "v-keep-group",
            )
        )
    assert str(stored.variant_id) == original_variant
    assert db_assignment_count(eid) == 1


def test_server_side_assignment_returns_same_variant_on_repeat(client, admin):
    """同一访客重复分配返回原变体（服务端分组稳定 + 幂等）。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 重复分组")
    experiment = api_build_experiment(client, auth, brand_id, traffic_fraction=1.0)
    api_start(client, auth, experiment["id"])

    first = api_assign(client, auth, experiment["id"], {"visitor_id": "v-repeat"})
    assert_status(first, 200)
    second = api_assign(client, auth, experiment["id"], {"visitor_id": "v-repeat"})
    assert_status(second, 200)

    assert first.json()["variant_id"] == second.json()["variant_id"]
    assert first.json()["created"] is True
    assert second.json()["created"] is False


def test_different_visitors_distribute_by_weight(client, admin):
    """不同访客按权重分布：先经真实 API 验证链路，再经服务层放大样本并统计真实落库分布。

    接口有 60 次/分钟的限流，分布统计改走服务层写入同一实验，
    仍使用真实 PostgreSQL 与真实分配算法，不做任何 Mock。
    """
    from app.growth_experiments.assignment import assign_visitor as service_assign

    auth, _ = admin
    brand_id = create_brand(auth, "R2 API 权重分布")
    experiment = api_create_experiment(client, auth, brand_id, traffic_fraction=1.0)
    api_add_variant(client, auth, experiment["id"], "对照组", is_control=True, weight=70)
    api_add_variant(client, auth, experiment["id"], "实验组", is_control=False, weight=30)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])

    # 前 20 个访客走真实 HTTP 接口，确认链路可用且不指定变体
    for i in range(20):
        resp = api_assign(client, auth, experiment["id"], {"visitor_id": f"v-api-dist-{i}"})
        assert_status(resp, 200)
        assert resp.json()["status"] == "assigned"

    # 其余样本走服务层，扩大样本量以做有意义的分布检验
    with SessionLocal() as db:
        auth_context = _auth_context(auth)
        for i in range(20, 400):
            service_assign(db, auth_context, experiment_id=eid, visitor_id=f"v-api-dist-{i}")
        db.commit()

    counts = {"对照组": 0, "实验组": 0}
    variants = db_variants(eid)
    id_to_name = {str(v.id): name for name, v in variants.items()}
    with SessionLocal() as db:
        rows = db.scalars(
            select(GrowthExperimentAssignment.variant_id).where(
                GrowthExperimentAssignment.experiment_id == eid
            )
        ).all()
    for variant_id in rows:
        counts[id_to_name[str(variant_id)]] += 1

    total = sum(counts.values())
    assert total == 400, f"分配总数 {total} 与预期 400 不符"
    control_share = counts["对照组"] / total
    assert abs(control_share - 0.7) < 0.06, f"对照组占比 {control_share:.3f} 偏离权重 0.7 过多"


def test_excluded_visitor_creates_no_assignment(client, admin):
    """traffic_fraction 未准入的访客仍不创建分配记录，返回 excluded/not_in_experiment。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 未准入")
    experiment = api_build_experiment(client, auth, brand_id, traffic_fraction=0.1)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])

    with SessionLocal() as db:
        salt = db.scalar(select(GrowthExperiment.salt).where(GrowthExperiment.id == eid))

    excluded_visitor = next(
        f"v-excluded-{i}" for i in range(5000) if not traffic_admitted(salt, f"v-excluded-{i}", 0.1)
    )
    resp = api_assign(client, auth, experiment["id"], {"visitor_id": excluded_visitor})
    assert_status(resp, 200)
    body = resp.json()
    assert body["status"] == "excluded"
    assert body["reason"] == "not_in_experiment"
    assert body["variant_id"] is None
    assert body["created"] is False
    assert db_assignment_count(eid) == 0


# ============================================================
# R2-3：真实区分零转化与转化数据源缺失
# ============================================================


def _analytics(client, auth, experiment_id) -> dict:
    resp = client.get(f"/api/v1/experiments/{experiment_id}/analytics", headers=auth)
    assert_status(resp, 200)
    return resp.json()


def test_zero_conversion_reports_0_rate_and_unverified(client, admin):
    """有曝光、零转化 → 转化率 0.0，转化数据状态 unverified（不臆断缺失、也不断言真实零转化）。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 零转化")
    # 目标样本量压到 10，排除 SAMPLE_BELOW_TARGET 等与零转化无关的降级因素
    experiment = api_build_experiment(client, auth, brand_id, target_sample_size=10)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])
    variants = db_variants(eid)

    with SessionLocal() as db:
        started_at = db.scalar(select(GrowthExperiment.started_at).where(GrowthExperiment.id == eid))
        # 两组都分配并曝光，确保唯一被检验的就是"转化数为 0"这一情形
        for name in ("对照组", "实验组"):
            for i in range(5):
                visitor = f"v-zero-{name}-{i}"
                db_assign(db, eid, variants[name].id, brand_id, visitor, started_at)
                db_event(db, eid, variants[name].id, brand_id, visitor, "experiment_exposure", f"e-zero-{name}-{i}", started_at)

    body = _analytics(client, auth, experiment["id"])
    assert body["overall"]["exposed_visitors"] == 10
    assert body["overall"]["converted_visitors"] == 0
    assert body["overall"]["conversion_rate"] == 0.0
    by_name = {item["name"]: item for item in body["variants"]}
    assert by_name["对照组"]["conversion_rate"] == 0.0
    assert by_name["实验组"]["conversion_rate"] == 0.0

    health = body["conversion_health"]
    assert health["state"] == "unverified"
    assert health["verified_zero_conversion"] is False
    assert health["data_source_missing_evidence"] is False
    assert health["limitation"]
    codes = [a["code"] for a in body["anomalies"]]
    assert "CONVERSION_ZERO_UNVERIFIED" in codes
    assert "CONVERSION_DATA_MISSING" not in codes
    # 零转化不降级数据质量
    assert body["data_quality"]["status"] == "sufficient"


def test_no_exposure_reports_none_rate_and_no_exposure_state(client, admin):
    """无有效曝光 → 转化率 None，状态 no_exposure（不是零转化）。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 无曝光")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])

    body = _analytics(client, auth, experiment["id"])
    assert body["overall"]["exposed_visitors"] == 0
    assert body["overall"]["conversion_rate"] is None
    for item in body["variants"]:
        assert item["conversion_rate"] is None
    assert body["conversion_health"]["state"] == "no_exposure"
    assert body["data_quality"]["status"] == "not_computable"
    codes = [a["code"] for a in body["anomalies"]]
    assert "CONVERSION_ZERO_UNVERIFIED" not in codes


def test_observed_conversion_marks_state_observed(client, admin):
    """存在有效转化 → 状态 observed，转化率反映真实比例。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 有转化")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])
    variants = db_variants(eid)

    with SessionLocal() as db:
        started_at = db.scalar(select(GrowthExperiment.started_at).where(GrowthExperiment.id == eid))
        for i in range(4):
            visitor = f"v-observed-{i}"
            db_assign(db, eid, variants["对照组"].id, brand_id, visitor, started_at)
            db_event(db, eid, variants["对照组"].id, brand_id, visitor, "experiment_exposure", f"e-obs-x{i}", started_at)
            if i < 2:
                db_event(db, eid, variants["对照组"].id, brand_id, visitor, "experiment_conversion", f"e-obs-c{i}", started_at + timedelta(minutes=5))

    body = _analytics(client, auth, experiment["id"])
    by_name = {item["name"]: item for item in body["variants"]}
    assert by_name["对照组"]["exposed_visitors"] == 4
    assert by_name["对照组"]["converted_visitors"] == 2
    assert by_name["对照组"]["conversion_rate"] == 0.5
    assert body["conversion_health"]["state"] == "observed"
    assert body["conversion_health"]["zero_conversion_variants"] == []


def test_conversion_health_consistent_with_snapshot(client, admin):
    """数据质量、异常提示、结果快照之间的状态必须一致。"""
    auth, _ = admin
    brand_id = create_brand(auth, "R2 快照一致性")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    eid = uuid.UUID(experiment["id"])
    variants = db_variants(eid)

    with SessionLocal() as db:
        started_at = db.scalar(select(GrowthExperiment.started_at).where(GrowthExperiment.id == eid))
        for i in range(5):
            visitor = f"v-snap-{i}"
            db_assign(db, eid, variants["对照组"].id, brand_id, visitor, started_at)
            db_event(db, eid, variants["对照组"].id, brand_id, visitor, "experiment_exposure", f"e-snap-{i}", started_at)

    analysis = _analytics(client, auth, experiment["id"])
    assert analysis["conversion_health"]["state"] == "unverified"

    # 结束实验时生成不可变结果快照
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth)
    assert_status(resp, 200)
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/results", headers=auth)
    assert_status(resp, 200)
    snapshot = resp.json()["items"][0]

    # API 保持响应结构兼容：data_completeness 以 data_quality 字段对外暴露
    completeness = snapshot["data_quality"]
    assert completeness["status"] == analysis["data_quality"]["status"]
    assert completeness["conversion_state"] == "unverified"
    assert completeness["conversion_basis"]
    # 快照的限制说明必须保留"无法区分真实零转化与数据源缺失"这一不确定性
    limitations = " ".join(snapshot["limitations"])
    assert "无法" in limitations or "未验证" in limitations or "不持久化" in limitations
    # 快照的指标结果必须保留完整转化健康状态（对外字段名 analytics，保持响应结构兼容）
    assert snapshot["analytics"]["conversion_health"]["state"] == "unverified"
