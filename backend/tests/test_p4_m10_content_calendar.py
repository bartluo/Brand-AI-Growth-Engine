"""P4-M10 内容日历与定时发布专项测试。

全部使用真实 PostgreSQL / 认证上下文 / API / Worker 调用；只用 fake WordPress 客户端
替代外部 HTTP，不绕过审核、品牌隔离、权限、幂等键与 fencing。
"""
from __future__ import annotations

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.adapters.publishing.wordpress import WordPressPost
from app.content_factory import content_calendar_service as svc
from app.db.session import Base, SessionLocal, engine, get_db
from app.main import app
from app.models import (
    ApiKey,
    AuditLog,
    Brand,
    ContentAsset,
    ContentPlatformVariant,
    ContentPlatformVariantVersion,
    ContentSchedule,
    ContentVersion,
    PublishingConnection,
    PublishingRecord,
    TeamMember,
    User,
    UserOrgMember,
)
from app.publishing import service as publishing_service
from app.security.credential_crypto import encrypt_secret
from app.worker import queue


AUTH_ORGS: dict[str, uuid.UUID] = {}


class FakeWP:
    """只模拟 WordPress REST 结果，不模拟任何业务权限判断。"""

    def __init__(self) -> None:
        self.created: list[dict] = []
        self.by_slug: dict[str, WordPressPost] = {}

    async def __aenter__(self) -> "FakeWP":
        return self

    async def __aexit__(self, *args) -> None:
        return None

    async def find_post_by_slug(self, slug: str, *, status: str = "any") -> WordPressPost | None:
        post = self.by_slug.get(slug)
        return post if status == "any" or (post and post.status == status) else None

    async def create_post(
        self,
        *,
        title: str,
        content: str,
        excerpt: str = "",
        slug: str | None = None,
        categories: list[int] | None = None,
        tags: list[int] | None = None,
        status: str = "draft",
    ) -> WordPressPost:
        post = WordPressPost(
            id=f"wp-{len(self.created) + 1}",
            link=f"https://wp.example.com/p/{len(self.created) + 1}",
            status=status,
            slug=slug,
        )
        self.created.append({
            "title": title,
            "content": content,
            "excerpt": excerpt,
            "slug": slug,
            "status": status,
        })
        if slug:
            self.by_slug[slug] = post
        return post

    async def get_post(self, post_id: str) -> WordPressPost:
        for post in self.by_slug.values():
            if post.id == post_id:
                return post
        raise AssertionError(f"未找到文章 {post_id}")

    async def delete_post(self, post_id: str) -> bool:
        for slug, post in list(self.by_slug.items()):
            if post.id == post_id:
                del self.by_slug[slug]
                return True
        return False


def override_get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def env():
    class Env:
        registry: dict = {"users": []}

    return Env()


@pytest.fixture(scope="module")
def client(env):
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    with SessionLocal() as db:
        db.execute(text(
            "TRUNCATE TABLE users, organizations, teams, brands, publishing_connections "
            "RESTART IDENTITY CASCADE"
        ))
        db.commit()


def register(client: TestClient, env, name: str):
    email = f"p4m10-{uuid.uuid4().hex}@example.com"
    uname = email.split("@")[0]
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": email,
        "password": "Test123456!",
        "full_name": name,
        "org_name": f"P4-M10 {name} Org",
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    auth = {"Authorization": f"Bearer {body['access_token']}"}
    me = client.get("/api/v1/auth/me", headers=auth)
    assert_status(me, 200)
    user_id = uuid.UUID(me.json()["user"]["id"])
    env.registry["users"].append(user_id)
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    assert org_id is not None
    AUTH_ORGS[auth["Authorization"]] = org_id
    return auth, str(user_id)


