"""Stage 17 Wave 2.3 F-2 — Content-Disposition 跨域暴露头测试。

目标：验证 CORSMiddleware 新增的 expose_headers=["Content-Disposition"] 让合法跨域
前端 JS 能读取附件文件名，同时不扩大任何 CORS/认证/品牌隔离安全边界。

设计原则：
- 复用真实 app（app.main:app）与真实中间件链、真实 PostgreSQL 测试库，无 mock；
- 完全沿用 Wave 2.2 已验证的 TestClient / 自助注册 / 建品牌 / RBAC 降级范式；
- 不删除/关闭任何认证或权限，strict 行为用 monkeypatch fixture 隔离；
- filename*（RFC5987）真实导出端点当前不产生，故用独立隔离小应用做辅助验证，
  与真实导出端到端用例明确区分，不互相冒充。
"""
from __future__ import annotations

import uuid
from urllib.parse import unquote

import pytest
from fastapi import FastAPI
from fastapi.responses import Response
from fastapi.testclient import TestClient
from starlette.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.main import app

settings = get_settings()
client = TestClient(app)

ORIGIN = "http://127.0.0.1:3000"
EVIL_ORIGIN = "http://evil.example"
PASSWORD = "Passw0rd@2026!"
PREFLIGHT_H = {
    "Origin": ORIGIN,
    "Access-Control-Request-Method": "GET",
    "Access-Control-Request-Headers": "authorization,content-type",
}


# ------------------------------ 测试数据工厂（同 Wave 2.2） ------------------------------

