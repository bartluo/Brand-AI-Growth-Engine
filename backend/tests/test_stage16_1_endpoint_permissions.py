"""阶段 16.1 L2 验收：API 端点细粒度权限覆盖。

静态扫描所有业务端点（排除公开白名单），断言每个端点都挂载了
require_permission / require_role / require_authenticated 显式守卫。
"""
from __future__ import annotations

from app.db.session import SessionLocal
from app.main import app
from app.models import Permission, Role, RolePermission
from sqlalchemy import select

# 公开端点（无需认证/权限）
PUBLIC_PREFIXES = (
    "/health",
    "/ready",
    # P4-M35：存活与监控指标。只读健康端点；/metrics 由 nginx 内网白名单限制访问，
    # 不作为业务端点，无需 RBAC（与 /health /ready 同类）。
    "/live",
    "/metrics",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/api/v1/auth/login",
    "/api/v1/auth/register",
    "/api/v1/auth/refresh",
    # P4-M14：第一方追踪的公开采集入口。它们按设计无需登录，
    # 由"公开 tracking key + 域名白名单 + 属性/客户端两级限流 + 参数校验"保护，
    # 不使用 RBAC；管理类接口（properties/conversions/attribution 等）仍强制守卫。
    "/api/v1/tracking/events",
    "/api/v1/tracking/sdk.js",
    # P4-M28：实验第一方事件（曝光/转化/排除）的公开 SDK 采集入口。按设计无需登录，
    # 由"公开 tracking key + M14 consent 规则 + 服务端实验/变体归属校验 + 事件幂等"保护，
    # 不使用 RBAC；实验管理类接口全部强制守卫。
    "/api/v1/experiments/events",
)

GUARD_KINDS = ("authenticated", "role", "permission", "hmac")


def _has_guard(dependant) -> bool:
    for sub in dependant.dependencies:
        guard = getattr(sub.call, "guard", None)
        if guard and guard[0] in GUARD_KINDS:
            return True
        if _has_guard(sub):
            return True
    return False


def _business_routes():
    for route in app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", "")
        if not methods:
            continue
        if path.startswith(PUBLIC_PREFIXES):
            continue
        yield sorted(methods), path, route.dependant


def test_all_business_endpoints_have_explicit_guards() -> None:
    """L2 核心：每个业务端点必须有显式认证/权限守卫。"""
    missing = [(m, p) for m, p, d in _business_routes() if not _has_guard(d)]
    assert not missing, f"以下端点缺少显式权限守卫: {missing}"


def test_guard_coverage_rate() -> None:
    routes = list(_business_routes())
    guarded = sum(1 for _, _, d in routes if _has_guard(d))
    assert len(routes) > 0
    # 要求 100% 覆盖
    assert guarded == len(routes), f"覆盖率 {guarded}/{len(routes)}"


def test_public_endpoints_exist() -> None:
    """公开白名单端点必须仍然可达（注册/登录/健康检查不被误锁）。"""
    paths = {r.path for r in app.routes}
    for p in PUBLIC_PREFIXES:
        # 前缀路径会以真实路由存在（/health、/api/v1/auth/login 等）
        assert any(x.startswith(p) for x in paths), f"公开端点 {p} 不存在"


def _collect_permission_guards(dependant, out: set[str]) -> None:
    """收集依赖树上 require_permission 声明的权限码。"""
    for sub in dependant.dependencies:
        guard = getattr(sub.call, "guard", None)
        if guard and guard[0] == "permission" and len(guard) > 1:
            out.update(guard[1])
        _collect_permission_guards(sub, out)


def test_all_guarded_permission_codes_exist_in_db() -> None:
    """端点守卫引用的每个权限码必须存在于 permissions 表（防拼错码永远 403）。"""
    used: set[str] = set()
    for _, _, dependant in _business_routes():
        _collect_permission_guards(dependant, used)

    with SessionLocal() as db:
        known = {p[0] for p in db.execute(select(Permission.code)).all()}

    unknown = used - known
    assert not unknown, f"端点引用了不存在的权限码: {unknown}"
    assert len(used) >= 30, f"权限码覆盖过少（仅 {len(used)} 个）"


def test_all_roles_have_valid_permissions() -> None:
    """6 角色矩阵：角色映射的权限码必须存在，且每个角色至少有基础读权限。"""
    with SessionLocal() as db:
        roles = db.execute(select(Role)).scalars().all()
        known = {p[0] for p in db.execute(select(Permission.code)).all()}
        mappings = db.execute(select(RolePermission)).scalars().all()

    assert len(roles) == 6
    role_codes = {r.code for r in roles}
    assert {"super_admin", "org_admin", "brand_manager", "content_editor", "analyst", "viewer"} == role_codes

    for role in roles:
        if role.code == "super_admin":
            continue  # 超级管理员不落映射，隐式全权
        perms = {m.permission_code for m in mappings if m.role_id == role.id}
        assert perms, f"角色 {role.code} 无权限映射"
        assert perms <= known, f"角色 {role.code} 映射了未知权限码: {perms - known}"
        # 每个角色至少能看品牌
        assert "brand.view" in perms, f"角色 {role.code} 缺少 brand.view"
