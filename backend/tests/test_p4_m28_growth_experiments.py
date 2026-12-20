# P4-M28 增长实验与 A/B 测试管理 —— 真实 PostgreSQL 专项测试
# 边界：使用真实数据库 + 真实 RBAC（注册/权限依赖/品牌中间件），
# 覆盖实验状态机、变体权重、稳定分组与幂等、并发一致、品牌隔离、授权拒绝、
# 曝光幂等、consent 拒绝、访客删除、转化窗口、样本不足、统计边界、
# 配置版本快照、暂停恢复、结束后分配限制、结果不可变、人工复核与 GrowthDecision
# 关联、异常分组比例、重复实验/污染检查、隐私边界。
from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select, text

from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    Brand,
    GrowthDecision,
    GrowthExperiment,
    GrowthExperimentAssignment,
    GrowthExperimentEvent,
    GrowthExperimentResultSnapshot,
    GrowthExperimentReview,
    GrowthExperimentVariant,
    GrowthExperimentVersion,
    TrackingProperty,
    TeamMember,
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


def _truncate_shared_tables() -> None:
    """清理本模块写入的共享表。

    TRUNCATE 需要 AccessExclusiveLock；若同一会话中仍有未结束的事务持有这些表
    （例如前面的测试把 Session 交给策略查询后未关闭），默认会无限等待，在 CI 上表现为
    整个 Job 静默挂死。这里给等待设上界：超时后终止阻塞的 idle-in-transaction 后端，
    再重试一次。断言与测试数据不受影响，只避免清理阶段无界阻塞。
    """
    statement = "TRUNCATE TABLE users, organizations, teams, brands RESTART IDENTITY CASCADE"
    for attempt in range(2):
        with SessionLocal() as db:
            db.execute(text("SET LOCAL lock_timeout = '30s'"))
            try:
                db.execute(text(statement))
                db.commit()
                return
            except Exception:
                db.rollback()
                if attempt == 1:
                    raise
                db.execute(text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE state = 'idle in transaction' AND pid <> pg_backend_pid() "
                    "AND datname = current_database()"
                ))
                db.commit()


@pytest.fixture(scope="module")
def client(env):
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    _truncate_shared_tables()


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def error_code(resp) -> str:
    body = resp.json()
    return body.get("code") or body.get("error") or (body.get("detail") or {}).get("code")


def register(client: TestClient, env, name: str):
    email = f"p4m28-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M28 {name} Org",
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
    return register(client, env, "实验主账号")


@pytest.fixture(scope="module")
def other_admin(client, env):
    return register(client, env, "实验另一组织账号")


@pytest.fixture(scope="module")
def viewer(client, env):
    auth_user, user_id = register(client, env, "实验只读账号")
    _downgrade_role(user_id, "viewer")
    return auth_user, user_id


@pytest.fixture(scope="module")
def outsider(client, env, admin):
    auth_user, user_id = register(client, env, "实验无品牌权限账号")
    with SessionLocal() as db:
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uuid.UUID(user_id)))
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
            slug=f"p4m28-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def grant_brand(user_id: str, brand_id: uuid.UUID, role_code: str = "viewer") -> None:
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(
            delete(UserBrandPermission).where(
                UserBrandPermission.user_id == uid, UserBrandPermission.brand_id == brand_id
            )
        )
        db.add(UserBrandPermission(user_id=uid, brand_id=brand_id, role_code=role_code))
        db.commit()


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
    # httpx 用原生 json.dumps 编码请求体，datetime 必须先转 ISO 字符串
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
    """创建实验 + 对照组/实验组，返回实验 dict。"""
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


# ============================================================
# 实验创建与状态机
# ============================================================


