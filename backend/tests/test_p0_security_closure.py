"""P0 多租户安全封口回归测试（PHASE-P0-SECURITY-CLOSURE-001）。

覆盖四个 P0 漏洞的攻击复现与修复后回归：
- P0-01 公开注册组织接管
- P0-02 租户角色字符串提权为平台超级管理员
- P0-03 usage / ai-costs 跨品牌读取
- P0-04 knowledge 上传跨品牌写入

约束：
- 仅使用本地隔离数据库（loopback + 非 production），不触碰生产数据。
- 全部身份 / 组织 / 品牌均带 p0sec 前缀，模块结束时物理清理。
- 不打印任何 token / 密码 / 连接串。
"""
from __future__ import annotations

import asyncio
import io
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.auth.api_key_service import create_api_key
from app.auth.context import AuthContext
from app.auth.dependencies import require_role
from app.auth.resolver import ResolvedUser
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    ApiKey,
    Brand,
    KnowledgeDocument,
    Organization,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
)

PREFIX = "p0sec"
PASSWORD = "P0Sec@2026!Strong"
client = TestClient(app)

ROLE_PROBE = "/api/v1/audit-logs"  # require_role("super_admin") 的干净探针


# --------------------------------------------------------------------------- #
# 隔离环境闸门
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P0 安全回归测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    """模块级资源登记 + 结束清理（不改业务数据，只清本模块创建的虚拟对象）。"""
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "documents": [], "files": [], "api_keys": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["documents"]:
            db.execute(delete(KnowledgeDocument).where(
                KnowledgeDocument.id.in_(registry["documents"])
            ))
        if registry["brands"]:
            db.execute(delete(KnowledgeDocument).where(
                KnowledgeDocument.brand_id.in_(registry["brands"])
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
    for raw in registry["files"]:
        Path(raw).unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _register(env: dict, *, org_name: str | None = None, org_slug: str | None = None) -> dict:
    """真实公开注册，返回身份信息。org 名默认唯一。"""
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    payload = {
        "username": uname,
        "email": f"{uname}@p0sec.test.local",
        "password": PASSWORD,
        "full_name": uname,
        "org_name": org_name if org_name is not None else f"{PREFIX} Org {uname}",
    }
    if org_slug is not None:
        payload["org_slug"] = org_slug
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
        org = db.get(Organization, org_id) if org_id else None
        team_id = db.execute(
            select(Team.id).where(Team.org_id == org_id)
        ).scalars().first() if org_id else None
    if org_id:
        env["orgs"].append(org_id)
    return {
        "username": uname,
        "password": PASSWORD,
        "token": token,
        "user_id": user_id,
        "org_id": org_id,
        "org_name": payload["org_name"],
        "org_slug": org.slug if org else None,
        "team_id": team_id,
    }


def _login(username: str, password: str = PASSWORD) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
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


def _set_super_admin(user_id: uuid.UUID, value: bool = True) -> None:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user is not None
        user.is_super_admin = value
        db.commit()


def _org_member_role(user_id: uuid.UUID, org_id: uuid.UUID) -> str | None:
    with SessionLocal() as db:
        return db.execute(
            select(UserOrgMember.role_code).where(
                UserOrgMember.user_id == user_id, UserOrgMember.org_id == org_id
            )
        ).scalar_one_or_none()


def _count(model, **filters) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(model)
        for key, value in filters.items():
            stmt = stmt.where(getattr(model, key) == value)
        return db.execute(stmt).scalar_one()


def _brand_files(brand_id: uuid.UUID) -> list[str]:
    folder = settings.upload_path / str(brand_id)
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file())


# =========================================================================== #
# P0-01 公开注册不得接管已有组织
# =========================================================================== #
def test_p0_01_register_new_org_success(env) -> None:
    ident = _register(env)
    assert ident["org_id"] is not None
    assert _org_member_role(ident["user_id"], ident["org_id"]) == "org_admin"
    with SessionLocal() as db:
        team_count = db.execute(
            select(func.count()).select_from(TeamMember).where(
                TeamMember.user_id == ident["user_id"],
                TeamMember.team_id == ident["team_id"],
                TeamMember.role_code == "org_admin",
            )
        ).scalar_one()
    assert team_count == 1


def test_p0_01_register_existing_org_name_rejected(env) -> None:
    victim = _register(env)
    before_members = _count(UserOrgMember, org_id=victim["org_id"])

    uname = f"{PREFIX}_atk_{uuid.uuid4().hex[:10]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@p0sec.test.local",
        "password": PASSWORD,
        "org_name": victim["org_name"],  # 指向已有组织
    })
    assert resp.status_code in (400, 403, 409), f"已有组织名注册未被拒绝: {resp.status_code} {resp.text}"

    with SessionLocal() as db:
        leaked_user = db.execute(select(User).where(User.username == uname)).scalar_one_or_none()
    assert leaked_user is None, "注册失败却残留 User 记录"
    assert _count(UserOrgMember, org_id=victim["org_id"]) == before_members, "注册失败却新增组织成员"


