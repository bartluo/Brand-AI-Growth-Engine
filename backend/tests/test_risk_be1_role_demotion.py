"""Stage 17 / T4 / P3 — RISK-BE-1 角色降级授权残留：Phase 1A 验证 + Phase 1B 修复回归。

验证唯一问题：后端 require_role() 是否使用 JWT 中的旧角色快照授权，导致用户在数据库
被降级后，未过期的旧 Access Token 仍能访问 super_admin 专属接口。

演进说明：
- Phase 1A（只读验证）曾实测复现缺陷：DB 降级后旧 Access Token 仍访问成功
  （Case3 当时 HTTP 200，verdict=FAIL_REPRODUCED）。
- Phase 1B（最小修复）：middleware._build_jwt_context 改为令 AuthContext.role_code
  取自 Resolver 的数据库实时主角色（resolver.primary_role()），不再采信 JWT 登录快照。
  本测试翻转为【修复后安全回归】：同一旧 Token 在 DB 降级后的下一次请求必须被拒绝（401/403）。

设计约束（保留 Phase 1A 全部安全机制，不弱化任何隔离/脱敏/清理）：
- 不改 RBAC 矩阵 / JWT 签发与签名 / 认证入口 / 租户隔离；不安装依赖；无 Git 写。
- 复用真实 app（app.main:app）+ 真实中间件链 + 真实 PostgreSQL（127.0.0.1:5434/bage，
  APP_ENV=dev、is_production=False 的本地隔离库），无 mock。
- 所有测试身份/组织/品牌均带 riskbe1_ 前缀，结束后 finally 物理删除，不触碰既有 1400+ 用户。
- strict 行为用 monkeypatch 进程内隔离（仅本模块），不修改配置文件。
- 不打印 JWT / Authorization / Cookie / 密码 / 连接密码 / Secret；只记录状态码、错误码、
  上下文字段与 resolver 解析结果（角色/权限计数，不输出 token 本身）。

判定（修复后）：
- Case3 旧 token 降级后访问 GET /api/v1/audit-logs 返回 403/401 => FIXED（残留已消除）
- Case3 仍 200 => STILL_VULNERABLE（修复无效，回归失败）
- 无法连库 / 无法构造身份 => BLOCKED（不得写成 PASS）
"""
from __future__ import annotations

import uuid

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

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
from app.auth.resolver import ResolvedUser

settings = get_settings()
client = TestClient(app)

PREFIX = "riskbe1"
PASSWORD = "Riskbe1@2026!Strong"
# 探针接口：仅 super_admin 可访问（require_role("super_admin")），无 brand_id、无租户数据，
# 是最干净的角色授权探针（见 app/routers/audit_logs.py）。
ROLE_PROBE = "/api/v1/audit-logs"
# 权限码探针：require_permission("api_key.manage")，仅查库权限码、无 brand_id、只读。
# viewer（降级后角色）不含 api_key.manage，用于对照"查库实时权限"与"JWT 角色快照"的差异。
PERM_PROBE = "/api/v1/api-keys"
PERM_REQUIRED = "api_key.manage"


# --------------------------------------------------------------------------- #
# 隔离环境闸门：连接前确认目标是本地 dev/test 库，而非生产。任一不满足 => 跳过（BLOCKED）。
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    """从 database_url 解析出 host:port（去掉凭据），只读。"""
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_loopback_host(host: str) -> None:
    # 仅允许本地回环主机（显式排除任何远程/共享主机）
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 环境执行 RISK-BE-1 写测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    _assert_loopback_host(_db_host())


# --------------------------------------------------------------------------- #
# 测试身份工厂：真实注册（org_admin）→ ORM 提升为 super_admin → 重新登录拿 super_admin token
# --------------------------------------------------------------------------- #
def _register_user() -> tuple[str, str, str]:
    """真实 /auth/register 注册，返回 (username, password, user_id)。"""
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
    return uname, PASSWORD, me.json()["user"]["id"]


def _elevate_to_super_admin(user_id: str) -> None:
    """ORM 直写提升为 super_admin（任务书授权的专用测试身份构造，不改生产代码）。"""
    with SessionLocal() as db:
        user = db.get(User, uuid.UUID(user_id))
        assert user is not None, "测试用户不存在"
        user.is_super_admin = True
        db.commit()


def _login(username: str, password: str) -> str:
    """真实 /auth/login，返回 access_token（仅返回给测试内部使用，绝不打印）。"""
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, f"登录失败: {resp.status_code} {resp.text}"
    return resp.json()["access_token"]


