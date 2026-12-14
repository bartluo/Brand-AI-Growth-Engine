"""P4-M11 增长活动与内容战役工作台专项测试。

覆盖真实认证、品牌隔离、内容版本/平台版本溯源、真实统计、KPI 历史、
UTM 链接安全与 P4-M08/M09/M10 回归。不伪造流量、点击或转化数据。
"""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    Brand,
    CampaignContent,
    CampaignMetric,
    CampaignTrackingLink,
    ContentAsset,
    ContentPlatformVariant,
    ContentPlatformVariantVersion,
    ContentSchedule,
    ContentVersion,
    GrowthCampaign,
    PublishingRecord,
    TeamMember,
    UserOrgMember,
)


def override_get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def env():
    return {"orgs": {}}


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


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def register(client: TestClient, env, name: str):
    email = f"p4m11-{uuid.uuid4().hex}@example.com"
    uname = email.split("@")[0]
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": email,
        "password": "Test123456!",
        "full_name": name,
        "org_name": f"P4-M11 {name} Org",
    })
    assert_status(resp, 200)
    token = resp.json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=auth)
    assert_status(me, 200)
    user_id = uuid.UUID(me.json()["user"]["id"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    assert org_id is not None
    env["orgs"][token] = org_id
    return auth, str(user_id)


def create_brand(client: TestClient, env, auth: dict, name: str) -> uuid.UUID:
    token = auth["Authorization"].split()[1]
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=f"p4m11-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][token],
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_asset(db, brand_id: uuid.UUID, *, title: str = "M11 内容", status: str = "approved", version_status: str = "approved", version: int = 1):
    asset = ContentAsset(
        brand_id=brand_id,
        title=title,
        content_type="article",
        target_audience="增长负责人",
        target_question="如何衡量活动增长？",
        keywords=["增长"],
        outline=["背景", "方案"],
        body="真实内容正文",
        status=status,
        current_version=version,
        generation_meta={},
        fact_check_report={},
        quality_scores={"total": 90},
    )
    db.add(asset)
    db.flush()
    snapshot = ContentVersion(
        asset_id=asset.id,
        version=version,
        title=title,
        body="真实内容正文",
        outline=["背景", "方案"],
        status=version_status,
        fact_check_report={},
        quality_scores={"total": 90},
        created_by="p4m11-test",
    )
    db.add(snapshot)
    db.flush()
    asset_ref = SimpleNamespace(id=asset.id, brand_id=asset.brand_id, title=title, current_version=version)
    version_ref = SimpleNamespace(id=snapshot.id, version=version)
    db.commit()
    db.expunge(asset)
    db.expunge(snapshot)
    return asset_ref, version_ref


def make_variant(db, asset: ContentAsset, *, platform: str = "小红书", review_status: str = "approved"):
    variant = ContentPlatformVariant(
        brand_id=asset.brand_id,
        asset_id=asset.id,
        platform=platform,
        current_version=1,
        review_status=review_status,
        created_by="p4m11-test",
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
        adapted_body="平台适配正文",
        adapted_summary="平台适配摘要",
        platform_meta={},
        rule_check={"all_passed": True},
        review_status=review_status,
        reviewed_by="p4m11-test" if review_status == "approved" else None,
        reviewed_at=datetime.now(timezone.utc) if review_status == "approved" else None,
        origin="generated",
        created_by="p4m11-test",
    )
    db.add(snapshot)
    db.flush()
    variant_ref = SimpleNamespace(id=variant.id, platform=platform)
    snapshot_ref = SimpleNamespace(id=snapshot.id, version=1, source_version=asset.current_version)
    db.commit()
    db.expunge(variant)
    db.expunge(snapshot)
    return variant_ref, snapshot_ref


def campaign_payload(brand, **extra):
    base = {
        "brand_id": str(brand),
        "name": "增长活动",
        "description": "真实业务活动",
        "campaign_type": "seo_geo_growth",
        "objective": "提升品牌内容产出",
        "target_audience": "AI 工具采购负责人",
        "start_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        "timezone": "Asia/Shanghai",
        "status": "planned",
        "planned_content_count": 2,
        "platforms": ["小红书", "官网博客"],
    }
    base.update(extra)
    return base


def create_campaign(client: TestClient, auth: dict, brand_id: uuid.UUID, **extra):
    return client.post("/api/v1/campaigns", headers=auth, json=campaign_payload(brand_id, **extra))


def add_content(client: TestClient, auth: dict, campaign_id, asset, version, **extra):
    payload = {
        "content_asset_id": str(asset.id),
        "content_version_id": str(version.id),
        "content_role": "primary",
        "status": "planned",
    }
    payload.update(extra)
    return client.post(f"/api/v1/campaigns/{campaign_id}/contents", headers=auth, json=payload)


def make_schedule(client: TestClient, auth: dict, asset_id: uuid.UUID, *, platform: str = "小红书", offset_hours: int = 0):
    resp = client.post("/api/v1/content/calendar", headers=auth, json={
        "content_asset_id": str(asset_id),
        "content_version": 1,
        "platform": platform,
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=1, hours=offset_hours)).isoformat(),
        "timezone": "UTC",
        "publish_mode": "manual",
    })
    assert_status(resp, 200)
    return resp.json()["id"]


