"""Stage 17 Wave 2.2 — CORS 预检修复的后端验收测试。

覆盖任务书要求：
- CORS-01..05：合法预检、非法 Origin、不允许的方法/请求头、普通 OPTIONS 不得被误判
- AUTH-01..04：无 JWT / 坏 JWT / 有效 JWT / 缺 report.export 权限
- BRAND-01..03：自有品牌 / 跨品牌 / 无效 brand_id
- 中间件回归：SecurityHeaders、Audit、RateLimit、Auth、BrandAccess、CORS 行为不退化

设计原则：
- 全部使用 TestClient + 自助注册的测试账号/品牌，不依赖预置业务数据。
- 应用真实 CORS 配置为 allow_methods/allow_headers=["*"]，故“不允许的方法/头”
  通过独立收紧配置的 CORSMiddleware 实例验证框架行为，绝不修改应用真实配置。
- 不删除/弱化任何既有测试；本文件为纯新增。
"""
from __future__ import annotations

import json
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models import AuditLog

settings = get_settings()
client = TestClient(app)

ORIGIN = "http://127.0.0.1:3000"
PASSWORD = "Passw0rd@2026!"
PREFLIGHT_H = {
    "Origin": ORIGIN,
    "Access-Control-Request-Method": "GET",
    "Access-Control-Request-Headers": "authorization,content-type",
}


# ------------------------------ 测试数据工厂 ------------------------------

def _register(prefix: str) -> tuple[str, str]:
    """注册测试账号，返回 (access_token, user_id)。"""
    uname = f"{prefix}_{uuid.uuid4().hex[:10]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@w22.test.local",
        "password": PASSWORD,
        "full_name": uname,
        "org_name": f"Org-{uname}",
    })
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200, me.text
    return token, me.json()["user"]["id"]


def _create_brand(token: str) -> dict:
    slug = f"w22-brand-{uuid.uuid4().hex[:10]}"
    resp = client.post("/api/v1/brands", headers={"Authorization": f"Bearer {token}"}, json={
        "name": f"W22 Brand {slug[-6:]}",
        "slug": slug,
        "keywords": ["w22"],
        "contact": {},
        "social_links": {},
    })
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


def _export_path(brand_id: str, fmt: str = "markdown") -> str:
    return (f"/api/v1/reports/export?brand_id={brand_id}"
            "&report_type=growth&period=weekly"
            f"&format={fmt}")


def _downgrade_to_viewer(admin_token: str, user_id: str, brand_id: str) -> None:
    """三层级降级为 viewer（org/team/brand），剥离品牌级 brand_manager 的 report.export。"""
    orgs = client.get("/api/v1/rbac/organizations",
                      headers={"Authorization": f"Bearer {admin_token}"})
    assert orgs.status_code == 200 and orgs.json(), orgs.text
    org_id = orgs.json()[0]["id"]
    teams = client.get(f"/api/v1/rbac/organizations/{org_id}/teams",
                       headers={"Authorization": f"Bearer {admin_token}"})
    assert teams.status_code == 200 and teams.json(), teams.text
    team_id = teams.json()[0]["id"]

    r1 = client.post(f"/api/v1/rbac/organizations/{org_id}/members",
                     headers={"Authorization": f"Bearer {admin_token}"},
                     json={"org_id": org_id, "user_id": user_id, "role_code": "viewer"})
    r2 = client.post("/api/v1/rbac/teams/members",
                     headers={"Authorization": f"Bearer {admin_token}"},
                     json={"team_id": team_id, "user_id": user_id, "role_code": "viewer"})
    r3 = client.post(f"/api/v1/rbac/brands/{brand_id}/members",
                     headers={"Authorization": f"Bearer {admin_token}"},
                     json={"brand_id": brand_id, "user_id": user_id, "role_code": "viewer"})
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text
    assert r3.status_code == 200, r3.text


@pytest.fixture
def strict(monkeypatch):
    """在 rbac_strict=True 下运行（与生产/真实 E2E 拓扑一致）。"""
    monkeypatch.setattr(settings, "rbac_strict", True)
    yield