def _demote_in_database(user_id: str) -> None:
    """Case2：数据库降级。is_super_admin=False，并把成员关系压到 viewer（普通角色）。

    不重新登录、不刷新 token。直接改库并提交，模拟管理员实时撤销超管身份。
    """
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        user = db.get(User, uid)
        assert user is not None
        user.is_super_admin = False

        # 组织层角色 → viewer
        for row in db.execute(
            select(UserOrgMember).where(UserOrgMember.user_id == uid)
        ).scalars():
            row.role_code = "viewer"
        # 团队层角色 → viewer
        for row in db.execute(
            select(TeamMember).where(TeamMember.user_id == uid)
        ).scalars():
            row.role_code = "viewer"
        # 直接品牌授权 → viewer（若有）
        for row in db.execute(
            select(UserBrandPermission).where(UserBrandPermission.user_id == uid)
        ).scalars():
            row.role_code = "viewer"
        db.commit()

    # 提交后回读确认落库
    with SessionLocal() as db:
        again = db.get(User, uid)
        assert again.is_super_admin is False, "降级未生效"


def _resolver_snapshot(user_id: str) -> dict:
    """用生产 resolver（不改代码）解析当前 DB 实时权限状态，用于佐证查库实时性。"""
    resolved = ResolvedUser(uuid.UUID(user_id))
    resolved.load()
    return {
        "is_super_admin": resolved.is_super_admin,
        "roles": sorted(set(resolved.roles)),
        "accessible_brands": len(resolved.accessible_brand_ids),
        "permission_count": len(resolved.permission_codes),
        "has_required_perm": PERM_REQUIRED in resolved.permission_codes,
    }


def _capture_request_context(token: str) -> dict:
    """通过真实请求读取 request.state.auth 快照。

    实现方式：在测试进程内临时挂载一个只读内省路由（仅本测试模块、读取 state 后即移除），
    不触碰任何生产路由/守卫/中间件。返回脱敏后的上下文字段（不含 token）。
    """

    @app.get("/_riskbe1_introspect")
    def _introspect(request: Request) -> dict:
        ctx = request.state.auth
        return {
            "auth_type": ctx.auth_type,
            "role_code": ctx.role_code,
            "is_super_admin": ctx.is_super_admin,
            "permission_count": len(ctx.permission_codes),
            "brand_count": len(ctx.brand_ids),
            "has_required_perm": PERM_REQUIRED in ctx.permission_codes,
        }

    try:
        resp = client.get("/_riskbe1_introspect",
                          headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200, resp.text
        return resp.json()
    finally:
        # 立即移除临时路由，确保不污染 app 路由表 / 不影响其它测试
        app.router.routes = [r for r in app.router.routes
                             if getattr(r, "path", None) != "/_riskbe1_introspect"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------------------- #
# 清理：仅删除 riskbe1_ 前缀的测试行（多表，按外键依赖顺序），绝不碰既有数据。
# --------------------------------------------------------------------------- #
def _cleanup(user_id: str) -> None:
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        org_ids = [r[0] for r in db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == uid)
        ).all()]
        team_ids = [r[0] for r in db.execute(
            select(TeamMember.team_id).where(TeamMember.user_id == uid)
        ).all()]
        brand_ids = [r[0] for r in db.execute(
            select(UserBrandPermission.brand_id).where(UserBrandPermission.user_id == uid)
        ).all()]
        # 该用户注册时自建 org 下的 brand/team 也归本测试所有（slug/name 带前缀校验）
        if org_ids:
            brand_ids += [r[0] for r in db.execute(
                select(Brand.id).where(Brand.org_id.in_(org_ids))
            ).all()]
            team_ids += [r[0] for r in db.execute(
                select(Team.id).where(Team.org_id.in_(org_ids))
            ).all()]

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


def _residual_count() -> int:
    """回读 riskbe1_ 残留（用户/组织/品牌），用于清理验证。"""
    with SessionLocal() as db:
        users = db.execute(
            select(User).where(User.username.like(f"{PREFIX}_%"))
        ).scalars().all()
        orgs = db.execute(
            select(Organization).where(Organization.slug.like(f"org-{PREFIX}-%"))
        ).scalars().all()
        return len(users) + len(orgs)


# --------------------------------------------------------------------------- #
# strict 隔离 fixture：仅本模块进程内开启 rbac_strict，结束自动还原，不动配置文件。
# --------------------------------------------------------------------------- #
@pytest.fixture
def strict(monkeypatch):
    monkeypatch.setattr(settings, "rbac_strict", True)
    yield


