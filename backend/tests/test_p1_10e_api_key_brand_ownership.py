"""P1-10E：API Key 品牌创建归属与角色委派边界专项测试。

覆盖 U10 及其直接关联的委派越权：
- T1-T5：Brand 创建归属（API Key 拒绝、JWT 唯一组织、无组织拒绝、多组织拒绝、super_admin 兼容）
- T6-T13：API Key 角色委派上限（brand_manager 不得铸 org_admin、API Key 不得提权/扩品牌/建全量）
- T14：既有 API Key 认证、撤销、过期、品牌范围回归
- T15：历史孤儿品牌只读盘点（不修改任何历史数据）

安全约束：仅本地回环 PostgreSQL；禁止 production；独立前缀 p1e10；模块结束物理清理。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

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

PREFIX = "p1e10"
PASSWORD = "P1E10@2026!Strong"

client = TestClient(app)


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-10E 安全测试"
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
        # API Key 先删（依赖 org）
        if registry["api_keys"]:
            db.execute(delete(ApiKey).where(ApiKey.id.in_(registry["api_keys"])))
        if registry["orgs"]:
            db.execute(delete(ApiKey).where(ApiKey.org_id.in_(registry["orgs"])))
        # 通过接口创建的品牌不在 registry，按本阶段组织兜底收集
        brand_ids = set(registry["brands"])
        if registry["orgs"]:
            brand_ids |= set(db.execute(
                select(Brand.id).where(Brand.org_id.in_(registry["orgs"]))
            ).scalars().all())
        if registry["users"]:
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.user_id.in_(registry["users"])
            ))
        if brand_ids:
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(list(brand_ids))
            ))
            db.execute(delete(Brand).where(Brand.id.in_(list(brand_ids))))
        if registry["users"]:
            db.execute(delete(TeamMember).where(TeamMember.user_id.in_(registry["users"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.user_id.in_(registry["users"])))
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


def _api_key_headers(key: str) -> dict:
    return {"X-API-Key": key}


def _login(username: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert resp.status_code == 200, f"登录失败: {resp.status_code} {resp.text}"
    return resp.json()["access_token"]


def _register(env: dict) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@p1e10.test.local",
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


def _make_user(env: dict, label: str) -> dict:
    uname = f"{PREFIX}_{label}_{uuid.uuid4().hex[:10]}"
    with SessionLocal() as db:
        user = User(
            username=uname, email=f"{uname}@p1e10.test.local",
            hashed_password=hash_password(PASSWORD), full_name=uname, status="active",
        )
        db.add(user)
        db.commit()
        user_id = user.id
    env["users"].append(user_id)
    return {"username": uname, "user_id": user_id, "token": _login(uname)}


def _make_org(env: dict, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        org = Organization(
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            status="active",
        )
        db.add(org)
        db.commit()
        org_id = org.id
    env["orgs"].append(org_id)
    return org_id


def _make_super_admin(env: dict) -> dict:
    user = _register(env)
    with SessionLocal() as db:
        row = db.get(User, user["user_id"])
        row.is_super_admin = True
        db.commit()
    return {**user, "token": _login(user["username"])}


def _make_brand(env: dict, org_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            org_id=org_id, status="active",
        )
        db.add(brand)
        db.commit()
        brand_id = brand.id
    env["brands"].append(brand_id)
    return brand_id


def _add_org_role(env: dict, user_id: uuid.UUID, org_id: uuid.UUID, role_code: str) -> None:
    with SessionLocal() as db:
        db.add(UserOrgMember(org_id=org_id, user_id=user_id, role_code=role_code))
        db.commit()


def _add_brand_role(env: dict, user_id: uuid.UUID, brand_id: uuid.UUID,
                    role_code: str) -> None:
    with SessionLocal() as db:
        db.add(UserBrandPermission(
            user_id=user_id, brand_id=brand_id, role_code=role_code, granted_by=user_id,
        ))
        db.commit()


def _count_brands(env: dict) -> int:
    if not env["orgs"]:
        return 0
    with SessionLocal() as db:
        return db.execute(
            select(func.count()).select_from(Brand).where(Brand.org_id.in_(env["orgs"]))
        ).scalar_one()


def _count_keys(env: dict, name: str | None = None, org_ids: list[uuid.UUID] | None = None) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(ApiKey)
        if name is not None:
            stmt = stmt.where(ApiKey.name == name)
        if org_ids:
            stmt = stmt.where(ApiKey.org_id.in_(org_ids))
        return db.execute(stmt).scalar_one()


def _brand_payload(slug_suffix: str | None = None) -> dict:
    return {
        "name": f"{PREFIX} Brand {uuid.uuid4().hex[:8]}",
        "slug": f"{PREFIX}-api-{slug_suffix or uuid.uuid4().hex[:10]}",
        "industry": "t",
    }


def _key_payload(org_id: uuid.UUID, *, role_code: str = "viewer",
                 scoped: list[uuid.UUID] | None = None,
                 mode: str = "restricted", name: str | None = None) -> dict:
    return {
        "name": name or f"{PREFIX}-key-{uuid.uuid4().hex[:10]}",
        "description": "",
        "org_id": str(org_id),
        "role_code": role_code,
        "scoped_brand_ids": [str(b) for b in (scoped or [])],
        "brand_scope_mode": mode,
        "permission_codes": [],
    }


# =========================================================================== #
# A. Brand 创建归属
# =========================================================================== #
def test_t1_api_key_cannot_create_brand(env) -> None:
    admin = _register(env)
    with SessionLocal() as db:
        record, plaintext = create_api_key(
            db, name=f"{PREFIX}-t1-key-{uuid.uuid4().hex[:8]}", org_id=admin["org_id"],
            created_by=admin["user_id"], role_code="org_admin",
            brand_scope_mode="organization_all",
        )
        env["api_keys"].append(record.id)

    before = _count_brands(env)
    payload = _brand_payload(f"t1-{uuid.uuid4().hex[:8]}")
    resp = client.post("/api/v1/brands", json=payload,
                       headers=_api_key_headers(plaintext))

    assert resp.status_code == 403, f"T1 API Key 创建品牌未被拒绝: {resp.status_code} {resp.text}"
    assert _count_brands(env) == before, "T1 拒绝后仍新增了 Brand"
    with SessionLocal() as db:
        leaked = db.execute(select(Brand).where(Brand.slug == payload["slug"])).scalar_one_or_none()
    assert leaked is None, "T1 拒绝后数据库出现新品牌"


def test_t2_jwt_org_admin_creates_brand_with_org(env) -> None:
    admin = _register(env)
    payload = _brand_payload("t2")

    resp = client.post("/api/v1/brands", json=payload, headers=_auth(admin["token"]))

    assert resp.status_code == 201, f"T2 合法 org_admin 创建品牌被误伤: {resp.status_code} {resp.text}"
    body = resp.json()
    assert body["org_id"] == str(admin["org_id"]), (
        f"T2 品牌组织归属错误: {body['org_id']} != {admin['org_id']}"
    )
    with SessionLocal() as db:
        perm = db.execute(
            select(UserBrandPermission).where(
                UserBrandPermission.brand_id == uuid.UUID(body["id"]),
                UserBrandPermission.user_id == admin["user_id"],
                UserBrandPermission.role_code == "brand_manager",
            )
        ).scalar_one_or_none()
    assert perm is not None, "T2 创建者品牌管理授权未写入"


def test_t3_orgless_jwt_cannot_create_orphan_brand(env) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t3")
    outsider = _make_user(env, "t3out")
    # 历史遗留：品牌级 org_admin 直接记录，使其聚合出 brand.create 权限
    _add_brand_role(env, outsider["user_id"], brand, "org_admin")

    before = _count_brands(env)
    payload = _brand_payload(f"t3-{uuid.uuid4().hex[:8]}")
    resp = client.post("/api/v1/brands", json=payload, headers=_auth(outsider["token"]))

    assert resp.status_code == 403, f"T3 无组织 JWT 创建品牌未被拒绝: {resp.status_code} {resp.text}"
    assert _count_brands(env) == before, "T3 无组织用户仍创建了 Brand"


def test_t4_multi_org_jwt_cannot_pick_org_arbitrarily(env) -> None:
    org_a = _make_org(env, "t4a")
    org_b = _make_org(env, "t4b")
    user = _make_user(env, "t4multi")
    _add_org_role(env, user["user_id"], org_a, "org_admin")
    _add_org_role(env, user["user_id"], org_b, "org_admin")

    before = _count_brands(env)
    created = []
    for _ in range(3):
        payload = _brand_payload(f"t4-{uuid.uuid4().hex[:8]}")
        resp = client.post("/api/v1/brands", json=payload, headers=_auth(user["token"]))
        created.append(resp.status_code)
        if resp.status_code == 201:
            env["brands"].append(uuid.UUID(resp.json()["id"]))

    assert created == [403, 403, 403], f"T4 多组织用户未被确定性拒绝: {created}"
    assert _count_brands(env) == before, "T4 多组织用户仍创建了 Brand"


def test_t5_super_admin_brand_creation_still_works(env) -> None:
    root = _make_super_admin(env)
    payload = _brand_payload("t5")

    resp = client.post("/api/v1/brands", json=payload, headers=_auth(root["token"]))

    assert resp.status_code == 201, f"T5 super_admin 创建品牌被误伤: {resp.status_code} {resp.text}"
    body = resp.json()
    assert body["org_id"] is None, (
        f"T5 super_admin 既有归属语义被改变: org_id={body['org_id']}"
    )
    env["brands"].append(uuid.UUID(body["id"]))
    with SessionLocal() as db:
        perm = db.execute(
            select(UserBrandPermission).where(
                UserBrandPermission.brand_id == uuid.UUID(body["id"]),
                UserBrandPermission.user_id == root["user_id"],
            )
        ).scalar_one_or_none()
    assert perm is not None, "T5 super_admin 创建者品牌授权未写入"


# =========================================================================== #
# B. API Key 角色委派边界
# =========================================================================== #
def _brand_manager_identity(env: dict) -> dict:
    """组织内 viewer + 品牌 A 的 brand_manager（可管理 Key，但不能授予组织级角色）。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "mgr")
    user = _make_user(env, "mgr")
    _add_org_role(env, user["user_id"], owner["org_id"], "viewer")
    _add_brand_role(env, user["user_id"], brand, "brand_manager")
    return {**user, "org_id": owner["org_id"], "brand_id": brand}