def create_brand(client: TestClient, auth: dict, name: str) -> uuid.UUID:
    slug = f"p4m10-{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=slug,
            org_id=AUTH_ORGS[auth["Authorization"]],
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_asset(
    db,
    brand_id: uuid.UUID,
    *,
    status: str = "approved",
    version_status: str = "approved",
    title: str = "P4-M10 测试内容",
    version: int = 1,
    body: str = "原始内容正文，包含可验证的品牌事实。",
):
    asset = ContentAsset(
        brand_id=brand_id,
        title=title,
        content_type="article",
        target_audience="企业采购负责人",
        target_question="如何选择可靠的 AI 增长工具？",
        keywords=["AI增长"],
        outline=["背景", "方案"],
        body=body,
        status=status,
        current_version=version,
        generation_meta={},
        fact_check_report={"verified_items": [{"claim": "测试事实", "status": "verified"}]},
        quality_scores={"total": 90},
    )
    db.add(asset)
    db.flush()
    snapshot = ContentVersion(
        asset_id=asset.id,
        version=version,
        title=title,
        body=body,
        outline=["背景", "方案"],
        status=version_status,
        fact_check_report={"verified_items": [{"claim": "测试事实", "status": "verified"}]},
        quality_scores={"total": 90},
        created_by="p4m10-test",
    )
    db.add(snapshot)
    db.commit()
    db.refresh(asset)
    db.refresh(snapshot)
    db.expunge(asset)
    db.expunge(snapshot)
    return asset, snapshot


def make_variant(
    db,
    asset: ContentAsset,
    *,
    platform: str,
    review_status: str = "draft",
    adapted_body: str = "平台版本正文，包含独立的适配内容。",
):
    variant = ContentPlatformVariant(
        brand_id=asset.brand_id,
        asset_id=asset.id,
        platform=platform,
        current_version=1,
        review_status=review_status,
        created_by="p4m10-test",
    )
    db.add(variant)
    db.flush()
    snapshot = ContentPlatformVariantVersion(
        variant_id=variant.id,
        asset_id=asset.id,
        brand_id=asset.brand_id,
        platform=platform,
        version=1,
        source_version=asset.current_version,
        source_title=asset.title,
        adapted_title=f"{asset.title}（{platform}）",
        adapted_body=adapted_body,
        adapted_summary="平台版本摘要",
        platform_meta={},
        rule_check={"all_passed": True},
        review_status=review_status,
        review_note="P4-M10 测试",
        reviewed_by="p4m10-test" if review_status == "approved" else None,
        reviewed_at=datetime.now(timezone.utc) if review_status == "approved" else None,
        origin="generated",
        created_by="p4m10-test",
    )
    db.add(snapshot)
    db.commit()
    db.refresh(variant)
    db.refresh(snapshot)
    db.expunge(variant)
    db.expunge(snapshot)
    return variant, snapshot


def make_connection(db, brand_id: uuid.UUID, *, status: str = "active") -> PublishingConnection:
    conn = PublishingConnection(
        brand_id=brand_id,
        platform="wordpress",
        name="测试官网站点",
        site_url="https://wp.example.com",
        username="editor",
        credential_ciphertext=encrypt_secret("application password"),
        credential_fingerprint="p4m10-fingerprint",
        credential_updated_at=datetime.now(timezone.utc),
        status=status,
        last_test_status="ok",
        default_publish_mode="publish",
        created_by="p4m10-test",
    )
    db.add(conn)
    db.commit()
    db.refresh(conn)
    db.expunge(conn)
    return conn


def future_iso(hours: int = 2, tz: ZoneInfo | None = None) -> str:
    value = datetime.now(tz or timezone.utc) + timedelta(hours=hours)
    return value.isoformat()


def create_schedule_api(
    client: TestClient,
    auth: dict,
    asset_id: uuid.UUID,
    *,
    platform: str = "小红书",
    version: int = 1,
    scheduled_at: str | None = None,
    timezone_name: str = "UTC",
    publish_mode: str = "manual",
    connection_id: uuid.UUID | None = None,
    variant_id: uuid.UUID | None = None,
    variant_version: int | None = None,
    **extra,
):
    payload = {
        "content_asset_id": str(asset_id),
        "content_version": version,
        "platform": platform,
        "scheduled_at": scheduled_at or future_iso(),
        "timezone": timezone_name,
        "publish_mode": publish_mode,
    }
    if connection_id is not None:
        payload["publishing_connection_id"] = str(connection_id)
    if variant_id is not None:
        payload["platform_variant_id"] = str(variant_id)
        payload["platform_variant_version"] = variant_version
    payload.update(extra)
    return client.post("/api/v1/content/calendar", headers=auth, json=payload)


def schedule_row(schedule_id: uuid.UUID) -> ContentSchedule:
    with SessionLocal() as db:
        schedule = db.get(ContentSchedule, schedule_id)
        assert schedule is not None
        db.refresh(schedule)
        return schedule