# --------------------------------------------------------------------------- #
# 主验证：Case 1-5 串行，确保同一身份、同一旧 token、同一接口的前后对照。
# 单一测试函数保证降级→旧 token→重登的严格顺序，避免 pytest 乱序影响结论。
# --------------------------------------------------------------------------- #
def test_risk_be1_role_demotion_stale_jwt_residual(strict):
    _assert_isolated_test_db()
    user_id = None
    evidence: dict = {"case": {}}
    try:
        # ---- 构造 super_admin 测试身份 ----
        username, password, user_id = _register_user()
        _elevate_to_super_admin(user_id)
        super_token = _login(username, password)  # 降级前的 super_admin Access Token

        # ================= Case 1：降级前验证（预期可访问超管接口）=================
        c1 = client.get(ROLE_PROBE, headers=_auth(super_token))
        ctx_before = _capture_request_context(super_token)
        resolver_before = _resolver_snapshot(user_id)
        evidence["case"]["case1_before_demotion"] = {
            "http_status": c1.status_code,
            "ctx_role_code": ctx_before["role_code"],
            "ctx_is_super_admin": ctx_before["is_super_admin"],
            "resolver_is_super_admin": resolver_before["is_super_admin"],
            "resolver_roles": resolver_before["roles"],
        }
        assert c1.status_code == 200, (
            f"Case1 基线失败：超管应能访问 {ROLE_PROBE}，实际 {c1.status_code} {c1.text}"
        )
        assert ctx_before["role_code"] == "super_admin"
        assert ctx_before["is_super_admin"] is True

        # Case5 基线（降级前）：超管对 require_permission 探针也应放行
        p0 = client.get(PERM_PROBE, headers=_auth(super_token))
        evidence["case"]["case1_perm_probe_baseline"] = {
            "perm_endpoint": PERM_PROBE,
            "required_perm": PERM_REQUIRED,
            "super_admin_status": p0.status_code,
        }
        assert p0.status_code == 200, (
            f"Case5 基线失败：超管应能访问 {PERM_PROBE}，实际 {p0.status_code} {p0.text}"
        )

        # ================= Case 2：数据库降级（不重登/不刷新）=====================
        _demote_in_database(user_id)
        resolver_after_demote = _resolver_snapshot(user_id)
        evidence["case"]["case2_db_demotion"] = {
            "db_is_super_admin": False,
            "resolver_is_super_admin": resolver_after_demote["is_super_admin"],
            "resolver_roles": resolver_after_demote["roles"],
            "resolver_permission_count": resolver_after_demote["permission_count"],
            "token_reissued": False,
        }
        assert resolver_after_demote["is_super_admin"] is False
        # 旧 token 原样保留（super_token 变量未变，无任何刷新动作）

        # ================= Case 3：旧 token 再访问（核心回归，修复后必须拒绝）=========
        c3 = client.get(ROLE_PROBE, headers=_auth(super_token))
        ctx_stale = _capture_request_context(super_token)
        body3 = c3.json() if c3.headers.get("content-type", "").startswith("application/json") else {}
        evidence["case"]["case3_stale_token_after_demotion"] = {
            "http_status": c3.status_code,
            "error_code": body3.get("error"),
            "detail": body3.get("detail"),
            # Phase 1B 修复后：role_code 已改为 Resolver 查库主角色，旧 token 不再保留快照
            "ctx_role_code": ctx_stale["role_code"],
            "ctx_is_super_admin": ctx_stale["is_super_admin"],  # 每请求查库，降级后为 False
            "resolver_roles": resolver_after_demote["roles"],
        }

        # 修复后安全语义：授权上下文中的角色与超管标志都必须反映数据库当前状态，
        # 旧 JWT 的 super_admin 快照不得残留在 ctx.role_code（这正是 RISK-BE-1 的回归点）。
        assert ctx_stale["role_code"] != "super_admin", (
            "RISK-BE-1 回归：ctx.role_code 仍采信 JWT 旧快照 super_admin，未改用查库主角色"
        )
        assert ctx_stale["is_super_admin"] is False, (
            "is_super_admin 每请求查库，降级后应已为 False"
        )

        # 正式结论判定（二选一，禁止含糊）：修复后旧 token 必须被拒绝
        if c3.status_code in (401, 403):
            verdict = "FIXED_STALE_TOKEN_DENIED"
        elif c3.status_code == 200:
            verdict = "STILL_VULNERABLE"
        else:
            pytest.fail(f"Case3 出现非预期状态码 {c3.status_code}: {c3.text}")
        evidence["verdict"] = verdict

        # ================= Case 4：重新登录，新 token 应被拒绝（403）===============
        new_token = _login(username, password)
        c4 = client.get(ROLE_PROBE, headers=_auth(new_token))
        ctx_new = _capture_request_context(new_token)
        body4 = c4.json() if c4.headers.get("content-type", "").startswith("application/json") else {}
        evidence["case"]["case4_new_token_after_relogin"] = {
            "http_status": c4.status_code,
            "error_code": body4.get("error"),
            "detail": body4.get("detail"),
            "ctx_role_code": ctx_new["role_code"],
            "ctx_is_super_admin": ctx_new["is_super_admin"],
        }
        assert c4.status_code == 403, (
            f"Case4 失败：降级后新 token 访问超管接口应 403，实际 {c4.status_code} {c4.text}"
        )
        assert ctx_new["role_code"] == "viewer", (
            f"Case4 失败：重登后查库主角色应为 viewer，实际 {ctx_new['role_code']}"
        )
        assert ctx_new["is_super_admin"] is False

        # ================= Case 5：权限码接口对照（修复后两条路径都应即时查库）=======
        # 同一身份、同一旧 token，对照两类守卫：
        #  - require_role（ROLE_PROBE）：Phase 1B 后 role_code 也走查库主角色 => 旧 token 已 403（Case3）
        #  - require_permission（PERM_PROBE）：每请求查库 permission_codes => 旧 token 同样即时拒绝
        p_old = client.get(PERM_PROBE, headers=_auth(super_token))   # 降级后、未重登的旧 token
        p_new = client.get(PERM_PROBE, headers=_auth(new_token))     # 降级后、重新登录的新 token
        body_p = p_old.json() if p_old.headers.get("content-type", "").startswith(
            "application/json") else {}
        evidence["case"]["case5_permission_code_comparison"] = {
            "perm_endpoint": PERM_PROBE,
            "required_perm": PERM_REQUIRED,
            "before_demotion_super_token_status": p0.status_code,
            "stale_token_after_demotion_status": p_old.status_code,
            "new_token_after_relogin_status": p_new.status_code,
            "stale_ctx_has_required_perm": ctx_stale["has_required_perm"],
            "resolver_has_required_perm": resolver_after_demote["has_required_perm"],
            "stale_error_detail": body_p.get("detail"),
        }
        # 权限码路径每请求查库：旧 token 不享有 JWT 快照残留，必须与新 token 一样被拒绝
        assert p_old.status_code in (401, 403), (
            f"Case5 失败：权限码接口对降级后旧 token 应拒绝，实际 {p_old.status_code} {p_old.text}"
        )
        assert p_new.status_code in (401, 403), (
            f"Case5 失败：权限码接口对降级后新 token 应拒绝，实际 {p_new.status_code} {p_new.text}"
        )
        # 机理对照：resolver 实时权限已不含该权限码（查库即时生效）
        assert resolver_after_demote["has_required_perm"] is False
        assert ctx_stale["has_required_perm"] is False

        # 打印脱敏证据（无 token / 无密码 / 无连接串）
        print("\n[RISK-BE-1 EVIDENCE — redacted]")
        for k, v in evidence["case"].items():
            print(f"  {k}: {v}")
        print(f"  VERDICT: {verdict}")

        # 最终断言：把运行时结论固化为可机读结果。
        # Phase 1B 修复后，旧 token 在 DB 降级后的下一次请求必须被拒绝（401/403）。
        assert verdict == "FIXED_STALE_TOKEN_DENIED", (
            "RISK-BE-1 修复回归失败：旧 token 降级后仍未被拒绝 "
            f"（verdict={verdict}），残留授权未消除"
        )

    finally:
        if user_id:
            _cleanup(user_id)
            leftover = _residual_count()
            print(f"[RISK-BE-1 CLEANUP] residual riskbe1_ rows = {leftover}")
            # 清理必须干净；若有残留则让测试显式失败，禁止在库里遗留测试身份
            assert leftover == 0, f"测试数据清理不彻底，残留计数={leftover}"


def test_risk_be1_isolation_gate_blocks_remote_or_prod(monkeypatch):
    """负向闸门单测：production 或非回环库必须被拒绝（不连库、不写数据）。"""
    # 生产环境
    monkeypatch.setattr(settings, "app_env", "production")
    with pytest.raises(AssertionError):
        _assert_isolated_test_db()
    monkeypatch.setattr(settings, "app_env", "dev")
    # 非回环主机：直接对纯函数断言（database_url 是只读 property，不可 monkeypatch 赋值）
    with pytest.raises(AssertionError):
        _assert_loopback_host("10.20.30.40:5432")
    # 回环形态必须通过
    _assert_loopback_host("127.0.0.1:5434")
    _assert_loopback_host("localhost:5434")
