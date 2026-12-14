"""P4-M13 SEO/GEO 内容优化闭环专项测试。

覆盖：真实数据机会识别、证据快照、去重、AI 建议成功/失败、审批权限与幂等、
批准后创建真实 ContentVersion、原版本不被覆盖、新版本进入既有审核、
未审核不能排期、效果对比只使用确认 URL、缺失数据不补零、跨品牌隔离与回归。

Google 数据由测试直接写入 M12 的持久化表（等价于同步结果），不访问外部网络；
AI 通过受控假适配器验证成功/失败路径。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.adapters.llm.base import LLMResult
from app.auth.context import AuthContext
from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    AnalyticsConnection,
    AnalyticsPageMapping,
    Brand,
    ContentAsset,
    ContentVersion,
    PublishingRecord,
    SEOOptimizationTask,
    SEOOptimizationTaskHistory,
    SearchPerformanceDaily,
    TeamMember,
    UserOrgMember,
    WebAnalyticsDaily,
)
from app.seo_optimization import generator, service

TODAY = datetime.now(timezone.utc).date()
END = TODAY - timedelta(days=2)
START = END - timedelta(days=27)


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
    email = f"p4m13-{uuid.uuid4().hex}@example.com"
    resp = client.post("/api/v1/auth/register", json={
        "username": email.split("@")[0],
        "email": email,
        "password": "Test123456!",
        "full_name": name,
        "org_name": f"P4-M13 {name} Org",
    })
    assert_status(resp, 200)
    token = resp.json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=auth)
    user_id = uuid.UUID(me.json()["user"]["id"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    env["orgs"][token] = org_id
    return auth, str(user_id)


def create_brand(client: TestClient, env, auth: dict, name: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=f"p4m13-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][auth["Authorization"].split()[1]],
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
    title: str = "增长白皮书",
    body: str = "本文介绍品牌增长的基本方法。",
    status: str = "published",
    sources: list[dict] | None = None,
):
    asset = ContentAsset(
        brand_id=brand_id,
        title=title,
        content_type="article",
        target_audience="增长负责人",
        target_question="如何做 GEO 优化？",
        keywords=["增长"],
        outline=["背景", "方案"],
        body=body,
        status=status,
        current_version=1,
        generation_meta={"sources": sources if sources is not None else [
            {"text": "品牌事实：我们提供 GEO 内容服务", "type": "brand_fact"}
        ]},
        fact_check_report={},
        quality_scores={"total": 80},
    )
    db.add(asset)
    db.flush()
    version = ContentVersion(
        asset_id=asset.id,
        version=1,
        title=title,
        body=body,
        outline=["背景", "方案"],
        status=status,
        fact_check_report={},
        quality_scores={"total": 80},
        change_note="初始版本",
        created_by="p4m13-test",
    )
    db.add(version)
    db.flush()
    ref = SimpleNamespace(id=asset.id, brand_id=asset.brand_id, title=title)
    version_ref = SimpleNamespace(id=version.id, version=1)
    db.commit()
    db.expunge(asset)
    db.expunge(version)
    return ref, version_ref


def add_search(
    db,
    brand_id: uuid.UUID,
    *,
    day: date,
    clicks: int,
    impressions: int,
    position: float,
    page: str = "",
    query: str = "",
    device: str = "",
    country: str = "",
    search_type: str = "",
):
    db.add(SearchPerformanceDaily(
        brand_id=brand_id,
        connection_id=None,
        date=day,
        query=query,
        page=page,
        device=device,
        country=country,
        search_type=search_type,
        clicks=clicks,
        impressions=impressions,
        ctr=(clicks / impressions) if impressions else 0,
        average_position=position,
        source="google_search_console",
        synced_at=datetime.now(timezone.utc),
    ))


def add_web(
    db,
    brand_id: uuid.UUID,
    *,
    day: date,
    page_path: str,
    sessions: int,
    engaged: int,
    page_views: int,
):
    db.add(WebAnalyticsDaily(
        brand_id=brand_id,
        connection_id=None,
        date=day,
        page_path=page_path,
        source="",
        medium="",
        device_category="",
        country="",
        sessions=sessions,
        total_users=sessions,
        new_users=max(1, sessions // 2),
        engaged_sessions=engaged,
        engagement_rate=(engaged / sessions) if sessions else 0,
        conversions=0,
        event_count=0,
        page_views=page_views,
        provider="google_analytics_4",
        synced_at=datetime.now(timezone.utc),
    ))


def seed_search_data(brand_id: uuid.UUID, *, page_a: str, page_b: str, other: str):
    """构造真实可解释的数据：品牌 CTR 10%，/a 明显偏低且有下降趋势。"""
    with SessionLocal() as db:
        add_search(db, brand_id, day=END, clicks=100, impressions=1000, position=5.0,
                   search_type="web")
        add_search(db, brand_id, day=END, clicks=20, impressions=500, position=6.5, page=page_a)
        add_search(db, brand_id, day=END, clicks=5, impressions=400, position=20.0, page=page_b)
        add_search(db, brand_id, day=END, clicks=10, impressions=200, position=9.0, page=other)
        add_search(db, brand_id, day=END, clicks=3, impressions=100, position=8.0,
                   page=page_a, query="geo 优化 方法")
        # 下降对比：上期点击 60，近期点击合计 30（含主行 20）
        add_search(db, brand_id, day=END - timedelta(days=20), clicks=60, impressions=1200,
                   position=5.0, page=page_a)
        add_search(db, brand_id, day=END - timedelta(days=7), clicks=10, impressions=600,
                   position=5.0, page=page_a)
        db.commit()


def add_connection(brand_id: uuid.UUID, provider: str = "google_search_console") -> uuid.UUID:
    with SessionLocal() as db:
        row = AnalyticsConnection(
            brand_id=brand_id,
            provider=provider,
            property_id="https://example.com/" if provider == "google_search_console" else "123456789",
            property_name="测试属性",
            connection_status="connected",
            encrypted_credentials="aes256gcm.fake",
            created_by="p4m13-test",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def add_mapping(brand_id: uuid.UUID, asset_id: uuid.UUID, url: str) -> uuid.UUID:
    from app.analytics.url_utils import normalize_url
    with SessionLocal() as db:
        row = AnalyticsPageMapping(
            brand_id=brand_id,
            content_asset_id=asset_id,
            url=url,
            normalized_url=normalize_url(url),
            match_source="manual",
            match_status="confirmed",
            created_by="p4m13-test",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def scan(client: TestClient, auth: dict, brand_id: uuid.UUID, **extra):
    payload = {
        "brand_id": str(brand_id),
        "date_from": START.isoformat(),
        "date_to": END.isoformat(),
    }
    payload.update(extra)
    return client.post("/api/v1/seo-optimization/opportunities/scan", headers=auth, json=payload)


def tasks_of(client: TestClient, auth: dict, brand_id: uuid.UUID, **params):
    query = {"brand_id": str(brand_id)}
    query.update(params)
    return client.get("/api/v1/seo-optimization/tasks", headers=auth, params=query)


def setup_brand_with_evidence(client: TestClient, env, name: str):
    """创建品牌 + 内容 + 页面关联 + 真实搜索数据，并完成一次扫描。"""
    auth, user_id = register(client, env, name)
    brand = create_brand(client, env, auth, f"{name}品牌")
    page_a = "https://example.com/a"
    page_b = "https://example.com/b"
    other = "https://example.com/other"
    with SessionLocal() as db:
        asset, version = make_asset(db, brand)
        asset_b, version_b = make_asset(db, brand, title="另一篇内容", body="另一篇正文")
    add_connection(brand)
    add_mapping(brand, asset.id, page_a)
    add_mapping(brand, asset_b.id, page_b)
    seed_search_data(brand, page_a=page_a, page_b=page_b, other=other)
    resp = scan(client, auth, brand)
    assert_status(resp, 200)
    return {
        "auth": auth,
        "user_id": user_id,
        "brand": brand,
        "asset": asset,
        "version": version,
        "asset_b": asset_b,
        "scan": resp.json(),
    }


def test_scan_identifies_all_opportunity_types_with_real_evidence(client: TestClient, env):
    ctx = setup_brand_with_evidence(client, env, "机会识别")
    scan_payload = ctx["scan"]
    assert scan_payload["data_state"] == "ok"
    assert scan_payload["unmatched_page_count"] == 1
    assert scan_payload["created"] == 6
    for code in ("low_ctr", "ranking_opportunity", "content_gap", "geo_coverage_gap", "performance_decline"):
        assert scan_payload["counts_by_type"].get(code, 0) >= 1
    assert scan_payload["counts_by_type"]["low_ctr"] == 2
    assert scan_payload["counts_by_type"]["ranking_opportunity"] >= 1
    assert scan_payload["counts_by_type"]["content_gap"] == 1
    assert scan_payload["counts_by_type"]["geo_coverage_gap"] == 1
    assert scan_payload["counts_by_type"]["performance_decline"] == 1

    listing = tasks_of(client, ctx["auth"], ctx["brand"])
    assert_status(listing, 200)
    body = listing.json()
    assert body["total"] == 6
    low_ctr = next(item for item in body["items"] if item["opportunity_type"] == "low_ctr")
    assert low_ctr["evidence_snapshot"]["page_url"] == "https://example.com/a"
    # 窗口内该页面真实合计：20 + 60 + 10 = 90 次点击、2300 次曝光
    assert low_ctr["evidence_snapshot"]["clicks"] == 90
    assert low_ctr["evidence_snapshot"]["impressions"] == 2300
    assert low_ctr["baseline_metrics"]["brand_ctr"] == pytest.approx(0.1)
    assert low_ctr["score_breakdown"]["components"]
    assert low_ctr["priority"] in ("high", "medium", "low")
    assert low_ctr["unverified_flags"]
    assert "title" not in (low_ctr["evidence_snapshot"].get("reason") or "")

    # 未匹配页面不生成任务
    assert not any(item["evidence_snapshot"].get("page_url") == "https://example.com/other"
                   for item in body["items"])

    # 重复扫描不产生重复待办
    second = scan(client, ctx["auth"], ctx["brand"])
    assert second.json()["created"] == 0
    assert second.json()["skipped_duplicate"] == 6
    assert tasks_of(client, ctx["auth"], ctx["brand"]).json()["total"] == 6


def test_no_data_source_returns_insufficient_data_without_fake_scores(client: TestClient, env):
    auth, _ = register(client, env, "无数据")
    brand = create_brand(client, env, auth, "无数据品牌")
    with SessionLocal() as db:
        asset, _ = make_asset(db, brand)

    opportunities = client.get("/api/v1/seo-optimization/opportunities", headers=auth,
                               params={"brand_id": str(brand)})
    assert_status(opportunities, 200)
    assert opportunities.json()["data_state"] == "not_connected"
    assert opportunities.json()["items"] == []
    assert opportunities.json()["insufficient_data"] is True

    result = scan(client, auth, brand)
    assert_status(result, 200)
    assert result.json()["created"] == 0
    assert result.json()["insufficient_data"] is True
    with SessionLocal() as db:
        assert db.scalar(
            select(text("count(*)")).select_from(SEOOptimizationTask)
            .where(SEOOptimizationTask.brand_id == brand)
        ) == 0

    # 没有证据时手工创建任务也必须拒绝
    rejected = client.post("/api/v1/seo-optimization/tasks", headers=auth, json={
        "brand_id": str(brand), "content_asset_id": str(asset.id),
        "opportunity_type": "low_ctr",
    })
    assert_status(rejected, 422)
    assert rejected.json()["code"] == "NO_EVIDENCE"


def test_evidence_snapshot_is_frozen_after_later_sync(client: TestClient, env):
    ctx = setup_brand_with_evidence(client, env, "证据冻结")
    listing = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="low_ctr").json()
    task = listing["items"][0]
    before = task["evidence_snapshot"]

    with SessionLocal() as db:
        add_search(db, ctx["brand"], day=END, clicks=999, impressions=9999, position=1.0,
                   page="https://example.com/a")
        db.commit()

    detail = client.get(f"/api/v1/seo-optimization/tasks/{task['id']}", headers=ctx["auth"])
    assert_status(detail, 200)
    assert detail.json()["evidence_snapshot"] == before


def test_generate_success_sets_structured_suggestion(client: TestClient, env, monkeypatch):
    ctx = setup_brand_with_evidence(client, env, "生成成功")
    task = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="low_ctr").json()["items"][0]

    class FakeLLM:
        def is_configured(self):
            return True

        def complete(self, messages, **kwargs):
            assert "不得声称已知任何 AI 搜索引擎的引用率" in messages[0].content
            return LLMResult(
                content=(
                    '{"title":"GEO 优化完整指南","keywords":["geo 优化","内容结构"],'
                    '"outline":["问题","方法","常见问答"],'
                    '"body":"## 问题\\n正文改写\\n## 方法\\n步骤\\n",'
                    '"geo_suggestions":[{"type":"faq","suggestion":"补充 3 条FAQ"}],'
                    '"unverified_flags":["需要补充真实的客户案例"]}'
                ),
                model="fake-model",
                usage={"total_tokens": 100},
            )

    monkeypatch.setattr(generator, "get_llm", lambda: FakeLLM())
    resp = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/generate", headers=ctx["auth"])
    assert_status(resp, 200)
    body = resp.json()
    assert body["suggested_title"] == "GEO 优化完整指南"
    assert body["suggested_keywords"] == ["geo 优化", "内容结构"]
    assert body["suggested_outline"] == ["问题", "方法", "常见问答"]
    assert "正文改写" in body["suggested_body"]
    assert body["geo_suggestions"][0]["type"] == "faq"
    assert any("必须人工核实" in flag for flag in body["unverified_flags"])
    assert "需要补充真实的客户案例" in body["unverified_flags"]
    assert body["ai_generation_meta"]["model"] == "fake-model"
    assert body["ai_generation_meta"]["error_code"] is None


def test_generate_failures_are_explicit_and_do_not_fake_content(client: TestClient, env, monkeypatch):
    ctx = setup_brand_with_evidence(client, env, "生成失败")
    task = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="low_ctr").json()["items"][0]

    class NotConfigured:
        def is_configured(self):
            return False

        def complete(self, messages, **kwargs):  # pragma: no cover
            raise AssertionError("未配置时不应调用模型")

    monkeypatch.setattr(generator, "get_llm", lambda: NotConfigured())
    resp = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/generate", headers=ctx["auth"])
    assert_status(resp, 502)
    assert resp.json()["code"] == "AI_NOT_CONFIGURED"

    detail = client.get(f"/api/v1/seo-optimization/tasks/{task['id']}", headers=ctx["auth"]).json()
    assert detail["suggested_title"] is None
    assert detail["suggested_body"] is None
    assert detail["ai_generation_meta"]["error_code"] == "AI_NOT_CONFIGURED"

    class BrokenJSON:
        def is_configured(self):
            return True

        def complete(self, messages, **kwargs):
            return LLMResult(content="这不是 JSON", model="fake", usage={}, error=None)

    monkeypatch.setattr(generator, "get_llm", lambda: BrokenJSON())
    resp2 = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/generate", headers=ctx["auth"])
    assert_status(resp2, 502)
    assert resp2.json()["code"] == "AI_INVALID_RESPONSE"
    detail2 = client.get(f"/api/v1/seo-optimization/tasks/{task['id']}", headers=ctx["auth"]).json()
    assert detail2["suggested_body"] is None


def test_state_machine_and_permissions(client: TestClient, env, monkeypatch):
    ctx = setup_brand_with_evidence(client, env, "状态机")
    task = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="low_ctr").json()["items"][0]

    # 未提交直接批准 → 非法迁移
    illegal = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/approve", headers=ctx["auth"])
    assert_status(illegal, 409)
    assert illegal.json()["code"] == "INVALID_TRANSITION"

    assert_status(client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/submit",
                              headers=ctx["auth"]), 200)

    # 编辑建议
    patched = client.patch(f"/api/v1/seo-optimization/tasks/{task['id']}", headers=ctx["auth"], json={
        "suggested_title": "人工确认后的标题",
        "suggested_body": "人工确认后的正文内容，保留原有事实。",
        "suggested_outline": ["背景", "方法"],
        "suggested_keywords": ["geo 优化"],
    })
    assert_status(patched, 200)
    assert patched.json()["suggested_title"] == "人工确认后的标题"

    # 重复批准幂等
    first = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/approve", headers=ctx["auth"])
    assert_status(first, 200)
    second = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/approve", headers=ctx["auth"])
    assert_status(second, 200)
    assert second.json()["task_status"] == "approved"
    assert second.json()["approved_at"] == first.json()["approved_at"]

    history = client.get(f"/api/v1/seo-optimization/tasks/{task['id']}/history", headers=ctx["auth"])
    assert_status(history, 200)
    actions = [item["action"] for item in history.json()]
    assert "created" in actions and "submit" in actions and "approve" in actions

    # 只读角色不能审批
    with SessionLocal() as db:
        for model in (TeamMember, UserOrgMember):
            member = db.query(model).filter(model.user_id == uuid.UUID(ctx["user_id"])).first()
            if member:
                member.role_code = "viewer"
        db.commit()
    denied = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/approve", headers=ctx["auth"])
    assert_status(denied, 403)


def test_reject_requires_reason_and_allows_resubmit(client: TestClient, env):
    ctx = setup_brand_with_evidence(client, env, "驳回")
    task = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="low_ctr").json()["items"][0]
    assert_status(client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/submit",
                              headers=ctx["auth"]), 200)

    empty = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/reject",
                        headers=ctx["auth"], json={"reason": ""})
    assert empty.status_code in (422, 400)

    rejected = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/reject",
                           headers=ctx["auth"], json={"reason": "证据不足，先补充数据"})
    assert_status(rejected, 200)
    assert rejected.json()["task_status"] == "rejected"
    assert rejected.json()["review_note"] == "证据不足，先补充数据"

    resubmit = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/submit",
                           headers=ctx["auth"])
    assert_status(resubmit, 200)
    assert resubmit.json()["task_status"] == "pending_review"


def _approve_with_suggestion(client: TestClient, ctx, task_id: str) -> dict:
    client.patch(f"/api/v1/seo-optimization/tasks/{task_id}", headers=ctx["auth"], json={
        "suggested_title": "优化后的 GEO 指南",
        "suggested_body": "本文介绍品牌增长与 GEO 优化的基本方法，并补充了真实可核实的信息。",
        "suggested_outline": ["背景", "方法", "问答"],
        "suggested_keywords": ["geo 优化"],
    })
    client.post(f"/api/v1/seo-optimization/tasks/{task_id}/submit", headers=ctx["auth"])
    approved = client.post(f"/api/v1/seo-optimization/tasks/{task_id}/approve", headers=ctx["auth"])
    assert_status(approved, 200)
    return approved.json()


def test_create_version_preserves_history_and_returns_to_review(client: TestClient, env):
    ctx = setup_brand_with_evidence(client, env, "创建版本")
    task = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="low_ctr").json()["items"][0]
    _approve_with_suggestion(client, ctx, task["id"])

    with SessionLocal() as db:
        before_versions = db.scalars(
            select(ContentVersion).where(ContentVersion.asset_id == ctx["asset"].id)
        ).all()
        before_snapshot = {row.version: (row.title, row.body) for row in before_versions}

    created = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/create-version",
                          headers=ctx["auth"])
    assert_status(created, 200)
    body = created.json()
    assert body["task_status"] == "version_created"
    assert body["resulting_version"] == 2
    assert body["resulting_content_version_id"]
    assert body["baseline_version"] == 1

    with SessionLocal() as db:
        asset = db.get(ContentAsset, ctx["asset"].id)
        assert asset.current_version == 2
        assert asset.status == "draft"  # 必须重新走审核
        assert asset.title == "优化后的 GEO 指南"
        versions = db.scalars(
            select(ContentVersion).where(ContentVersion.asset_id == asset.id)
        ).all()
        # 历史版本原样保留，新版本追加
        for version, (title, content) in before_snapshot.items():
            row = next(item for item in versions if item.version == version)
            assert row.title == title
            assert row.body == content
        new_row = next(item for item in versions if item.version == 2)
        assert new_row.status == "draft"
        assert new_row.title == "优化后的 GEO 指南"

    # 重复创建幂等
    again = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/create-version",
                        headers=ctx["auth"])
    assert_status(again, 200)
    assert again.json()["resulting_version"] == 2
    with SessionLocal() as db:
        count = db.scalar(
            select(text("count(*)")).select_from(ContentVersion)
            .where(ContentVersion.asset_id == ctx["asset"].id)
        )
        assert count == 2

    diff = client.get(f"/api/v1/seo-optimization/tasks/{task['id']}/versions/diff", headers=ctx["auth"])
    assert_status(diff, 200)
    assert diff.json()["baseline"]["version"] == 1
    assert diff.json()["resulting"]["version"] == 2
    assert diff.json()["changed"]["title"] is True

    # 新版本必须进入既有审核状态机：未审核通过不能排期
    schedule_blocked = client.post("/api/v1/content/calendar", headers=ctx["auth"], json={
        "content_asset_id": str(ctx["asset"].id),
        "content_version": 2,
        "platform": "小红书",
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
        "timezone": "UTC",
        "publish_mode": "manual",
    })
    assert schedule_blocked.status_code == 409

    assert_status(client.post(f"/api/v1/content/assets/{ctx['asset'].id}/submit",
                              headers=ctx["auth"]), 200)
    assert_status(client.post(f"/api/v1/content/assets/{ctx['asset'].id}/approve",
                              headers=ctx["auth"], json={"note": "人工复核通过"}), 200)
    with SessionLocal() as db:
        asset = db.get(ContentAsset, ctx["asset"].id)
        assert asset.status == "approved"

    synced = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/sync", headers=ctx["auth"])
    assert_status(synced, 200)
    assert synced.json()["task_status"] == "content_review"


def test_create_version_requires_changes_and_sources(client: TestClient, env):
    ctx = setup_brand_with_evidence(client, env, "版本前置")
    task = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="low_ctr").json()["items"][0]

    not_approved = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/create-version",
                               headers=ctx["auth"])
    assert_status(not_approved, 409)
    assert not_approved.json()["code"] == "INVALID_TRANSITION"

    client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/submit", headers=ctx["auth"])
    client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/approve", headers=ctx["auth"])
    no_changes = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/create-version",
                             headers=ctx["auth"])
    assert_status(no_changes, 409)
    assert no_changes.json()["code"] == "NO_CHANGES"

    client.patch(f"/api/v1/seo-optimization/tasks/{task['id']}", headers=ctx["auth"], json={
        "suggested_title": "新标题",
    })
    with SessionLocal() as db:
        asset = db.get(ContentAsset, ctx["asset"].id)
        asset.generation_meta = {"sources": []}
        db.commit()
    no_sources = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/create-version",
                             headers=ctx["auth"])
    assert_status(no_sources, 422)
    assert no_sources.json()["code"] == "NO_SOURCES"
    with SessionLocal() as db:
        asset = db.get(ContentAsset, ctx["asset"].id)
        assert asset.current_version == 1  # 失败不得产生版本
        task_row = db.get(SEOOptimizationTask, uuid.UUID(task["id"]))
        assert task_row.task_status == "approved"


def test_cross_brand_isolation(client: TestClient, env):
    ctx = setup_brand_with_evidence(client, env, "隔离A")
    other_auth, _ = register(client, env, "隔离B")
    other_brand = create_brand(client, env, other_auth, "隔离B品牌")
    task = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="low_ctr").json()["items"][0]

    assert_status(client.get(f"/api/v1/seo-optimization/tasks/{task['id']}",
                             headers=other_auth), 404)
    assert_status(client.patch(f"/api/v1/seo-optimization/tasks/{task['id']}",
                               headers=other_auth, json={"suggested_title": "跨品牌"}),
                  404)
    assert_status(client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/submit",
                              headers=other_auth), 404)
    assert_status(client.get("/api/v1/seo-optimization/tasks", headers=other_auth,
                             params={"brand_id": str(ctx["brand"])}), 403)
    own = client.get("/api/v1/seo-optimization/tasks", headers=other_auth,
                     params={"brand_id": str(other_brand)})
    assert_status(own, 200)
    assert own.json()["total"] == 0


def test_task_filters_and_pagination(client: TestClient, env):
    ctx = setup_brand_with_evidence(client, env, "筛选")
    high = tasks_of(client, ctx["auth"], ctx["brand"], priority="high")
    assert_status(high, 200)
    assert all(item["priority"] == "high" for item in high.json()["items"])

    low_ctr = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="low_ctr")
    assert low_ctr.json()["total"] == 2

    by_status = tasks_of(client, ctx["auth"], ctx["brand"], task_status="suggested")
    assert by_status.json()["total"] == 6

    by_keyword = tasks_of(client, ctx["auth"], ctx["brand"], keyword="增长白皮书")
    assert by_keyword.json()["total"] >= 1

    paged = tasks_of(client, ctx["auth"], ctx["brand"], page=2, page_size=2)
    assert paged.json()["page"] == 2
    assert paged.json()["page_size"] == 2
    assert len(paged.json()["items"]) == 2

    overview = client.get("/api/v1/seo-optimization/overview", headers=ctx["auth"],
                          params={"brand_id": str(ctx["brand"])})
    assert_status(overview, 200)
    assert overview.json()["task_counts"]["total"] == 6
    assert overview.json()["unmatched_page_count"] == 1

    rules = client.get("/api/v1/seo-optimization/rules", headers=ctx["auth"])
    assert_status(rules, 200)
    assert any(item["key"] == "min_impressions" for item in rules.json()["rules"])


def test_performance_tracking_uses_confirmed_urls_and_publish_date(client: TestClient, env):
    ctx = setup_brand_with_evidence(client, env, "效果追踪")
    task = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="low_ctr").json()["items"][0]
    _approve_with_suggestion(client, ctx, task["id"])
    created = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/create-version",
                          headers=ctx["auth"])
    assert_status(created, 200)

    with SessionLocal() as db:
        task_row = db.get(SEOOptimizationTask, uuid.UUID(task["id"]))
        task_row.version_created_at = datetime.now(timezone.utc) - timedelta(days=10)
        db.commit()

    not_published = client.get(f"/api/v1/seo-optimization/tasks/{task['id']}/performance",
                               headers=ctx["auth"])
    assert_status(not_published, 200)
    assert not_published.json()["data_state"] == "not_published"
    assert not_published.json()["post"] is None
    assert not_published.json()["versions"]["published_at"] is None

    published_day = TODAY - timedelta(days=8)
    with SessionLocal() as db:
        db.add(PublishingRecord(
            brand_id=ctx["brand"],
            content_asset_id=ctx["asset"].id,
            content_version_id=task["resulting_content_version_id"],
            platform="wordpress",
            publish_mode="publish",
            external_url="https://example.com/a",
            publish_status="published",
            idempotency_key=f"p4m13-{uuid.uuid4().hex}",
            created_by="p4m13-test",
            published_at=datetime.combine(published_day, datetime.min.time(), tzinfo=timezone.utc),
        ))
        # 基线窗口（发布前）与观察窗口（发布后）的真实数据
        add_search(db, ctx["brand"], day=TODAY - timedelta(days=20), clicks=20, impressions=200,
                   position=8.0, page="https://example.com/a")
        add_search(db, ctx["brand"], day=TODAY - timedelta(days=5), clicks=30, impressions=300,
                   position=4.0, page="https://example.com/a")
        add_web(db, ctx["brand"], day=TODAY - timedelta(days=20), page_path="/a", sessions=10,
                engaged=4, page_views=20)
        add_web(db, ctx["brand"], day=TODAY - timedelta(days=5), page_path="/a", sessions=20,
                engaged=12, page_views=40)
        db.commit()

    perf = client.get(f"/api/v1/seo-optimization/tasks/{task['id']}/performance",
                      headers=ctx["auth"])
    assert_status(perf, 200)
    data = perf.json()
    assert data["data_state"] == "ok"
    assert data["versions"]["published_at"] is not None
    # 基线窗口包含测试写入的 60 + 20 + 10 次点击；观察窗口为 30 + 之前已有的 20 = 50 次
    assert data["baseline"]["search"]["clicks"] == 90
    assert data["post"]["search"]["clicks"] == 50
    assert data["changes"]["clicks"]["rate"] == pytest.approx((50 - 90) / 90)
    assert data["baseline"]["web"]["sessions"] == 10
    assert data["post"]["web"]["sessions"] == 20
    assert any("不代表因果效果" in item for item in data["caveats"])
    assert data["urls"] == ["https://example.com/a"]

    asset_view = client.get("/api/v1/seo-optimization/performance", headers=ctx["auth"],
                            params={"brand_id": str(ctx["brand"]),
                                    "content_asset_id": str(ctx["asset"].id)})
    assert_status(asset_view, 200)
    assert asset_view.json()["versions"][0]["resulting_version"] == 2


def test_performance_missing_data_is_null_not_zero(client: TestClient, env):
    auth, _ = register(client, env, "缺失数据")
    brand = create_brand(client, env, auth, "缺失数据品牌")
    url = "https://example.com/fresh"
    with SessionLocal() as db:
        asset, _version = make_asset(db, brand, title="新页面内容")
    add_connection(brand)
    add_mapping(brand, asset.id, url)
    with SessionLocal() as db:
        # 证据只落在基线窗口（今天-20），观察窗口没有任何行
        add_search(db, brand, day=TODAY - timedelta(days=20), clicks=100, impressions=1000,
                   position=5.0, search_type="web")
        add_search(db, brand, day=TODAY - timedelta(days=20), clicks=5, impressions=400,
                   position=12.0, page=url)
        db.commit()
    seeded = scan(client, auth, brand)
    assert_status(seeded, 200)
    assert seeded.json()["created"] >= 1
    task = tasks_of(client, auth, brand, opportunity_type="low_ctr").json()["items"][0]
    _approve_with_suggestion(client, {"auth": auth}, task["id"])
    client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/create-version", headers=auth)

    with SessionLocal() as db:
        task_row = db.get(SEOOptimizationTask, uuid.UUID(task["id"]))
        task_row.version_created_at = datetime.now(timezone.utc) - timedelta(days=10)
        db.add(PublishingRecord(
            brand_id=brand,
            content_asset_id=asset.id,
            content_version_id=task_row.resulting_content_version_id,
            platform="wordpress",
            publish_mode="publish",
            external_url=url,
            publish_status="published",
            idempotency_key=f"p4m13-{uuid.uuid4().hex}",
            created_by="p4m13-test",
            published_at=datetime.now(timezone.utc) - timedelta(days=8),
        ))
        db.commit()

    perf = client.get(f"/api/v1/seo-optimization/tasks/{task['id']}/performance", headers=auth)
    assert_status(perf, 200)
    data = perf.json()
    assert data["baseline"]["search"]["clicks"] == 5
    assert data["post"]["search"]["clicks"] is None
    assert data["post"]["search"]["data_state"] == "no_data"
    assert data["changes"]["clicks"]["rate"] is None
    # 只连接了 Search Console，GA4 未连接时整体状态为 not_connected 也是真实状态
    assert data["data_state"] in ("partial", "no_data", "not_connected")
    assert data["post"]["web"]["data_state"] == "not_connected"


def test_close_task_and_history(client: TestClient, env):
    ctx = setup_brand_with_evidence(client, env, "关闭")
    task = tasks_of(client, ctx["auth"], ctx["brand"], opportunity_type="content_gap").json()["items"][0]
    closed = client.post(f"/api/v1/seo-optimization/tasks/{task['id']}/close", headers=ctx["auth"],
                         json={"reason": "主题不符合当前内容规划"})
    assert_status(closed, 200)
    assert closed.json()["task_status"] == "closed"

    # 关闭后允许重新扫描产生新任务（部分唯一索引只约束未完成任务）
    again = scan(client, ctx["auth"], ctx["brand"])
    assert_status(again, 200)
    assert again.json()["created"] >= 1


def test_existing_modules_regression(client: TestClient, env):
    """M08~M12 核心链路回归：内容版本、平台适配、日历、活动、分析仍可用。"""
    auth, _ = register(client, env, "回归")
    brand = create_brand(client, env, auth, "回归品牌")
    with SessionLocal() as db:
        asset, _version = make_asset(db, brand, status="approved", title="回归内容")
    add_connection(brand)

    versions = client.get(f"/api/v1/content/assets/{asset.id}/versions", headers=auth)
    assert_status(versions, 200)

    variants = client.get(f"/api/v1/content/platform-adaptation/assets/{asset.id}/variants",
                          headers=auth)
    assert_status(variants, 200)

    schedule = client.post("/api/v1/content/calendar", headers=auth, json={
        "content_asset_id": str(asset.id),
        "content_version": 1,
        "platform": "小红书",
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        "timezone": "UTC",
        "publish_mode": "manual",
    })
    assert_status(schedule, 200)

    campaign = client.post("/api/v1/campaigns", headers=auth, json={
        "brand_id": str(brand),
        "name": "回归活动",
        "start_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        "status": "planned",
    })
    assert_status(campaign, 201)

    analytics = client.get("/api/v1/analytics/search-performance", headers=auth,
                           params={"brand_id": str(brand)})
    assert_status(analytics, 200)
    assert analytics.json()["data_state"] in ("ok", "no_data", "not_connected")

    scan_result = client.get("/api/v1/seo-optimization/opportunities", headers=auth,
                             params={"brand_id": str(brand)})
    assert_status(scan_result, 200)