def test_t6_brand_manager_cannot_create_org_admin_key(env) -> None:
    manager = _brand_manager_identity(env)
    name = f"{PREFIX}-t6-{uuid.uuid4().hex[:8]}"

    resp = client.post(
        "/api/v1/api-keys",
        json=_key_payload(manager["org_id"], role_code="org_admin",
                          scoped=[manager["brand_id"]], name=name),
        headers=_auth(manager["token"]),
    )

    assert resp.status_code == 403, f"T6 brand_manager 铸造 org_admin Key 未被拒绝: {resp.status_code} {resp.text}"
    assert _count_keys(env, name=name) == 0, "T6 拒绝后仍新增了 ApiKey"


def test_t7_brand_manager_can_create_legal_lower_key(env) -> None:
    manager = _brand_manager_identity(env)
    name = f"{PREFIX}-t7-{uuid.uuid4().hex[:8]}"

    resp = client.post(
        "/api/v1/api-keys",
        json=_key_payload(manager["org_id"], role_code="viewer",
                          scoped=[manager["brand_id"]], name=name),
        headers=_auth(manager["token"]),
    )

    assert resp.status_code == 201, f"T7 合法同级/低权 Key 被误伤: {resp.status_code} {resp.text}"
    body = resp.json()
    env["api_keys"].append(uuid.UUID(body["id"]))
    assert body["role_code"] == "viewer"
    assert body["scoped_brand_ids"] == [str(manager["brand_id"])]
    assert body["org_id"] == str(manager["org_id"])