@pytest.fixture
def owned_brand(strict):
    """strict 模式下的有效账号 + 自有品牌。"""
    token, user_id = _register("w22owner")
    brand = _create_brand(token)
    return {"token": token, "user_id": user_id, "brand_id": brand["id"]}


# ------------------------------ CORS-01：合法预检 ------------------------------

def test_cors01_legal_preflight_brand_scoped_export(owned_brand) -> None:
    """带合法 UUID brand_id 的导出预检必须 200 并带齐 CORS 头（BUG-1 回归）。"""
    resp = client.options(_export_path(owned_brand["brand_id"]), headers=PREFLIGHT_H)
    assert resp.status_code == 200, resp.text
    assert resp.headers["access-control-allow-origin"] == ORIGIN
    assert "GET" in resp.headers["access-control-allow-methods"]
    allow_headers = resp.headers["access-control-allow-headers"].lower()
    assert "authorization" in allow_headers
    assert "content-type" in allow_headers
    assert resp.headers["access-control-allow-credentials"] == "true"
    # 预检短路：不触达业务，无附件、无业务 body
    assert "content-disposition" not in resp.headers


def test_cors01_preflight_passes_through_auth_and_ratelimit(owned_brand) -> None:
    """修复后预检向内经过 Auth 与 RateLimit（带 request-id、限流头）。

    说明：预检在 CORSMiddleware 层短路返回，而 SecurityHeaders 位于 CORS 内侧，
    故预检响应不经过 SecurityHeaders、不带安全头——这是 starlette 分层的真实且正确
    的行为（A3 实测一致）。安全头在真实业务响应上由专门回归用例校验。
    """
    resp = client.options(_export_path(owned_brand["brand_id"]), headers=PREFLIGHT_H)
    assert resp.status_code == 200
    assert resp.headers.get("x-request-id")
    assert "x-ratelimit-limit" in resp.headers
    assert "x-ratelimit-remaining" in resp.headers
    # 预检响应不触达业务路由，无附件
    assert "content-disposition" not in resp.headers


def test_cors01_preflight_is_audit_logged_as_anonymous(owned_brand) -> None:
    """修复后预检到达 Audit，落一条匿名 OPTIONS 审计（修复前 BUG 态漏记）。"""
    resp = client.options(_export_path(owned_brand["brand_id"]), headers=PREFLIGHT_H)
    request_id = resp.headers["x-request-id"]
    with SessionLocal() as db:
        rows = db.query(AuditLog).filter(AuditLog.request_id == request_id).all()
    assert len(rows) == 1
    assert rows[0].method == "OPTIONS"
    assert rows[0].status_code == 200
    assert rows[0].auth_type == "anonymous"


# ------------------------------ CORS-02：非法 Origin ------------------------------