def _register(prefix: str) -> tuple[str, str]:
    uname = f"{prefix}_{uuid.uuid4().hex[:10]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@w23.test.local",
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
    slug = f"w23-brand-{uuid.uuid4().hex[:10]}"
    resp = client.post("/api/v1/brands", headers={"Authorization": f"Bearer {token}"}, json={
        "name": f"W23 Brand {slug[-6:]}",
        "slug": slug,
        "keywords": ["w23"],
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
    """三层级降级为 viewer（org/team/brand），剥离 report.export（同 Wave 2.2）。"""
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
    monkeypatch.setattr(settings, "rbac_strict", True)
    yield


@pytest.fixture
def owned_brand(strict):
    token, user_id = _register("w23owner")
    brand = _create_brand(token)
    return {"token": token, "user_id": user_id, "brand_id": brand["id"]}


def _auth(t: str) -> dict:
    return {"Origin": ORIGIN, "Authorization": f"Bearer {t}"}


# ------------------------------ 测试 1：合法来源真实跨域导出 ------------------------------

def test_w23_01_preflight_and_real_get_expose_content_disposition(owned_brand):
    url = _export_path(owned_brand["brand_id"])

    pre = client.options(url, headers=PREFLIGHT_H)
    assert pre.status_code == 200
    assert pre.headers["access-control-allow-origin"] == ORIGIN
    assert pre.headers["access-control-allow-credentials"] == "true"
    assert "GET" in pre.headers["access-control-allow-methods"]

    r = client.get(url, headers=_auth(owned_brand["token"]))
    assert r.status_code == 200, r.text
    # F-2 核心断言
    assert r.headers["access-control-expose-headers"] == "Content-Disposition"
    assert r.headers["content-disposition"].startswith("attachment;")
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert r.headers["access-control-allow-credentials"] == "true"


def test_w23_02_content_disposition_carries_real_filename(owned_brand):
    r = client.get(_export_path(owned_brand["brand_id"], "markdown"),
                   headers=_auth(owned_brand["token"]))
    assert 'filename="report.md"' in r.headers["content-disposition"]


# ------------------------------ 测试 2：非法来源不获得 CORS 授权 ------------------------------

def test_w23_03_illegal_origin_preflight_not_authorized(owned_brand):
    pre = client.options(
        _export_path(owned_brand["brand_id"]),
        headers={"Origin": EVIL_ORIGIN, "Access-Control-Request-Method": "GET"},
    )
    assert pre.headers.get("access-control-allow-origin") in (None, "")
    assert pre.headers.get("access-control-expose-headers") in (None, "")


def test_w23_04_illegal_origin_real_get_no_cors_authorization(owned_brand):
    r = client.get(
        _export_path(owned_brand["brand_id"]),
        headers={"Origin": EVIL_ORIGIN, "Authorization": f"Bearer {owned_brand['token']}"},
    )
    # 安全边界的操作性判据：非法 Origin 绝不回显 Access-Control-Allow-Origin，
    # 浏览器据此判定 CORS 失败并屏蔽整个跨域响应（含所有响应头与 body）。
    assert r.headers.get("access-control-allow-origin") in (None, "")
    # 说明（Starlette 0.38.6 真实行为，见 starlette/middleware/cors.py）：
    # Allow-Credentials / Expose-Headers 属于 simple_headers，对任何带 Origin 的响应
    # 无条件写入；它们在缺少 Allow-Origin 时完全失效（inert），不授予任何读取权限，
    # 也不泄露数据。因此安全断言以 Allow-Origin 缺失为准，而非要求其余 CORS 头消失。


def test_w23_05_never_wildcard_origin(owned_brand):
    r = client.get(_export_path(owned_brand["brand_id"], "csv"),
                   headers=_auth(owned_brand["token"]))
    assert r.headers["access-control-allow-origin"] != "*"


# ------------------------------ 测试 3：三种格式 Content-Type / Disposition ------------------------------

@pytest.mark.parametrize(
    "fmt,media_subtype,expected_filename",
    [
        ("markdown", "text/markdown", "report.md"),
        ("csv", "text/csv", "report.csv"),
        ("json", "application/json", "report.json"),
    ],
)
def test_w23_06_three_formats_headers_and_body(owned_brand, fmt, media_subtype, expected_filename):
    r = client.get(_export_path(owned_brand["brand_id"], fmt),
                   headers=_auth(owned_brand["token"]))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith(media_subtype)
    assert f'filename="{expected_filename}"' in r.headers["content-disposition"]
    assert r.headers["access-control-expose-headers"] == "Content-Disposition"
    assert len(r.content) > 0


# ------------------------------ 测试 4：认证 / 权限 / 租户隔离 ------------------------------

def test_w23_07_anonymous_export_still_401(strict):
    token, _ = _register("w23anon")
    brand_id = _create_brand(token)["id"]
    r = client.get(_export_path(brand_id), headers={"Origin": ORIGIN})
    assert r.status_code == 401
    assert r.json()["error"] == "RBAC_AUTH_REQUIRED"


def test_w23_08_viewer_without_permission_still_403(strict):
    token, user_id = _register("w23viewer")
    brand_id = _create_brand(token)["id"]
    _downgrade_to_viewer(token, user_id, brand_id)
    r = client.get(_export_path(brand_id), headers=_auth(token))
    assert r.status_code == 403
    assert "report.export" in r.text


def test_w23_09_cross_tenant_access_still_403(strict):
    token_a, _ = _register("w23tenanta")
    brand_a = _create_brand(token_a)["id"]
    token_b, _ = _register("w23tenantb")
    r = client.get(_export_path(brand_a), headers=_auth(token_b))
    assert r.status_code == 403
    assert r.json()["error"] == "RBAC_BRAND_ACCESS_DENIED"


def test_w23_10_authorized_user_can_still_export(owned_brand):
    r = client.get(_export_path(owned_brand["brand_id"], "json"),
                   headers=_auth(owned_brand["token"]))
    assert r.status_code == 200
    assert r.headers["access-control-expose-headers"] == "Content-Disposition"


# ------------------------------ 测试 5：安全中间件无退化 ------------------------------

def test_w23_11_strict_preflight_logic_unchanged(owned_brand):
    """Wave 2.2 三条件严格预检仍透传并由 CORS 短路。"""
    r = client.options(_export_path(owned_brand["brand_id"]), headers=PREFLIGHT_H)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == ORIGIN


def test_w23_12_plain_options_without_acrm_not_treated_as_preflight(strict):
    """普通 OPTIONS（缺 ACRM）不享受预检豁免，不返回预检放行头。"""
    token, _ = _register("w23plainopt")
    brand_id = _create_brand(token)["id"]
    r = client.options(_export_path(brand_id), headers={"Origin": ORIGIN})
    assert r.headers.get("access-control-allow-methods") in (None, "")


def test_w23_13_real_get_without_token_denied_even_with_origin(strict):
    token, _ = _register("w23getdeny")
    brand_id = _create_brand(token)["id"]
    r = client.get(_export_path(brand_id, "csv"), headers={"Origin": ORIGIN})
    assert r.status_code == 401


def test_w23_14_security_headers_still_present_on_export(owned_brand):
    r = client.get(_export_path(owned_brand["brand_id"]),
                   headers=_auth(owned_brand["token"]))
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


def test_w23_15_outer_error_response_readable_but_not_disguised_as_attachment(strict):
    """匿名 401 经最外层 CorsErrorHeaders 补 ACAO 可读，但无附件头、无暴露头。"""
    token, _ = _register("w23errhdr")
    brand_id = _create_brand(token)["id"]
    r = client.get(_export_path(brand_id), headers={"Origin": ORIGIN})
    assert r.status_code == 401
    assert r.headers.get("access-control-allow-origin") == ORIGIN
    assert r.headers.get("content-disposition") in (None, "")
    assert r.headers.get("access-control-expose-headers") in (None, "")


# ------------------------------ 辅助验证：filename* RFC5987 暴露机制 ------------------------------
# 真实 /reports/export 当前仅产生 ASCII 普通 filename，不产生 filename*。
# 下列用独立隔离小应用验证「expose_headers 含 Content-Disposition 时，带 filename*
# 的原始响应头可被跨域 JS 读取且可 RFC5987 解码」，仅为机制辅助验证，非真实导出实测。

def _build_rfc5987_isolated_app() -> FastAPI:
    isolated = FastAPI()
    isolated.add_middleware(
        CORSMiddleware,
        allow_origins=[ORIGIN],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    @isolated.get("/aux/utf8-export")
    def utf8_export():
        encoded = "report-%E4%B8%AD%E6%96%87.md"  # report-中文.md
        return Response(
            content=b"# aux\n",
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition":
                     f"attachment; filename=\"report-fallback.md\"; filename*=UTF-8''{encoded}"},
        )

    return isolated


def test_w23_16_aux_filename_star_exposed_and_decodable_to_chinese():
    aux = TestClient(_build_rfc5987_isolated_app())
    r = aux.get("/aux/utf8-export", headers={"Origin": ORIGIN})
    assert r.status_code == 200
    assert r.headers["access-control-expose-headers"] == "Content-Disposition"
    cdisp = r.headers["content-disposition"]
    assert "filename*=UTF-8''" in cdisp
    decoded = unquote(cdisp.split("filename*=UTF-8''", 1)[1])
    assert decoded == "report-中文.md"  # 无乱码
    assert 'filename="report-fallback.md"' in cdisp


def test_w23_17_aux_illegal_origin_cannot_read_exposed_header():
    aux = TestClient(_build_rfc5987_isolated_app())
    r = aux.get("/aux/utf8-export", headers={"Origin": EVIL_ORIGIN})
    # 同 w23_04：非法 Origin 不回显 Access-Control-Allow-Origin 即判 CORS 失败，
    # 浏览器屏蔽整个响应，Expose-Headers/Credentials 即便存在也为 inert，无法读取。
    assert r.headers.get("access-control-allow-origin") in (None, "")
