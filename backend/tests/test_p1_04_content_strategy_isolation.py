"""P1-04 内容策略模块多租户隔离回归测试。

覆盖 `backend/app/routers/content_strategy.py` 全部资源访问入口：
- brand_id 资源接口（查询参数）：strategies / clusters / gaps 的读取、分析、生成、保存
- asset_id 资源接口：adapt（修复重点）、fact-verify、platforms、track、performance
- optimizations/{brand_id} 已有 P1-01 守卫的回归

约束（沿用 P0/P1 口径）：
- 仅本地回环隔离 PostgreSQL，`APP_ENV != production`；
- 身份/组织/品牌统一 `p1c4` 前缀，模块结束物理清理；
- 不打印 token / 明文 Key / 连接串；
- 攻击用例必须验证真实 API 行为与数据库副作用，禁止只 mock 授权函数。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.auth.api_key_service import create_api_key
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    ApiKey,
    Brand,
    ContentAsset,
    ContentCluster,
    ContentPerformance,
    ContentPlatformVersion,
    ContentStrategy,
    Organization,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
)

PREFIX = "p1c4"
PASSWORD = "P1C4@2026!Strong"
client = TestClient(app)

# (method, 路由模板, 是否写入型)
BRAND_ENDPOINTS = [
    ("GET", "/api/v1/content/m12/strategies", False),
    ("POST", "/api/v1/content/m12/strategies/analyze", False),
    ("POST", "/api/v1/content/m12/strategies/generate", True),
    ("GET", "/api/v1/content/m12/clusters/analyze", False),
    ("GET", "/api/v1/content/m12/clusters", False),
    ("POST", "/api/v1/content/m12/clusters/analyze-and-save", True),
    ("GET", "/api/v1/content/m12/gaps", False),
]

ASSET_ENDPOINTS = [
    ("POST", "/api/v1/content/m12/fact-verify/{asset_id}"),
    ("GET", "/api/v1/content/m12/assets/{asset_id}/platforms"),
    ("POST", "/api/v1/content/m12/assets/{asset_id}/track"),
    ("GET", "/api/v1/content/m12/assets/{asset_id}/performance"),
]


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-04 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "assets": [], "api_keys": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["brands"]:
            db.execute(delete(ContentPlatformVersion).where(
                ContentPlatformVersion.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(ContentPerformance).where(
                ContentPerformance.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(ContentStrategy).where(
                ContentStrategy.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(ContentCluster).where(
                ContentCluster.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(ContentAsset).where(
                ContentAsset.brand_id.in_(registry["brands"])
            ))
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
        "email": f"{uname}@p1c4.test.local",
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


def _login(username: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert resp.status_code == 200, f"登录失败: {resp.status_code} {resp.text}"
    return resp.json()["access_token"]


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


def _make_asset(env: dict, brand_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        asset = ContentAsset(
            brand_id=brand_id,
            title=f"{PREFIX} asset {label}",
            content_type="blog",
            body="原始正文内容",
            keywords=["GEO"],
            outline=["一", "二"],
            status="draft",
            generation_meta={"sources": [{"id": 1, "name": "来源", "url": "https://example.test"}]},
        )
        db.add(asset)
        db.commit()
        db.refresh(asset)
        asset_id = asset.id
    env["assets"].append(asset_id)
    return asset_id


def _brand_scoped_user(env: dict, org_id: uuid.UUID, brand_id: uuid.UUID) -> dict:
    """同组织成员，但只被直接授权到指定品牌（content_editor）。"""
    user = _register(env)
    with SessionLocal() as db:
        db.add(UserOrgMember(org_id=org_id, user_id=user["user_id"], role_code="viewer"))
        db.add(UserBrandPermission(
            user_id=user["user_id"], brand_id=brand_id,
            role_code="content_editor", granted_by=user["user_id"],
        ))
        db.commit()
    return {**user, "token": _login(user["username"])}


def _set_super_admin(user_id: uuid.UUID, value: bool = True) -> None:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user is not None
        user.is_super_admin = value
        db.commit()


def _api_key(env: dict, org_id: uuid.UUID, created_by: uuid.UUID,
             scoped: list[uuid.UUID]) -> str:
    with SessionLocal() as db:
        record, plaintext = create_api_key(
            db, name=f"{PREFIX}-key-{uuid.uuid4().hex[:6]}", org_id=org_id,
            created_by=created_by, role_code="org_admin", scoped_brand_ids=scoped,
        )
        env["api_keys"].append(record.id)
    return plaintext


def _count(model, **filters) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(model)
        for key, value in filters.items():
            stmt = stmt.where(getattr(model, key) == value)
        return db.execute(stmt).scalar_one()


def _call(method: str, path: str, headers: dict):
    return client.request(method, path, headers=headers)


# =========================================================================== #
# 1. brand_id 接口：JWT 同品牌合法 / 跨品牌拒绝
# =========================================================================== #
@pytest.mark.parametrize("method,path,is_write", BRAND_ENDPOINTS)
def test_brand_endpoint_jwt_own_ok_cross_denied(env, method, path, is_write) -> None:
    user_a = _register(env)
    user_b = _register(env)
    brand_a = _make_brand(env, user_a["org_id"], "ja")
    brand_b = _make_brand(env, user_b["org_id"], "jb")

    own = _call(method, f"{path}?brand_id={brand_a}", _auth(user_a["token"]))
    assert own.status_code == 200, f"同品牌被误伤 {method} {path}: {own.status_code} {own.text}"

    cross = _call(method, f"{path}?brand_id={brand_b}", _auth(user_a["token"]))
    assert cross.status_code == 403, (
        f"跨品牌未被拒绝 {method} {path}: {cross.status_code} {cross.text}"
    )


@pytest.mark.parametrize("method,path,is_write", BRAND_ENDPOINTS)
def test_brand_endpoint_super_admin_cross_ok(env, method, path, is_write) -> None:
    admin = _register(env)
    other = _register(env)
    brand_other = _make_brand(env, other["org_id"], "sa")
    _set_super_admin(admin["user_id"], True)
    token = _login(admin["username"])
    resp = _call(method, f"{path}?brand_id={brand_other}", _auth(token))
    assert resp.status_code == 200, (
        f"super_admin 跨品牌被误伤 {method} {path}: {resp.status_code} {resp.text}"
    )


@pytest.mark.parametrize("method,path,is_write", BRAND_ENDPOINTS)
def test_brand_endpoint_anonymous_strict_401(env, monkeypatch, method, path, is_write) -> None:
    user = _register(env)
    brand = _make_brand(env, user["org_id"], "anon")
    monkeypatch.setattr(settings, "rbac_strict", True)
    resp = _call(method, f"{path}?brand_id={brand}", {})
    assert resp.status_code == 401, (
        f"严格模式匿名未被拒绝 {method} {path}: {resp.status_code} {resp.text}"
    )


@pytest.mark.parametrize("method,path,is_write", BRAND_ENDPOINTS)
def test_brand_endpoint_api_key_scope(env, method, path, is_write) -> None:
    owner = _register(env)
    stranger = _register(env)
    brand_owned = _make_brand(env, owner["org_id"], "ka")
    brand_strange = _make_brand(env, stranger["org_id"], "kb")
    plaintext = _api_key(env, owner["org_id"], owner["user_id"], [brand_owned])

    ok = _call(method, f"{path}?brand_id={brand_owned}", {"X-API-Key": plaintext})
    assert ok.status_code == 200, (
        f"API Key 授权品牌被误伤 {method} {path}: {ok.status_code} {ok.text}"
    )
    denied = _call(method, f"{path}?brand_id={brand_strange}", {"X-API-Key": plaintext})
    assert denied.status_code == 403, (
        f"API Key 跨品牌未被拒绝 {method} {path}: {denied.status_code} {denied.text}"
    )


def test_brand_endpoint_same_org_unallocated_brand_denied(env) -> None:
    owner = _register(env)
    brand_allowed = _make_brand(env, owner["org_id"], "so1")
    brand_sibling = _make_brand(env, owner["org_id"], "so2")
    member = _brand_scoped_user(env, owner["org_id"], brand_allowed)

    ok = client.get(f"/api/v1/content/m12/strategies?brand_id={brand_allowed}",
                    headers=_auth(member["token"]))
    assert ok.status_code == 200, f"同组织已授权品牌被误伤: {ok.text}"

    denied = client.get(f"/api/v1/content/m12/strategies?brand_id={brand_sibling}",
                        headers=_auth(member["token"]))
    assert denied.status_code == 403, f"同组织未授权品牌未被拒绝: {denied.status_code}"


def test_write_endpoints_cross_brand_no_side_effects(env) -> None:
    attacker = _register(env)
    victim = _register(env)
    victim_brand = _make_brand(env, victim["org_id"], "wv")

    cases = [
        ("/api/v1/content/m12/strategies/generate", ContentStrategy),
        ("/api/v1/content/m12/clusters/analyze-and-save", ContentCluster),
    ]
    for path, model in cases:
        before = _count(model, brand_id=victim_brand)
        resp = client.post(f"{path}?brand_id={victim_brand}", headers=_auth(attacker["token"]))
        assert resp.status_code == 403, f"跨品牌写入未被拒绝 {path}: {resp.status_code}"
        assert _count(model, brand_id=victim_brand) == before, f"越权请求写入 {model.__name__}"


# =========================================================================== #
# 2. asset_id 接口：/adapt 资源级品牌授权
# =========================================================================== #
def _adapt(asset_id: uuid.UUID, headers: dict, platform: str = "小红书"):
    return client.post(
        "/api/v1/content/m12/adapt",
        json={"asset_id": str(asset_id), "platform": platform},
        headers=headers,
    )


def test_adapt_own_brand_ok(env, monkeypatch) -> None:
    import app.routers.content_strategy as cs_module

    user = _register(env)
    brand = _make_brand(env, user["org_id"], "ad-own")
    asset = _make_asset(env, brand, "own")
    calls: list[tuple] = []
    original = cs_module.adapt_to_platform

    def _spy(**kwargs):
        calls.append(tuple(kwargs.keys()))
        return original(**kwargs)

    monkeypatch.setattr(cs_module, "adapt_to_platform", _spy)
    before_versions = _count(ContentPlatformVersion, asset_id=asset)
    with SessionLocal() as db:
        before_asset = db.get(ContentAsset, asset)

    resp = _adapt(asset, _auth(user["token"]))
    assert resp.status_code == 200, f"同品牌适配被误伤: {resp.status_code} {resp.text}"
    assert len(calls) == 1, "合法适配未调用适配引擎"
    assert _count(ContentPlatformVersion, asset_id=asset) == before_versions + 1

    with SessionLocal() as db:
        after_asset = db.get(ContentAsset, asset)
    assert after_asset.body == before_asset.body
    assert after_asset.performance_status == before_asset.performance_status


def test_adapt_cross_brand_denied_no_side_effects(env, monkeypatch) -> None:
    import app.routers.content_strategy as cs_module

    attacker = _register(env)
    victim = _register(env)
    victim_brand = _make_brand(env, victim["org_id"], "ad-v")
    asset = _make_asset(env, victim_brand, "victim")

    def _boom(**kwargs):
        raise AssertionError("越权适配不得调用适配引擎")

    monkeypatch.setattr(cs_module, "adapt_to_platform", _boom)
    before_versions = _count(ContentPlatformVersion, asset_id=asset)
    with SessionLocal() as db:
        before_asset = db.get(ContentAsset, asset)

    resp = _adapt(asset, _auth(attacker["token"]))
    assert resp.status_code == 403, f"跨品牌适配未被拒绝: {resp.status_code} {resp.text}"
    assert _count(ContentPlatformVersion, asset_id=asset) == before_versions
    with SessionLocal() as db:
        after_asset = db.get(ContentAsset, asset)
    assert after_asset.body == before_asset.body
    assert after_asset.updated_at == before_asset.updated_at


def test_adapt_api_key_cross_brand_denied(env, monkeypatch) -> None:
    import app.routers.content_strategy as cs_module

    owner = _register(env)
    stranger = _register(env)
    brand_owned = _make_brand(env, owner["org_id"], "ad-ka")
    brand_strange = _make_brand(env, stranger["org_id"], "ad-kb")
    asset_strange = _make_asset(env, brand_strange, "kb")
    plaintext = _api_key(env, owner["org_id"], owner["user_id"], [brand_owned])

    monkeypatch.setattr(cs_module, "adapt_to_platform",
                        lambda **kw: (_ for _ in ()).throw(AssertionError("不得调用引擎")))
    before = _count(ContentPlatformVersion, asset_id=asset_strange)
    resp = _adapt(asset_strange, {"X-API-Key": plaintext})
    assert resp.status_code == 403, f"API Key 跨品牌适配未被拒绝: {resp.status_code}"
    assert _count(ContentPlatformVersion, asset_id=asset_strange) == before


def test_adapt_super_admin_cross_brand_ok(env) -> None:
    admin = _register(env)
    other = _register(env)
    brand_other = _make_brand(env, other["org_id"], "ad-sa")
    asset = _make_asset(env, brand_other, "sa")
    _set_super_admin(admin["user_id"], True)
    token = _login(admin["username"])
    before = _count(ContentPlatformVersion, asset_id=asset)
    resp = _adapt(asset, _auth(token))
    assert resp.status_code == 200, f"super_admin 跨品牌适配被误伤: {resp.status_code} {resp.text}"
    assert _count(ContentPlatformVersion, asset_id=asset) == before + 1


def test_adapt_missing_asset_404(env) -> None:
    user = _register(env)
    missing = uuid.uuid4()
    resp = _adapt(missing, _auth(user["token"]))
    assert resp.status_code == 404, f"不存在 asset 应 404: {resp.status_code} {resp.text}"


# =========================================================================== #
# 3. 已有 asset 资源守卫回归
# =========================================================================== #
@pytest.mark.parametrize("method,path", ASSET_ENDPOINTS)
def test_asset_guard_cross_brand_denied(env, method, path) -> None:
    attacker = _register(env)
    victim = _register(env)
    victim_brand = _make_brand(env, victim["org_id"], "ag")
    asset = _make_asset(env, victim_brand, "guard")

    url = path.format(asset_id=asset)
    if method == "POST":
        before_perf = _count(ContentPerformance, asset_id=asset)
    resp = _call(method, url, _auth(attacker["token"]))
    assert resp.status_code == 403, f"已有资源守卫失效 {method} {url}: {resp.status_code} {resp.text}"
    if method == "POST":
        assert _count(ContentPerformance, asset_id=asset) == before_perf, "越权 track 产生记录"


# =========================================================================== #
# 4. optimizations/{brand_id} P1-01 回归
# =========================================================================== #
def test_optimizations_cross_brand_regression(env) -> None:
    user_a = _register(env)
    user_b = _register(env)
    brand_a = _make_brand(env, user_a["org_id"], "op-a")
    brand_b = _make_brand(env, user_b["org_id"], "op-b")

    ok = client.get(f"/api/v1/content/m12/optimizations/{brand_a}", headers=_auth(user_a["token"]))
    assert ok.status_code == 200, f"合法优化建议被误伤: {ok.status_code}"
    denied = client.get(f"/api/v1/content/m12/optimizations/{brand_b}",
                        headers=_auth(user_a["token"]))
    assert denied.status_code == 403, f"优化建议跨品牌回归: {denied.status_code}"