def test_t8_org_admin_creates_legal_key(env, strict) -> None:
    admin = _register(env)
    brand = _make_brand(env, admin["org_id"], "t8")
    other = _register(env)
    foreign_brand = _make_brand(env, other["org_id"], "t8x")

    resp = client.post(
        "/api/v1/api-keys",
        json=_key_payload(admin["org_id"], role_code="viewer", mode="organization_all"),
        headers=_auth(admin["token"]),
    )
    assert resp.status_code == 201, f"T8 组织管理员创建 Key 被误伤: {resp.status_code} {resp.text}"
    body = resp.json()
    env["api_keys"].append(uuid.UUID(body["id"]))
    assert body["brand_scope_mode"] == "organization_all"
    assert body["org_id"] == str(admin["org_id"])

    ok = client.get(f"/api/v1/brands/{brand}", headers=_api_key_headers(body["api_key"]))
    assert ok.status_code == 200, f"T8 组织内品牌访问异常: {ok.status_code} {ok.text}"
    deny = client.get(f"/api/v1/brands/{foreign_brand}",
                      headers=_api_key_headers(body["api_key"]))
    assert deny.status_code == 403, f"T8 组织级 Key 越界访问: {deny.status_code} {deny.text}"


def test_t9_api_key_cannot_escalate_own_role(env) -> None:
    manager = _brand_manager_identity(env)
    created = client.post(
        "/api/v1/api-keys",
        json=_key_payload(manager["org_id"], role_code="brand_manager",
                          scoped=[manager["brand_id"]]),
        headers=_auth(manager["token"]),
    )
    assert created.status_code == 201, f"T9 前置 Key 创建失败: {created.status_code} {created.text}"
    base_key = created.json()
    env["api_keys"].append(uuid.UUID(base_key["id"]))
    name = f"{PREFIX}-t9-{uuid.uuid4().hex[:8]}"

    resp = client.post(
        "/api/v1/api-keys",
        json=_key_payload(manager["org_id"], role_code="org_admin",
                          scoped=[manager["brand_id"]], name=name),
        headers=_api_key_headers(base_key["api_key"]),
    )

    assert resp.status_code == 403, f"T9 API Key 提权未被拒绝: {resp.status_code} {resp.text}"
    assert _count_keys(env, name=name) == 0, "T9 拒绝后仍新增了 ApiKey"