def set_publish_result(schedule_id: uuid.UUID, *, publish_status: str, schedule_status: str, external_url: str | None = None):
    with SessionLocal() as db:
        schedule = db.get(ContentSchedule, schedule_id)
        record = PublishingRecord(
            brand_id=schedule.brand_id,
            content_asset_id=schedule.content_asset_id,
            content_version_id=schedule.content_version_id,
            platform=schedule.platform,
            publish_mode=schedule.publish_mode,
            external_url=external_url,
            publish_status=publish_status,
            idempotency_key=f"p4m11-{uuid.uuid4().hex}",
            created_by="p4m11-test",
        )
        db.add(record)
        db.flush()
        schedule.schedule_status = schedule_status
        schedule.publishing_record_id = record.id
        db.commit()
        return record.id


def test_campaign_create_edit_and_status(client: TestClient, env):
    auth, _ = register(client, env, "生命周期")
    brand = create_brand(client, env, auth, "生命周期品牌")
    resp = create_campaign(client, auth, brand, name="生命周期活动")
    assert_status(resp, 201)
    campaign = resp.json()
    assert campaign["status"] == "planned"
    assert campaign["brand_id"] == str(brand)

    patched = client.patch(f"/api/v1/campaigns/{campaign['id']}", headers=auth, json={
        "name": "生命周期活动改名",
        "planned_content_count": 5,
    })
    assert_status(patched, 200)
    assert patched.json()["name"] == "生命周期活动改名"
    assert patched.json()["planned_content_count"] == 5

    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/activate", headers=auth), 200)
    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/pause", headers=auth), 200)
    detail = client.get(f"/api/v1/campaigns/{campaign['id']}", headers=auth)
    assert_status(detail, 200)
    assert detail.json()["status"] == "paused"
    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/complete", headers=auth), 200)
    assert client.get(f"/api/v1/campaigns/{campaign['id']}", headers=auth).json()["completed_at"]


def test_brand_isolation(client: TestClient, env):
    auth_a, _ = register(client, env, "隔离A")
    auth_b, _ = register(client, env, "隔离B")
    brand_a = create_brand(client, env, auth_a, "隔离品牌A")
    brand_b = create_brand(client, env, auth_b, "隔离品牌B")
    campaign_a = create_campaign(client, auth_a, brand_a, name="A私密活动").json()

    assert_status(client.get(f"/api/v1/campaigns/{campaign_a['id']}", headers=auth_b), 404)
    assert_status(client.get("/api/v1/campaigns", headers=auth_b, params={"brand_id": str(brand_a)}), 403)
    own = client.get("/api/v1/campaigns", headers=auth_b, params={"brand_id": str(brand_b)})
    assert_status(own, 200)
    assert all(item["id"] != campaign_a["id"] for item in own.json()["items"])


def test_permission_and_forged_brand_rejected(client: TestClient, env):
    auth, user_id = register(client, env, "无权限")
    brand = create_brand(client, env, auth, "权限品牌")
    with SessionLocal() as db:
        for model in (TeamMember, UserOrgMember):
            member = db.query(model).filter(model.user_id == uuid.UUID(user_id)).first()
            assert member is not None
            member.role_code = "viewer"
        db.commit()
    assert_status(create_campaign(client, auth, brand), 403)

    auth2, _ = register(client, env, "伪造品牌")
    own_brand = create_brand(client, env, auth2, "自己的品牌")
    forged = client.post(
        "/api/v1/campaigns",
        headers=auth2,
        json=campaign_payload(own_brand, brand_id=str(uuid.uuid4()), name="伪造活动"),
    )
    assert forged.status_code in {403, 404}, forged.text
    listing = client.get("/api/v1/campaigns", headers=auth2, params={"brand_id": str(uuid.uuid4())})
    assert listing.status_code == 403