def test_cors02_disallowed_origin_preflight_rejected(owned_brand) -> None:
    """非法 Origin 的预检不得获得 allow-origin（在收紧白名单的独立实例上确定性验证）。"""
    resp = client.options(
        _export_path(owned_brand["brand_id"]),
        headers={
            "Origin": "http://evil.example.test",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    # 应用白名单不含 evil：starlette 返回 400 且不回显 allow-origin
    assert resp.status_code == 400
    assert "access-control-allow-origin" not in resp.headers


# ------------------------------ CORS-03 / 04：收紧配置下的方法/头 ------------------------------

def _restricted_cors_client(methods: list[str], headers: list[str]) -> TestClient:
    """独立 FastAPI 应用 + 收紧 CORS，验证框架对越权方法/头的拒绝（不改应用真实配置）。"""
    application = FastAPI()

    @application.get("/x")
    def _x():
        return JSONResponse({"ok": True})

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[ORIGIN],
        allow_credentials=True,
        allow_methods=methods,
        allow_headers=headers,
        max_age=600,
    )
    return TestClient(application)


def test_cors03_disallowed_method_rejected() -> None:
    """白名单仅 GET 时，预检 DELETE 必须被拒（400，body 标注 method 失败，浏览器不放行）。

    starlette 语义：400 响应仍带基础 CORS 头，但 failures 非空即表示预检不通过；
    浏览器据 400 拒绝发送真实请求。故断言状态码与失败原因，而非头缺失。
    """
    rclient = _restricted_cors_client(methods=["GET"], headers=["Authorization", "Content-Type"])
    resp = rclient.options("/x", headers={
        "Origin": ORIGIN,
        "Access-Control-Request-Method": "DELETE",
    })
    assert resp.status_code == 400
    assert "method" in resp.text


def test_cors04_disallowed_header_rejected() -> None:
    """白名单不含 X-Evil 时，请求该头的预检必须被拒（400，body 标注 headers 失败）。"""
    rclient = _restricted_cors_client(methods=["GET"], headers=["Authorization", "Content-Type"])
    resp = rclient.options("/x", headers={
        "Origin": ORIGIN,
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "x-evil",
    })
    assert resp.status_code == 400
    assert "headers" in resp.text
    allow_headers = resp.headers.get("access-control-allow-headers", "").lower()
    assert "x-evil" not in allow_headers


# ------------------------------ CORS-05：普通 OPTIONS 不得绕过 ------------------------------

def test_cors05_plain_options_without_preflight_headers_still_401(owned_brand) -> None:
    """缺 Origin/ACRM 的普通 OPTIONS 不是预检，strict 下仍被 BrandAccess 401 拦截。"""
    resp = client.options(_export_path(owned_brand["brand_id"]))
    assert resp.status_code == 401
    assert resp.json()["error"] == "RBAC_AUTH_REQUIRED"
    assert "access-control-allow-origin" not in resp.headers


def test_cors05_options_with_origin_but_no_acrm_still_401(owned_brand) -> None:
    """只有 Origin 没有 Access-Control-Request-Method，不满足严格预检合取条件，仍 401。

    BUG-2 修复后语义：这是一次被 BrandAccess 拒绝的真实请求（非预检），状态码与授权判定
    不变（401 RBAC_AUTH_REQUIRED），但因 Origin 命中白名单，外层 CorsErrorHeadersMiddleware
    会补 ACAO/ACAC，使浏览器能读取这个 401 而非退化为 Failed to fetch。它不含任何预检放行
    头（无 Access-Control-Allow-Methods），证明并未被当成预检放行。
    """
    resp = client.options(_export_path(owned_brand["brand_id"]),
                          headers={"Origin": ORIGIN})
    assert resp.status_code == 401
    assert resp.json()["error"] == "RBAC_AUTH_REQUIRED"
    # 非预检：绝不能出现预检放行头
    assert "access-control-allow-methods" not in resp.headers
    # BUG-2：白名单 Origin 的错误响应现在可读（带 ACAO），但授权结果仍是 401
    assert resp.headers["access-control-allow-origin"] == ORIGIN
    assert resp.headers["access-control-allow-credentials"] == "true"


# ------------------------------ AUTH-01..04 ------------------------------

def test_auth01_get_without_jwt_returns_401(owned_brand) -> None:
    resp = client.get(_export_path(owned_brand["brand_id"]))
    assert resp.status_code == 401
    assert resp.json()["error"] == "RBAC_AUTH_REQUIRED"


def test_auth02_get_with_malformed_jwt_returns_401(owned_brand) -> None:
    resp = client.get(_export_path(owned_brand["brand_id"]),
                      headers={"Authorization": "Bearer not.a.valid.jwt"})
    assert resp.status_code == 401
    assert resp.json()["error"] == "RBAC_AUTH_REQUIRED"


def test_auth03_valid_jwt_reaches_permission_layer_200(owned_brand) -> None:
    """有效管理员 JWT + 自有品牌 + report.export：真实导出 200 附件（非 401）。"""
    resp = client.get(_export_path(owned_brand["brand_id"]),
                      headers={"Authorization": f"Bearer {owned_brand['token']}"})
    assert resp.status_code == 200
    assert "attachment" in resp.headers["content-disposition"]


def test_auth04_viewer_without_report_export_returns_403(owned_brand) -> None:
    _downgrade_to_viewer(owned_brand["token"], owned_brand["user_id"],
                         owned_brand["brand_id"])
    resp = client.get(_export_path(owned_brand["brand_id"]),
                      headers={"Authorization": f"Bearer {owned_brand['token']}"})
    assert resp.status_code == 403
    assert "report.export" in resp.text


# ------------------------------ BRAND-01..03 ------------------------------

def test_brand01_own_brand_with_permission_allowed(owned_brand) -> None:
    resp = client.get(_export_path(owned_brand["brand_id"], fmt="json"),
                      headers={"Authorization": f"Bearer {owned_brand['token']}"})
    assert resp.status_code == 200
    # JSON 导出可被解析
    json.loads(resp.content.decode("utf-8"))


def test_brand02_cross_brand_access_denied(strict) -> None:
    token_a, _ = _register("w22a")
    brand_a = _create_brand(token_a)
    token_b, _ = _register("w22b")
    resp = client.get(_export_path(brand_a["id"]),
                      headers={"Authorization": f"Bearer {token_b}"})
    assert resp.status_code == 403
    assert resp.json()["error"] == "RBAC_BRAND_ACCESS_DENIED"


def test_brand03_invalid_brand_id_rejected_not_bypassed(owned_brand) -> None:
    """非 UUID brand_id 由 Pydantic query 校验 422 拒绝，不得绕过验证。"""
    resp = client.get(_export_path("not-a-uuid"),
                      headers={"Authorization": f"Bearer {owned_brand['token']}"})
    assert resp.status_code == 422


# ------------------------------ 中间件回归 ------------------------------

def test_security_headers_present_on_business_response(owned_brand) -> None:
    resp = client.get(_export_path(owned_brand["brand_id"]),
                      headers={"Authorization": f"Bearer {owned_brand['token']}"})
    assert resp.status_code == 200
    assert resp.headers.get("x-frame-options") == "DENY"
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert "content-security-policy" in resp.headers
    assert "referrer-policy" in resp.headers


def test_cors_simple_get_echoes_allow_origin(owned_brand) -> None:
    """带 Origin 的真实 GET（非预检）响应仍正确回显 CORS 头。"""
    resp = client.get(_export_path(owned_brand["brand_id"]), headers={
        "Origin": ORIGIN,
        "Authorization": f"Bearer {owned_brand['token']}",
    })
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == ORIGIN
    assert resp.headers["access-control-allow-credentials"] == "true"
    assert resp.headers["vary"] == "Origin"


def test_no_wildcard_origin_in_app_config() -> None:
    """安全扫描锁：应用 CORS 白名单绝不允许通配 origin。"""
    assert "*" not in settings.cors_origins
    assert ORIGIN in settings.cors_origins


def test_preflight_helper_requires_all_three_conditions() -> None:
    """单元锁：严格预检判定为合取条件，防止被放宽成无条件放行 OPTIONS。"""
    from starlette.requests import Request

    from app.auth.middleware import _is_cors_preflight

    def make_request(method: str, hdrs: dict) -> Request:
        scope = {
            "type": "http", "http_version": "1.1", "method": method,
            "scheme": "http", "path": "/", "raw_path": b"/",
            "query_string": b"", "headers": [
                (k.lower().encode(), v.encode()) for k, v in hdrs.items()],
            "client": ("testclient", 50000), "server": ("testserver", 80),
        }
        return Request(scope)

    assert _is_cors_preflight(make_request("OPTIONS", {
        "Origin": ORIGIN, "Access-Control-Request-Method": "GET"})) is True
    assert _is_cors_preflight(make_request("GET", {
        "Origin": ORIGIN, "Access-Control-Request-Method": "GET"})) is False
    assert _is_cors_preflight(make_request("OPTIONS", {
        "Origin": ORIGIN})) is False
    assert _is_cors_preflight(make_request("OPTIONS", {
        "Access-Control-Request-Method": "GET"})) is False
    assert _is_cors_preflight(make_request("OPTIONS", {})) is False


# ------------------------------ BUG-2：外层错误响应补 CORS 头中间件 ------------------------------

def _error_header_client() -> TestClient:
    """独立小应用：仅 CorsErrorHeadersMiddleware + 一个恒定 401 的路由。

    用 monkeypatch 收紧 settings.cors_origins_raw，使白名单确定可控，
    绝不修改应用真实 CORS 配置。
    """
    from app.core.cors_error_headers import CorsErrorHeadersMiddleware

    application = FastAPI()

    @application.get("/deny")
    def _deny():
        return JSONResponse(
            status_code=401,
            content={"detail": "需要 JWT 或 API Key", "error": "RBAC_AUTH_REQUIRED"},
        )

    application.add_middleware(CorsErrorHeadersMiddleware)
    return TestClient(application)


def test_bug2_whitelisted_origin_error_gets_cors_headers(monkeypatch) -> None:
    """白名单 Origin 的外层短路 401 必须补 ACAO/ACAC/Vary，且状态码与 body 不变（BUG-2 核心）。"""
    monkeypatch.setattr(settings, "cors_origins_raw", ORIGIN)
    rclient = _error_header_client()
    resp = rclient.get("/deny", headers={"Origin": ORIGIN})
    assert resp.status_code == 401
    assert resp.json()["error"] == "RBAC_AUTH_REQUIRED"
    assert resp.headers["access-control-allow-origin"] == ORIGIN
    assert resp.headers["access-control-allow-credentials"] == "true"
    assert "origin" in resp.headers["vary"].lower()


def test_bug2_non_whitelisted_origin_gets_no_cors_headers(monkeypatch) -> None:
    """非法 Origin 的错误响应一律不补头（fail-closed，等同修复前行为）。"""
    monkeypatch.setattr(settings, "cors_origins_raw", ORIGIN)
    rclient = _error_header_client()
    resp = rclient.get("/deny", headers={"Origin": "http://evil.example.test"})
    assert resp.status_code == 401
    assert "access-control-allow-origin" not in resp.headers
    assert "access-control-allow-credentials" not in resp.headers


def test_bug2_no_origin_request_untouched(monkeypatch) -> None:
    """无 Origin（同源/服务端到服务端）的请求不补任何 CORS 头。"""
    monkeypatch.setattr(settings, "cors_origins_raw", ORIGIN)
    rclient = _error_header_client()
    resp = rclient.get("/deny")
    assert resp.status_code == 401
    assert "access-control-allow-origin" not in resp.headers


def test_bug2_does_not_duplicate_existing_cors_headers(monkeypatch) -> None:
    """内层已设置 ACAO/ACAC 时不重复写头；Vary 已含 Origin 时不重复追加。"""
    from app.core.cors_error_headers import CorsErrorHeadersMiddleware

    monkeypatch.setattr(settings, "cors_origins_raw", ORIGIN)
    application = FastAPI()

    @application.get("/ok")
    def _ok():
        return JSONResponse(
            status_code=200,
            content={"ok": True},
            headers={
                "Access-Control-Allow-Origin": ORIGIN,
                "Access-Control-Allow-Credentials": "true",
                "Vary": "Origin",
            },
        )

    application.add_middleware(CorsErrorHeadersMiddleware)
    resp = TestClient(application).get("/ok", headers={"Origin": ORIGIN})
    assert resp.status_code == 200
    # 同名头只出现一次（TestClient 将多值合并为逗号串，重复值会暴露为重复片段）
    assert resp.headers.get_list("access-control-allow-origin") == [ORIGIN]
    assert resp.headers.get_list("access-control-allow-credentials") == ["true"]
    # Vary 仅一个 Origin，不出现 "Origin, Origin"
    assert [v.strip() for v in resp.headers["vary"].split(",")] == ["Origin"]


def test_bug2_app_wire_registers_middleware_outermost() -> None:
    """锁：CorsErrorHeadersMiddleware 已注册，且位于中间件栈最外层（最后 add）。"""
    from app.core.cors_error_headers import CorsErrorHeadersMiddleware

    names = [m.cls.__name__ for m in app.user_middleware]
    assert "CorsErrorHeadersMiddleware" in names
    # add_middleware 用 insert(0)：最后 add 的在列表 index 0，即运行时最外层
    assert names[0] == "CorsErrorHeadersMiddleware"