def test_t10_api_key_cannot_expand_brand_scope(env) -> None:
    manager = _brand_manager_identity(env)
    other_brand = _make_brand(env, manager["org_id"], "t10x")
    created = client.post(
        "/api/v1/api-keys",
        json=_key_payload(manager["org_id"], role_code="brand_manager",
                          scoped=[manager["brand_id"]]),
        headers=_auth(manager["token"]),
    )
    assert created.status_code == 201, created.text
    base_key = created.json()
    env["api_keys"].append(uuid.UUID(base_key["id"]))
    name = f"{PREFIX}-t10-{uuid.uuid4().hex[:8]}"

    resp = client.post(
        "/api/v1/api-keys",
        json=_key_payload(manager["org_id"], role_code="viewer",
                          scoped=[other_brand], name=name),
        headers=_api_key_headers(base_key["api_key"]),
    )

    assert resp.status_code == 403, f"T10 API Key 扩大品牌范围未被拒绝: {resp.status_code} {resp.text}"
    assert _count_keys(env, name=name) == 0, "T10 拒绝后仍新增了 ApiKey"


def test_t11_api_key_cannot_create_organization_all(env) -> None:
    manager = _brand_manager_identity(env)
    created = client.post(
        "/api/v1/api-keys",
        json=_key_payload(manager["org_id"], role_code="brand_manager",
                          scoped=[manager["brand_id"]]),
        headers=_auth(manager["token"]),
    )
    assert created.status_code == 201, created.text
    base_key = created.json()
    env["api_keys"].append(uuid.UUID(base_key["id"]))
    name = f"{PREFIX}-t11-{uuid.uuid4().hex[:8]}"

    resp = client.post(
        "/api/v1/api-keys",
        json=_key_payload(manager["org_id"], role_code="viewer",
                          mode="organization_all", name=name),
        headers=_api_key_headers(base_key["api_key"]),
    )

    assert resp.status_code == 403, f"T11 API Key 创建全量授权未被拒绝: {resp.status_code} {resp.text}"
    assert _count_keys(env, name=name) == 0, "T11 拒绝后仍新增了 ApiKey"


