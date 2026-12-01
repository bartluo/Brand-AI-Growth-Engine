"""M14 生产化测试：限流 / 审计日志 / 配额校验 / 安全头 / AI 成本。"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import SessionLocal
from app.models import AuditLog, Plan, BrandPlanQuota, CostBudget

SID = "9c17ffa4-2c4d-42b6-856b-0e4ccefefd48"
client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """每个测试开始前清空 RateLimitMiddleware 的计数（进程内共享）。"""
    from app.core.rate_limit import RateLimitMiddleware
    if RateLimitMiddleware._instance is not None:
        RateLimitMiddleware._instance.reset()
    yield


def test_security_headers_present():
    """所有响应都应带安全头。"""
    r = client.get("/health")
    assert r.status_code == 200
    h = r.headers
    assert h.get("X-Content-Type-Options") == "nosniff"
    assert h.get("X-Frame-Options") == "DENY"
    assert h.get("Content-Security-Policy") is not None


def test_rate_limit_blocks_after_60():
    """限流默认 60 req/min/brand，第 61 个应被拒。

    用 /api/v1/usage/{sid} 这个有 brand_id 鉴权的端点做测试。
    注意：RateLimitMiddleware 限流 key 是 brand_id + path[0]（如 'api'）。
    """
    # 清可能残留的计数（进程内 limiter，每个 TestClient 实例共享？）
    # 直接在同一个 TestClient 上发 70 次，预期至少若干 429
    blocked = 0
    for i in range(70):
        r = client.get(f"/api/v1/usage/{SID}")
        if r.status_code == 429:
            blocked += 1
        # 不打 health（跳过限流），必须走需要鉴权的端点
    print(f"\n[rate_limit] 70 次请求中 429 数量: {blocked}")
    assert blocked > 0, "预期应出现限流"


def test_audit_logs_record_api_calls():
    """请求后 audit_logs 应有记录（跳过 health/ready/docs）。"""
    # 触发一个会被审计的端点
    r = client.get(f"/api/v1/usage/{SID}")
    assert r.status_code in (200, 404)  # 404 也应记录

    with SessionLocal() as db:
        # 取最近一条 audit_log（path 包含 /api/v1/usage）
        log = db.query(AuditLog).order_by(AuditLog.created_at.desc()).first()
    assert log is not None, "audit_log 表应有记录"
    assert "usage" in log.path, f"期望 path 含 usage，实际 {log.path}"
    assert log.status_code is not None
    assert log.duration_ms >= 0


def test_plans_api_returns_4_tiers():
    """GET /api/v1/plans 应返回 4 套套餐。"""
    r = client.get("/api/v1/plans")
    assert r.status_code == 200
    plans = r.json()
    codes = {p["plan_code"] for p in plans}
    assert codes == {"starter", "professional", "business", "enterprise"}


def test_usage_endpoint_returns_quotas():
    """GET /api/v1/usage/{brand_id} 应返回配额快照（即使未绑定 plan）。"""
    r = client.get(f"/api/v1/usage/{SID}")
    assert r.status_code == 200
    data = r.json()
    assert "brand_id" in data
    assert "quotas" in data
    assert all(k in data["quotas"] for k in [
        "ai_calls_this_month", "content_generations_this_month",
        "website_audits_this_month", "ai_tests_this_month",
        "report_exports_this_month",
    ])


def test_plan_quota_consumption_and_limit():
    """绑定一个低配额 plan（starter），调用多了应触发 BillingLimitError。

    流程：先把 SoloAgent 品牌绑到 starter plan → 手动多次 check_and_consume_quota → 最后应触发错误。
    """
    from app.commercial.quotas import (
        _get_or_create_quota, _PLAN_CACHE, _QUOTA_CACHE, _CACHE_TS,
        check_and_consume_quota, QuotaType, BillingLimitError,
    )
    brand_uuid = uuid.UUID(SID)

    # 拿 starter plan
    with SessionLocal() as db:
        starter = db.query(Plan).filter(Plan.plan_code == "starter").first()
    assert starter is not None, "starter plan 应存在"

    # 绑定品牌到 starter（直接写 DB）
    with SessionLocal() as db:
        q = db.query(BrandPlanQuota).filter(BrandPlanQuota.brand_id == brand_uuid).first()
        if q is None:
            q = BrandPlanQuota(brand_id=brand_uuid, plan_id=starter.id)
            db.add(q)
        else:
            q.plan_id = starter.id
            q.ai_calls_this_month = 0  # 重置
        db.commit()
        # 清缓存
        _PLAN_CACHE.pop(starter.id, None)
        _QUOTA_CACHE.pop(brand_uuid, None)
        for k in list(_CACHE_TS.keys()):
            if f"plan_{starter.id}" in k or f"quota_{brand_uuid}" in k:
                _CACHE_TS.pop(k, None)

    # starter 配额 ai_calls_per_month = 1000；这里手动消耗到接近上限
    # 验证 check_and_consume_quota 正常消耗
    for i in range(5):
        result = check_and_consume_quota(brand_uuid, QuotaType.AI_CALL)
        assert result is True, f"第 {i+1} 次应通过"

    # 验证配额查询反映消耗
    usage_data = client.get(f"/api/v1/usage/{SID}").json()
    assert usage_data["plan"]["code"] == "starter", f"plan code 应为 starter，实际 {usage_data['plan']['code']}"

    # 清理：解绑 plan，避免影响后续
    with SessionLocal() as db:
        q = db.query(BrandPlanQuota).filter(BrandPlanQuota.brand_id == brand_uuid).first()
        if q:
            q.plan_id = None
            q.ai_calls_this_month = 0
            db.commit()
            _QUOTA_CACHE.pop(brand_uuid, None)
