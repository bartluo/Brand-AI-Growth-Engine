"""P1-06 内容生成跨品牌写入闭环 — 攻击与回归测试。

风险编号：P1-05-R1
接口：POST /api/v1/content/assets/generate
修复：在读取 topic 后、任何写入/入队之前，按数据库真实 topic.brand_id 执行
      assert_brand_access(ctx, topic.brand_id, ...)。

测试约束（沿用 P0/P1/P1-04/P1-05）：
- 仅本地回环隔离 PostgreSQL；APP_ENV=production 与 is_production=True 均拒绝执行；
- 身份/品牌/选题统一 p1a6 前缀，模块结束物理清理；
- 真实调用 API + 真实数据库副作用断言，不 mock 授权函数；
- 队列依赖用 spy 隔离（monkeypatch enqueue），用于断言“越权时未入队”。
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
    ContentAsset,
    ContentTopic,
    Organization,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
)

PREFIX = "p1a6"
PASSWORD = "P1A6@2026!Strong"

client = TestClient(app)


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-06 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {"users": [], "orgs": [], "brands": [], "api_keys": [], "topics": []}
    yield registry
    with SessionLocal() as db:
        if registry["brands"]:
            db.execute(delete(ContentAsset).where(ContentAsset.brand_id.in_(registry["brands"])))
            db.execute(delete(ContentTopic).where(ContentTopic.brand_id.in_(registry["brands"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(Brand).where(Brand.id.in_(registry["brands"])))
        if registry["topics"]:
            db.execute(delete(ContentAsset).where(ContentAsset.topic_id.in_(registry["topics"])))
            db.execute(delete(ContentTopic).where(ContentTopic.id.in_(registry["topics"])))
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
        "email": f"{uname}@p1a6.test.local",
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


def _make_topic(env: dict, brand_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        topic = ContentTopic(
            brand_id=brand_id,
            title=f"{PREFIX} topic {label}",
            content_type="blog",
            target_audience="测试受众",
            target_question="测试问题",
            search_intent="informational",
            keywords=["GEO"],
            outline=["一", "二"],
            expected_effect="测试效果",
            status="planned",
        )
        db.add(topic)
        db.commit()
        db.refresh(topic)
        topic_id = topic.id
    env["topics"].append(topic_id)
    return topic_id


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


def _asset_count(**filters) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(ContentAsset)
        for key, value in filters.items():
            stmt = stmt.where(getattr(ContentAsset, key) == value)
        return db.execute(stmt).scalar_one()


def _topic_status(topic_id: uuid.UUID) -> str:
    with SessionLocal() as db:
        topic = db.get(ContentTopic, topic_id)
        assert topic is not None
        return topic.status


@pytest.fixture()
def queue_spy(monkeypatch):
    """隔离 ARQ 入队依赖（不 mock 授权逻辑），记录调用次数。"""
    calls: list[tuple] = []

    async def _spy(*args, **kwargs):
        calls.append((args, kwargs))
        return "job-p1a6"

    monkeypatch.setattr("app.routers.content.enqueue_content_generation", _spy)
    return calls


# =========================================================================== #
# T1：JWT 跨品牌攻击
# =========================================================================== #
def test_t1_jwt_cross_brand_topic_denied_without_side_effects(env, queue_spy) -> None:
    attacker = _register(env)
    victim = _register(env)
    victim_brand = _make_brand(env, victim["org_id"], "t1-v")
    topic = _make_topic(env, victim_brand, "t1")

    before_assets = _asset_count(brand_id=victim_brand)
    before_status = _topic_status(topic)
    assert before_status == "planned"

    resp = client.post("/api/v1/content/assets/generate",
                       json={"topic_id": str(topic)}, headers=_auth(attacker["token"]))

    assert resp.status_code == 403, f"T1 预期 403，实际 {resp.status_code} {resp.text}"
    assert resp.headers.get("X-RBAC-Error") == "RBAC_BRAND_ACCESS_DENIED"
    assert _asset_count(brand_id=victim_brand) == before_assets, "T1 受害品牌出现 ContentAsset 写入"
    assert _asset_count(topic_id=topic) == 0, "T1 受害选题出现 ContentAsset 写入"
    assert _topic_status(topic) == before_status, "T1 受害选题状态被修改"
    assert queue_spy == [], "T1 越权请求触发了异步任务入队"


# =========================================================================== #
# T2：API Key 跨品牌攻击
# =========================================================================== #
def test_t2_api_key_cross_brand_topic_denied_without_side_effects(env, queue_spy) -> None:
    owner = _register(env)
    victim = _register(env)
    own_brand = _make_brand(env, owner["org_id"], "t2-a")
    victim_brand = _make_brand(env, victim["org_id"], "t2-v")
    topic = _make_topic(env, victim_brand, "t2")
    plaintext = _api_key(env, owner["org_id"], owner["user_id"], [own_brand])

    before_assets = _asset_count(brand_id=victim_brand)
    resp = client.post("/api/v1/content/assets/generate",
                       json={"topic_id": str(topic)}, headers={"X-API-Key": plaintext})

    assert resp.status_code == 403, f"T2 预期 403，实际 {resp.status_code} {resp.text}"
    assert _asset_count(brand_id=victim_brand) == before_assets
    assert _asset_count(topic_id=topic) == 0
    assert _topic_status(topic) == "planned"
    assert queue_spy == [], "T2 越权 API Key 触发了异步任务入队"


# =========================================================================== #
# T3：同品牌合法生成（JWT / API Key）
# =========================================================================== #
def test_t3_jwt_same_brand_generate_succeeds(env, queue_spy) -> None:
    user = _register(env)
    brand = _make_brand(env, user["org_id"], "t3-jwt")
    topic = _make_topic(env, brand, "t3-jwt")

    resp = client.post("/api/v1/content/assets/generate",
                       json={"topic_id": str(topic)}, headers=_auth(user["token"]))

    assert resp.status_code == 202, f"T3 同品牌合法生成失败: {resp.status_code} {resp.text}"
    body = resp.json()
    asset_id = uuid.UUID(body["id"])
    assert uuid.UUID(body["brand_id"]) == brand
    with SessionLocal() as db:
        asset = db.get(ContentAsset, asset_id)
        assert asset is not None
        assert asset.brand_id == brand and asset.topic_id == topic
        assert asset.status == "draft"
    assert _topic_status(topic) == "generating", "T3 合法生成未更新选题状态"
    assert len(queue_spy) == 1, "T3 合法生成未进入入队流程"
    _, kwargs = queue_spy[0]
    assert uuid.UUID(str(kwargs["brand_id"])) == brand


def test_t3b_api_key_same_brand_generate_succeeds(env, queue_spy) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t3-key")
    topic = _make_topic(env, brand, "t3-key")
    plaintext = _api_key(env, owner["org_id"], owner["user_id"], [brand])

    resp = client.post("/api/v1/content/assets/generate",
                       json={"topic_id": str(topic)}, headers={"X-API-Key": plaintext})

    assert resp.status_code == 202, f"T3b API Key 同品牌生成失败: {resp.status_code} {resp.text}"
    assert uuid.UUID(resp.json()["brand_id"]) == brand
    assert _topic_status(topic) == "generating"
    assert len(queue_spy) == 1


# =========================================================================== #
# T4：合法 super_admin 跨品牌
# =========================================================================== #
def test_t4_super_admin_cross_brand_generate_allowed(env, queue_spy) -> None:
    admin = _register(env)
    _set_super_admin(admin["user_id"])
    victim = _register(env)
    victim_brand = _make_brand(env, victim["org_id"], "t4-v")
    topic = _make_topic(env, victim_brand, "t4")

    resp = client.post("/api/v1/content/assets/generate",
                       json={"topic_id": str(topic)}, headers=_auth(admin["token"]))

    assert resp.status_code == 202, f"T4 super_admin 合法跨品牌被误伤: {resp.status_code} {resp.text}"
    assert uuid.UUID(resp.json()["brand_id"]) == victim_brand
    assert _asset_count(brand_id=victim_brand) == 1
    assert _topic_status(topic) == "generating"
    assert len(queue_spy) == 1


def test_t4b_role_code_spoof_without_flag_denied(env, queue_spy) -> None:
    """伪造 role_code=super_admin 但 is_super_admin=False 的租户身份不得放行。"""
    attacker = _register(env)
    victim = _register(env)
    victim_brand = _make_brand(env, victim["org_id"], "t4b-v")
    topic = _make_topic(env, victim_brand, "t4b")
    with SessionLocal() as db:
        attacker_org = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == attacker["user_id"])
        ).scalars().first()
        row = db.execute(
            select(UserOrgMember).where(
                UserOrgMember.user_id == attacker["user_id"],
                UserOrgMember.org_id == attacker_org,
            )
        ).scalars().first()
        row.role_code = "super_admin"
        db.commit()

    resp = client.post("/api/v1/content/assets/generate",
                       json={"topic_id": str(topic)}, headers=_auth(attacker["token"]))
    assert resp.status_code == 403, f"T4b 租户级 super_admin 伪造被放行: {resp.status_code}"
    assert _asset_count(brand_id=victim_brand) == 0
    assert queue_spy == []


# =========================================================================== #
# T5：不存在的 topic
# =========================================================================== #
def test_t5_missing_topic_returns_404_without_side_effects(env, queue_spy) -> None:
    user = _register(env)
    brand = _make_brand(env, user["org_id"], "t5")
    missing = uuid.uuid4()

    before = _asset_count(brand_id=brand)
    resp = client.post("/api/v1/content/assets/generate",
                       json={"topic_id": str(missing)}, headers=_auth(user["token"]))

    assert resp.status_code == 404, f"T5 预期 404，实际 {resp.status_code} {resp.text}"
    assert _asset_count(brand_id=brand) == before
    assert _asset_count(topic_id=missing) == 0
    assert queue_spy == []


# =========================================================================== #
# T6：已有未完成资产冲突
# =========================================================================== #
def test_t6_existing_asset_conflict_without_side_effects(env, queue_spy) -> None:
    user = _register(env)
    brand = _make_brand(env, user["org_id"], "t6")
    topic = _make_topic(env, brand, "t6")
    with SessionLocal() as db:
        db.add(ContentAsset(
            brand_id=brand, topic_id=topic, title="existing", content_type="blog",
            target_audience="a", target_question="q", keywords=[], outline=[],
            status="draft", generation_meta={"status": "queued"},
        ))
        db.commit()

    before = _asset_count(topic_id=topic)
    resp = client.post("/api/v1/content/assets/generate",
                       json={"topic_id": str(topic)}, headers=_auth(user["token"]))

    assert resp.status_code == 409, f"T6 预期 409，实际 {resp.status_code} {resp.text}"
    assert _asset_count(topic_id=topic) == before == 1, "T6 冲突时新增了第二条资产"
    assert _topic_status(topic) == "planned", "T6 冲突时修改了选题状态"
    assert queue_spy == []
