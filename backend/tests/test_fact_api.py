"""品牌事实接口测试：校验规则与状态区分（依赖本地开发数据库）。"""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _create_brand() -> str:
    resp = client.post(
        "/api/v1/brands",
        json={"name": f"测试品牌-{uuid.uuid4().hex[:6]}", "slug": f"test-{uuid.uuid4().hex[:8]}"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_verified_fact_requires_source_url() -> None:
    brand_id = _create_brand()
    resp = client.post(
        "/api/v1/facts",
        json={
            "brand_id": brand_id,
            "fact_type": "claim",
            "content": "没有来源却声称已验证",
            "review_status": "verified",
        },
    )
    assert resp.status_code == 422
    assert "source_url" in resp.json()["message"]


def test_fact_crud_and_status_lifecycle() -> None:
    brand_id = _create_brand()
    created = client.post(
        "/api/v1/facts",
        json={
            "brand_id": brand_id,
            "fact_type": "statistic",
            "content": "待验证的统计数字",
            "review_status": "pending",
            "confidence": 0.4,
        },
    )
    assert created.status_code == 201
    fact_id = created.json()["id"]
    assert created.json()["verified_at"] is None

    patched = client.patch(
        f"/api/v1/facts/{fact_id}",
        json={"review_status": "verified", "source_url": "https://example.com/source"},
    )
    assert patched.status_code == 200
    assert patched.json()["review_status"] == "verified"
    assert patched.json()["verified_at"] is not None