def test_t12_unrelated_brand_high_role_cannot_raise_delegation(env) -> None:
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t12a")
    brand_b = _make_brand(env, owner["org_id"], "t12b")
    user = _make_user(env, "t12")
    _add_org_role(env, user["user_id"], owner["org_id"], "viewer")
    _add_brand_role(env, user["user_id"], brand_a, "viewer")
    _add_brand_role(env, user["user_id"], brand_b, "brand_manager")

    # 品牌 A 只有 viewer：brand_manager / org_admin 委派都必须拒绝
    for role_code in ("brand_manager", "org_admin"):
        name = f"{PREFIX}-t12-{role_code}-{uuid.uuid4().hex[:6]}"
        resp = client.post(
            "/api/v1/api-keys",
            json=_key_payload(owner["org_id"], role_code=role_code,
                              scoped=[brand_a], name=name),
            headers=_auth(user["token"]),
        )
        assert resp.status_code == 403, (
            f"T12 借品牌 B 高权限为品牌 A 委派 {role_code} 未被拒绝: {resp.status_code} {resp.text}"
        )
        assert _count_keys(env, name=name) == 0, f"T12 {role_code} 拒绝后仍新增 ApiKey"

    # 按品牌 A 的真实 viewer 权限委派 → 合法
    legal_name = f"{PREFIX}-t12-viewer-{uuid.uuid4().hex[:6]}"
    legal = client.post(
        "/api/v1/api-keys",
        json=_key_payload(owner["org_id"], role_code="viewer",
                          scoped=[brand_a], name=legal_name),
        headers=_auth(user["token"]),
    )
    assert legal.status_code == 201, f"T12 合法 viewer 委派被误伤: {legal.status_code} {legal.text}"
    env["api_keys"].append(uuid.UUID(legal.json()["id"]))
    assert legal.json()["role_code"] == "viewer"


def test_t13_rejections_have_no_side_effects(env) -> None:
    manager = _brand_manager_identity(env)
    other_brand = _make_brand(env, manager["org_id"], "t13x")
    with SessionLocal() as db:
        base, base_plain = create_api_key(
            db, name=f"{PREFIX}-t13-base-{uuid.uuid4().hex[:6]}",
            org_id=manager["org_id"], created_by=manager["user_id"],
            role_code="brand_manager", scoped_brand_ids=[manager["brand_id"]],
        )
        env["api_keys"].append(base.id)

    before = _count_keys(env, org_ids=[manager["org_id"]])
    attempts = [
        ("org_admin", [manager["brand_id"]], "restricted", "brand_manager_key"),
        ("viewer", [other_brand], "restricted", "brand_manager_key"),
        ("viewer", [], "organization_all", "brand_manager_key"),
    ]
    names = []
    for role_code, scoped, mode, actor in attempts:
        name = f"{PREFIX}-t13-{uuid.uuid4().hex[:8]}"
        names.append(name)
        headers = (_api_key_headers(base_plain) if actor == "brand_manager_key"
                   else _auth(manager["token"]))
        resp = client.post(
            "/api/v1/api-keys",
            json=_key_payload(manager["org_id"], role_code=role_code,
                              scoped=scoped, mode=mode, name=name),
            headers=headers,
        )
        assert resp.status_code == 403, f"T13 场景 {name} 未被拒绝: {resp.status_code} {resp.text}"

    after = _count_keys(env, org_ids=[manager["org_id"]])
    assert after == before, f"T13 拒绝场景存在副作用: {before} -> {after}"
    for name in names:
        assert _count_keys(env, name=name) == 0, f"T13 拒绝后出现半成品 Key: {name}"


