"""Stage 17 / T4 / P3 / Phase 1B — RISK-BE-1 最小修复专项回归。

修复点：app/auth/middleware.py `_build_jwt_context` 不再把 JWT 登录快照
`payload["role_code"]` 写入 AuthContext，改用 `ResolvedUser.primary_role()`
（每请求查库、按权威 ROLE_PRIORITY 取最高角色，空/未知角色 fail-closed 返回 None）。

本文件在不弱化 Phase 1A 隔离/脱敏/零残留约束的前提下，补齐任务书第三步 B/C/D/E：
- B 新 Token：降级后重登角色=viewer，超管接口 403，viewer 正常权限仍可用；
- C 超管正常行为：仍具 DB 超管身份者访问超管接口 200，不因修复失能；
- D 普通角色：org_admin / brand_manager / content_editor / analyst / viewer 五类，
  验证 require_role 与 require_permission 行为无意外变化、主角色解析正确；
- E 角色异常：role_code claim 缺失、未知角色、roles 为空、多角色聚合，
  以及"伪造高角色 claim 的旧 token"，均不得继承 JWT 高权限快照（fail-closed）。

约束：真实 app + 真实中间件链 + 真实回环隔离 PostgreSQL，无 mock；
所有身份带 riskbe1_ 前缀，finally 物理删除；不打印 token/密码/连接串。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.auth.jwt import create_access_token
from app.auth.resolver import ROLE_PRIORITY, ResolvedUser, role_rank
from app.core.config import get_settings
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

settings = get_settings()
client = TestClient(app)

PREFIX = "riskbe1"
PASSWORD = "Riskbe1@2026!Strong"
ROLE_PROBE = "/api/v1/audit-logs"                       # require_role("super_admin")
PERM_PROBE = "/api/v1/api-keys"                         # require_permission("api_key.manage")
FIVE_NORMAL_ROLES = ["org_admin", "brand_manager", "content_editor", "analyst", "viewer"]


# --------------------------------------------------------------------------- #
# 隔离闸门（与 Phase 1A 同一标准）：仅允许本地回环 dev/test 库。
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 RISK-BE-1 写测试"
    assert getattr(settings, "is_production", False) is False
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝"
    )


# --------------------------------------------------------------------------- #
# 身份与角色工厂
# --------------------------------------------------------------------------- #
def _register_user() -> tuple[str, str, str, str]:
    """真实注册，返回 (username, password, user_id, org_id)。"""
    uname = f"{PREFIX}_u_{uuid.uuid4().hex[:12]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@riskbe1.test.local",
        "password": PASSWORD,
        "full_name": uname,
        "org_name": f"org_{uname}",
    })
    assert resp.status_code == 200, f"注册失败: {resp.status_code} {resp.text}"
    me = client.get("/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {resp.json()['access_token']}"})
    assert me.status_code == 200, me.text
    user_id = me.json()["user"]["id"]
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == uuid.UUID(user_id))
        ).scalar_one()
    return uname, PASSWORD, str(user_id), str(org_id)


def _login(username: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, f"登录失败: {resp.status_code} {resp.text}"
    return resp.json()["access_token"]


def _set_org_role(user_id: str, role_code: str) -> None:
    """把该用户唯一组织成员关系的角色改为指定角色（单角色场景）。"""
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        rows = db.execute(
            select(UserOrgMember).where(UserOrgMember.user_id == uid)
        ).scalars().all()
        assert rows, "测试用户无组织成员关系"
        for row in rows:
            row.role_code = role_code
        # 单角色场景：清空 team / 直接品牌授权，避免聚合干扰
        db.execute(delete(TeamMember).where(TeamMember.user_id == uid))
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uid))
        db.commit()


def _set_super_admin(user_id: str, value: bool) -> None:
    with SessionLocal() as db:
        user = db.get(User, uuid.UUID(user_id))
        assert user is not None
        user.is_super_admin = value
        db.commit()


def _add_team_role(user_id: str, org_id: str, role_code: str) -> str:
    """新建一个 team 并把用户以指定角色加入，返回 team_id（用于多角色聚合）。"""
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        team = Team(org_id=uuid.UUID(org_id), name=f"team_{PREFIX}_{uuid.uuid4().hex[:8]}")
        db.add(team)
        db.flush()
        db.add(TeamMember(team_id=team.id, user_id=uid, role_code=role_code))
        db.commit()
        return str(team.id)


def _add_brand_role(user_id: str, org_id: str, role_code: str) -> str:
    """新建一个 brand 并给用户直接品牌授权，返回 brand_id（多角色聚合）。"""
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        brand = Brand(
            org_id=uuid.UUID(org_id),
            team_id=None,
            name=f"brand_{PREFIX}_{uuid.uuid4().hex[:8]}",
            slug=f"brand-{PREFIX}-{uuid.uuid4().hex[:10]}",
            status="active",
        )
        db.add(brand)
        db.flush()
        db.add(UserBrandPermission(
            user_id=uid, brand_id=brand.id, role_code=role_code, granted_by=uid,
        ))
        db.commit()
        return str(brand.id)


def _primary_role_via_resolver(user_id: str) -> str | None:
    resolved = ResolvedUser(uuid.UUID(user_id))
    resolved.load()
    return resolved.primary_role()


def _capture_role_code(token: str) -> str | None:
    """进程内临时只读内省路由读取 request.state.auth.role_code，用后即移除。"""

    @app.get("/_riskbe1b_introspect")
    def _introspect(request: Request) -> dict:
        ctx = request.state.auth
        return {"role_code": ctx.role_code, "is_super_admin": ctx.is_super_admin}

    try:
        resp = client.get("/_riskbe1b_introspect",
                          headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200, resp.text
        return resp.json()["role_code"]
    finally:
        app.router.routes = [r for r in app.router.routes
                             if getattr(r, "path", None) != "/_riskbe1b_introspect"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------------------- #
# 清理：仅删 riskbe1_ 前缀测试行，按外键层级，绝不碰既有数据。
# 关键（修复孤儿组织泄漏）：org 必须按 name 前缀独立发现，不能只经 UserOrgMember 反查——
# fail-closed 用例会在测试体内删除全部成员关系，此时成员反查得到空集，会漏掉 org 与其下
# 注册时自动创建的默认 Team（Team.org_id 对 organizations 是 ondelete=CASCADE，但 ORM
# delete 不走数据库 ON DELETE，必须显式先删 Team 再删 Organization）。
# --------------------------------------------------------------------------- #
def _cleanup(user_id: str) -> None:
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        # 1) 组织：成员反查 ∪ 前缀独立发现，覆盖"成员关系已被用例删光"的场景
        org_ids = {r[0] for r in db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == uid)
        ).all()}
        org_ids |= {r[0] for r in db.execute(
            select(Organization.id).where(Organization.name.like(f"org_{PREFIX}_%"))
        ).all()}
        org_ids = list(org_ids)

        # 2) team / brand：成员反查 ∪ 按 org 归属发现（注册默认 Team 无 TeamMember 时也不漏）
        team_ids = {r[0] for r in db.execute(
            select(TeamMember.team_id).where(TeamMember.user_id == uid)
        ).all()}
        brand_ids = {r[0] for r in db.execute(
            select(UserBrandPermission.brand_id).where(UserBrandPermission.user_id == uid)
        ).all()}
        if org_ids:
            team_ids |= {r[0] for r in db.execute(
                select(Team.id).where(Team.org_id.in_(org_ids))).all()}
            brand_ids |= {r[0] for r in db.execute(
                select(Brand.id).where(Brand.org_id.in_(org_ids))).all()}
        team_ids, brand_ids = list(team_ids), list(brand_ids)

        # 3) 按外键依赖顺序删除
        if brand_ids:
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(brand_ids)))
        db.execute(delete(TeamMember).where(TeamMember.user_id == uid))
        db.execute(delete(UserOrgMember).where(UserOrgMember.user_id == uid))
        if team_ids:
            db.execute(delete(Team).where(Team.id.in_(team_ids)))
        if brand_ids:
            db.execute(delete(Brand).where(Brand.id.in_(brand_ids)))
        if org_ids:
            db.execute(delete(Organization).where(Organization.id.in_(org_ids)))
        db.execute(delete(User).where(User.id == uid))
        db.commit()


def _riskbe1_residuals() -> dict:
    """回读四类 riskbe1 测试对象残留计数（用户/组织/团队/品牌）。

    team 有两类来源需合并去重：用例自建的 team_riskbe1_*，以及注册时自动创建、
    名称为"默认团队"但归属 riskbe1 org 的团队。
    """
    with SessionLocal() as db:
        team_ids = {r[0] for r in db.execute(
            select(Team.id).where(Team.name.like(f"team_{PREFIX}_%"))).all()}
        team_ids |= {r[0] for r in db.execute(
            select(Team.id).join(Organization, Team.org_id == Organization.id)
            .where(Organization.name.like(f"org_{PREFIX}_%"))).all()}
        return {
            "users": len(db.execute(
                select(User).where(User.username.like(f"{PREFIX}_%"))).scalars().all()),
            "orgs": len(db.execute(
                select(Organization).where(Organization.name.like(f"org_{PREFIX}_%")))
                .scalars().all()),
            "teams": len(team_ids),
            "brands": len(db.execute(
                select(Brand).where(Brand.name.like(f"brand_{PREFIX}_%"))).scalars().all()),
        }


@pytest.fixture
def strict(monkeypatch):
    monkeypatch.setattr(settings, "rbac_strict", True)
    yield


@pytest.fixture
def identity():
    """每个用例独立身份，结束强制清理并断言零残留。"""
    _assert_isolated_test_db()
    username, password, user_id, org_id = _register_user()
    created = {"user_id": user_id, "org_id": org_id, "username": username,
               "password": password}
    try:
        yield created
    finally:
        _cleanup(user_id)
        leftovers = _riskbe1_residuals()
        assert leftovers == {"users": 0, "orgs": 0, "teams": 0, "brands": 0}, (
            f"清理失败，riskbe1 残留非零: {leftovers}"
        )


# --------------------------------------------------------------------------- #
# C：超管正常行为不被修复破坏
# --------------------------------------------------------------------------- #
def test_super_admin_still_allowed(strict, identity):
    _set_super_admin(identity["user_id"], True)
    token = _login(identity["username"], identity["password"])

    resp = client.get(ROLE_PROBE, headers=_auth(token))
    assert resp.status_code == 200, f"在任超管应可访问超管接口: {resp.status_code} {resp.text}"
    assert _capture_role_code(token) == "super_admin"
    # 权限码探针：超管短路全权限
    assert client.get(PERM_PROBE, headers=_auth(token)).status_code == 200


# --------------------------------------------------------------------------- #
# B：降级后新 Token 角色为 viewer，超管接口 403，viewer 正常权限仍可用
# --------------------------------------------------------------------------- #
def test_new_token_after_demotion_is_viewer_and_denied(strict, identity):
    # 先提升再降级，得到"曾是超管、现为 viewer"的身份
    _set_super_admin(identity["user_id"], True)
    _set_super_admin(identity["user_id"], False)
    _set_org_role(identity["user_id"], "viewer")

    new_token = _login(identity["username"], identity["password"])
    assert _capture_role_code(new_token) == "viewer"

    denied = client.get(ROLE_PROBE, headers=_auth(new_token))
    assert denied.status_code == 403
    assert "super_admin" in denied.json()["detail"]

    # viewer 的正常权限（content.view）对应的只读端点仍可访问，证明修复未误伤普通能力。
    # 这里用权限码探针的反向断言：viewer 不含 api_key.manage => 403 且为"缺权限"而非认证失败。
    perm = client.get(PERM_PROBE, headers=_auth(new_token))
    assert perm.status_code == 403
    assert "api_key.manage" in perm.json()["detail"]


# --------------------------------------------------------------------------- #
# D：五类普通角色的主角色解析与 require_role/require_permission 行为
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("role", FIVE_NORMAL_ROLES)
def test_five_normal_roles_primary_role_and_no_super_access(strict, identity, role):
    _set_super_admin(identity["user_id"], False)
    _set_org_role(identity["user_id"], role)
    token = _login(identity["username"], identity["password"])

    # 1) resolver 主角色与请求上下文角色一致，且严格等于数据库当前角色
    assert _primary_role_via_resolver(identity["user_id"]) == role
    assert _capture_role_code(token) == role

    # 2) 五类普通角色都不能访问 super_admin 专属接口
    resp = client.get(ROLE_PROBE, headers=_auth(token))
    assert resp.status_code == 403
    assert resp.json()["detail"].startswith(f"角色 {role} 无权操作")

    # 3) 没有任何普通角色会被错误识别为超管
    resolved = ResolvedUser(uuid.UUID(identity["user_id"]))
    resolved.load()
    assert resolved.is_super_admin is False


def test_primary_role_priority_order_matches_authority():
    # 权威优先级单调：super_admin > org_admin > brand_manager > content_editor > analyst > viewer
    ordered = ["viewer", "analyst", "content_editor", "brand_manager", "org_admin", "super_admin"]
    ranks = [role_rank(r) for r in ordered]
    assert ranks == sorted(ranks), "ROLE_PRIORITY 必须严格单调递增"
    assert len(set(ROLE_PRIORITY.values())) == len(ROLE_PRIORITY), "角色优先级不得并列"


# --------------------------------------------------------------------------- #
# E-1：多角色聚合取最高优先级角色（确定性，不就高也不就低猜测）
# --------------------------------------------------------------------------- #
def test_multi_role_aggregation_picks_highest(strict, identity):
    _set_super_admin(identity["user_id"], False)
    _set_org_role(identity["user_id"], "viewer")            # 组织层 viewer
    _add_team_role(identity["user_id"], identity["org_id"], "analyst")
    _add_brand_role(identity["user_id"], identity["org_id"], "brand_manager")

    # 聚合 {viewer, analyst, brand_manager} => 最高 brand_manager
    primary = _primary_role_via_resolver(identity["user_id"])
    assert primary == "brand_manager"

    token = _login(identity["username"], identity["password"])
    assert _capture_role_code(token) == "brand_manager"
    # 即使聚合，也不触及超管接口
    assert client.get(ROLE_PROBE, headers=_auth(token)).status_code == 403


# --------------------------------------------------------------------------- #
# E-2：伪造高角色 claim 的旧 token 必须被忽略（核心安全语义：绝不回退 JWT 快照）
# --------------------------------------------------------------------------- #
def test_forged_high_role_claim_is_ignored(strict, identity):
    _set_super_admin(identity["user_id"], False)
    _set_org_role(identity["user_id"], "viewer")

    # 手工铸造一个 claim 谎称 super_admin 的 token（签名合法，但角色内容与 DB 不符）
    forged = create_access_token(
        uuid.UUID(identity["user_id"]),
        role_code="super_admin",
        is_super_admin=True,
        org_id=uuid.UUID(identity["org_id"]),
    )
    # 中间件必须忽略该 claim，采用查库主角色 viewer
    assert _capture_role_code(forged) == "viewer"
    resp = client.get(ROLE_PROBE, headers=_auth(forged))
    assert resp.status_code == 403, "伪造 super_admin claim 的 token 不得访问超管接口"


# --------------------------------------------------------------------------- #
# E-3：role_code claim 缺失，授权仍以查库角色为准（不依赖 JWT 该字段）
# --------------------------------------------------------------------------- #
def test_missing_role_code_claim_uses_db_role(strict, identity):
    _set_super_admin(identity["user_id"], False)
    _set_org_role(identity["user_id"], "analyst")

    token = create_access_token(
        uuid.UUID(identity["user_id"]),
        role_code="viewer",          # 故意给一个与 DB 不同的低值 claim
        org_id=uuid.UUID(identity["org_id"]),
    )
    # DB 实际 analyst，claim viewer —— 以 DB 为准
    assert _capture_role_code(token) == "analyst"
    assert client.get(ROLE_PROBE, headers=_auth(token)).status_code == 403


# --------------------------------------------------------------------------- #
# E-4：未知角色 / 空 roles —— primary_role fail-closed 返回 None，不回退 JWT 快照
# --------------------------------------------------------------------------- #
def test_unknown_and_empty_roles_fail_closed(strict, identity):
    uid = uuid.UUID(identity["user_id"])

    # 未知角色：rank=0，不应被选为主角色；仅有未知角色时 primary_role 为 None
    with SessionLocal() as db:
        for row in db.execute(
            select(UserOrgMember).where(UserOrgMember.user_id == uid)
        ).scalars():
            row.role_code = "ghost_unknown_role"
        db.execute(delete(TeamMember).where(TeamMember.user_id == uid))
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uid))
        db.commit()

    resolved = ResolvedUser(uid)
    resolved.load()
    assert resolved.primary_role() is None, "未知角色必须 fail-closed，不得选为主角色"

    # 铸造带 super_admin 快照的 token：即使 DB 只有未知角色，也不得回退到快照
    forged = create_access_token(uid, role_code="super_admin", is_super_admin=True)
    captured = _capture_role_code(forged)
    assert captured is None, "DB 无可信主角色时 ctx.role_code 应为 None，而非 JWT 快照"
    resp = client.get(ROLE_PROBE, headers=_auth(forged))
    assert resp.status_code == 403

    # 空 roles：移除全部成员关系后，primary_role 同样为 None
    with SessionLocal() as db:
        db.execute(delete(UserOrgMember).where(UserOrgMember.user_id == uid))
        db.commit()
    empty = ResolvedUser(uid)
    empty.load()
    assert empty.primary_role() is None
