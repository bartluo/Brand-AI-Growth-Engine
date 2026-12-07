"""P1-07 RBAC 品牌成员授权/撤销 跨品牌隔离测试。

覆盖风险：
- P1-05-R2：POST /api/v1/rbac/brands/{brand_id}/members body/path 不一致提权
- P1-05-R3：DELETE /api/v1/rbac/brands/{brand_id}/members/{user_id} 仅组织校验

约束（沿用 P0/P1/P1-04/P1-05/P1-06）：
- 仅本地回环隔离 PostgreSQL；production / is_production 直接拒绝；
- 身份/品牌统一 p1a7 前缀，结束物理清理；
- 真实 API + 真实 DB 副作用断言，不 mock 授权函数。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.auth.api_key_service import create_api_key
from app.auth.password import hash_password
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    ApiKey,
    Brand,
    Organization,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
)

PREFIX = "p1a7"
PASSWORD = "P1A7@2026!Strong"

client = TestClient(app)


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-07 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {"users": [], "orgs": [], "brands": [], "api_keys": []}
    yield registry
    with SessionLocal() as db:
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
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@p1a7.test.local",
        "password": PASSWORD,
        "full_name": uname,
        "org_name": f"{PREFIX} Org {uname}",
    })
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


def _make_user(env: dict, org_id: uuid.UUID, org_role: str,
               brand_perms: list[tuple[uuid.UUID, str]] | None = None) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        user = User(
            username=uname, email=f"{uname}@p1a7.test.local",
            hashed_password=hash_password(PASSWORD), full_name=uname, status="active",
        )
        db.add(user)
        db.flush()
        db.add(UserOrgMember(org_id=org_id, user_id=user.id, role_code=org_role))
        for brand_id, role_code in (brand_perms or []):
            db.add(UserBrandPermission(
                user_id=user.id, brand_id=brand_id, role_code=role_code, granted_by=user.id,
            ))
        db.commit()
        user_id = user.id
    env["users"].append(user_id)
    tok = client.post("/api/v1/auth/login", json={"username": uname, "password": PASSWORD})
    assert tok.status_code == 200, tok.text
    return {"username": uname, "user_id": user_id, "org_id": org_id,
            "token": tok.json()["access_token"]}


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


def _api_key(env: dict, org_id: uuid.UUID, created_by: uuid.UUID,
             scoped: list[uuid.UUID]) -> str:
    with SessionLocal() as db:
        record, plaintext = create_api_key(
            db, name=f"{PREFIX}-key-{uuid.uuid4().hex[:6]}", org_id=org_id,
            created_by=created_by, role_code="org_admin", scoped_brand_ids=scoped,
        )
        env["api_keys"].append(record.id)
    return plaintext


def _set_super_admin(user_id: uuid.UUID, value: bool = True) -> None:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user is not None
        user.is_super_admin = value
        db.commit()


def _perm(user_id: uuid.UUID, brand_id: uuid.UUID) -> UserBrandPermission | None:
    with SessionLocal() as db:
        return db.execute(
            select(UserBrandPermission).where(
                UserBrandPermission.user_id == user_id,
                UserBrandPermission.brand_id == brand_id,
            )
        ).scalars().first()


def _perm_count(**filters) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(UserBrandPermission)
        for key, value in filters.items():
            stmt = stmt.where(getattr(UserBrandPermission, key) == value)
        return db.execute(stmt).scalar_one()


def _can_access(token: str, brand_id: uuid.UUID) -> int:
    return client.get(f"/api/v1/brands/{brand_id}", headers=_auth(token)).status_code


# =========================================================================== #
# T1：body/path 品牌不一致
# =========================================================================== #
def test_t1_body_path_mismatch_rejected(env) -> None:
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t1-a")
    brand_b = _make_brand(env, owner["org_id"], "t1-b")
    attacker = _make_user(env, owner["org_id"], "viewer", [(brand_a, "brand_manager")])
    target = _make_user(env, owner["org_id"], "viewer")

    resp = client.post(
        f"/api/v1/rbac/brands/{brand_b}/members",
        json={"brand_id": str(brand_a), "user_id": str(target["user_id"]),
              "role_code": "content_editor"},
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 422, f"T1 预期 422，实际 {resp.status_code} {resp.text}"
    assert _perm_count(user_id=target["user_id"], brand_id=brand_b) == 0
    assert _perm(target["user_id"], brand_b) is None
    assert _perm_count(brand_id=brand_a) == 1  # 仅攻击者自身既有品牌 A 记录
    assert _can_access(attacker["token"], brand_b) == 403


# =========================================================================== #
# T2：body 与 path 一致但无品牌权限
# =========================================================================== #
def test_t2_cross_brand_grant_denied(env) -> None:
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t2-a")
    brand_b = _make_brand(env, owner["org_id"], "t2-b")
    attacker = _make_user(env, owner["org_id"], "viewer", [(brand_a, "brand_manager")])
    target = _make_user(env, owner["org_id"], "viewer")

    before = _perm_count(brand_id=brand_b)
    resp = client.post(
        f"/api/v1/rbac/brands/{brand_b}/members",
        json={"brand_id": str(brand_b), "user_id": str(target["user_id"]),
              "role_code": "brand_manager"},
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 403, f"T2 预期 403，实际 {resp.status_code} {resp.text}"
    assert _perm_count(brand_id=brand_b) == before == 0
    assert _can_access(attacker["token"], brand_b) == 403


# =========================================================================== #
# T3：同品牌合法授权
# =========================================================================== #
def test_t3_same_brand_grant_succeeds(env) -> None:
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t3-a")
    brand_b = _make_brand(env, owner["org_id"], "t3-b")
    manager = _make_user(env, owner["org_id"], "viewer", [(brand_a, "brand_manager")])
    target = _make_user(env, owner["org_id"], "viewer", [(brand_b, "viewer")])

    before_b = _perm_count(brand_id=brand_b)
    resp = client.post(
        f"/api/v1/rbac/brands/{brand_a}/members",
        json={"brand_id": str(brand_a), "user_id": str(target["user_id"]),
              "role_code": "content_editor"},
        headers=_auth(manager["token"]),
    )

    assert resp.status_code == 200, f"T3 同品牌合法授权失败: {resp.status_code} {resp.text}"
    row = _perm(target["user_id"], brand_a)
    assert row is not None and row.role_code == "content_editor"
    assert _perm_count(brand_id=brand_b) == before_b, "T3 误改其他品牌权限记录"


# =========================================================================== #
# T4：跨品牌撤销
# =========================================================================== #
def test_t4_cross_brand_revoke_denied(env) -> None:
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t4-a")
    brand_b = _make_brand(env, owner["org_id"], "t4-b")
    attacker = _make_user(env, owner["org_id"], "viewer", [(brand_a, "brand_manager")])
    victim = _make_user(env, owner["org_id"], "viewer", [(brand_b, "content_editor")])
    assert _perm(victim["user_id"], brand_b) is not None

    before = _perm_count(brand_id=brand_b)
    resp = client.request(
        "DELETE",
        f"/api/v1/rbac/brands/{brand_b}/members/{victim['user_id']}",
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 403, f"T4 预期 403，实际 {resp.status_code} {resp.text}"
    assert _perm(victim["user_id"], brand_b) is not None, "T4 受害用户品牌 B 权限被删除"
    assert _perm_count(brand_id=brand_b) == before
    assert _can_access(victim["token"], brand_b) == 200, "T4 受害用户失去品牌 B 访问能力"


# =========================================================================== #
# T5：同品牌合法撤销
# =========================================================================== #
def test_t5_same_brand_revoke_succeeds(env) -> None:
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t5-a")
    brand_b = _make_brand(env, owner["org_id"], "t5-b")
    manager = _make_user(env, owner["org_id"], "viewer", [(brand_a, "brand_manager")])
    victim = _make_user(env, owner["org_id"], "viewer",
                        [(brand_a, "content_editor"), (brand_b, "viewer")])
    assert _perm(victim["user_id"], brand_a) is not None

    resp = client.request(
        "DELETE",
        f"/api/v1/rbac/brands/{brand_a}/members/{victim['user_id']}",
        headers=_auth(manager["token"]),
    )

    assert resp.status_code == 200, f"T5 同品牌合法撤销失败: {resp.status_code} {resp.text}"
    assert _perm(victim["user_id"], brand_a) is None, "T5 目标权限未删除"
    assert _perm(victim["user_id"], brand_b) is not None, "T5 误删其他品牌权限"
    assert _perm(manager["user_id"], brand_a) is not None, "T5 误删操作者自身权限"


# =========================================================================== #
# T6：org_admin 合法管理
# =========================================================================== #
def test_t6_org_admin_manages_own_brand(env) -> None:
    admin = _register(env)  # 注册即 org_admin
    brand = _make_brand(env, admin["org_id"], "t6")
    target = _make_user(env, admin["org_id"], "viewer")

    grant = client.post(
        f"/api/v1/rbac/brands/{brand}/members",
        json={"brand_id": str(brand), "user_id": str(target["user_id"]),
              "role_code": "analyst"},
        headers=_auth(admin["token"]),
    )
    assert grant.status_code == 200, f"T6 org_admin 合法授权被误伤: {grant.status_code} {grant.text}"
    assert _perm(target["user_id"], brand) is not None
    assert _can_access(target["token"], brand) == 200

    revoke = client.request(
        "DELETE", f"/api/v1/rbac/brands/{brand}/members/{target['user_id']}",
        headers=_auth(admin["token"]),
    )
    assert revoke.status_code == 200, f"T6 org_admin 合法撤销被误伤: {revoke.status_code} {revoke.text}"
    assert _perm(target["user_id"], brand) is None


# =========================================================================== #
# T7：API Key 品牌作用域
# =========================================================================== #
def test_t7_api_key_scope_enforced(env) -> None:
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t7-a")
    brand_b = _make_brand(env, owner["org_id"], "t7-b")
    target = _make_user(env, owner["org_id"], "viewer", [(brand_b, "viewer")])
    key_a = _api_key(env, owner["org_id"], owner["user_id"], [brand_a])

    # scope 内：合法授权
    ok = client.post(
        f"/api/v1/rbac/brands/{brand_a}/members",
        json={"brand_id": str(brand_a), "user_id": str(target["user_id"]),
              "role_code": "content_editor"},
        headers={"X-API-Key": key_a},
    )
    assert ok.status_code == 200, f"T7 scope 内授权失败: {ok.status_code} {ok.text}"
    assert _perm(target["user_id"], brand_a) is not None

    # scope 外：grant 403
    denied_grant = client.post(
        f"/api/v1/rbac/brands/{brand_b}/members",
        json={"brand_id": str(brand_b), "user_id": str(target["user_id"]),
              "role_code": "brand_manager"},
        headers={"X-API-Key": key_a},
    )
    assert denied_grant.status_code == 403, (
        f"T7 scope 外 grant 未被拒绝: {denied_grant.status_code} {denied_grant.text}"
    )
    assert _perm_count(brand_id=brand_b) == 1  # 仅目标用户原有 viewer 记录
    assert _perm(target["user_id"], brand_b).role_code == "viewer"

    # scope 外：revoke 403，记录保留
    denied_revoke = client.request(
        "DELETE", f"/api/v1/rbac/brands/{brand_b}/members/{target['user_id']}",
        headers={"X-API-Key": key_a},
    )
    assert denied_revoke.status_code == 403, (
        f"T7 scope 外 revoke 未被拒绝: {denied_revoke.status_code} {denied_revoke.text}"
    )
    assert _perm(target["user_id"], brand_b) is not None

    # scope 内：合法撤销
    ok_revoke = client.request(
        "DELETE", f"/api/v1/rbac/brands/{brand_a}/members/{target['user_id']}",
        headers={"X-API-Key": key_a},
    )
    assert ok_revoke.status_code == 200, f"T7 scope 内撤销失败: {ok_revoke.text}"
    assert _perm(target["user_id"], brand_a) is None


# =========================================================================== #
# T8：strict 模式匿名
# =========================================================================== #
def test_t8_strict_anonymous_denied(env, monkeypatch) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t8")
    target = _make_user(env, owner["org_id"], "viewer")
    before = _perm_count(brand_id=brand)
    monkeypatch.setattr(settings, "rbac_strict", True)

    grant = client.post(
        f"/api/v1/rbac/brands/{brand}/members",
        json={"brand_id": str(brand), "user_id": str(target["user_id"]),
              "role_code": "viewer"},
    )
    assert grant.status_code == 401, f"T8 匿名 grant 未返回 401: {grant.status_code} {grant.text}"

    revoke = client.request("DELETE", f"/api/v1/rbac/brands/{brand}/members/{target['user_id']}")
    assert revoke.status_code == 401, f"T8 匿名 revoke 未返回 401: {revoke.status_code} {revoke.text}"

    assert _perm_count(brand_id=brand) == before == 0


# =========================================================================== #
# T9：真实 super_admin 跨品牌
# =========================================================================== #
def test_t9_real_super_admin_cross_brand_allowed(env) -> None:
    admin = _register(env)
    _set_super_admin(admin["user_id"])
    other = _register(env)
    brand_b = _make_brand(env, other["org_id"], "t9-b")
    target = _make_user(env, other["org_id"], "viewer")

    resp = client.post(
        f"/api/v1/rbac/brands/{brand_b}/members",
        json={"brand_id": str(brand_b), "user_id": str(target["user_id"]),
              "role_code": "brand_manager"},
        headers=_auth(admin["token"]),
    )
    assert resp.status_code == 200, f"T9 super_admin 合法跨品牌被误伤: {resp.status_code} {resp.text}"
    assert _perm(target["user_id"], brand_b) is not None
    assert _can_access(target["token"], brand_b) == 200


# =========================================================================== #
# T10：不存在的品牌 / 用户
# =========================================================================== #
def test_t10_not_found_semantics(env) -> None:
    admin = _register(env)
    _set_super_admin(admin["user_id"])
    brand = _make_brand(env, admin["org_id"], "t10")
    missing_brand = uuid.uuid4()
    missing_user = uuid.uuid4()

    grant_missing_brand = client.post(
        f"/api/v1/rbac/brands/{missing_brand}/members",
        json={"brand_id": str(missing_brand), "user_id": str(missing_user),
              "role_code": "viewer"},
        headers=_auth(admin["token"]),
    )
    assert grant_missing_brand.status_code == 404, (
        f"T10 不存在品牌未返回 404: {grant_missing_brand.status_code} {grant_missing_brand.text}"
    )

    grant_missing_user = client.post(
        f"/api/v1/rbac/brands/{brand}/members",
        json={"brand_id": str(brand), "user_id": str(missing_user),
              "role_code": "viewer"},
        headers=_auth(admin["token"]),
    )
    assert grant_missing_user.status_code == 404, (
        f"T10 不存在用户未返回 404: {grant_missing_user.status_code} {grant_missing_user.text}"
    )

    revoke_missing_brand = client.request(
        "DELETE", f"/api/v1/rbac/brands/{missing_brand}/members/{missing_user}",
        headers=_auth(admin["token"]),
    )
    assert revoke_missing_brand.status_code == 404, (
        f"T10 revoke 不存在品牌未返回 404: {revoke_missing_brand.status_code}"
    )
    assert _perm_count(brand_id=brand) == 0