def test_cross_brand_content_rejected(client: TestClient, env):
    auth, _ = register(client, env, "跨品牌")
    brand_a = create_brand(client, env, auth, "活动品牌")
    brand_b = create_brand(client, env, auth, "内容品牌")
    campaign = create_campaign(client, auth, brand_a).json()
    with SessionLocal() as db:
        asset, version = make_asset(db, brand_b, title="其他品牌内容")
    resp = add_content(client, auth, campaign["id"], asset, version)
    assert_status(resp, 409)
    assert "品牌不一致" in resp.json()["message"]


def test_content_and_platform_version_lineage(client: TestClient, env):
    auth, _ = register(client, env, "版本溯源")
    brand = create_brand(client, env, auth, "溯源品牌")
    campaign = create_campaign(client, auth, brand).json()
    with SessionLocal() as db:
        asset, version = make_asset(db, brand, title="溯源内容")
        variant, snapshot = make_variant(db, asset, platform="小红书")
        other_asset, other_version = make_asset(db, brand, title="另一篇内容")
        extra_version = ContentVersion(
            asset_id=asset.id,
            version=2,
            title="溯源内容 V2",
            body="新正文",
            outline=[],
            status="approved",
            fact_check_report={},
            quality_scores={},
            created_by="p4m11-test",
        )
        db.add(extra_version)
        db.flush()
        extra_version_ref = SimpleNamespace(id=extra_version.id, version=2)
        db.commit()
        db.expunge(extra_version)

    wrong_version = add_content(client, auth, campaign["id"], asset, other_version)
    assert_status(wrong_version, 404)

    wrong_source = add_content(
        client, auth, campaign["id"], asset, extra_version_ref,
        platform_variant_id=str(variant.id), platform_variant_version_id=str(snapshot.id),
    )
    assert_status(wrong_source, 409)
    assert "溯源关系" in wrong_source.json()["message"]

    linked = add_content(
        client, auth, campaign["id"], asset, version,
        platform_variant_id=str(variant.id), platform_variant_version_id=str(snapshot.id),
        content_role="social",
    )
    assert_status(linked, 201)
    body = linked.json()
    assert body["content_version"] == 1
    assert body["platform_variant_version"] == 1
    assert body["platform_review_status"] == "approved"
    assert body["platform"] == "小红书"


def test_real_stats_from_schedules_and_publishing_records(client: TestClient, env):
    auth, _ = register(client, env, "真实统计")
    brand = create_brand(client, env, auth, "统计品牌")
    campaign = create_campaign(client, auth, brand, planned_content_count=3).json()
    with SessionLocal() as db:
        asset_a, version_a = make_asset(db, brand, title="已发布内容")
        asset_b, version_b = make_asset(db, brand, title="失败内容")
        asset_c, version_c = make_asset(db, brand, title="人工处理内容")
    assert_status(add_content(client, auth, campaign["id"], asset_a, version_a), 201)
    assert_status(add_content(client, auth, campaign["id"], asset_b, version_b), 201)
    assert_status(add_content(client, auth, campaign["id"], asset_c, version_c), 201)

    schedule_a = make_schedule(client, auth, asset_a.id, offset_hours=0)
    schedule_b = make_schedule(client, auth, asset_b.id, offset_hours=2)
    schedule_c = make_schedule(client, auth, asset_c.id, offset_hours=4)
    link_rows = client.get(f"/api/v1/campaigns/{campaign['id']}/contents", headers=auth).json()
    by_title = {row["asset_title"]: row for row in link_rows}
    assert_status(client.patch(
        f"/api/v1/campaigns/{campaign['id']}/contents/{by_title['已发布内容']['id']}",
        headers=auth, json={"content_schedule_id": schedule_a},
    ), 200)
    assert_status(client.patch(
        f"/api/v1/campaigns/{campaign['id']}/contents/{by_title['失败内容']['id']}",
        headers=auth, json={"content_schedule_id": schedule_b},
    ), 200)
    assert_status(client.patch(
        f"/api/v1/campaigns/{campaign['id']}/contents/{by_title['人工处理内容']['id']}",
        headers=auth, json={"content_schedule_id": schedule_c},
    ), 200)

    set_publish_result(uuid.UUID(schedule_a), publish_status="published", schedule_status="published", external_url="https://wp.example.com/a")
    set_publish_result(uuid.UUID(schedule_b), publish_status="failed", schedule_status="failed")
    with SessionLocal() as db:
        schedule = db.get(ContentSchedule, uuid.UUID(schedule_c))
        schedule.schedule_status = "needs_review"
        db.commit()

    overview = client.get(f"/api/v1/campaigns/{campaign['id']}/overview", headers=auth)
    assert_status(overview, 200)
    body = overview.json()
    actual = body["actual"]
    assert actual["planned_content_count"] == 3
    assert actual["linked_content_count"] == 3
    assert actual["approved_content_count"] == 3
    assert actual["scheduled_content_count"] == 3
    assert actual["published_content_count"] == 1
    assert actual["failed_content_count"] == 1
    assert actual["needs_manual_count"] == 1
    assert actual["completion_rate"] == round(1 / 3, 4)
    assert body["plan"]["planned_content_count"] == 3
    assert body["plan"]["platforms"] == ["小红书", "官网博客"]