def test_p0_01_register_existing_org_slug_rejected(env) -> None:
    victim = _register(env)
    before_members = _count(UserOrgMember, org_id=victim["org_id"])

    uname = f"{PREFIX}_slug_{uuid.uuid4().hex[:10]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@p0sec.test.local",
        "password": PASSWORD,
        "org_name": f"Totally Different Org {uuid.uuid4().hex[:6]}",
        "org_slug": victim["org_slug"],  # 通过 slug 绕过
    })
    assert resp.status_code in (400, 403, 409), f"已有组织 slug 注册未被拒绝: {resp.status_code} {resp.text}"
    with SessionLocal() as db:
        assert db.execute(select(User).where(User.username == uname)).scalar_one_or_none() is None
    assert _count(UserOrgMember, org_id=victim["org_id"]) == before_members


def test_p0_01_register_slug_case_space_variant_rejected(env) -> None:
    victim = _register(env)
    assert victim["org_slug"]
    # 大小写变体 + 空格归一后与 victim slug 相同
    variant = victim["org_slug"].upper().replace("-", " ")
    uname = f"{PREFIX}_var_{uuid.uuid4().hex[:10]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@p0sec.test.local",
        "password": PASSWORD,
        "org_name": variant,
    })
    assert resp.status_code in (400, 403, 409), (
        f"大小写/空格变体绕过未被拒绝: {resp.status_code} {resp.text}"
    )


def test_p0_01_login_still_works(env) -> None:
    ident = _register(env)
    token = _login(ident["username"])
    resp = client.get("/api/v1/auth/me", headers=_auth(token))
    assert resp.status_code == 200
    assert resp.json()["user"]["username"] == ident["username"]


# =========================================================================== #
# P0-02 租户角色不得提权为平台超级管理员
# =========================================================================== #
def test_p0_02_org_admin_cannot_grant_super_admin_to_self(env) -> None:
    admin = _register(env)
    resp = client.post(
        f"/api/v1/rbac/organizations/{admin['org_id']}/members",
        json={"org_id": str(admin["org_id"]), "user_id": str(admin["user_id"]),
              "role_code": "super_admin"},
        headers=_auth(admin["token"]),
    )
    assert resp.status_code in (400, 403), f"org_admin 自授 super_admin 未被拒绝: {resp.status_code} {resp.text}"
    assert _org_member_role(admin["user_id"], admin["org_id"]) == "org_admin"


def test_p0_02_org_admin_cannot_grant_super_admin_to_other(env) -> None:
    admin = _register(env)
    target = _register(env)
    resp = client.post(
        f"/api/v1/rbac/organizations/{admin['org_id']}/members",
        json={"org_id": str(admin["org_id"]), "user_id": str(target["user_id"]),
              "role_code": "super_admin"},
        headers=_auth(admin["token"]),
    )
    assert resp.status_code in (400, 403), f"org_admin 给他人授 super_admin 未被拒绝: {resp.status_code} {resp.text}"
    assert _org_member_role(target["user_id"], admin["org_id"]) is None


