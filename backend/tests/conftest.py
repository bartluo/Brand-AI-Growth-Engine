"""测试共享夹具：确保测试依赖的固定 UUID 品牌存在（幂等 seed）。

背景：test_m13_growth.py 与 test_m14_production.py 硬编码
BRAND_ID = 9c17ffa4-2c4d-42b6-856b-0e4ccefefd48（早期 SoloAgent 测试品牌）。
Stage 16 数据清理 TRUNCATE 业务表后该品牌消失，导致外键级联失败
（brand_plan_quotas.brand_id FK violation / growth_plans.brand_id FK violation）。

修复方式：autouse fixture 幂等重建该品牌（每条测试前检查一次），让测试自包含、
不依赖任何预置数据，也不受其它测试模块 TRUNCATE brands 的影响。不影响业务代码。
"""
from __future__ import annotations

import uuid

import pytest

from app.db.session import SessionLocal
from app.core.rate_limit import RateLimitMiddleware
from app.models import Brand

# 两个测试文件共用的固定测试品牌 UUID（保持与历史测试一致）
TEST_BRAND_ID = uuid.UUID("9c17ffa4-2c4d-42b6-856b-0e4ccefefd48")
TEST_BRAND_SLUG = "test-soloagent-stage16"


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """每测试前重置进程内限流计数，避免全量运行时 429 误报（阶段16.1.1）。"""
    limiter = getattr(RateLimitMiddleware, "_instance", None)
    if limiter is not None:
        limiter.reset()
    yield


@pytest.fixture(autouse=True)
def _seed_test_brand():
    """幂等创建测试品牌（存在则跳过）。

    使用函数级（而非 session 级）autouse：部分测试模块（如 test_p4_m28_growth_experiments.py）
    会在自身 teardown 中 TRUNCATE brands 表，若本 fixture 只在会话开始执行一次，
    后续依赖该固定品牌的测试（test_m13_growth / test_m14_production）就会因品牌缺失而外键失败。
    每条测试前幂等补种可让各测试文件真正自包含、与执行顺序无关。
    """
    with SessionLocal() as db:
        existing = db.get(Brand, TEST_BRAND_ID)
        if existing is None:
            brand = Brand(
                id=TEST_BRAND_ID,
                name="SoloAgent 测试品牌",
                slug=TEST_BRAND_SLUG,
                industry="AI 工具",
                target_market="中国",
                status="active",
            )
            db.add(brand)
            db.commit()
    yield