def test_pause_and_complete_rules(client: TestClient, env):
    auth, _ = register(client, env, "状态规则")
    brand = create_brand(client, env, auth, "规则品牌")
    campaign = create_campaign(client, auth, brand, status="draft").json()
    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/pause", headers=auth), 409)
    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/complete", headers=auth), 409)
    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/activate", headers=auth), 200)
    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/activate", headers=auth), 200)
    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/complete", headers=auth), 200)
    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/pause", headers=auth), 409)


def test_kpi_system_vs_manual_and_history(client: TestClient, env):
    auth, _ = register(client, env, "KPI")
    brand = create_brand(client, env, auth, "KPI 品牌")
    campaign = create_campaign(client, auth, brand).json()
    with SessionLocal() as db:
        asset, version = make_asset(db, brand, title="KPI 内容")
    assert_status(add_content(client, auth, campaign["id"], asset, version), 201)

    metrics = client.get(f"/api/v1/campaigns/{campaign['id']}/metrics", headers=auth)
    assert_status(metrics, 200)
    system = {row["metric_type"]: row for row in metrics.json() if row["source_kind"] == "system"}
    assert float(system["content_output"]["actual_value"]) == 1
    assert float(system["content_output"]["target_value"]) == 2
    assert system["publish_success_rate"]["data_source"].startswith("系统计算")
    assert not any(row["metric_type"] == "impressions" for row in metrics.json())

    created = client.post(f"/api/v1/campaigns/{campaign['id']}/metrics", headers=auth, json={
        "metric_name": "曝光量",
        "metric_type": "impressions",
        "target_value": 1000,
        "actual_value": 320,
        "statistics_period": "2026-12-01~2026-12-14",
        "data_source": "品牌后台人工导出",
        "notes": "真实人工录入",
    })
    assert_status(created, 201)
    metric_id = created.json()["id"]
    assert created.json()["source_kind"] == "manual"
    assert created.json()["entered_by"]

    corrected = client.patch(f"/api/v1/campaigns/{campaign['id']}/metrics/{metric_id}", headers=auth, json={
        "actual_value": 350,
        "notes": "按后台更正",
    })
    assert_status(corrected, 200)
    assert corrected.json()["supersedes_id"] == metric_id
    history = client.get(f"/api/v1/campaigns/{campaign['id']}/metrics", headers=auth, params={"include_history": "true"})
    assert_status(history, 200)
    revisions = [row for row in history.json() if row["metric_type"] == "impressions"]
    assert len(revisions) == 2
    assert sum(1 for row in revisions if row["is_current"]) == 1
    assert {DecimalToFloat(row["actual_value"]) for row in revisions} == {320.0, 350.0}


def DecimalToFloat(value):
    return float(value)


def test_utm_links_encoding_and_invalid_protocol(client: TestClient, env):
    auth, _ = register(client, env, "UTM")
    brand = create_brand(client, env, auth, "UTM 品牌")
    campaign = create_campaign(client, auth, brand, name="春季 活动&增长").json()
    with SessionLocal() as db:
        asset, version = make_asset(db, brand, title="落地页内容")
    assert_status(add_content(client, auth, campaign["id"], asset, version), 201)

    created = client.post(f"/api/v1/campaigns/{campaign['id']}/tracking-links", headers=auth, json={
        "base_url": "https://example.com/landing?x=1",
        "utm_source": "newsletter",
        "utm_medium": "email",
        "utm_content": "春季 活动&优惠",
        "utm_term": "AI 搜索",
        "content_asset_id": str(asset.id),
        "platform": "官网博客",
    })
    assert_status(created, 201)
    generated = created.json()["generated_url"]
    parsed = urlsplit(generated)
    assert parsed.scheme == "https"
    assert parsed.netloc == "example.com"
    query = parse_qs(parsed.query)
    assert query["x"] == ["1"]
    assert query["utm_source"] == ["newsletter"]
    assert query["utm_medium"] == ["email"]
    assert query["utm_content"] == ["春季 活动&优惠"]
    assert query["utm_term"] == ["AI 搜索"]
    assert "%" in generated or query["utm_content"] == ["春季 活动&优惠"]

    second = client.post(f"/api/v1/campaigns/{campaign['id']}/tracking-links", headers=auth, json={
        "base_url": "https://example.com/landing",
        "utm_source": "wechat",
        "utm_medium": "social",
    })
    assert_status(second, 201)
    links = client.get(f"/api/v1/campaigns/{campaign['id']}/tracking-links", headers=auth)
    assert_status(links, 200)
    assert len(links.json()) == 2

    for bad in ("javascript:alert(1)", "data:text/html,<script>alert(1)</script>"):
        resp = client.post(f"/api/v1/campaigns/{campaign['id']}/tracking-links", headers=auth, json={
            "base_url": bad,
            "utm_source": "bad",
            "utm_medium": "bad",
        })
        assert_status(resp, 422)


