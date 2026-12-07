"""P1-10A 组织枚举与品牌级角色边界专项测试。

覆盖：
- U4：品牌级 org_admin 授予边界（T1-T3）；
- 组织成员管理正向对照（T4-T5）；
- 组织列表空上下文 fail-closed（T6-T7）；
- 正常组织 / 跨组织 / super_admin 组织列表（T8-T10）；
- strict 模式匿名 brand_id query 与已认证跨品牌边界（T11-T15）。

安全约束：仅本地回环 PostgreSQL；禁止 production；独立前缀 p1a10；模块结束物理清理。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.auth.password import hash_password
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    Brand,
    Organization,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
)

PREFIX = "p1a10"
PASSWORD = "P1A10@2026!Strong"

client = TestClient(app)


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-10A 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["users"]:
            db.execute(delete(TeamMember).where(TeamMember.user_id.in_(registry["users"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.user_id.in_(registry["users"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.user_id.in_(registry["users"])
            ))
        if registry["brands"]:
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(Brand).where(Brand.id.in_(registry["brands"])))
        if registry["orgs"]:
            db.execute(delete(Team).where(Team.org_id.in_(registry["orgs"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.org_id.in_(registry["orgs"])))
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        if registry["users"]:
            db.execute(delete(User).where(User.id.in_(registry["users"])))
        db.commit()


@pytest.fixture()
def strict(monkeypatch):
    monkeypatch.setattr(settings, "rbac_strict", True)


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _login(username: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert resp.status_code == 200, f"登录失败: {resp.status_code} {resp.text}"
    return resp.json()["access_token"]


def _register(env: dict) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@p1a10.test.local",
        "password": PASSWORD,
        "full_name": uname,
        "org_name": f"{PREFIX} Org {uname}",
    })
    assert resp.status_code == 200, f"注册失败: {resp.status_code} {resp.text}"
    token = resp.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers=_auth(token))
    assert me.status_code == 200, me.text
    user_id = uuid.UUID(me.json()["user"]["id"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    assert org_id is not None
    env["users"].append(user_id)
    env["orgs"].append(org_id)
    return {"username": uname, "token": token, "user_id": user_id, "org_id": org_id}


def _make_orgless_user(env: dict) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        user = User(
            username=uname, email=f"{uname}@p1a10.test.local",
            hashed_password=hash_password(PASSWORD), full_name=uname, status="active",
        )
        db.add(user)
        db.commit()
        user_id = user.id
    env["users"].append(user_id)
    return {"username": uname, "user_id": user_id, "token": _login(uname)}


def _make_super_admin(env: dict) -> dict:
    user = _register(env)
    with SessionLocal() as db:
        row = db.get(User, user["user_id"])
        row.is_super_admin = True
        db.commit()
    token = _login(user["username"])
    return {**user, "token": token}


def _make_brand(env: dict, org_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            org_id=org_id, status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        brand_id = brand.id
    env["brands"].append(brand_id)
    return brand_id


def _make_scoped_brand_manager(env: dict, org_id: uuid.UUID, brand_id: uuid.UUID,
                               label: str) -> dict:
    """同组织成员 + 品牌级 brand_manager：具备品牌成员管理权限，且能通过组织归属校验。"""
    uname = f"{PREFIX}_{label}_{uuid.uuid4().hex[:10]}"
    with SessionLocal() as db:
        user = User(
            username=uname, email=f"{uname}@p1a10.test.local",
            hashed_password=hash_password(PASSWORD), full_name=uname, status="active",
        )
        db.add(user)
        db.flush()
        db.add(UserOrgMember(org_id=org_id, user_id=user.id, role_code="viewer"))
        db.add(UserBrandPermission(
            user_id=user.id, brand_id=brand_id, role_code="brand_manager",
        ))
        db.commit()
        user_id = user.id
    env["users"].append(user_id)
    return {"username": uname, "user_id": user_id, "org_id": org_id,
            "token": _login(uname)}


def _grant_brand_permission(env: dict, user_id: uuid.UUID, brand_id: uuid.UUID,
                            role_code: str, granted_by: uuid.UUID | None = None) -> None:
    with SessionLocal() as db:
        db.add(UserBrandPermission(
            user_id=user_id, brand_id=brand_id,
            role_code=role_code, granted_by=granted_by,
        ))
        db.commit()


def _brand_perm_count(user_id: uuid.UUID, brand_id: uuid.UUID) -> int:
    with SessionLocal() as db:
        return db.execute(
            select(func.count()).select_from(UserBrandPermission).where(
                UserBrandPermission.user_id == user_id,
                UserBrandPermission.brand_id == brand_id,
            )
        ).scalar_one()


def _org_ids(resp) -> list[str]:
    assert resp.status_code == 200, f"{resp.status_code} {resp.text}"
    return [row["id"] for row in resp.json()]


# =========================================================================== #
# A. 品牌级 org_admin 授权拒绝
# =========================================================================== #
def test_t1_brand_manager_cannot_grant_org_admin(env) -> None:
    admin = _register(env)
    brand = _make_brand(env, admin["org_id"], "t1")
    manager = _make_scoped_brand_manager(env, admin["org_id"], brand, "t1mgr")
    target = _make_orgless_user(env)

    resp = client.post(
        f"/api/v1/rbac/brands/{brand}/members",
        json={"brand_id": str(brand), "user_id": str(target["user_id"]),
              "role_code": "org_admin"},
        headers=_auth(manager["token"]),
    )

    assert resp.status_code in (403, 422), (
        f"T1 品牌级 org_admin 授权未被拒绝: {resp.status_code} {resp.text}"
    )


def test_t2_rejected_org_admin_grant_creates_no_record(env) -> None:
    admin = _register(env)
    brand = _make_brand(env, admin["org_id"], "t2")
    manager = _make_scoped_brand_manager(env, admin["org_id"], brand, "t2mgr")
    target = _make_orgless_user(env)

    before_total = _brand_perm_count(target["user_id"], brand)
    resp = client.post(
        f"/api/v1/rbac/brands/{brand}/members",
        json={"brand_id": str(brand), "user_id": str(target["user_id"]),
              "role_code": "org_admin"},
        headers=_auth(manager["token"]),
    )

    assert resp.status_code in (403, 422), f"T2 预期拒绝，实际 {resp.status_code} {resp.text}"
    assert _brand_perm_count(target["user_id"], brand) == before_total
    with SessionLocal() as db:
        leaked = db.execute(
            select(UserBrandPermission).where(
                UserBrandPermission.user_id == target["user_id"],
                UserBrandPermission.brand_id == brand,
                UserBrandPermission.role_code == "org_admin",
            )
        ).scalars().all()
    assert leaked == [], "T2 拒绝后仍新增了品牌级 org_admin 记录"


def test_t3_brand_manager_can_grant_normal_brand_role(env) -> None:
    admin = _register(env)
    brand = _make_brand(env, admin["org_id"], "t3")
    manager = _make_scoped_brand_manager(env, admin["org_id"], brand, "t3mgr")
    target = _make_orgless_user(env)

    resp = client.post(
        f"/api/v1/rbac/brands/{brand}/members",
        json={"brand_id": str(brand), "user_id": str(target["user_id"]),
              "role_code": "brand_manager"},
        headers=_auth(manager["token"]),
    )

    assert resp.status_code == 200, f"T3 合法品牌角色授权被误伤: {resp.status_code} {resp.text}"
    assert _brand_perm_count(target["user_id"], brand) == 1


def test_t4_org_admin_can_manage_org_members(env) -> None:
    admin = _register(env)
    target = _make_orgless_user(env)

    resp = client.post(
        f"/api/v1/rbac/organizations/{admin['org_id']}/members",
        json={"org_id": str(admin["org_id"]), "user_id": str(target["user_id"]),
              "role_code": "viewer"},
        headers=_auth(admin["token"]),
    )

    assert resp.status_code == 200, f"T4 组织成员管理被误伤: {resp.status_code} {resp.text}"
    with SessionLocal() as db:
        row = db.execute(
            select(UserOrgMember).where(
                UserOrgMember.org_id == admin["org_id"],
                UserOrgMember.user_id == target["user_id"],
            )
        ).scalar_one_or_none()
    assert row is not None and row.role_code == "viewer"


def test_t5_super_admin_can_manage_org_admin(env) -> None:
    root = _make_super_admin(env)
    org = _register(env)
    target = _make_orgless_user(env)

    resp = client.post(
        f"/api/v1/rbac/organizations/{org['org_id']}/members",
        json={"org_id": str(org["org_id"]), "user_id": str(target["user_id"]),
              "role_code": "org_admin"},
        headers=_auth(root["token"]),
    )

    assert resp.status_code == 200, f"T5 super_admin 管理组织管理员被误伤: {resp.status_code} {resp.text}"
    with SessionLocal() as db:
        row = db.execute(
            select(UserOrgMember).where(
                UserOrgMember.org_id == org["org_id"],
                UserOrgMember.user_id == target["user_id"],
            )
        ).scalar_one_or_none()
    assert row is not None and row.role_code == "org_admin"


# =========================================================================== #
# B. 组织列表空上下文
# =========================================================================== #
def test_t6_orgless_user_cannot_list_organizations(env) -> None:
    org = _register(env)
    user = _make_orgless_user(env)

    resp = client.get("/api/v1/rbac/organizations", headers=_auth(user["token"]))

    assert resp.status_code in (403, 200), f"T6 意外状态: {resp.status_code} {resp.text}"
    if resp.status_code == 200:
        assert resp.json() == [], f"T6 无组织用户仍获得组织数据: {resp.json()}"
    else:
        assert str(org["org_id"]) not in resp.text


def test_t7_historical_brand_org_admin_cannot_enumerate(env) -> None:
    org = _register(env)
    brand = _make_brand(env, org["org_id"], "t7")
    user = _make_orgless_user(env)
    # 模拟历史遗留：品牌级 org_admin 直接记录（绕过接口写入）
    _grant_brand_permission(env, user["user_id"], brand, "org_admin", org["user_id"])

    resp = client.get("/api/v1/rbac/organizations", headers=_auth(user["token"]))

    assert resp.status_code in (403, 200), f"T7 意外状态: {resp.status_code} {resp.text}"
    if resp.status_code == 200:
        assert resp.json() == [], f"T7 历史品牌级 org_admin 仍枚举组织: {resp.json()}"
    else:
        assert str(org["org_id"]) not in resp.text


def test_t8_org_admin_sees_only_own_organization(env) -> None:
    admin = _register(env)
    other = _register(env)

    resp = client.get("/api/v1/rbac/organizations", headers=_auth(admin["token"]))
    ids = _org_ids(resp)

    assert ids == [str(admin["org_id"])], f"T8 组织管理员看到异常组织集合: {ids}"


def test_t9_org_admin_cannot_see_other_org(env) -> None:
    admin = _register(env)
    other = _register(env)

    resp = client.get("/api/v1/rbac/organizations", headers=_auth(admin["token"]))
    ids = _org_ids(resp)

    assert str(other["org_id"]) not in ids, "T9 组织 A 管理员看到了组织 B"


def test_t10_super_admin_sees_all_organizations(env) -> None:
    root = _make_super_admin(env)
    org_a = _register(env)
    org_b = _register(env)

    resp = client.get("/api/v1/rbac/organizations", headers=_auth(root["token"]))
    ids = _org_ids(resp)

    assert str(org_a["org_id"]) in ids and str(org_b["org_id"]) in ids, (
        "T10 super_admin 未获得全部组织"
    )


# =========================================================================== #
# C. strict 认证边界
# =========================================================================== #
def test_t11_strict_anonymous_facts_returns_401(env, strict) -> None:
    admin = _register(env)
    brand = _make_brand(env, admin["org_id"], "t11")

    resp = client.get("/api/v1/facts", params={"brand_id": str(brand)})
    assert resp.status_code == 401, f"T11 预期 401，实际 {resp.status_code} {resp.text}"


def test_t12_strict_anonymous_knowledge_returns_401(env, strict) -> None:
    admin = _register(env)
    brand = _make_brand(env, admin["org_id"], "t12")

    resp = client.get("/api/v1/knowledge/documents", params={"brand_id": str(brand)})
    assert resp.status_code == 401, f"T12 预期 401，实际 {resp.status_code} {resp.text}"


def test_t13_strict_anonymous_growth_returns_401(env, strict) -> None:
    admin = _register(env)
    brand = _make_brand(env, admin["org_id"], "t13")

    resp = client.get("/api/v1/growth/tasks", params={"brand_id": str(brand)})
    assert resp.status_code == 401, f"T13 预期 401，实际 {resp.status_code} {resp.text}"


def test_t14_strict_anonymous_content_returns_401(env, strict) -> None:
    admin = _register(env)
    brand = _make_brand(env, admin["org_id"], "t14")

    resp = client.get("/api/v1/content/m12/strategies", params={"brand_id": str(brand)})
    assert resp.status_code == 401, f"T14 预期 401，实际 {resp.status_code} {resp.text}"


def test_t15_strict_authenticated_cross_brand_returns_403(env, strict) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_b = _make_brand(env, victim["org_id"], "t15-b")

    resp = client.get(
        "/api/v1/facts", params={"brand_id": str(brand_b)},
        headers=_auth(attacker["token"]),
    )
    assert resp.status_code == 403, f"T15 预期 403，实际 {resp.status_code} {resp.text}"