def prepare_dispatch(schedule_id: uuid.UUID) -> str:
    token = f"token-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        schedule = db.get(ContentSchedule, schedule_id)
        schedule.schedule_status = "dispatching"
        schedule.claim_token = token
        schedule.dispatched_at = datetime.now(timezone.utc)
        db.commit()
    return token


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def test_calendar_query_date_range(client: TestClient, env):
    auth, _ = register(client, env, "日历查询")
    brand_id = create_brand(client, auth, "日历查询品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id, title="日期范围内容")
    at = datetime.now(timezone.utc) + timedelta(hours=3)
    resp = create_schedule_api(client, auth, asset.id, scheduled_at=at.isoformat())
    assert_status(resp, 200)

    inside = client.get("/api/v1/content/calendar", headers=auth, params={
        "start": (at - timedelta(hours=1)).isoformat(),
        "end": (at + timedelta(hours=1)).isoformat(),
        "brand_id": str(brand_id),
        "timezone": "UTC",
    })
    assert_status(inside, 200)
    assert any(e["title"] == "日期范围内容" for e in inside.json()["events"])

    outside = client.get("/api/v1/content/calendar", headers=auth, params={
        "start": (at + timedelta(days=1)).isoformat(),
        "end": (at + timedelta(days=2)).isoformat(),
        "brand_id": str(brand_id),
        "timezone": "UTC",
    })
    assert_status(outside, 200)
    assert all(e["title"] != "日期范围内容" for e in outside.json()["events"])


def test_brand_isolation(client: TestClient, env):
    auth_a, _ = register(client, env, "品牌A负责人")
    auth_b, _ = register(client, env, "品牌B负责人")
    brand_a = create_brand(client, auth_a, "隔离品牌A")
    brand_b = create_brand(client, auth_b, "隔离品牌B")
    with SessionLocal() as db:
        asset_a, _ = make_asset(db, brand_a, title="A品牌私密内容")
    resp = create_schedule_api(client, auth_a, asset_a.id)
    assert_status(resp, 200)
    schedule_id = resp.json()["id"]

    forbidden = client.get("/api/v1/content/calendar", headers=auth_b, params={"brand_id": str(brand_a)})
    assert_status(forbidden, 403)
    hidden_detail = client.get(f"/api/v1/content/calendar/{schedule_id}", headers=auth_b)
    assert_status(hidden_detail, 404)
    own = client.get("/api/v1/content/calendar", headers=auth_b, params={"brand_id": str(brand_b)})
    assert_status(own, 200)
    assert all(e["id"] != schedule_id for e in own.json()["events"])


def test_create_without_permission_denied(client: TestClient, env):
    auth, user_id = register(client, env, "无权限用户")
    brand_id = create_brand(client, auth, "权限测试品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id)
        for model in (TeamMember, UserOrgMember):
            member = db.query(model).filter(model.user_id == uuid.UUID(user_id)).first()
            assert member is not None
            member.role_code = "viewer"
        db.commit()

    resp = create_schedule_api(client, auth, asset.id)
    assert_status(resp, 403)


def test_unapproved_original_asset_rejected(client: TestClient, env):
    auth, _ = register(client, env, "草稿内容用户")
    brand_id = create_brand(client, auth, "草稿内容品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id, status="draft", version_status="draft")
    resp = create_schedule_api(client, auth, asset.id)
    assert_status(resp, 409)
    assert "审核闸门" in resp.json()["message"]


def test_unapproved_platform_variant_rejected(client: TestClient, env):
    auth, _ = register(client, env, "平台版本未审用户")
    brand_id = create_brand(client, auth, "平台版本未审品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id, title="原始已批准")
        variant, snapshot = make_variant(db, asset, platform="小红书", review_status="draft")
    resp = create_schedule_api(
        client, auth, asset.id, platform="小红书", variant_id=variant.id,
        variant_version=snapshot.version,
    )
    assert_status(resp, 409)
    assert "平台适配版本" in resp.json()["message"]


def test_forged_brand_id_rejected(client: TestClient, env):
    auth, _ = register(client, env, "伪造品牌用户")
    brand_id = create_brand(client, auth, "真实品牌")
    fake_brand_id = uuid.uuid4()
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id)
    resp = create_schedule_api(client, auth, asset.id, brand_id=str(fake_brand_id))
    assert_status(resp, 403)


def test_forged_version_and_review_status_rejected(client: TestClient, env):
    auth, _ = register(client, env, "伪造版本用户")
    brand_id = create_brand(client, auth, "伪造版本品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id, status="draft", version_status="draft", title="未批准内容")

    wrong_version = create_schedule_api(client, auth, asset.id, version=99)
    assert_status(wrong_version, 404)

    forged_approval = create_schedule_api(client, auth, asset.id, review_status="approved")
    assert_status(forged_approval, 422)


def test_timezone_and_bound_version_are_stored(client: TestClient, env):
    auth, _ = register(client, env, "时区用户")
    brand_id = create_brand(client, auth, "时区品牌")
    with SessionLocal() as db:
        asset, version = make_asset(db, brand_id, title="时区内容")
    resp = create_schedule_api(
        client, auth, asset.id, scheduled_at="2030-01-02T09:00:00",
        timezone_name="Asia/Shanghai",
    )
    assert_status(resp, 200)
    body = resp.json()
    assert body["timezone"] == "Asia/Shanghai"
    assert body["scheduled_at"].startswith("2030-01-02T01:00:00")
    assert body["content_version"] == 1
    assert body["content_version_id"] == str(version.id)


def test_edit_and_cancel_schedule(client: TestClient, env):
    auth, _ = register(client, env, "编辑取消用户")
    brand_id = create_brand(client, auth, "编辑取消品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id)
    resp = create_schedule_api(client, auth, asset.id)
    assert_status(resp, 200)
    schedule_id = resp.json()["id"]

    patched = client.patch(f"/api/v1/content/calendar/{schedule_id}", headers=auth, json={
        "scheduled_at": "2030-02-03T10:30:00",
        "timezone": "Asia/Shanghai",
    })
    assert_status(patched, 200)
    assert patched.json()["timezone"] == "Asia/Shanghai"
    assert patched.json()["scheduled_at"].startswith("2030-02-03T02:30:00")

    cancelled = client.post(f"/api/v1/content/calendar/{schedule_id}/cancel", headers=auth)
    assert_status(cancelled, 200)
    assert cancelled.json()["schedule_status"] == "cancelled"
    assert cancelled.json()["cancelled_at"] is not None


def test_batch_partial_failure(client: TestClient, env):
    auth, _ = register(client, env, "批量用户")
    brand_id = create_brand(client, auth, "批量品牌")
    with SessionLocal() as db:
        good, _ = make_asset(db, brand_id, title="批量合格")
        bad, _ = make_asset(db, brand_id, status="draft", version_status="draft", title="批量不合格")
    at = datetime.now(timezone.utc) + timedelta(hours=4)
    resp = client.post("/api/v1/content/calendar/batch", headers=auth, json={
        "items": [
            {
                "content_asset_id": str(good.id), "content_version": 1,
                "platform": "小红书", "publish_mode": "manual",
                "scheduled_at": at.isoformat(), "timezone": "UTC",
            },
            {
                "content_asset_id": str(bad.id), "content_version": 1,
                "platform": "小红书", "publish_mode": "manual",
                "scheduled_at": (at + timedelta(minutes=10)).isoformat(), "timezone": "UTC",
            },
        ]
    })
    assert_status(resp, 200)
    body = resp.json()
    assert body["success_count"] == 1
    assert body["failed_count"] == 1
    assert body["results"][0]["success"] is True
    assert body["results"][1]["success"] is False
    assert body["results"][1]["schedule"] is None
    with SessionLocal() as db:
        count = db.query(ContentSchedule).filter(ContentSchedule.brand_id == brand_id).count()
    assert count == 1


def test_concurrent_claim_and_repeated_scan(client: TestClient, env, monkeypatch):
    auth, _ = register(client, env, "并发领取用户")
    brand_id = create_brand(client, auth, "并发品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id)
    resp = create_schedule_api(client, auth, asset.id)
    assert_status(resp, 200)
    schedule_id = uuid.UUID(resp.json()["id"])
    with SessionLocal() as db:
        schedule = db.get(ContentSchedule, schedule_id)
        schedule.scheduled_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        schedule.timezone = "UTC"
        db.commit()

    calls = []
    lock = asyncio.Lock()

    async def fake_enqueue(schedule_id: uuid.UUID, brand_id: uuid.UUID, params: dict):
        async with lock:
            calls.append((str(schedule_id), str(params["job_id"])))
        return f"job-{uuid.uuid4().hex}"

    monkeypatch.setattr(queue, "enqueue_content_schedule", fake_enqueue)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: asyncio.run(queue.dispatch_due_content_schedules({})), range(2)))

    assert len(calls) == 1
    row = schedule_row(schedule_id)
    assert row.schedule_status == "dispatching"
    assert row.claim_token == calls[0][1]

    asyncio.run(queue.dispatch_due_content_schedules({}))
    assert len(calls) == 1


def test_stale_claim_recovery(client: TestClient, env):
    auth, _ = register(client, env, "恢复用户")
    brand_id = create_brand(client, auth, "恢复品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id)
        schedule = ContentSchedule(
            brand_id=brand_id,
            content_asset_id=asset.id,
            content_version=asset.current_version,
            content_version_id=db.query(ContentVersion).filter_by(asset_id=asset.id).first().id,
            platform="小红书",
            scheduled_at=datetime.now(timezone.utc) - timedelta(minutes=10),
            timezone="UTC",
            schedule_status="dispatching",
            publish_mode="manual",
            claim_token="lost-worker-token",
            dispatched_at=datetime.now(timezone.utc) - timedelta(hours=2),
            created_by=f"user:{uuid.uuid4()}",
            updated_by="p4m10-test",
        )
        db.add(schedule)
        db.commit()
        schedule_id = schedule.id

    with SessionLocal() as db:
        svc.recover_stale_schedules()
    row = schedule_row(schedule_id)
    assert row.schedule_status == "scheduled"
    assert row.claim_token is None


def test_approval_change_before_execution_blocks(client: TestClient, env):
    auth, _ = register(client, env, "审核变化用户")
    brand_id = create_brand(client, auth, "审核变化品牌")
    with SessionLocal() as db:
        asset, version = make_asset(db, brand_id)
        connection = make_connection(db, brand_id)
    resp = create_schedule_api(
        client, auth, asset.id, platform="官网博客", publish_mode="publish",
        connection_id=connection.id,
    )
    assert_status(resp, 200)
    schedule_id = uuid.UUID(resp.json()["id"])
    token = prepare_dispatch(schedule_id)

    with SessionLocal() as db:
        changed = db.get(ContentVersion, version.id)
        changed.status = "reviewing"
        db.commit()

    result = asyncio.run(svc.run_due_schedule(
        schedule_id, expected_brand_id=brand_id, claim_token=token,
    ))
    row = schedule_row(schedule_id)
    assert result["status"] == "needs_review"
    assert row.schedule_status == "needs_review"
    assert row.last_error_code == svc.ERR_APPROVAL_CHANGED
    assert row.publishing_record_id is None


def test_disabled_connection_blocks_execution(client: TestClient, env):
    auth, _ = register(client, env, "禁用站点用户")
    brand_id = create_brand(client, auth, "禁用站点品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id)
        connection = make_connection(db, brand_id)
    resp = create_schedule_api(
        client, auth, asset.id, platform="官网博客", publish_mode="publish",
        connection_id=connection.id, timezone_name="UTC",
    )
    assert_status(resp, 200)
    schedule_id = uuid.UUID(resp.json()["id"])
    token = prepare_dispatch(schedule_id)

    with SessionLocal() as db:
        disabled = db.get(PublishingConnection, connection.id)
        disabled.status = "disabled"
        db.commit()

    result = asyncio.run(svc.run_due_schedule(
        schedule_id, expected_brand_id=brand_id, claim_token=token,
    ))
    row = schedule_row(schedule_id)
    assert result["status"] == "needs_review"
    assert row.schedule_status == "needs_review"
    assert row.last_error_code == publishing_service.ERR_CONNECTION_DISABLED
    assert row.publishing_record_id is None


def test_wordpress_idempotency_and_unknown_no_retry(client: TestClient, env, monkeypatch):
    auth, _ = register(client, env, "WordPress 幂等用户")
    brand_id = create_brand(client, auth, "WordPress 品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id, title="定时发布内容")
        connection = make_connection(db, brand_id)
    resp = create_schedule_api(
        client, auth, asset.id, platform="官网博客", publish_mode="publish",
        connection_id=connection.id,
    )
    assert_status(resp, 200)
    schedule_id = uuid.UUID(resp.json()["id"])
    token = prepare_dispatch(schedule_id)
    fake = FakeWP()
    monkeypatch.setattr(publishing_service, "build_client", lambda *args, **kwargs: fake)

    result = asyncio.run(svc.run_due_schedule(
        schedule_id, expected_brand_id=brand_id, claim_token=token,
    ))
    assert result["status"] == "published"
    row = schedule_row(schedule_id)
    assert row.schedule_status == "published"
    assert row.publishing_record_id is not None
    assert len(fake.created) == 1

    record_id = row.publishing_record_id
    second = asyncio.run(publishing_service.execute_publish(record_id))
    assert second["status"] in {"already_done", "published"}
    assert len(fake.created) == 1

    with SessionLocal() as db:
        record = db.get(PublishingRecord, record_id)
        record.publish_status = "unknown"
        row = db.get(ContentSchedule, schedule_id)
        row.schedule_status = "failed"
        db.commit()

    retry = client.post(f"/api/v1/content/calendar/{schedule_id}/retry", headers=auth)
    assert_status(retry, 409)
    assert "人工核对" in retry.json()["message"]
    assert schedule_row(schedule_id).schedule_status == "failed"


def test_platform_variant_publish_traceability(client: TestClient, env, monkeypatch):
    auth, _ = register(client, env, "平台版本发布用户")
    brand_id = create_brand(client, auth, "平台版本品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id, title="官网博客原始内容")
        variant, snapshot = make_variant(
            db, asset, platform="官网博客", review_status="approved",
            adapted_body="<p>已批准的官网博客平台版本正文</p>",
        )
        connection = make_connection(db, brand_id)
    resp = create_schedule_api(
        client, auth, asset.id, platform="官网博客", publish_mode="publish",
        connection_id=connection.id, variant_id=variant.id, variant_version=snapshot.version,
    )
    assert_status(resp, 200)
    schedule_id = uuid.UUID(resp.json()["id"])
    token = prepare_dispatch(schedule_id)
    fake = FakeWP()
    monkeypatch.setattr(publishing_service, "build_client", lambda *args, **kwargs: fake)

    result = asyncio.run(svc.run_due_schedule(
        schedule_id, expected_brand_id=brand_id, claim_token=token,
    ))
    assert result["status"] == "published"
    row = schedule_row(schedule_id)
    with SessionLocal() as db:
        record = db.get(PublishingRecord, row.publishing_record_id)
        assert record.platform_variant_id == variant.id
        assert record.platform_variant_version == snapshot.version
        assert record.content_asset_id == asset.id
        assert record.content_version_id is not None
    assert any("已批准的官网博客平台版本正文" in item["content"] for item in fake.created)


def test_p4_m07_original_asset_regression(client: TestClient, env, monkeypatch):
    auth, _ = register(client, env, "M07回归用户")
    brand_id = create_brand(client, auth, "M07回归品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id, title="M07原始发布回归")
        connection = make_connection(db, brand_id)
    fake = FakeWP()
    monkeypatch.setattr(publishing_service, "build_client", lambda *args, **kwargs: fake)

    with SessionLocal() as db:
        record, created = publishing_service.create_or_get_record(
            db, asset=asset, connection=connection, publish_mode="publish",
            request_id="p4m10-m07-regression", actor="p4m10-test", version_number=1,
        )
        record_id = record.id
    assert created is True
    result = asyncio.run(publishing_service.execute_publish(record_id))
    assert result["status"] == "published"
    with SessionLocal() as db:
        updated = db.get(ContentAsset, asset.id)
        assert updated.status == "published"
        assert updated.canonical_url is not None
        assert updated.primary_platform == "wordpress"


def test_p4_m08_content_workbench_regression(client: TestClient, env):
    auth, _ = register(client, env, "M08回归用户")
    brand_id = create_brand(client, auth, "M08回归品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id, title="M08内容工作台回归")
    resp = client.get("/api/v1/content/assets", headers=auth, params={"brand_id": str(brand_id)})
    assert_status(resp, 200)
    assert any(item["id"] == str(asset.id) for item in resp.json()["items"])


def test_p4_m09_variant_workbench_regression(client: TestClient, env):
    auth, _ = register(client, env, "M09回归用户")
    brand_id = create_brand(client, auth, "M09回归品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand_id, title="M09平台适配回归")
    created = client.post(f"/api/v1/content/platform-adaptation/assets/{asset.id}/variants/官网博客",
                          headers=auth, json={"platform": "官网博客"})
    assert_status(created, 200)
    listed = client.get(f"/api/v1/content/platform-adaptation/assets/{asset.id}/variants", headers=auth)
    assert_status(listed, 200)
    assert len(listed.json()) >= 1