def test_archive_preserves_associations(client: TestClient, env):
    auth, _ = register(client, env, "归档")
    brand = create_brand(client, env, auth, "归档品牌")
    campaign = create_campaign(client, auth, brand).json()
    with SessionLocal() as db:
        asset, version = make_asset(db, brand, title="归档内容")
    assert_status(add_content(client, auth, campaign["id"], asset, version), 201)
    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/metrics", headers=auth, json={
        "metric_name": "线索数量", "metric_type": "leads", "actual_value": 5,
        "data_source": "CRM 人工导出",
    }), 201)
    assert_status(client.post(f"/api/v1/campaigns/{campaign['id']}/tracking-links", headers=auth, json={
        "base_url": "https://example.com", "utm_source": "seo", "utm_medium": "organic",
    }), 201)

    assert_status(client.delete(f"/api/v1/campaigns/{campaign['id']}", headers=auth), 204)
    detail = client.get(f"/api/v1/campaigns/{campaign['id']}", headers=auth)
    assert_status(detail, 200)
    assert detail.json()["status"] == "archived"
    assert detail.json()["content_count"] == 1
    assert len(detail.json()["contents"]) == 1
    assert len(detail.json()["metrics"]) >= 1
    assert len(detail.json()["tracking_links"]) == 1
    assert_status(add_content(client, auth, campaign["id"], asset, version), 409)
    with SessionLocal() as db:
        assert db.scalar(select(CampaignContent.id).where(CampaignContent.campaign_id == uuid.UUID(campaign["id"]))) is not None
        assert db.scalar(select(CampaignMetric.id).where(CampaignMetric.campaign_id == uuid.UUID(campaign["id"]))) is not None
        assert db.scalar(select(CampaignTrackingLink.id).where(CampaignTrackingLink.campaign_id == uuid.UUID(campaign["id"]))) is not None


def test_pagination_filter_and_concurrent_update(client: TestClient, env):
    auth, _ = register(client, env, "分页并发")
    brand = create_brand(client, env, auth, "分页品牌")
    ids = []
    for i in range(3):
        resp = create_campaign(
            client, auth, brand,
            name=f"活动{i}",
            campaign_type="custom" if i < 2 else "brand_awareness",
            status="draft" if i == 0 else "planned",
        )
        assert_status(resp, 201)
        ids.append(resp.json()["id"])

    page1 = client.get("/api/v1/campaigns", headers=auth, params={"page": 1, "page_size": 2})
    assert_status(page1, 200)
    assert page1.json()["total"] == 3
    assert len(page1.json()["items"]) == 2
    filtered = client.get("/api/v1/campaigns", headers=auth, params={"campaign_type": "custom", "status": "draft"})
    assert_status(filtered, 200)
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["id"] == ids[0]

    target = ids[1]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(client.patch, f"/api/v1/campaigns/{target}", headers=auth, json={"planned_content_count": n})
            for n in (7, 9)
        ]
        responses = [future.result() for future in futures]
    assert all(resp.status_code == 200 for resp in responses)
    with SessionLocal() as db:
        rows = db.scalars(select(GrowthCampaign).where(GrowthCampaign.id == uuid.UUID(target))).all()
        assert len(rows) == 1
        assert rows[0].planned_content_count in {7, 9}


def test_regression_content_platform_and_calendar(client: TestClient, env):
    auth, _ = register(client, env, "回归")
    brand = create_brand(client, env, auth, "回归品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand, title="回归内容")
        variant, _ = make_variant(db, asset, platform="小红书")

    content = client.get("/api/v1/content/assets", headers=auth, params={"brand_id": str(brand)})
    assert_status(content, 200)
    platform = client.get(f"/api/v1/content/platform-adaptation/assets/{asset.id}/variants", headers=auth)
    assert_status(platform, 200)
    calendar = client.get("/api/v1/content/calendar", headers=auth, params={"brand_id": str(brand)})
    assert_status(calendar, 200)
