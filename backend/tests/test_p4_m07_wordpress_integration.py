"""P4-M07-WP1：真实 WordPress 站点集成测试入口（默认跳过）。

只有同时配置以下环境变量才会执行，不会使用任何默认凭证：
    WP_TEST_SITE_URL=https://your-test-site.example.com
    WP_TEST_USERNAME=editor
    WP_TEST_APPLICATION_PASSWORD="xxxx xxxx xxxx xxxx"

可选：
    WP_TEST_ALLOW_PUBLISH=1   创建正式发布文章（默认只创建草稿）

安全约束：
- 测试文章标题统一带 `[BAGE-TEST]` 前缀与随机后缀，绝不修改或删除站点已有文章；
- 失败不会回滚/删除已创建文章，便于人工核对；
- 凭证只从环境变量读取，不写入仓库。

未配置上述变量时全部用例 skip —— 此时项目仅完成"协议 mock 测试"，不代表真实站点发布验证。
"""
from __future__ import annotations

import asyncio
import os
import uuid

import pytest

from app.adapters.publishing.wordpress import WordPressClient

SITE = os.environ.get("WP_TEST_SITE_URL", "").strip()
USER = os.environ.get("WP_TEST_USERNAME", "").strip()
APP_PASSWORD = os.environ.get("WP_TEST_APPLICATION_PASSWORD", "").strip()
ALLOW_PUBLISH = os.environ.get("WP_TEST_ALLOW_PUBLISH", "").strip() == "1"

pytestmark = pytest.mark.skipif(
    not (SITE and USER and APP_PASSWORD),
    reason="未配置 WP_TEST_SITE_URL / WP_TEST_USERNAME / WP_TEST_APPLICATION_PASSWORD，跳过真实 WordPress 集成测试",
)

PREFIX = "[BAGE-TEST]"


def _client() -> WordPressClient:
    return WordPressClient(SITE, USER, APP_PASSWORD,
                           connect_timeout=10.0, read_timeout=30.0)


def test_real_test_connection() -> None:
    async def run():
        async with _client() as wp:
            return await wp.test_connection()

    result = asyncio.run(run())
    assert result["ok"] is True
    assert result["user_name"]


def test_real_create_draft_and_find_by_slug() -> None:
    suffix = uuid.uuid4().hex[:8]
    slug = f"bage-test-{suffix}"

    async def run():
        async with _client() as wp:
            post = await wp.create_post(
                title=f"{PREFIX} 草稿 {suffix}",
                content="<p>Brand AI Growth Engine 集成测试草稿，可安全删除。</p>",
                excerpt="集成测试",
                slug=slug,
                status="draft",
            )
            found = await wp.find_post_by_slug(slug, status="draft")
            fetched = await wp.get_post(post.id)
            return post, found, fetched

    post, found, fetched = asyncio.run(run())
    assert post.id
    assert post.link.startswith("http")
    assert found is not None and found.id == post.id
    assert fetched.id == post.id
    assert fetched.status == "draft"


@pytest.mark.skipif(not ALLOW_PUBLISH, reason="未设置 WP_TEST_ALLOW_PUBLISH=1，不创建正式发布文章")
def test_real_publish_post() -> None:
    suffix = uuid.uuid4().hex[:8]

    async def run():
        async with _client() as wp:
            return await wp.create_post(
                title=f"{PREFIX} 正式发布 {suffix}",
                content="<p>Brand AI Growth Engine 集成测试正式文章，可安全删除。</p>",
                slug=f"bage-test-pub-{suffix}",
                status="publish",
            )

    post = asyncio.run(run())
    assert post.status == "publish"
    assert post.link.startswith("http")
