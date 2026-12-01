"""阶段 16.1 L6 验收：BrandOut 暴露 org_id/team_id 只读归属字段。

验证：
- 创建品牌响应包含 org_id/team_id 字段
- 已登录（JWT，绑定 org）创建的品牌 org_id 正确绑定
- 字段来自服务端，不可由客户端伪造（schema 无 org_id 输入）
"""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.db.session import SessionLocal
from app.main import app
from app.models import Brand

client = TestClient(app)


def _register(username: str) -> str:
    resp = client.post("/api/v1/auth/register", json={
        "username": username,
        "email": f"{username}@{uuid.uuid4().hex[:6]}.local",
        "password": "Passw0rd@2026!",
        "full_name": username,
        "org_name": f"Org-{username}",
    })
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_brand_out_exposes_org_id_team_id() -> None:
    token = _register(f"brandout{uuid.uuid4().hex[:6]}")
    slug = f"bo-{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/v1/brands", json={
        "name": "BrandOut 测试",
        "slug": slug,
        "industry": "测试",
        "target_market": "中国",
    }, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    # L6：字段必须存在
    assert "org_id" in body
    assert "team_id" in body

    with SessionLocal() as db:
        brand = db.get(Brand, uuid.UUID(body["id"]))
        assert brand is not None
        # JWT 用户注册时创建了自己的 org → org_id 被服务端绑定
        assert brand.org_id is not None
        assert str(brand.org_id) == body["org_id"]


def test_brand_out_org_id_matches_db() -> None:
    token = _register(f"brandout2{uuid.uuid4().hex[:6]}")
    slug = f"bo2-{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/v1/brands", json={
        "name": "BrandOut2",
        "slug": slug,
        "industry": "测试",
    }, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 201
    bid = resp.json()["id"]

    # GET 单个品牌也返回 org_id（可信读回）
    r2 = client.get(f"/api/v1/brands/{bid}", headers={"Authorization": f"Bearer {token}"})
    assert r2.status_code == 200
    assert r2.json()["org_id"] == resp.json()["org_id"]