def test_create_experiment_draft(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-创建")
    experiment = api_create_experiment(client, auth, brand_id)
    assert experiment["status"] == "draft"
    assert experiment["current_version"] == 1
    with SessionLocal() as db:
        row = db.scalar(
            select(GrowthExperiment).where(GrowthExperiment.id == uuid.UUID(experiment["id"]))
        )
        # 实验盐值只保存在服务端，不出现在 API 响应中
        assert row is not None
        assert row.salt
        version = db.scalar(
            select(GrowthExperimentVersion).where(
                GrowthExperimentVersion.experiment_id == uuid.UUID(experiment["id"]),
                GrowthExperimentVersion.version == 1,
            )
        )
        assert version is not None
        assert version.config_snapshot["experiment"]["name"] == experiment["name"]


def test_create_experiment_requires_brand(client, admin):
    auth, _ = admin
    payload = exp_payload(uuid.uuid4())
    payload.pop("brand_id")
    resp = client.post("/api/v1/experiments", headers=auth, json=payload)
    assert_status(resp, 422)
    assert error_code(resp) == "BRAND_REQUIRED"


def test_create_experiment_brand_forbidden(client, outsider):
    auth, _ = outsider
    payload = exp_payload(uuid.uuid4())
    resp = client.post("/api/v1/experiments", headers=auth, json=payload)
    assert_status(resp, 403)
    assert error_code(resp) in ("RBAC_BRAND_ACCESS_DENIED", "BRAND_FORBIDDEN")


def test_create_experiment_campaign_mismatch(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-活动错配")
    payload = exp_payload(brand_id, campaign_id=str(uuid.uuid4()))
    resp = client.post("/api/v1/experiments", headers=auth, json=payload)
    assert_status(resp, 422)
    assert error_code(resp) == "CAMPAIGN_BRAND_MISMATCH"


def test_status_transition_pause_resume(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-暂停恢复")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/pause", headers=auth, json={})
    assert_status(resp, 200)
    assert resp.json()["status"] == "paused"
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/resume", headers=auth, json={})
    assert_status(resp, 200)
    assert resp.json()["status"] == "running"


def test_status_transition_invalid_blocked(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-非法转换")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    # running -> 不能再 start（应 409）
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/start", headers=auth, json={})
    assert_status(resp, 409)
    assert error_code(resp) == "INVALID_TRANSITION"
    # 普通编辑不能绕过状态机：取消后不可编辑
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/cancel", headers=auth, json={})
    assert_status(resp, 200)
    resp = client.put(
        f"/api/v1/experiments/{experiment['id']}",
        headers=auth,
        json={"name": "试图改名"},
    )
    assert_status(resp, 409)
    assert error_code(resp) == "EXPERIMENT_FROZEN"


def test_complete_generates_result_snapshot(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-结果快照")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth, json={})
    assert_status(resp, 200)
    assert resp.json()["status"] == "completed"
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/results", headers=auth)
    assert_status(resp, 200)
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["version"] == 1
    assert items[0]["conclusion"]


# ============================================================
# 变体与权重校验
# ============================================================


def test_variant_weight_total_validation(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-权重")
    experiment = api_create_experiment(client, auth, brand_id)
    # 权重总和必须大于 0：全部 0 权重被拒绝
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/variants",
        headers=auth,
        json={"name": "A", "is_control": True, "traffic_weight": 0},
    )
    assert_status(resp, 422)
    assert error_code(resp) == "INVALID_TRAFFIC_WEIGHTS"
    # 修改后总和为 0 被拒绝：先把对照组降到 0（剩余 50，合法），
    # 再把实验组降到 0（总和为 0，非法）
    control = api_add_variant(client, auth, experiment["id"], "对照组", is_control=True, weight=50)
    treatment = api_add_variant(client, auth, experiment["id"], "实验组", is_control=False, weight=50)
    resp = client.put(
        f"/api/v1/experiments/{experiment['id']}/variants/{control['id']}",
        headers=auth,
        json={"traffic_weight": 0},
    )
    assert_status(resp, 200)
    resp = client.put(
        f"/api/v1/experiments/{experiment['id']}/variants/{treatment['id']}",
        headers=auth,
        json={"traffic_weight": 0},
    )
    assert_status(resp, 422)
    assert error_code(resp) == "INVALID_TRAFFIC_WEIGHTS"


def test_variant_second_control_rejected(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-双对照")
    experiment = api_build_experiment(client, auth, brand_id)
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/variants",
        headers=auth,
        json={"name": "第二对照组", "is_control": True, "traffic_weight": 25},
    )
    assert_status(resp, 409)
    assert error_code(resp) == "MULTIPLE_CONTROL"


def test_variant_duplicate_name_rejected(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-重名变体")
    experiment = api_build_experiment(client, auth, brand_id)
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/variants",
        headers=auth,
        json={"name": "对照组", "is_control": False, "traffic_weight": 25},
    )
    assert_status(resp, 409)
    assert error_code(resp) == "VARIANT_NAME_EXISTS"


def test_validate_blocking_issues(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-校验失败")
    experiment = api_create_experiment(
        client, auth, brand_id, objective="", target_metrics=[]
    )
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/validate", headers=auth, json={})
    assert_status(resp, 200)
    body = resp.json()
    assert body["valid"] is False
    codes = [issue["code"] for issue in body["issues"]]
    assert "OBJECTIVE_MISSING" in codes
    assert "TARGET_METRICS_MISSING" in codes
    assert "NOT_ENOUGH_VARIANTS" in codes


def test_validate_passes_transitions_to_scheduled(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-校验通过")
    experiment = api_build_experiment(client, auth, brand_id)
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/validate", headers=auth, json={})
    assert_status(resp, 200)
    assert resp.json()["valid"] is True
    detail = client.get(f"/api/v1/experiments/{experiment['id']}", headers=auth).json()
    assert detail["status"] == "scheduled"


def test_start_refuses_when_validation_fails(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-启动拒绝")
    experiment = api_create_experiment(client, auth, brand_id, objective="")
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/start", headers=auth, json={})
    assert_status(resp, 409)
    assert error_code(resp) == "EXPERIMENT_VALIDATION_FAILED"


# ============================================================
# 稳定分组、幂等与并发
# ============================================================


def test_assign_deterministic_and_idempotent(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-稳定分组")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    first = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-1", "session_id": "sess-1"},
    )
    assert_status(first, 200)
    first_variant = first.json()["variant_id"]
    second = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-1", "session_id": "sess-2"},
    )
    assert_status(second, 200)
    assert second.json()["variant_id"] == first_variant
    assert second.json()["created"] is False


def test_assign_server_side_variant_and_idempotent(client, admin):
    """P4-M28-R2-2：禁止调用方指定变体，分组由服务端稳定计算且重复请求幂等。"""
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-服务端分组")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    variants = db_variants(uuid.UUID(experiment["id"]))
    treatment = variants["实验组"]
    control = variants["对照组"]
    # P4-M28-R2-2：调用方不得指定变体，必须被明确拒绝（422），不得静默忽略
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-pin", "variant_id": str(treatment.id)},
    )
    assert_status(resp, 422)
    # 服务端按实验盐值 + 访客 ID + 权重自动分组
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-pin"},
    )
    assert_status(resp, 200)
    first = resp.json()
    assert first["variant_id"] in (str(treatment.id), str(control.id))
    assert first["created"] is True
    # 幂等：重复请求返回同一变体，created=False；再次尝试指定变体仍被拒绝
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-pin"},
    )
    assert_status(resp, 200)
    assert resp.json()["variant_id"] == first["variant_id"]
    assert resp.json()["created"] is False
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-pin", "variant_id": str(control.id)},
    )
    assert_status(resp, 422)


def test_assign_different_experiments_independent(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-独立分组")
    exp_a = api_build_experiment(client, auth, brand_id)
    exp_b = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, exp_a["id"])
    api_start(client, auth, exp_b["id"])
    # 同一访客在两个实验中的分组互不影响（不同盐值）；记录各自独立
    a = client.post(
        f"/api/v1/experiments/{exp_a['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-x"},
    ).json()
    b = client.post(
        f"/api/v1/experiments/{exp_b['id']}/assign",
        headers=auth,
        json={"visitor_id": "visitor-x"},
    ).json()
    assert a["assignment_key"] != b["assignment_key"]


