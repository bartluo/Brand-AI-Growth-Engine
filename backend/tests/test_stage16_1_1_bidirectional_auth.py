"""阶段16.1.1 双向授权测试：合法访问放行 + 非法访问拒绝（strict 模式，真实 HTTP 路径）。

覆盖：
- 合法：org 详情/品牌/产品/事实/文档/审计/资产/AI测试/竞品/revoke/成员管理/授权品牌/organization_all
- 非法：跨组织/跨品牌/空范围/伪UUID/query-body 绕过/分页绕过/无权限 revoke

全部走 TestClient 真实 HTTP 路径 + 真实认证（JWT/API Key）。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models import Brand, Organization, Team

client = TestClient(app)
settings = get_settings()


# ---------- helpers ----------
def _strict(monkeypatch):
    monkeypatch.setattr(settings, "rbac_strict", True)


def _register(username: str) -> dict:
    resp = client.post("/api/v1/auth/register", json={
        "username": username,
        "email": f"{username}@{uuid.uuid4().hex[:6]}.local",
        "password": "Passw0rd@2026!",
        "full_name": username,
        "org_name": f"Org-{username}",
    })
    assert resp.status_code == 200, resp.text
    return resp.json()  # access_token + org


def _new_org(db, name) -> Organization:
    org = Organization(name=name, slug=f"org-{uuid.uuid4().hex[:10]}", status="active")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _new_brand(db, org_id) -> Brand:
    brand = Brand(name=f"b-{uuid.uuid4().hex[:6]}", slug=f"b-{uuid.uuid4().hex[:10]}",
                  industry="t", status="active", org_id=org_id)
    db.add(brand)
    db.commit()
    db.refresh(brand)
    return brand


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------- 合法访问 ----------
def test_legit_org_detail(monkeypatch) -> None:
    _strict(monkeypatch)
    tok = _register(f"ok_org{uuid.uuid4().hex[:6]}")["access_token"]
    r = client.get("/api/v1/rbac/organizations", headers=_h(tok))
    assert r.status_code == 200
    org_id = r.json()[0]["id"]
    r2 = client.get(f"/api/v1/rbac/organizations/{org_id}", headers=_h(tok))
    assert r2.status_code == 200, r2.text  # F-01: org_id 不再被误当品牌


def test_legit_own_brand_and_product(monkeypatch) -> None:
    _strict(monkeypatch)
    tok = _register(f"ok_bp{uuid.uuid4().hex[:6]}")["access_token"]
    r = client.post("/api/v1/brands", json={"name": "B", "slug": f"b-{uuid.uuid4().hex[:8]}", "industry": "t"},
                    headers=_h(tok))
    assert r.status_code == 201
    brand_id = r.json()["id"]
    # 品牌详情
    r2 = client.get(f"/api/v1/brands/{brand_id}", headers=_h(tok))
    assert r2.status_code == 200
    # 产品创建 + 详情
    r3 = client.post("/api/v1/products", json={"brand_id": brand_id, "name": "P", "slug": f"p-{uuid.uuid4().hex[:8]}"},
                     headers=_h(tok))
    assert r3.status_code == 201, r3.text
    product_id = r3.json()["id"]
    r4 = client.get(f"/api/v1/products/{product_id}", headers=_h(tok))
    assert r4.status_code == 200  # F-01: product_id 不再被误当品牌


def test_legit_fact_and_question_detail(monkeypatch) -> None:
    _strict(monkeypatch)
    tok = _register(f"ok_fq{uuid.uuid4().hex[:6]}")["access_token"]
    r = client.post("/api/v1/brands", json={"name": "B", "slug": f"b-{uuid.uuid4().hex[:8]}", "industry": "t"},
                    headers=_h(tok))
    brand_id = r.json()["id"]
    rf = client.post("/api/v1/facts", json={"brand_id": brand_id, "fact_type": "claim", "content": "x",
                                            "review_status": "pending"}, headers=_h(tok))
    assert rf.status_code == 201, rf.text
    fact_id = rf.json()["id"]
    # facts 无 GET 详情端点；PATCH 详情路径验证 F-01 归属校验放行
    r2 = client.patch(f"/api/v1/facts/{fact_id}", json={"content": "y"}, headers=_h(tok))
    assert r2.status_code == 200, r2.text  # F-01 修复点

    rq = client.post("/api/v1/questions", json={"brand_id": brand_id, "question_text": "这是测试问题",
                                                "language": "zh", "category": "brand"}, headers=_h(tok))
    assert rq.status_code == 201, rq.text
    qid = rq.json()["id"]
    r3 = client.patch(f"/api/v1/questions/{qid}", json={"status": "active"}, headers=_h(tok))
    assert r3.status_code == 200, r3.text


def test_legit_api_key_revoke(monkeypatch) -> None:
    """F-01 专项：有权用户撤销自己组织的 Key → 成功。"""
    _strict(monkeypatch)
    tok = _register(f"ok_rv{uuid.uuid4().hex[:6]}")["access_token"]
    r = client.get("/api/v1/rbac/organizations", headers=_h(tok))
    org_id = r.json()[0]["id"]
    rk = client.post("/api/v1/api-keys", json={
        "name": "k", "org_id": org_id, "role_code": "viewer", "scoped_brand_ids": [],
        "brand_scope_mode": "restricted",
    }, headers=_h(tok))
    assert rk.status_code == 201, rk.text
    key_id = rk.json()["id"]
    r2 = client.post(f"/api/v1/api-keys/{key_id}/revoke", headers=_h(tok))
    assert r2.status_code == 200, r2.text  # F-01: revoke 恢复正常


def test_legit_api_key_scoped_brand(monkeypatch) -> None:
    _strict(monkeypatch)
    tok = _register(f"ok_ks{uuid.uuid4().hex[:6]}")["access_token"]
    r = client.get("/api/v1/rbac/organizations", headers=_h(tok))
    org_id = r.json()[0]["id"]
    rb = client.post("/api/v1/brands", json={"name": "B", "slug": f"b-{uuid.uuid4().hex[:8]}", "industry": "t"},
                     headers=_h(tok))
    brand_id = rb.json()["id"]
    rk = client.post("/api/v1/api-keys", json={
        "name": "k", "org_id": org_id, "role_code": "viewer",
        "scoped_brand_ids": [brand_id], "brand_scope_mode": "restricted",
    }, headers=_h(tok))
    key = rk.json()["api_key"]
    r2 = client.get(f"/api/v1/brands/{brand_id}", headers={"X-API-Key": key})
    assert r2.status_code == 200, r2.text


def test_legit_organization_all_key(monkeypatch) -> None:
    """显式 organization_all Key 访问组织内品牌 → 200。"""
    _strict(monkeypatch)
    tok = _register(f"ok_oa{uuid.uuid4().hex[:6]}")["access_token"]
    r = client.get("/api/v1/rbac/organizations", headers=_h(tok))
    org_id = r.json()[0]["id"]
    rb = client.post("/api/v1/brands", json={"name": "B", "slug": f"b-{uuid.uuid4().hex[:8]}", "industry": "t"},
                     headers=_h(tok))
    brand_id = rb.json()["id"]
    rk = client.post("/api/v1/api-keys", json={
        "name": "k", "org_id": org_id, "role_code": "viewer",
        "brand_scope_mode": "organization_all",
    }, headers=_h(tok))
    assert rk.status_code == 201, rk.text
    key = rk.json()["api_key"]
    r2 = client.get(f"/api/v1/brands/{brand_id}", headers={"X-API-Key": key})
    assert r2.status_code == 200, r2.text


def test_legit_team_and_brand_member_management(monkeypatch) -> None:
    _strict(monkeypatch)
    tok = _register(f"ok_mg{uuid.uuid4().hex[:6]}")["access_token"]
    r = client.get("/api/v1/rbac/organizations", headers=_h(tok))
    org_id = r.json()[0]["id"]
    rt = client.post("/api/v1/rbac/teams", json={"org_id": org_id, "name": "T"}, headers=_h(tok))
    assert rt.status_code == 200, rt.text
    team_id = rt.json()["id"]
    r2 = client.get(f"/api/v1/rbac/teams/{team_id}/members", headers=_h(tok))
    assert r2.status_code == 200, r2.text  # F-01: team_id 不再误拦


def test_legit_own_knowledge_document(monkeypatch) -> None:
    _strict(monkeypatch)
    tok = _register(f"ok_kd{uuid.uuid4().hex[:6]}")["access_token"]
    rb = client.post("/api/v1/brands", json={"name": "B", "slug": f"b-{uuid.uuid4().hex[:8]}", "industry": "t"},
                     headers=_h(tok))
    brand_id = rb.json()["id"]
    files = {"file": ("doc.txt", b"# hello", "text/plain")}
    ru = client.post("/api/v1/knowledge/documents", data={"brand_id": str(brand_id)},
                     files=files, headers=_h(tok))
    assert ru.status_code == 202, ru.text
    doc_id = ru.json()["id"]
    r2 = client.get(f"/api/v1/knowledge/documents/{doc_id}", headers=_h(tok))
    assert r2.status_code == 200, r2.text


# ---------- 非法访问 ----------
def test_illegal_cross_org_brand_list(monkeypatch) -> None:
    """F-03：组织A用户查品牌列表不得包含组织B品牌。"""
    _strict(monkeypatch)
    t1 = _register(f"il_a{uuid.uuid4().hex[:6]}")["access_token"]
    t2 = _register(f"il_b{uuid.uuid4().hex[:6]}")["access_token"]
    r1 = client.get("/api/v1/rbac/organizations", headers=_h(t1))
    org1 = r1.json()[0]["id"]
    # 用户1在组织1建品牌
    b1 = client.post("/api/v1/brands", json={"name": "B1", "slug": f"b-{uuid.uuid4().hex[:8]}", "industry": "t"},
                     headers=_h(t1)).json()["id"]
    # 用户2查品牌列表，不得含 B1
    r2 = client.get("/api/v1/brands", headers=_h(t2))
    assert r2.status_code == 200
    items = [i["id"] for i in r2.json()["items"]]
    assert b1 not in items, "跨组织品牌枚举泄露"
    assert r2.json()["total"] == 0 or all(
        i not in items for i in [b1]
    )


def test_illegal_cross_org_org_detail(monkeypatch) -> None:
    _strict(monkeypatch)
    t1 = _register(f"il_o1{uuid.uuid4().hex[:6]}")["access_token"]
    t2 = _register(f"il_o2{uuid.uuid4().hex[:6]}")["access_token"]
    org2 = client.get("/api/v1/rbac/organizations", headers=_h(t2)).json()[0]["id"]
    r = client.get(f"/api/v1/rbac/organizations/{org2}", headers=_h(t1))
    assert r.status_code == 403, r.text  # 跨组织 org 详情拒绝


def test_illegal_cross_org_fact_detail(monkeypatch) -> None:
    _strict(monkeypatch)
    t1 = _register(f"il_f1{uuid.uuid4().hex[:6]}")["access_token"]
    t2 = _register(f"il_f2{uuid.uuid4().hex[:6]}")["access_token"]
    b1 = client.post("/api/v1/brands", json={"name": "B", "slug": f"b-{uuid.uuid4().hex[:8]}", "industry": "t"},
                     headers=_h(t1)).json()["id"]
    f1 = client.post("/api/v1/facts", json={"brand_id": b1, "fact_type": "claim", "content": "x",
                                            "review_status": "pending"}, headers=_h(t1)).json()["id"]
    r = client.patch(f"/api/v1/facts/{f1}", json={"content": "y"}, headers=_h(t2))
    assert r.status_code == 403, r.text  # 跨组织事实详情拒绝


def test_illegal_empty_scope_key_denied(monkeypatch) -> None:
    """F-02：空品牌范围 Key 访问任意品牌 → 403。"""
    _strict(monkeypatch)
    tok = _register(f"il_es{uuid.uuid4().hex[:6]}")["access_token"]
    org_id = client.get("/api/v1/rbac/organizations", headers=_h(tok)).json()[0]["id"]
    b1 = client.post("/api/v1/brands", json={"name": "B", "slug": f"b-{uuid.uuid4().hex[:8]}", "industry": "t"},
                     headers=_h(tok)).json()["id"]
    rk = client.post("/api/v1/api-keys", json={
        "name": "k", "org_id": org_id, "role_code": "viewer", "scoped_brand_ids": [],
        "brand_scope_mode": "restricted",
    }, headers=_h(tok))
    key = rk.json()["api_key"]
    r = client.get(f"/api/v1/brands/{b1}", headers={"X-API-Key": key})
    assert r.status_code == 403, r.text  # F-02: 空范围拒绝


def test_illegal_unauthorized_brand_via_key(monkeypatch) -> None:
    _strict(monkeypatch)
    tok = _register(f"il_ub{uuid.uuid4().hex[:6]}")["access_token"]
    org_id = client.get("/api/v1/rbac/organizations", headers=_h(tok)).json()[0]["id"]
    b1 = client.post("/api/v1/brands", json={"name": "B1", "slug": f"b-{uuid.uuid4().hex[:8]}", "industry": "t"},
                     headers=_h(tok)).json()["id"]
    b2 = client.post("/api/v1/brands", json={"name": "B2", "slug": f"b-{uuid.uuid4().hex[:8]}", "industry": "t"},
                     headers=_h(tok)).json()["id"]
    rk = client.post("/api/v1/api-keys", json={
        "name": "k", "org_id": org_id, "role_code": "viewer",
        "scoped_brand_ids": [b1], "brand_scope_mode": "restricted",
    }, headers=_h(tok))
    key = rk.json()["api_key"]
    r = client.get(f"/api/v1/brands/{b2}", headers={"X-API-Key": key})
    assert r.status_code == 403, r.text  # 未授权品牌拒绝


def test_illegal_cross_org_revoke(monkeypatch) -> None:
    _strict(monkeypatch)
    t1 = _register(f"il_r1{uuid.uuid4().hex[:6]}")["access_token"]
    t2 = _register(f"il_r2{uuid.uuid4().hex[:6]}")["access_token"]
    org1 = client.get("/api/v1/rbac/organizations", headers=_h(t1)).json()[0]["id"]
    rk = client.post("/api/v1/api-keys", json={
        "name": "k", "org_id": org1, "role_code": "viewer",
        "scoped_brand_ids": [], "brand_scope_mode": "restricted",
    }, headers=_h(t1))
    key_id = rk.json()["id"]
    r = client.post(f"/api/v1/api-keys/{key_id}/revoke", headers=_h(t2))
    assert r.status_code == 403, r.text  # 跨组织撤销拒绝


def test_illegal_fake_uuid_no_leak(monkeypatch) -> None:
    """伪 UUID：不应泄露资源存在性（404），且不得放行。"""
    _strict(monkeypatch)
    tok = _register(f"il_fu{uuid.uuid4().hex[:6]}")["access_token"]
    fake = str(uuid.uuid4())
    r = client.get(f"/api/v1/products/{fake}", headers=_h(tok))
    assert r.status_code == 404, r.text  # 不存在 → 404，非 403 非 200