def test_p0_02_org_unknown_role_rejected(env) -> None:
    admin = _register(env)
    resp = client.post(
        f"/api/v1/rbac/organizations/{admin['org_id']}/members",
        json={"org_id": str(admin["org_id"]), "user_id": str(admin["user_id"]),
              "role_code": "definitely_unknown_role"},
        headers=_auth(admin["token"]),
    )
    assert resp.status_code == 400, f"未知角色未被 fail-closed 拒绝: {resp.status_code} {resp.text}"


def test_p0_02_team_member_cannot_write_super_admin(env) -> None:
    admin = _register(env)
    assert admin["team_id"] is not None
    resp = client.post(
        "/api/v1/rbac/teams/members",
        json={"team_id": str(admin["team_id"]), "user_id": str(admin["user_id"]),
              "role_code": "super_admin"},
        headers=_auth(admin["token"]),
    )
    assert resp.status_code in (400, 403), f"团队接口写入 super_admin 未被拒绝: {resp.status_code} {resp.text}"
    with SessionLocal() as db:
        role = db.execute(
            select(TeamMember.role_code).where(
                TeamMember.team_id == admin["team_id"],
                TeamMember.user_id == admin["user_id"],
            )
        ).scalar_one_or_none()
    assert role != "super_admin"


def test_p0_02_brand_member_cannot_write_super_admin(env) -> None:
    admin = _register(env)
    brand_id = _make_brand(env, admin["org_id"], "bm")
    # org_admin 调用品牌成员接口尝试写入 super_admin
    resp = client.post(
        f"/api/v1/rbac/brands/{brand_id}/members",
        json={"brand_id": str(brand_id), "user_id": str(admin["user_id"]),
              "role_code": "super_admin"},
        headers=_auth(admin["token"]),
    )
    assert resp.status_code in (400, 403), f"品牌接口写入 super_admin 未被拒绝: {resp.status_code} {resp.text}"
    with SessionLocal() as db:
        role = db.execute(
            select(UserBrandPermission.role_code).where(
                UserBrandPermission.brand_id == brand_id,
                UserBrandPermission.user_id == admin["user_id"],
            )
        ).scalar_one_or_none()
    assert role != "super_admin"


def test_p0_02_brand_manager_cannot_grant_super_admin(env) -> None:
    admin = _register(env)
    brand_id = _make_brand(env, admin["org_id"], "bmgr")
    manager = _register(env)
    # 构造真实 brand_manager 身份（直接品牌授权）
    with SessionLocal() as db:
        db.add(UserBrandPermission(
            user_id=manager["user_id"], brand_id=brand_id,
            role_code="brand_manager", granted_by=admin["user_id"],
        ))
        db.commit()
    token = _login(manager["username"])
    resp = client.post(
        f"/api/v1/rbac/brands/{brand_id}/members",
        json={"brand_id": str(brand_id), "user_id": str(manager["user_id"]),
              "role_code": "super_admin"},
        headers=_auth(token),
    )
    assert resp.status_code in (400, 403), f"brand_manager 授予 super_admin 未被拒绝: {resp.status_code} {resp.text}"


def test_p0_02_require_role_rejects_role_string_only_context() -> None:
    """伪造 role_code=super_admin 但 is_super_admin=False 的上下文必须 403。"""
    from types import SimpleNamespace

    ctx = AuthContext(
        auth_type="jwt", user_id=uuid.uuid4(), role_code="super_admin", is_super_admin=False,
    )
    request = SimpleNamespace(state=SimpleNamespace(auth=ctx))
    check = require_role("super_admin")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(check(request))
    assert exc.value.status_code == 403