def test_assign_concurrent_same_visitor_same_variant(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-并发一致")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    results = {}

    def worker(index: int):
        barrier.wait()
        resp = client.post(
            f"/api/v1/experiments/{experiment['id']}/assign",
            headers=auth,
            json={"visitor_id": "visitor-race", "session_id": f"sess-{index}"},
        )
        results[index] = resp.json()

    barrier = threading.Barrier(4)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(worker, range(4)))
    variants = {results[index]["variant_id"] for index in results}
    assert len(variants) == 1


def test_assign_rejected_when_not_running(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-非运行拒绝")
    experiment = api_build_experiment(client, auth, brand_id)
    # draft 拒绝
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "v1"},
    )
    assert_status(resp, 409)
    assert error_code(resp) == "EXPERIMENT_NOT_RUNNING"
    # 暂停后拒绝
    api_start(client, auth, experiment["id"])
    client.post(f"/api/v1/experiments/{experiment['id']}/pause", headers=auth, json={})
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "v1"},
    )
    assert_status(resp, 409)
    # 结束后拒绝
    client.post(f"/api/v1/experiments/{experiment['id']}/resume", headers=auth, json={})
    client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth, json={})
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/assign",
        headers=auth,
        json={"visitor_id": "v1"},
    )
    assert_status(resp, 409)
    # 取消后拒绝
    exp2 = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, exp2["id"])
    client.post(f"/api/v1/experiments/{exp2['id']}/cancel", headers=auth, json={})
    resp = client.post(
        f"/api/v1/experiments/{exp2['id']}/assign",
        headers=auth,
        json={"visitor_id": "v1"},
    )
    assert_status(resp, 409)


def test_assign_variant_not_in_experiment_rejected(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-越权变体")
    exp_a = api_build_experiment(client, auth, brand_id)
    exp_b = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, exp_a["id"])
    api_start(client, auth, exp_b["id"])
    foreign_variant = db_variants(uuid.UUID(exp_b["id"]))["实验组"]
    resp = client.post(
        f"/api/v1/experiments/{exp_a['id']}/assign",
        headers=auth,
        json={"visitor_id": "v-foreign", "variant_id": str(foreign_variant.id)},
    )
    # P4-M28-R2-2：正式分配接口不再接受调用方指定变体，越权/越组变体在请求校验层即被拒绝，
    # 比原先的 VARIANT_NOT_FOUND(404) 更早拦截，且不会创建任何分配记录。
    assert_status(resp, 422)


def test_assign_brand_isolation(client, admin, other_admin):
    auth, _ = admin
    other_auth, _ = other_admin
    brand_a = create_brand(env, auth, "实验品牌-A")
    brand_b = create_brand(env, other_auth, "实验品牌-B")
    exp_a = api_build_experiment(client, auth, brand_a)
    # 另一组织账号无权访问品牌 A 的实验
    resp = client.post(
        f"/api/v1/experiments/{exp_a['id']}/assign",
        headers=other_auth,
        json={"visitor_id": "v1"},
    )
    assert_status(resp, 403)
    # 品牌 A 的访客不会出现在品牌 B 的实验中
    exp_b = api_build_experiment(client, other_auth, brand_b)
    api_start(client, other_auth, exp_b["id"])
    resp = client.get(f"/api/v1/experiments/{exp_b['id']}/assignments", headers=other_auth)
    assert_status(resp, 200)
    assert resp.json()["total"] == 0