# =========================================================================== #
# C. 既有认证与品牌访问回归
# =========================================================================== #
def test_t14_existing_api_key_lifecycle_regression(env, strict) -> None:
    admin = _register(env)
    brand = _make_brand(env, admin["org_id"], "t14a")
    other_brand = _make_brand(env, admin["org_id"], "t14b")

    created = client.post(
        "/api/v1/api-keys",
        json=_key_payload(admin["org_id"], role_code="viewer", scoped=[brand]),
        headers=_auth(admin["token"]),
    )
    assert created.status_code == 201, created.text
    key = created.json()
    env["api_keys"].append(uuid.UUID(key["id"]))

    ok = client.get(f"/api/v1/brands/{brand}", headers=_api_key_headers(key["api_key"]))
    assert ok.status_code == 200, f"T14 合法品牌访问异常: {ok.status_code} {ok.text}"

    deny = client.get(f"/api/v1/brands/{other_brand}", headers=_api_key_headers(key["api_key"]))
    assert deny.status_code == 403, f"T14 越权品牌访问未拒绝: {deny.status_code} {deny.text}"

    revoked = client.post(f"/api/v1/api-keys/{key['id']}/revoke", headers=_auth(admin["token"]))
    assert revoked.status_code == 200, revoked.text
    after_revoke = client.get(f"/api/v1/brands/{brand}", headers=_api_key_headers(key["api_key"]))
    assert after_revoke.status_code == 401, (
        f"T14 撤销后 Key 仍可用: {after_revoke.status_code} {after_revoke.text}"
    )

    with SessionLocal() as db:
        expired, expired_plain = create_api_key(
            db, name=f"{PREFIX}-t14-expired-{uuid.uuid4().hex[:6]}",
            org_id=admin["org_id"], created_by=admin["user_id"],
            role_code="viewer", scoped_brand_ids=[brand],
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        env["api_keys"].append(expired.id)
    expired_resp = client.get(f"/api/v1/brands/{brand}",
                              headers=_api_key_headers(expired_plain))
    assert expired_resp.status_code == 401, (
        f"T14 过期 Key 仍可用: {expired_resp.status_code} {expired_resp.text}"
    )


# =========================================================================== #
# D. 历史孤儿品牌只读盘点
# =========================================================================== #
def test_t15_orphan_brand_readonly_inventory(env) -> None:
    with SessionLocal() as db:
        total_before = db.execute(
            select(func.count()).select_from(Brand).where(Brand.org_id.is_(None))
        ).scalar_one()
        rows = db.execute(
            select(Brand.team_id, Brand.status, func.count())
            .where(Brand.org_id.is_(None))
            .group_by(Brand.team_id, Brand.status)
        ).all()
        team_linked = db.execute(
            select(func.count()).select_from(Brand)
            .join(Team, Brand.team_id == Team.id)
            .where(Brand.org_id.is_(None))
        ).scalar_one()
        team_resolvable = db.execute(
            select(func.count()).select_from(Brand)
            .join(Team, Brand.team_id == Team.id)
            .where(Brand.org_id.is_(None), Team.org_id.is_not(None))
        ).scalar_one()

    # 只读：再次统计必须与首次完全一致
    with SessionLocal() as db:
        total_after = db.execute(
            select(func.count()).select_from(Brand).where(Brand.org_id.is_(None))
        ).scalar_one()

    inventory = {
        "orphan_total": total_before,
        "by_team_and_status": [
            {"team_id": str(team_id) if team_id else None, "status": status, "count": count}
            for team_id, status, count in rows
        ],
        "team_linked": team_linked,
        "team_resolvable_org": team_resolvable,
    }
    print(f"T15_ORPHAN_BRAND_INVENTORY={inventory}")

    assert total_after == total_before, "T15 只读盘点期间孤儿品牌数量发生变化"
    assert team_resolvable <= team_linked <= total_before