def test_p0_02_legacy_illegal_tenant_super_admin_fails_closed(env) -> None:
    """历史库中残留的租户级 role_code=super_admin 不得产生平台级权限。"""
    attacker = _register(env)
    other = _register(env)
    foreign_brand = _make_brand(env, other["org_id"], "foreign")
    with SessionLocal() as db:
        db.add(UserOrgMember(org_id=other["org_id"], user_id=attacker["user_id"],
                             role_code="super_admin"))
        db.add(TeamMember(team_id=other["team_id"], user_id=attacker["user_id"],
                          role_code="super_admin"))
        db.add(UserBrandPermission(user_id=attacker["user_id"], brand_id=foreign_brand,
                                   role_code="super_admin"))
        db.commit()

    resolved = ResolvedUser(attacker["user_id"])
    resolved.load()
    assert resolved.is_super_admin is False, "租户级 super_admin 记录不得置位平台身份"
    assert "super_admin" not in resolved.roles, "租户级 super_admin 不得进入角色集合"
    assert foreign_brand not in resolved.accessible_brand_ids, "非法角色不得获得跨品牌访问"
    assert resolved.can_access_brand(foreign_brand) is False

    token = _login(attacker["username"])
    probe = client.get(ROLE_PROBE, headers=_auth(token))
    assert probe.status_code == 403, f"非法角色访问超管接口未被拒绝: {probe.status_code}"
    usage = client.get(f"/api/v1/usage/{foreign_brand}", headers=_auth(token))
    assert usage.status_code == 403, f"非法角色跨品牌读取未被拒绝: {usage.status_code}"


def test_p0_02_real_super_admin_still_allowed(env) -> None:
    real = _register(env)
    _set_super_admin(real["user_id"], True)
    token = _login(real["username"])
    probe = client.get(ROLE_PROBE, headers=_auth(token))
    assert probe.status_code == 200, f"真实 super_admin 被误伤: {probe.status_code} {probe.text}"

    uname = f"{PREFIX}_sa_{uuid.uuid4().hex[:10]}"
    created = client.post("/api/v1/rbac/users", json={
        "username": uname,
        "email": f"{uname}@p0sec.test.local",
        "password": PASSWORD,
        "is_super_admin": True,
    }, headers=_auth(token))
    assert created.status_code == 200, f"真实 super_admin 无法创建用户: {created.status_code} {created.text}"
    env["users"].append(uuid.UUID(created.json()["id"]))


def test_p0_02_org_admin_normal_member_management_ok(env) -> None:
    admin = _register(env)
    member = _register(env)
    resp = client.post(
        f"/api/v1/rbac/organizations/{admin['org_id']}/members",
        json={"org_id": str(admin["org_id"]), "user_id": str(member["user_id"]),
              "role_code": "viewer"},
        headers=_auth(admin["token"]),
    )
    assert resp.status_code == 200, f"合法成员管理被误伤: {resp.status_code} {resp.text}"
    assert _org_member_role(member["user_id"], admin["org_id"]) == "viewer"


# =========================================================================== #
# P0-03 usage / ai-costs 跨品牌读取
# =========================================================================== #
def test_p0_03_usage_same_brand_ok_cross_brand_denied(env) -> None:
    user_a = _register(env)
    user_b = _register(env)
    brand_a = _make_brand(env, user_a["org_id"], "ua")
    brand_b = _make_brand(env, user_b["org_id"], "ub")

    ok = client.get(f"/api/v1/usage/{brand_a}", headers=_auth(user_a["token"]))
    assert ok.status_code == 200, f"同品牌 usage 被误伤: {ok.status_code} {ok.text}"

    denied = client.get(f"/api/v1/usage/{brand_b}", headers=_auth(user_a["token"]))
    assert denied.status_code == 403, f"跨品牌 usage 未被拒绝: {denied.status_code} {denied.text}"

    reverse = client.get(f"/api/v1/usage/{brand_a}", headers=_auth(user_b["token"]))
    assert reverse.status_code == 403, f"反向跨品牌 usage 未被拒绝: {reverse.status_code}"