def test_unauthorized_access(client, outsider, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-越权读取")
    experiment = api_build_experiment(client, auth, brand_id)
    other_auth, _ = outsider
    resp = client.get(f"/api/v1/experiments/{experiment['id']}", headers=other_auth)
    assert_status(resp, 403)


def test_viewer_cannot_write(client, viewer, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-只读")
    experiment = api_build_experiment(client, auth, brand_id)
    viewer_auth, viewer_id = viewer
    # 只读角色被授予该品牌权限：可读（GET 200），但不可执行写操作（start 403）
    grant_brand(viewer_id, brand_id, "viewer")
    resp = client.get(f"/api/v1/experiments/{experiment['id']}", headers=viewer_auth)
    assert_status(resp, 200)
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/start", headers=viewer_auth, json={})
    assert_status(resp, 403)


# ============================================================
# 曝光 / 转化事件与隐私
# ============================================================


def test_exposure_event_idempotent(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-曝光幂等")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key)
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    variant = db_variants(uuid.UUID(experiment["id"]))["对照组"]
    # 曝光必须绑定真实分配：先为访客分配对照组，再验证事件幂等
    with SessionLocal() as db:
        db_assign(db, uuid.UUID(experiment["id"]), variant.id, brand_id, "visitor-e", T0)
    payload = {
        "tracking_key": key,
        "events": [
            {
                "event_type": "experiment_exposure",
                "experiment_id": experiment["id"],
                "variant_id": str(variant.id),
                "visitor_id": "visitor-e",
                "event_id": "event-exposure-1",
                "consent": "granted",
            }
        ],
    }
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    assert resp.json()["accepted"] == 1
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    assert resp.json()["duplicates"] == 1
    with SessionLocal() as db:
        count = db.scalar(
            select(GrowthExperimentEvent.id)
            .where(GrowthExperimentEvent.experiment_id == uuid.UUID(experiment["id"]))
        )
        assert count is not None


def test_exposure_consent_denied_ignored(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-consent拒绝")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key, require_consent=True)
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    variant = db_variants(uuid.UUID(experiment["id"]))["对照组"]
    payload = {
        "tracking_key": key,
        "events": [
            {
                "event_type": "experiment_exposure",
                "experiment_id": experiment["id"],
                "variant_id": str(variant.id),
                "visitor_id": "visitor-consent",
                "event_id": "event-consent-1",
                "consent": "denied",
            },
            {
                "event_type": "experiment_exposure",
                "experiment_id": experiment["id"],
                "variant_id": str(variant.id),
                "visitor_id": "visitor-consent-2",
                "event_id": "event-consent-2",
                "consent": "unknown",
            },
        ],
    }
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    assert resp.json()["ignored"] == 2
    assert resp.json()["accepted"] == 0


def test_exposure_rejected_when_not_running(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-非运行曝光")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key)
    experiment = api_build_experiment(client, auth, brand_id)
    variant = db_variants(uuid.UUID(experiment["id"]))["对照组"]
    payload = {
        "tracking_key": key,
        "events": [
            {
                "event_type": "experiment_exposure",
                "experiment_id": experiment["id"],
                "variant_id": str(variant.id),
                "visitor_id": "v1",
                "event_id": "e-1",
            }
        ],
    }
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    assert resp.json()["rejected"] == 1


def test_events_variant_brand_validation(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-事件归属")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key)
    exp_a = api_build_experiment(client, auth, brand_id)
    exp_b = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, exp_a["id"])
    foreign_variant = db_variants(uuid.UUID(exp_b["id"]))["对照组"]
    payload = {
        "tracking_key": key,
        "events": [
            {
                "event_type": "experiment_exposure",
                "experiment_id": exp_a["id"],
                "variant_id": str(foreign_variant.id),
                "visitor_id": "v1",
                "event_id": "e-foreign",
            }
        ],
    }
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 200)
    assert resp.json()["rejected"] == 1


def test_events_invalid_tracking_key(client):
    payload = {
        "tracking_key": "no-such-key",
        "events": [
            {
                "event_type": "experiment_exposure",
                "experiment_id": str(uuid.uuid4()),
                "variant_id": str(uuid.uuid4()),
                "visitor_id": "v1",
                "event_id": "e-1",
            }
        ],
    }
    resp = client.post("/api/v1/experiments/events", json=payload)
    assert_status(resp, 404)


def test_privacy_delete_visitor(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-隐私删除")
    key = f"key-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        create_tracking_property(db, brand_id, key)
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    variant = db_variants(uuid.UUID(experiment["id"]))["对照组"]
    with SessionLocal() as db:
        db_assign(db, uuid.UUID(experiment["id"]), variant.id, brand_id, "visitor-rm", T0)
        db_event(
            db, uuid.UUID(experiment["id"]), variant.id, brand_id,
            "visitor-rm", "experiment_exposure", "e-rm-1", T0,
        )
        db_event(
            db, uuid.UUID(experiment["id"]), variant.id, brand_id,
            "visitor-rm", "experiment_conversion", "e-rm-2", T0,
        )
    resp = client.delete(
        f"/api/v1/experiments/privacy/visitors/visitor-rm",
        headers=auth,
        params={"brand_id": str(brand_id)},
    )
    assert_status(resp, 200)
    body = resp.json()
    assert body["assignments"] == 1
    assert body["events"] == 2
    with SessionLocal() as db:
        remain = db.scalar(
            select(GrowthExperimentEvent.id).where(
                GrowthExperimentEvent.brand_id == brand_id,
                GrowthExperimentEvent.visitor_id == "visitor-rm",
            )
        )
        assert remain is None


def test_privacy_delete_visitor_not_found(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-隐私未找到")
    resp = client.delete(
        f"/api/v1/experiments/privacy/visitors/ghost",
        headers=auth,
        params={"brand_id": str(brand_id)},
    )
    assert_status(resp, 404)
    assert error_code(resp) == "VISITOR_NOT_FOUND"


# ============================================================
# 转化分析与统计口径
# ============================================================


def _running_experiment_with_data(client, auth, brand_id, visitors, *, start_at, end_at, sample_size=200):
    """创建已运行实验，并按给定 visitor 明细写入曝光/转化与分配。"""
    experiment = api_build_experiment(
        client, auth, brand_id, start_at=start_at, end_at=end_at, target_sample_size=sample_size
    )
    api_start(client, auth, experiment["id"])
    variants = db_variants(uuid.UUID(experiment["id"]))
    control = variants["对照组"]
    treatment = variants["实验组"]
    with SessionLocal() as db:
        for visitor, group in visitors.items():
            variant = control if group == "control" else treatment
            db_assign(db, uuid.UUID(experiment["id"]), variant.id, brand_id, visitor, start_at)
            db_event(
                db, uuid.UUID(experiment["id"]), variant.id, brand_id,
                visitor, "experiment_exposure", f"expo-{visitor}", start_at + timedelta(minutes=1),
            )
            if group.endswith("converted") or "convert" in group:
                db_event(
                    db, uuid.UUID(experiment["id"]), variant.id, brand_id,
                    visitor, "experiment_conversion", f"conv-{visitor}", start_at + timedelta(days=1),
                )
    return experiment, control, treatment


def test_analytics_dedup_counts(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-去重口径")
    experiment = api_build_experiment(client, auth, brand_id, start_at=T0, end_at=T0 + timedelta(days=30))
    api_start(client, auth, experiment["id"])
    variants = db_variants(uuid.UUID(experiment["id"]))
    control = variants["对照组"]
    with SessionLocal() as db:
        db_assign(db, uuid.UUID(experiment["id"]), control.id, brand_id, "visitor-d1", T0)
        # 同一访客 3 次曝光只计 1
        for i in range(3):
            db_event(
                db, uuid.UUID(experiment["id"]), control.id, brand_id,
                "visitor-d1", "experiment_exposure", f"expo-d1-{i}", T0 + timedelta(hours=i),
                session_id=f"session-{i}",
            )
        # 同一访客 2 次转化（不同会话）只计 1
        db_event(
            db, uuid.UUID(experiment["id"]), control.id, brand_id,
            "visitor-d1", "experiment_conversion", "conv-d1-1", T0 + timedelta(days=1),
            session_id="session-1",
        )
        db_event(
            db, uuid.UUID(experiment["id"]), control.id, brand_id,
            "visitor-d1", "experiment_conversion", "conv-d1-2", T0 + timedelta(days=2),
            session_id="session-2",
        )
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/analytics", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    assert body["overall"]["exposed_visitors"] == 1
    assert body["overall"]["converted_visitors"] == 1
    assert body["overall"]["conversion_rate"] == 1.0
    assert body["definitions"]["denominator"]
    assert body["definitions"]["dedup"]


def test_conversion_window_excludes_outside(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-转化窗口")
    experiment = api_build_experiment(client, auth, brand_id, start_at=T0, end_at=T0 + timedelta(days=7))
    api_start(client, auth, experiment["id"])
    variants = db_variants(uuid.UUID(experiment["id"]))
    control = variants["对照组"]
    with SessionLocal() as db:
        db_assign(db, uuid.UUID(experiment["id"]), control.id, brand_id, "visitor-w1", T0)
        db_event(
            db, uuid.UUID(experiment["id"]), control.id, brand_id,
            "visitor-w1", "experiment_exposure", "expo-w1", T0 + timedelta(minutes=1),
        )
        # 窗口外（开始前）的转化不计
        db_event(
            db, uuid.UUID(experiment["id"]), control.id, brand_id,
            "visitor-w1", "experiment_conversion", "conv-before", T0 - timedelta(days=1),
        )
        # 窗口内转化计入
        db_event(
            db, uuid.UUID(experiment["id"]), control.id, brand_id,
            "visitor-w1", "experiment_conversion", "conv-inside", T0 + timedelta(days=2),
        )
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/analytics", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    assert body["overall"]["converted_visitors"] == 1


def test_analytics_insufficient_sample_no_evidence(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-样本不足")
    experiment, control, treatment = _running_experiment_with_data(
        client, auth, brand_id,
        visitors={"c1": "control", "c2": "control", "t1": "treatment"},
        start_at=T0, end_at=T0 + timedelta(days=30),
    )
    with SessionLocal() as db:
        db_event(
            db, uuid.UUID(experiment["id"]), treatment.id, brand_id,
            "t1", "experiment_conversion", "conv-t1", T0 + timedelta(days=2),
        )
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/analytics", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    assert body["evidence"]["sufficient"] is False
    assert body["evidence"]["winner"] is None
    assert "证据不足" in body["evidence"]["conclusion"]


def test_analytics_winner_significant(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-显著优胜")
    visitors = {}
    for i in range(100):
        visitors[f"c{i}"] = "control"
    for i in range(100):
        visitors[f"t{i}"] = "treatment"
    experiment, control, treatment = _running_experiment_with_data(
        client, auth, brand_id, visitors=visitors,
        start_at=T0, end_at=T0 + timedelta(days=30),
    )
    # 控制组 10 转化 / 实验组 25 转化 → 显著
    with SessionLocal() as db:
        for i in range(10):
            db_event(
                db, uuid.UUID(experiment["id"]), control.id, brand_id,
                f"c{i}", "experiment_conversion", f"conv-c{i}", T0 + timedelta(days=2),
            )
        for i in range(25):
            db_event(
                db, uuid.UUID(experiment["id"]), treatment.id, brand_id,
                f"t{i}", "experiment_conversion", f"conv-t{i}", T0 + timedelta(days=2),
            )
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/analytics", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    assert body["evidence"]["sufficient"] is True
    assert body["evidence"]["winner"] == str(treatment.id)
    treatment_metrics = next(
        item for item in body["variants"] if item["variant_id"] == str(treatment.id)
    )
    assert treatment_metrics["p_value"] is not None
    assert treatment_metrics["p_value"] < 0.05
    assert treatment_metrics["absolute_difference"] > 0
    assert "不构成因果证明" in body["evidence"]["conclusion"]


def test_analytics_statistics_boundary_zero_control(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-统计边界")
    experiment, control, treatment = _running_experiment_with_data(
        client, auth, brand_id,
        visitors={"c1": "control", "t1": "treatment", "t2": "treatment"},
        start_at=T0, end_at=T0 + timedelta(days=30),
    )
    # 对照组有曝光但 0 转化 → 转化率是真实 0.0（M28-R1 口径：不把零转化当成数据缺失）；
    # 对照组为 0 时相对提升仍为 None，不伪造。
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/analytics", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    control_metrics = next(
        item for item in body["variants"] if item["variant_id"] == str(control.id)
    )
    assert control_metrics["exposed_visitors"] > 0
    assert control_metrics["converted_visitors"] == 0
    assert control_metrics["conversion_rate"] == 0.0
    for item in body["variants"]:
        if item["is_control"]:
            assert item["relative_lift"] is None
        else:
            assert item["relative_lift"] is None


def test_analytics_not_computable_without_exposure(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-无曝光")
    experiment = api_build_experiment(client, auth, brand_id, start_at=T0, end_at=T0 + timedelta(days=30))
    api_start(client, auth, experiment["id"])
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/analytics", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    assert body["data_quality"]["status"] == "not_computable"
    assert body["evidence"]["sufficient"] is False


def test_anomaly_assignment_ratio_deviation(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-分组偏差")
    experiment = api_build_experiment(client, auth, brand_id, start_at=T0, end_at=T0 + timedelta(days=30))
    api_start(client, auth, experiment["id"])
    variants = db_variants(uuid.UUID(experiment["id"]))
    control = variants["对照组"]
    treatment = variants["实验组"]
    with SessionLocal() as db:
        # 明显偏离 50/50：控制组 90 人、实验组 10 人
        for i in range(90):
            db_assign(db, uuid.UUID(experiment["id"]), control.id, brand_id, f"c{i}", T0)
            db_event(
                db, uuid.UUID(experiment["id"]), control.id, brand_id,
                f"c{i}", "experiment_exposure", f"expo-c{i}", T0 + timedelta(minutes=1),
            )
        for i in range(10):
            db_assign(db, uuid.UUID(experiment["id"]), treatment.id, brand_id, f"t{i}", T0)
            db_event(
                db, uuid.UUID(experiment["id"]), treatment.id, brand_id,
                f"t{i}", "experiment_exposure", f"expo-t{i}", T0 + timedelta(minutes=1),
            )
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/analytics", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    codes = [item["code"] for item in body["anomalies"]]
    assert "ASSIGNMENT_RATIO_DEVIATION" in codes


def test_anomaly_exposure_missing(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-曝光缺失")
    experiment = api_build_experiment(client, auth, brand_id, start_at=T0, end_at=T0 + timedelta(days=30))
    api_start(client, auth, experiment["id"])
    variants = db_variants(uuid.UUID(experiment["id"]))
    control = variants["对照组"]
    with SessionLocal() as db:
        db_assign(db, uuid.UUID(experiment["id"]), control.id, brand_id, "v1", T0)
        # 无曝光 → EXPOSURE_MISSING
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/analytics", headers=auth)
    assert_status(resp, 200)
    codes = [item["code"] for item in resp.json()["anomalies"]]
    assert "EXPOSURE_MISSING" in codes


def test_anomaly_conversion_missing(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-转化缺失")
    # 目标样本量设为 10，排除样本不足等与零转化无关的降级因素
    experiment = api_build_experiment(
        client, auth, brand_id, start_at=T0, end_at=T0 + timedelta(days=30), target_sample_size=10
    )
    api_start(client, auth, experiment["id"])
    variants = db_variants(uuid.UUID(experiment["id"]))
    eid = uuid.UUID(experiment["id"])
    with SessionLocal() as db:
        # 两组各 5 人：均已分配且已曝光，唯一异常就是"有曝光无转化"
        for name in ("对照组", "实验组"):
            variant = variants[name]
            for i in range(5):
                visitor = f"v-{name}-{i}"
                db_assign(db, eid, variant.id, brand_id, visitor, T0)
                db_event(
                    db, eid, variant.id, brand_id,
                    visitor, "experiment_exposure", f"expo-{name}-{i}", T0 + timedelta(minutes=1),
                )
        # 有曝光无转化 → P4-M28-R2-3 诚实标记为 CONVERSION_ZERO_UNVERIFIED（不臆断数据缺失）
    resp = client.get(f"/api/v1/experiments/{experiment['id']}/analytics", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    codes = [item["code"] for item in body["anomalies"]]
    assert "CONVERSION_ZERO_UNVERIFIED" in codes
    assert "CONVERSION_DATA_MISSING" not in codes
    # 既不能断言真实零转化，也不能断言数据源缺失；且不因零转化降级数据质量。
    assert body["conversion_health"]["state"] == "unverified"
    assert body["conversion_health"]["verified_zero_conversion"] is False
    assert body["conversion_health"]["data_source_missing_evidence"] is False
    assert body["data_quality"]["status"] == "sufficient"


# ============================================================
# 配置版本快照与结果不可变
# ============================================================


def test_running_config_change_bumps_version(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-版本快照")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    resp = client.put(
        f"/api/v1/experiments/{experiment['id']}",
        headers=auth,
        json={"target_sample_size": 2000},
    )
    assert_status(resp, 200)
    assert resp.json()["current_version"] == 2
    detail = client.get(f"/api/v1/experiments/{experiment['id']}", headers=auth).json()
    versions = detail["versions"]
    assert len(versions) == 2
    v1 = next(item for item in versions if item["version"] == 1)
    v2 = next(item for item in versions if item["version"] == 2)
    assert v1["config_snapshot"]["experiment"]["target_sample_size"] == 1000
    assert v2["config_snapshot"]["experiment"]["target_sample_size"] == 2000


def test_draft_edit_no_version_bump(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-草稿编辑")
    experiment = api_build_experiment(client, auth, brand_id)
    resp = client.put(
        f"/api/v1/experiments/{experiment['id']}",
        headers=auth,
        json={"name": "改名"},
    )
    assert_status(resp, 200)
    assert resp.json()["current_version"] == 1
    detail = client.get(f"/api/v1/experiments/{experiment['id']}", headers=auth).json()
    assert len(detail["versions"]) == 1


def test_running_variant_weight_change_bumps_version(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-变体版本")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    variants = db_variants(uuid.UUID(experiment["id"]))
    treatment = variants["实验组"]
    resp = client.put(
        f"/api/v1/experiments/{experiment['id']}/variants/{treatment.id}",
        headers=auth,
        json={"traffic_weight": 70},
    )
    assert_status(resp, 200)
    detail = client.get(f"/api/v1/experiments/{experiment['id']}", headers=auth).json()
    assert detail["current_version"] == 2
    versions = detail["versions"]
    # v1 为创建时刻快照（当时尚无变体）；v2 记录权重变更后的完整配置
    v1 = next(item for item in versions if item["version"] == 1)
    assert v1["config_snapshot"]["experiment"]["variants"] == []
    v2 = next(item for item in versions if item["version"] == 2)
    v2_weight = next(
        item for item in v2["config_snapshot"]["experiment"]["variants"]
        if item["id"] == str(treatment.id)
    )
    assert v2_weight["traffic_weight"] == 70


def test_result_snapshot_immutable(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-快照不可变")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth, json={})
    before = client.get(f"/api/v1/experiments/{experiment['id']}/results", headers=auth).json()["items"][0]
    # 完成/取消后禁止编辑与修改变体
    resp = client.put(
        f"/api/v1/experiments/{experiment['id']}",
        headers=auth,
        json={"name": "改"},
    )
    assert_status(resp, 409)
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/variants",
        headers=auth,
        json={"name": "新变体", "is_control": False, "traffic_weight": 10},
    )
    assert_status(resp, 409)
    # 复核不会改变 metric_results（不可变）
    client.post(
        f"/api/v1/experiments/{experiment['id']}/review",
        headers=auth,
        json={"decision": "continue", "note": "观察"},
    )
    after = client.get(f"/api/v1/experiments/{experiment['id']}/results", headers=auth).json()["items"][0]
    assert after["analytics"]["overall"] == before["analytics"]["overall"]


# ============================================================
# 人工复核与 GrowthDecision 关联
# ============================================================


def test_review_requires_completed(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-复核前置")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/review",
        headers=auth,
        json={"decision": "adopt", "note": ""},
    )
    assert_status(resp, 409)
    assert error_code(resp) == "EXPERIMENT_NOT_COMPLETED"


def test_review_without_snapshot_fails(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-无快照复核")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth, json={})
    with SessionLocal() as db:
        db.execute(
            delete(GrowthExperimentResultSnapshot).where(
                GrowthExperimentResultSnapshot.experiment_id == uuid.UUID(experiment["id"])
            )
        )
        db.commit()
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/review",
        headers=auth,
        json={"decision": "adopt", "note": ""},
    )
    assert_status(resp, 409)
    assert error_code(resp) == "NO_RESULT_SNAPSHOT"


def test_review_invalid_decision_rejected(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-非法复核")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth, json={})
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/review",
        headers=auth,
        json={"decision": "auto_publish", "note": ""},
    )
    assert_status(resp, 422)


def test_review_creates_growth_decision(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-复核决策")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth, json={})
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/review",
        headers=auth,
        json={"decision": "adopt", "note": "同意采纳实验组", "create_growth_decision": True},
    )
    assert_status(resp, 200)
    body = resp.json()
    assert body["growth_decision_id"]
    with SessionLocal() as db:
        decision = db.scalar(
            select(GrowthDecision).where(GrowthDecision.id == uuid.UUID(body["growth_decision_id"]))
        )
        assert decision is not None
        assert decision.target_type == "experiment"
        assert str(decision.target_id) == experiment["id"]
        assert decision.evidence_snapshot["experiment_id"] == experiment["id"]
        assert decision.status == "draft"
        review = db.scalar(
            select(GrowthExperimentReview).where(
                GrowthExperimentReview.experiment_id == uuid.UUID(experiment["id"])
            )
        )
        assert review.decision == "adopt"
        assert review.growth_decision_id == decision.id
        snapshot = db.scalar(
            select(GrowthExperimentResultSnapshot).where(
                GrowthExperimentResultSnapshot.experiment_id == uuid.UUID(experiment["id"])
            )
        )
        assert snapshot.review_decision == "adopt"
        assert snapshot.growth_decision_id == decision.id


def test_review_without_growth_decision(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-不建决策")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth, json={})
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/review",
        headers=auth,
        json={"decision": "inconclusive", "note": "证据不足", "create_growth_decision": False},
    )
    assert_status(resp, 200)
    assert resp.json()["growth_decision_id"] is None
    with SessionLocal() as db:
        reviews = list(
            db.scalars(
                select(GrowthExperimentReview).where(
                    GrowthExperimentReview.experiment_id == uuid.UUID(experiment["id"])
                )
            ).all()
        )
        assert len(reviews) == 1
        assert reviews[0].growth_decision_id is None


def test_review_targets_specific_result(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-指定快照复核")
    experiment = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, experiment["id"])
    client.post(f"/api/v1/experiments/{experiment['id']}/complete", headers=auth, json={})
    results = client.get(f"/api/v1/experiments/{experiment['id']}/results", headers=auth).json()["items"]
    foreign = api_build_experiment(client, auth, brand_id)
    api_start(client, auth, foreign["id"])
    client.post(f"/api/v1/experiments/{foreign['id']}/complete", headers=auth, json={})
    foreign_result = client.get(f"/api/v1/experiments/{foreign['id']}/results", headers=auth).json()["items"][0]
    # 关联其他实验的快照 → 404
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/review",
        headers=auth,
        json={"decision": "adopt", "note": "", "result_id": foreign_result["id"]},
    )
    assert_status(resp, 404)
    # 关联自己的快照 → 成功
    resp = client.post(
        f"/api/v1/experiments/{experiment['id']}/review",
        headers=auth,
        json={"decision": "adopt", "note": "", "result_id": results[0]["id"]},
    )
    assert_status(resp, 200)


# ============================================================
# 重复实验 / 污染检查
# ============================================================


def test_overlapping_experiment_warning(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-污染检查")
    exp_a = api_build_experiment(
        client, auth, brand_id, start_at=T0, end_at=T0 + timedelta(days=10)
    )
    api_start(client, auth, exp_a["id"])
    exp_b = api_build_experiment(
        client, auth, brand_id, start_at=T0 + timedelta(days=1), end_at=T0 + timedelta(days=5)
    )
    resp = client.post(f"/api/v1/experiments/{exp_b['id']}/validate", headers=auth, json={})
    assert_status(resp, 200)
    body = resp.json()
    codes = [issue["code"] for issue in body["issues"]]
    assert "OVERLAPPING_EXPERIMENT" in codes
    # 非重叠窗口不告警
    exp_c = api_build_experiment(
        client, auth, brand_id, start_at=T0 + timedelta(days=20), end_at=T0 + timedelta(days=25)
    )
    resp = client.post(f"/api/v1/experiments/{exp_c['id']}/validate", headers=auth, json={})
    assert_status(resp, 200)
    codes = [issue["code"] for issue in resp.json()["issues"]]
    assert "OVERLAPPING_EXPERIMENT" not in codes


def test_validate_does_not_transition_when_invalid(client, admin):
    auth, _ = admin
    brand_id = create_brand(env, auth, "实验品牌-校验不转态")
    experiment = api_create_experiment(client, auth, brand_id, objective="")
    resp = client.post(f"/api/v1/experiments/{experiment['id']}/validate", headers=auth, json={})
    assert_status(resp, 200)
    assert resp.json()["valid"] is False
    detail = client.get(f"/api/v1/experiments/{experiment['id']}", headers=auth).json()
    assert detail["status"] == "draft"
