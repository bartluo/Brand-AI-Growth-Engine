"""P1 剩余多租户隔离封口回归测试（PHASE-P1-TENANT-ISOLATION-001）。

覆盖三个已确认的 P1 漏洞的攻击复现与修复后回归：
- P1-01 `GET /api/v1/content/m12/optimizations/{brand_id}` 跨品牌读取
- P1-02 `POST /api/v1/growth/retests/create?task_id=` 跨品牌写入
- P1-03 API Key 创建（restricted / organization_all）请求者组织与品牌范围校验

约束（沿用 P0 测试口径）：
- 仅使用本地隔离数据库（loopback + 非 production），不触碰生产数据。
- 全部身份 / 组织 / 品牌均带 p1sec 前缀，模块结束时物理清理。
- 不打印任何 token / 密码 / 连接串。
- 修复前：攻击用例必须失败（复现漏洞）；修复后：全部通过。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.auth.api_key_service import authenticate_db_key, create_api_key
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    ApiKey,
    Brand,
    GrowthRetest,
    GrowthTask,
    Organization,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
)

PREFIX = "p1sec"
PASSWORD = "P1Sec@2026!Strong"
client = TestClient(app)

OPTIMIZATIONS = "/api/v1/content/m12/optimizations/{brand_id}"
RETEST_CREATE = "/api/v1/growth/retests/create"
API_KEYS = "/api/v1/api-keys"


# --------------------------------------------------------------------------- #
# 隔离环境闸门
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1 安全回归测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    """模块级资源登记 + 结束清理。"""
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "api_keys": [], "tasks": [], "retests": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["retests"]:
            db.execute(delete(GrowthRetest).where(GrowthRetest.id.in_(registry["retests"])))
        if registry["brands"]:
            db.execute(delete(GrowthRetest).where(GrowthRetest.brand_id.in_(registry["brands"])))
            db.execute(delete(GrowthTask).where(GrowthTask.brand_id.in_(registry["brands"])))
        if registry["tasks"]:
            db.execute(delete(GrowthRetest).where(GrowthRetest.task_id.in_(registry["tasks"])))
            db.execute(delete(GrowthTask).where(GrowthTask.id.in_(registry["tasks"])))
        if registry["brands"]:
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(Brand).where(Brand.id.in_(registry["brands"])))
        if registry["api_keys"]:
            db.execute(delete(ApiKey).where(ApiKey.id.in_(registry["api_keys"])))
        if registry["users"]:
            db.execute(delete(TeamMember).where(TeamMember.user_id.in_(registry["users"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.user_id.in_(registry["users"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.user_id.in_(registry["users"])
            ))
            db.execute(delete(User).where(User.id.in_(registry["users"])))
        if registry["orgs"]:
            db.execute(delete(Team).where(Team.org_id.in_(registry["orgs"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.org_id.in_(registry["orgs"])))
            db.execute(delete(ApiKey).where(ApiKey.org_id.in_(registry["orgs"])))
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        db.commit()


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _register(env: dict) -> dict:
    """真实公开注册（每个用户拥有独立组织，默认 org_admin）。"""
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    payload = {
        "username": uname,
        "email": f"{uname}@p1sec.test.local",
        "password": PASSWORD,
        "full_name": uname,
        "org_name": f"{PREFIX} Org {uname}",
    }
    resp = client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 200, f"注册失败: {resp.status_code} {resp.text}"
    token = resp.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers=_auth(token))
    assert me.status_code == 200, me.text
    user_id = uuid.UUID(me.json()["user"]["id"])
    env["users"].append(user_id)
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    assert org_id is not None
    env["orgs"].append(org_id)
    return {"username": uname, "token": token, "user_id": user_id, "org_id": org_id}


def _login(username: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert resp.status_code == 200, f"登录失败: {resp.status_code} {resp.text}"
    return resp.json()["access_token"]


def _make_brand(env: dict, org_id: uuid.UUID, label: str = "b") -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            org_id=org_id,
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        brand_id = brand.id
    env["brands"].append(brand_id)
    return brand_id


def _make_brand_manager(env: dict, base: dict, brand_id: uuid.UUID) -> dict:
    """把用户降级为「仅管理指定品牌」的 brand_manager。

    - 组织角色改为 viewer（去除 org_admin 的组织级权威）
    - 通过 user_brand_permissions 授予 brand_manager（保留 api_key.manage 权限）
    """
    with SessionLocal() as db:
        rows = db.execute(
            select(UserOrgMember).where(UserOrgMember.user_id == base["user_id"])
        ).scalars().all()
        for row in rows:
            row.role_code = "viewer"
        db.execute(delete(TeamMember).where(TeamMember.user_id == base["user_id"]))
        db.add(UserBrandPermission(
            user_id=base["user_id"], brand_id=brand_id,
            role_code="brand_manager", granted_by=base["user_id"],
        ))
        db.commit()
    token = _login(base["username"])
    return {**base, "token": token}


def _set_super_admin(user_id: uuid.UUID, value: bool = True) -> None:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user is not None
        user.is_super_admin = value
        db.commit()


def _make_task(env: dict, brand_id: uuid.UUID, label: str = "t") -> uuid.UUID:
    with SessionLocal() as db:
        task = GrowthTask(
            brand_id=brand_id,
            title=f"{PREFIX} task {label} {uuid.uuid4().hex[:6]}",
            category="content",
            source_module="p1sec",
            source_ref={},
            impact=3, confidence=3, urgency=3, effort=3,
            priority_score=9, score_reasons={},
            suggested_action="generate_geo_content",
            action_payload={},
            requires_approval=False,
            status="done",
            acceptance_criteria=[],
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        task_id = task.id
    env["tasks"].append(task_id)
    return task_id


def _count(model, **filters) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(model)
        for key, value in filters.items():
            stmt = stmt.where(getattr(model, key) == value)
        return db.execute(stmt).scalar_one()


def _key(env: dict, org_id: uuid.UUID, created_by: uuid.UUID | None,
         role_code: str = "org_admin", scoped: list[uuid.UUID] | None = None) -> str:
    with SessionLocal() as db:
        record, plaintext = create_api_key(
            db, name=f"{PREFIX}-key-{uuid.uuid4().hex[:6]}", org_id=org_id,
            created_by=created_by, role_code=role_code, scoped_brand_ids=scoped,
        )
        env["api_keys"].append(record.id)
    return plaintext


def _create_key_payload(org_id: uuid.UUID, scoped: list[uuid.UUID] | None = None,
                        mode: str = "restricted", role_code: str = "viewer") -> dict:
    return {
        "name": f"{PREFIX}-api-{uuid.uuid4().hex[:6]}",
        "org_id": str(org_id),
        "role_code": role_code,
        "scoped_brand_ids": [str(b) for b in (scoped or [])],
        "brand_scope_mode": mode,
    }


def _post_key(env: dict, token: str, payload: dict):
    resp = client.post(API_KEYS, json=payload, headers=_auth(token))
    if resp.status_code == 201:
        env["api_keys"].append(uuid.UUID(resp.json()["id"]))
    return resp


# =========================================================================== #
# P1-01 内容优化建议跨品牌读取
# =========================================================================== #
def test_p1_01_same_brand_ok(env) -> None:
    user = _register(env)
    brand = _make_brand(env, user["org_id"], "own")
    resp = client.get(OPTIMIZATIONS.format(brand_id=brand), headers=_auth(user["token"]))
    assert resp.status_code == 200, f"合法优化建议被误伤: {resp.status_code} {resp.text}"
    body = resp.json()
    assert "total_suggestions" in body and "suggestions" in body


def test_p1_01_cross_brand_denied_both_directions(env) -> None:
    user_a = _register(env)
    user_b = _register(env)
    brand_a = _make_brand(env, user_a["org_id"], "oa")
    brand_b = _make_brand(env, user_b["org_id"], "ob")

    denied = client.get(OPTIMIZATIONS.format(brand_id=brand_b), headers=_auth(user_a["token"]))
    assert denied.status_code == 403, f"跨品牌读取优化建议未被拒绝: {denied.status_code} {denied.text}"

    reverse = client.get(OPTIMIZATIONS.format(brand_id=brand_a), headers=_auth(user_b["token"]))
    assert reverse.status_code == 403, f"反向跨品牌读取未被拒绝: {reverse.status_code} {reverse.text}"


def test_p1_01_api_key_scope_ok_and_cross_denied(env) -> None:
    owner = _register(env)
    stranger = _register(env)
    brand_owned = _make_brand(env, owner["org_id"], "ka")
    brand_strange = _make_brand(env, stranger["org_id"], "kb")
    plaintext = _key(env, owner["org_id"], owner["user_id"], scoped=[brand_owned])

    ok = client.get(OPTIMIZATIONS.format(brand_id=brand_owned), headers={"X-API-Key": plaintext})
    assert ok.status_code == 200, f"授权品牌优化建议被误伤: {ok.status_code} {ok.text}"
    denied = client.get(
        OPTIMIZATIONS.format(brand_id=brand_strange), headers={"X-API-Key": plaintext}
    )
    assert denied.status_code == 403, f"API Key 跨品牌读取未被拒绝: {denied.status_code} {denied.text}"


def test_p1_01_super_admin_cross_brand_ok(env) -> None:
    admin = _register(env)
    other = _register(env)
    brand_other = _make_brand(env, other["org_id"], "sa")
    _set_super_admin(admin["user_id"], True)
    token = _login(admin["username"])
    resp = client.get(OPTIMIZATIONS.format(brand_id=brand_other), headers=_auth(token))
    assert resp.status_code == 200, f"super_admin 跨品牌读取被误伤: {resp.status_code} {resp.text}"


def test_p1_01_anonymous_strict_401(env, monkeypatch) -> None:
    user = _register(env)
    brand = _make_brand(env, user["org_id"], "anon")
    monkeypatch.setattr(settings, "rbac_strict", True)
    resp = client.get(OPTIMIZATIONS.format(brand_id=brand))
    assert resp.status_code == 401, f"严格模式匿名请求未被拒绝: {resp.status_code} {resp.text}"


def test_p1_01_missing_brand_semantics(env) -> None:
    user = _register(env)
    missing = uuid.uuid4()
    denied = client.get(OPTIMIZATIONS.format(brand_id=missing), headers=_auth(user["token"]))
    assert denied.status_code == 403, f"普通用户访问不存在品牌应 403（不泄露存在性）: {denied.status_code}"

    admin = _register(env)
    _set_super_admin(admin["user_id"], True)
    token = _login(admin["username"])
    not_found = client.get(OPTIMIZATIONS.format(brand_id=missing), headers=_auth(token))
    assert not_found.status_code == 404, f"super_admin 访问不存在品牌应 404: {not_found.status_code}"


# =========================================================================== #
# P1-02 Growth 复测跨品牌写入
# =========================================================================== #
def test_p1_02_same_brand_create_ok(env) -> None:
    user = _register(env)
    brand = _make_brand(env, user["org_id"], "rt-own")
    task_id = _make_task(env, brand, "own")
    before = _count(GrowthRetest, brand_id=brand)
    resp = client.post(f"{RETEST_CREATE}?task_id={task_id}", headers=_auth(user["token"]))
    assert resp.status_code == 200, f"合法复测创建被误伤: {resp.status_code} {resp.text}"
    body = resp.json()
    assert body.get("retest_id")
    env["retests"].append(uuid.UUID(body["retest_id"]))
    assert _count(GrowthRetest, brand_id=brand) == before + 1


def test_p1_02_cross_brand_denied_without_side_effects(env) -> None:
    attacker = _register(env)
    victim = _register(env)
    victim_brand = _make_brand(env, victim["org_id"], "rt-v")
    task_id = _make_task(env, victim_brand, "victim")
    before_retests = _count(GrowthRetest, brand_id=victim_brand)
    with SessionLocal() as db:
        before_link = db.get(GrowthTask, task_id).retest_task_id

    resp = client.post(f"{RETEST_CREATE}?task_id={task_id}", headers=_auth(attacker["token"]))
    assert resp.status_code == 403, f"跨品牌复测创建未被拒绝: {resp.status_code} {resp.text}"
    assert _count(GrowthRetest, brand_id=victim_brand) == before_retests, "越权请求产生复测记录"
    with SessionLocal() as db:
        assert db.get(GrowthTask, task_id).retest_task_id == before_link, "越权请求修改了原任务"


def test_p1_02_api_key_scope_ok_and_cross_denied(env) -> None:
    owner = _register(env)
    stranger = _register(env)
    brand_owned = _make_brand(env, owner["org_id"], "rt-ka")
    brand_strange = _make_brand(env, stranger["org_id"], "rt-kb")
    task_owned = _make_task(env, brand_owned, "owned")
    task_strange = _make_task(env, brand_strange, "strange")
    plaintext = _key(env, owner["org_id"], owner["user_id"], scoped=[brand_owned])

    ok = client.post(f"{RETEST_CREATE}?task_id={task_owned}", headers={"X-API-Key": plaintext})
    assert ok.status_code == 200, f"API Key 合法复测被误伤: {ok.status_code} {ok.text}"
    env["retests"].append(uuid.UUID(ok.json()["retest_id"]))

    before = _count(GrowthRetest, brand_id=brand_strange)
    denied = client.post(f"{RETEST_CREATE}?task_id={task_strange}", headers={"X-API-Key": plaintext})
    assert denied.status_code == 403, f"API Key 跨品牌复测未被拒绝: {denied.status_code} {denied.text}"
    assert _count(GrowthRetest, brand_id=brand_strange) == before


def test_p1_02_super_admin_cross_brand_ok(env) -> None:
    admin = _register(env)
    other = _register(env)
    brand_other = _make_brand(env, other["org_id"], "rt-sa")
    task_id = _make_task(env, brand_other, "super")
    _set_super_admin(admin["user_id"], True)
    token = _login(admin["username"])
    resp = client.post(f"{RETEST_CREATE}?task_id={task_id}", headers=_auth(token))
    assert resp.status_code == 200, f"super_admin 跨品牌复测被误伤: {resp.status_code} {resp.text}"
    env["retests"].append(uuid.UUID(resp.json()["retest_id"]))


def test_p1_02_missing_task_404(env) -> None:
    user = _register(env)
    missing = uuid.uuid4()
    resp = client.post(f"{RETEST_CREATE}?task_id={missing}", headers=_auth(user["token"]))
    assert resp.status_code == 404, f"不存在 task 应 404: {resp.status_code} {resp.text}"


# =========================================================================== #
# P1-03 API Key 创建权限边界
# =========================================================================== #
def test_p1_03_org_admin_own_org_restricted_ok(env) -> None:
    org_admin = _register(env)
    brand = _make_brand(env, org_admin["org_id"], "k-own")
    resp = _post_key(env, org_admin["token"], _create_key_payload(org_admin["org_id"], [brand]))
    assert resp.status_code == 201, f"org_admin 为自有组织创建 Key 被误伤: {resp.status_code} {resp.text}"
    assert resp.json()["scoped_brand_ids"] == [str(brand)]


def test_p1_03_org_admin_other_org_403(env) -> None:
    org_admin = _register(env)
    other = _register(env)
    other_brand = _make_brand(env, other["org_id"], "k-other")
    resp = _post_key(env, org_admin["token"], _create_key_payload(other["org_id"], [other_brand]))
    assert resp.status_code == 403, f"org_admin 为其他组织创建 Key 未被拒绝: {resp.status_code} {resp.text}"


def test_p1_03_super_admin_other_org_restricted_ok(env) -> None:
    admin = _register(env)
    other = _register(env)
    other_brand = _make_brand(env, other["org_id"], "k-sa")
    _set_super_admin(admin["user_id"], True)
    token = _login(admin["username"])
    resp = _post_key(env, token, _create_key_payload(other["org_id"], [other_brand]))
    assert resp.status_code == 201, f"super_admin 跨组织创建 Key 被误伤: {resp.status_code} {resp.text}"


def test_p1_03_brand_manager_authorized_brand_ok_unauthorized_brand_403(env) -> None:
    base = _register(env)
    brand_managed = _make_brand(env, base["org_id"], "k-bm1")
    brand_sibling = _make_brand(env, base["org_id"], "k-bm2")
    manager = _make_brand_manager(env, base, brand_managed)

    ok = _post_key(env, manager["token"], _create_key_payload(base["org_id"], [brand_managed]))
    assert ok.status_code == 201, f"brand_manager 授权自有品牌被误伤: {ok.status_code} {ok.text}"

    denied = _post_key(env, manager["token"], _create_key_payload(base["org_id"], [brand_sibling]))
    assert denied.status_code == 403, f"brand_manager 越权授权同组织品牌未被拒绝: {denied.status_code} {denied.text}"


def test_p1_03_brand_manager_unauthorized_org_403(env) -> None:
    base = _register(env)
    brand_managed = _make_brand(env, base["org_id"], "k-bm3")
    manager = _make_brand_manager(env, base, brand_managed)
    other = _register(env)
    other_brand = _make_brand(env, other["org_id"], "k-bm4")
    resp = _post_key(env, manager["token"], _create_key_payload(other["org_id"], [other_brand]))
    assert resp.status_code == 403, f"brand_manager 为无权组织创建 Key 未被拒绝: {resp.status_code} {resp.text}"


def test_p1_03_forged_org_id_403(env) -> None:
    org_admin = _register(env)
    victim = _register(env)
    victim_brand = _make_brand(env, victim["org_id"], "k-forge")
    payload = _create_key_payload(victim["org_id"], [victim_brand])
    resp = _post_key(env, org_admin["token"], payload)
    assert resp.status_code == 403, f"伪造 org_id 未被拒绝: {resp.status_code} {resp.text}"


def test_p1_03_mixed_org_brand_403(env) -> None:
    org_admin = _register(env)
    own_brand = _make_brand(env, org_admin["org_id"], "k-mix1")
    other = _register(env)
    foreign_brand = _make_brand(env, other["org_id"], "k-mix2")
    payload = _create_key_payload(org_admin["org_id"], [own_brand, foreign_brand])
    resp = _post_key(env, org_admin["token"], payload)
    assert resp.status_code == 403, f"混入其他组织品牌未被拒绝: {resp.status_code} {resp.text}"


def test_p1_03_organization_all_boundaries(env) -> None:
    owner = _register(env)
    _make_brand(env, owner["org_id"], "k-all1")
    own_all = _post_key(
        env, owner["token"], _create_key_payload(owner["org_id"], mode="organization_all")
    )
    assert own_all.status_code == 201, f"org_admin 自有组织全量 Key 被误伤: {own_all.status_code} {own_all.text}"

    other = _register(env)
    other_all = _post_key(
        env, owner["token"], _create_key_payload(other["org_id"], mode="organization_all")
    )
    assert other_all.status_code == 403, f"org_admin 为其他组织创建全量 Key 未被拒绝: {other_all.status_code}"

    base = _register(env)
    brand_managed = _make_brand(env, base["org_id"], "k-all2")
    manager = _make_brand_manager(env, base, brand_managed)
    manager_all = _post_key(
        env, manager["token"], _create_key_payload(base["org_id"], mode="organization_all")
    )
    assert manager_all.status_code == 403, f"brand_manager 取得组织级全量授权未被拒绝: {manager_all.status_code}"

    admin = _register(env)
    _set_super_admin(admin["user_id"], True)
    token = _login(admin["username"])
    super_all = _post_key(
        env, token, _create_key_payload(other["org_id"], mode="organization_all")
    )
    assert super_all.status_code == 201, f"super_admin 跨组织全量 Key 被误伤: {super_all.status_code} {super_all.text}"


def test_p1_03_restricted_empty_scope_denies_all(env) -> None:
    org_admin = _register(env)
    brand = _make_brand(env, org_admin["org_id"], "k-empty")
    resp = _post_key(env, org_admin["token"], _create_key_payload(org_admin["org_id"], []))
    assert resp.status_code == 201, f"restricted 空品牌列表创建被误伤: {resp.status_code} {resp.text}"
    plaintext = resp.json()["api_key"]
    denied = client.get(f"/api/v1/brands/{brand}", headers={"X-API-Key": plaintext})
    assert denied.status_code == 403, f"空作用域 Key 仍可访问品牌: {denied.status_code}"


def test_p1_03_api_key_cannot_be_super_admin(env) -> None:
    org_admin = _register(env)
    payload = _create_key_payload(org_admin["org_id"], [], role_code="super_admin")
    resp = _post_key(env, org_admin["token"], payload)
    assert resp.status_code == 400, f"API Key 取得 super_admin 未被拒绝: {resp.status_code} {resp.text}"


def test_p1_03_create_use_revoke_no_regression(env) -> None:
    org_admin = _register(env)
    brand = _make_brand(env, org_admin["org_id"], "k-life")
    created = _post_key(env, org_admin["token"], _create_key_payload(org_admin["org_id"], [brand]))
    assert created.status_code == 201, created.text
    body = created.json()
    plaintext = body["api_key"]

    ok = client.get(f"/api/v1/brands/{brand}", headers={"X-API-Key": plaintext})
    assert ok.status_code == 200, f"合法 Key 使用被误伤: {ok.status_code} {ok.text}"

    revoked = client.post(f"{API_KEYS}/{body['id']}/revoke", headers=_auth(org_admin["token"]))
    assert revoked.status_code == 200, f"合法 Key 撤销被误伤: {revoked.status_code} {revoked.text}"
    assert authenticate_db_key(plaintext) is None, "撤销后 Key 仍然可用"