def test_p0_03_ai_costs_cross_brand_denied(env) -> None:
    user_a = _register(env)
    user_b = _register(env)
    brand_a = _make_brand(env, user_a["org_id"], "ca")
    brand_b = _make_brand(env, user_b["org_id"], "cb")

    ok = client.get(f"/api/v1/ai-costs/{brand_a}", headers=_auth(user_a["token"]))
    assert ok.status_code == 200, f"同品牌 ai-costs 被误伤: {ok.status_code} {ok.text}"

    denied = client.get(f"/api/v1/ai-costs/{brand_b}", headers=_auth(user_a["token"]))
    assert denied.status_code == 403, f"跨品牌 ai-costs 未被拒绝: {denied.status_code} {denied.text}"


def test_p0_03_api_key_cross_brand_denied(env) -> None:
    user_a = _register(env)
    user_b = _register(env)
    brand_a = _make_brand(env, user_a["org_id"], "ka")
    brand_b = _make_brand(env, user_b["org_id"], "kb")

    with SessionLocal() as db:
        record, plaintext = create_api_key(
            db, name=f"{PREFIX}-key-{uuid.uuid4().hex[:6]}",
            org_id=user_a["org_id"], created_by=user_a["user_id"],
            role_code="org_admin", scoped_brand_ids=[brand_a],
        )
        env["api_keys"].append(record.id)

    ok = client.get(f"/api/v1/usage/{brand_a}", headers={"X-API-Key": plaintext})
    assert ok.status_code == 200, f"同作用域 API Key 被误伤: {ok.status_code} {ok.text}"
    denied = client.get(f"/api/v1/usage/{brand_b}", headers={"X-API-Key": plaintext})
    assert denied.status_code == 403, f"API Key 跨品牌 usage 未被拒绝: {denied.status_code} {denied.text}"
    denied_cost = client.get(f"/api/v1/ai-costs/{brand_b}", headers={"X-API-Key": plaintext})
    assert denied_cost.status_code == 403, f"API Key 跨品牌 ai-costs 未被拒绝: {denied_cost.status_code}"


def test_p0_03_super_admin_cross_brand_ok(env) -> None:
    user = _register(env)
    other = _register(env)
    brand_other = _make_brand(env, other["org_id"], "sa")
    _set_super_admin(user["user_id"], True)
    token = _login(user["username"])

    usage = client.get(f"/api/v1/usage/{brand_other}", headers=_auth(token))
    assert usage.status_code == 200, f"super_admin 跨品牌 usage 被误伤: {usage.status_code} {usage.text}"
    costs = client.get(f"/api/v1/ai-costs/{brand_other}", headers=_auth(token))
    assert costs.status_code == 200, f"super_admin 跨品牌 ai-costs 被误伤: {costs.status_code} {costs.text}"


def test_p0_03_nonexistent_brand_consistent(env) -> None:
    user = _register(env)
    missing = uuid.uuid4()
    denied = client.get(f"/api/v1/usage/{missing}", headers=_auth(user["token"]))
    assert denied.status_code == 403, f"普通用户访问不存在品牌应 403（不泄露存在性）: {denied.status_code}"

    admin = _register(env)
    _set_super_admin(admin["user_id"], True)
    token = _login(admin["username"])
    not_found = client.get(f"/api/v1/usage/{missing}", headers=_auth(token))
    assert not_found.status_code == 404, f"super_admin 访问不存在品牌应 404: {not_found.status_code}"


# =========================================================================== #
# P0-04 knowledge 上传跨品牌写入
# =========================================================================== #
def _upload(brand_id: uuid.UUID, headers: dict, name: str = "doc.txt", content: bytes = b"# p0"):
    return client.post(
        "/api/v1/knowledge/documents",
        data={"brand_id": str(brand_id)},
        files={"file": (name, io.BytesIO(content), "text/plain")},
        headers=headers,
    )


def test_p0_04_upload_same_brand_ok_and_enqueued(env, monkeypatch) -> None:
    import app.routers.knowledge as knowledge_module

    user = _register(env)
    brand_id = _make_brand(env, user["org_id"], "ku")
    calls: list[tuple] = []

    async def _spy(document_id, brand_id=None, ctx=None, source="user"):
        calls.append((document_id, brand_id))

    monkeypatch.setattr(knowledge_module, "enqueue_document_processing", _spy)
    resp = _upload(brand_id, _auth(user["token"]))
    assert resp.status_code == 202, f"合法上传被误伤: {resp.status_code} {resp.text}"
    doc_id = uuid.UUID(resp.json()["id"])
    env["documents"].append(doc_id)

    with SessionLocal() as db:
        doc = db.get(KnowledgeDocument, doc_id)
        assert doc is not None and doc.status == "pending"
        assert doc.brand_id == brand_id
        env["files"].append(doc.source_uri)
    assert Path(env["files"][-1]).is_file(), "合法上传未落盘"
    assert len(calls) == 1, "合法上传未进入异步处理流程"


def test_p0_04_upload_cross_brand_denied_no_side_effects(env, monkeypatch) -> None:
    import app.routers.knowledge as knowledge_module

    attacker = _register(env)
    victim = _register(env)
    victim_brand = _make_brand(env, victim["org_id"], "kv")

    async def _boom(*args, **kwargs):
        raise AssertionError("越权上传不得触发 Worker 入队")

    monkeypatch.setattr(knowledge_module, "enqueue_document_processing", _boom)
    before_rows = _count(KnowledgeDocument, brand_id=victim_brand)
    before_files = _brand_files(victim_brand)

    resp = _upload(victim_brand, _auth(attacker["token"]))
    assert resp.status_code == 403, f"跨品牌上传未被拒绝: {resp.status_code} {resp.text}"

    assert _count(KnowledgeDocument, brand_id=victim_brand) == before_rows, "越权上传产生数据库记录"
    assert _brand_files(victim_brand) == before_files, "越权上传在磁盘留下文件"


def test_p0_04_api_key_cross_brand_upload_denied(env, monkeypatch) -> None:
    import app.routers.knowledge as knowledge_module

    owner = _register(env)
    stranger = _register(env)
    brand_owned = _make_brand(env, owner["org_id"], "kka")
    brand_strange = _make_brand(env, stranger["org_id"], "kkb")

    with SessionLocal() as db:
        record, plaintext = create_api_key(
            db, name=f"{PREFIX}-kkey-{uuid.uuid4().hex[:6]}",
            org_id=owner["org_id"], created_by=owner["user_id"],
            role_code="org_admin", scoped_brand_ids=[brand_owned],
        )
        env["api_keys"].append(record.id)

    async def _boom(*args, **kwargs):
        raise AssertionError("越权上传不得触发 Worker 入队")

    monkeypatch.setattr(knowledge_module, "enqueue_document_processing", _boom)
    before_rows = _count(KnowledgeDocument, brand_id=brand_strange)
    before_files = _brand_files(brand_strange)
    resp = _upload(brand_strange, {"X-API-Key": plaintext})
    assert resp.status_code == 403, f"API Key 跨品牌上传未被拒绝: {resp.status_code} {resp.text}"
    assert _count(KnowledgeDocument, brand_id=brand_strange) == before_rows
    assert _brand_files(brand_strange) == before_files


def test_p0_04_super_admin_upload_ok(env, monkeypatch) -> None:
    import app.routers.knowledge as knowledge_module

    admin = _register(env)
    other = _register(env)
    brand_other = _make_brand(env, other["org_id"], "ksa")
    _set_super_admin(admin["user_id"], True)
    token = _login(admin["username"])

    async def _spy(document_id, brand_id=None, ctx=None, source="user"):
        return None

    monkeypatch.setattr(knowledge_module, "enqueue_document_processing", _spy)
    resp = _upload(brand_other, _auth(token))
    assert resp.status_code == 202, f"super_admin 上传被误伤: {resp.status_code} {resp.text}"
    doc_id = uuid.UUID(resp.json()["id"])
    env["documents"].append(doc_id)
    with SessionLocal() as db:
        doc = db.get(KnowledgeDocument, doc_id)
        env["files"].append(doc.source_uri)
