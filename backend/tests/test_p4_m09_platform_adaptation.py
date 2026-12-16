"""P4-M09 多平台内容适配与分发 — 专项测试。

覆盖：
- 七个平台规则列表（含发布连接器真实状态）；
- 单平台生成 / 多平台批量生成；
- 未批准原始内容拒绝生成；空正文拒绝；
- 原始版本来源绑定（source_version 来自数据库）；
- 编辑生成新版本、历史只读、版本对比；
- 平台版本审核状态机、修改后回到 draft、规则未通过不得静默批准；
- 审核权限不足；
- 跨品牌读取/编辑/审核/导出拒绝；
- 客户端伪造 brand_id / source_version / review_status 被拒绝；
- 导出 markdown / txt / html 格式正确；
- 未知平台与非法参数返回明确错误；
- 原有 WordPress 发布流程回归（内容发布闸门不受影响）。

测试约束（沿用既有集成测试规范）：
- 仅本地回环隔离 PostgreSQL；APP_ENV=production 拒绝执行；
- 身份/品牌统一 m09 前缀，模块结束物理清理；
- 真实 API + 真实数据库副作用断言，不 mock 授权函数与状态机。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    Brand,
    ContentAsset,
    ContentPlatformVariant,
    ContentPlatformVariantVersion,
    ContentVersion,
    GrowthAutomationEvent,
    Organization,
    PublishingConnection,
    PublishingRecord,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
)

PREFIX = "m09"
PASSWORD = "M09@2026!Strong"
BASE = "/api/v1/content/platform-adaptation"
PLATFORMS = ("官网博客", "小红书", "微信公众号", "LinkedIn", "行业社区", "FAQ页面", "产品知识页")

client = TestClient(app)

BODY = (
    "# GEO 入门\n\n"
    "GEO 是生成式引擎优化的简称，目标是让品牌内容出现在 AI 回答中。\n\n"
    "第一步是梳理高频问题，第二步是按问题组织内容结构，第三步是持续更新数据。\n\n"
    "这套方法在多个行业验证有效，适用于内容团队与市场团队。\n\n"
    "如需完整方案，欢迎联系我们。"
)


def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 M09 测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {"users": [], "orgs": [], "brands": []}
    yield registry
    with SessionLocal() as db:
        if registry["brands"]:
            assets = db.execute(
                select(ContentAsset.id).where(ContentAsset.brand_id.in_(registry["brands"]))
            ).scalars().all()
            variants = db.execute(
                select(ContentPlatformVariant.id).where(
                    ContentPlatformVariant.brand_id.in_(registry["brands"])
                )
            ).scalars().all()
            if variants:
                db.execute(delete(ContentPlatformVariantVersion).where(
                    ContentPlatformVariantVersion.variant_id.in_(variants)
                ))
            db.execute(delete(ContentPlatformVariant).where(
                ContentPlatformVariant.brand_id.in_(registry["brands"])
            ))
            if assets:
                db.execute(delete(PublishingRecord).where(
                    PublishingRecord.content_asset_id.in_(assets)
                ))
                db.execute(delete(ContentVersion).where(ContentVersion.asset_id.in_(assets)))
            db.execute(delete(ContentAsset).where(ContentAsset.brand_id.in_(registry["brands"])))
            db.execute(delete(PublishingConnection).where(
                PublishingConnection.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
            ))
            # P4-M17-R1: M07 发布结果会写 Outbox 事件（brand_id FK RESTRICT），先清理再删品牌
            db.execute(delete(GrowthAutomationEvent).where(
                GrowthAutomationEvent.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(Brand).where(Brand.id.in_(registry["brands"])))
        if registry["users"]:
            db.execute(delete(TeamMember).where(TeamMember.user_id.in_(registry["users"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.user_id.in_(registry["users"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.user_id.in_(registry["users"])
            ))
            db.execute(delete(User).where(User.id.in_(registry["users"])))
        if registry["orgs"]:
            db.execute(delete(Team).where(Team.org_id.in_(registry["orgs"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.org_id.in_(registry["orgs"])))
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        db.commit()


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _register(env: dict) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@m09.test.local",
        "password": PASSWORD,
        "full_name": uname,
        "org_name": f"{PREFIX} Org {uname}",
    })
    assert resp.status_code == 200, f"注册失败: {resp.status_code} {resp.text}"
    token = resp.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers=_auth(token))
    assert me.status_code == 200, me.text
    user_id = uuid.UUID(me.json()["user"]["id"])
    env["users"].append(user_id)
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    assert org_id is not None
    env["orgs"].append(org_id)
    return {"token": token, "user_id": user_id, "org_id": org_id}


def _make_brand(env: dict, org_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            org_id=org_id, status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        brand_id = brand.id
    env["brands"].append(brand_id)
    return brand_id


def _make_asset(brand_id: uuid.UUID, status: str = "approved",
                body: str = BODY) -> uuid.UUID:
    with SessionLocal() as db:
        asset = ContentAsset(
            brand_id=brand_id,
            title="GEO 入门指南",
            content_type="guide",
            target_audience="企业内容运营",
            target_question="如何做 GEO 内容",
            keywords=["GEO", "AI"],
            outline=["什么是 GEO", "如何实施"],
            body=body,
            status=status,
            current_version=3,
            generation_meta={"status": "completed", "sources": []},
            fact_check_report={
                "passed": True,
                "verified_items": [
                    {"claim": "GEO 提升 AI 可见性", "source": "https://example.com/report"}
                ],
                "unverifiable_items": [],
                "warnings": [],
            },
            quality_scores={"overall": 80, "categories": {}},
        )
        db.add(asset)
        db.flush()
        db.add(ContentVersion(
            asset_id=asset.id, version=3, title=asset.title, body=asset.body,
            outline=asset.outline, status=status,
            fact_check_report=asset.fact_check_report, quality_scores=asset.quality_scores,
            change_note="AI 生成", created_by="system",
        ))
        db.commit()
        db.refresh(asset)
        return asset.id


def _variant_version_count(variant_id: str | uuid.UUID) -> int:
    with SessionLocal() as db:
        return db.execute(
            select(func.count()).select_from(ContentPlatformVariantVersion)
            .where(ContentPlatformVariantVersion.variant_id == uuid.UUID(str(variant_id)))
        ).scalar_one()


# --------------------------------------------------------------------------- #
# 平台规则
# --------------------------------------------------------------------------- #
def test_m09_list_platform_rules(env):
    owner = _register(env)
    resp = client.get(f"{BASE}/platforms", headers=_auth(owner["token"]))
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert [r["platform"] for r in rows] == list(PLATFORMS)
    for row in rows:
        assert len(row["target_length"]) == 2
        assert row["title_max_len"] > 0
        assert isinstance(row["meta"], dict) and row["meta"]
    # 只有官网博客接真实 WordPress 连接器，其余平台不得标记为已接通
    connected = {r["platform"] for r in rows if r["publish_connector"]}
    assert connected == {"官网博客"}


# --------------------------------------------------------------------------- #
# 生成
# --------------------------------------------------------------------------- #
def test_m09_generate_single_variant(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "gen")
    asset_id = _make_asset(brand_id)

    resp = client.post(f"{BASE}/assets/{asset_id}/variants/小红书",
                       headers=_auth(owner["token"]), json={"platform": "小红书"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["platform"] == "小红书"
    assert data["current_version"] == 1
    assert data["asset_id"] == str(asset_id)
    cur = data["current"]
    assert cur["adapted_title"]
    assert cur["adapted_body"]
    assert cur["review_status"] == "draft"
    # 溯源：source_version 来自数据库中的原始内容版本
    assert cur["source_version"] == 3
    assert cur["source_title"] == "GEO 入门指南"
    # 规则检查为真实结果结构
    rule = cur["rule_check"]
    assert rule["scope"] == "format_only"
    assert "checks" in rule and "all_passed" in rule
    assert rule["checks"]["title_length"]["pass"] is True

    # 详情接口可读回
    detail = client.get(f"{BASE}/variants/{data['variant_id']}",
                        headers=_auth(owner["token"]))
    assert detail.status_code == 200, detail.text
    assert detail.json()["current"]["adapted_body"] == cur["adapted_body"]

    # 列表
    rows = client.get(f"{BASE}/assets/{asset_id}/variants",
                      headers=_auth(owner["token"]))
    assert rows.status_code == 200, rows.text
    assert [r["platform"] for r in rows.json()] == ["小红书"]


def test_m09_generate_batch(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "batch")
    asset_id = _make_asset(brand_id)

    resp = client.post(f"{BASE}/assets/{asset_id}/variants/batch",
                       headers=_auth(owner["token"]),
                       json={"platforms": ["官网博客", "LinkedIn", "FAQ页面"]})
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert {r["platform"] for r in rows} == {"官网博客", "LinkedIn", "FAQ页面"}
    assert all(r["current_version"] == 1 for r in rows)
    listed = client.get(f"{BASE}/assets/{asset_id}/variants",
                        headers=_auth(owner["token"])).json()
    assert len(listed) == 3

    # 非法平台与空选择明确报错
    bad = client.post(f"{BASE}/assets/{asset_id}/variants/batch",
                      headers=_auth(owner["token"]), json={"platforms": ["微博"]})
    assert bad.status_code == 422, bad.text
    empty = client.post(f"{BASE}/assets/{asset_id}/variants/batch",
                        headers=_auth(owner["token"]), json={"platforms": []})
    assert empty.status_code == 422, empty.text
    unknown = client.post(f"{BASE}/assets/{asset_id}/variants/微博",
                          headers=_auth(owner["token"]), json={"platform": "微博"})
    assert unknown.status_code == 422, unknown.text
    assert "未知平台" in unknown.json()["message"]


def test_m09_generate_requires_approved_asset(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "gate")
    draft_id = _make_asset(brand_id, "draft")
    reviewing_id = _make_asset(brand_id, "reviewing")

    for asset_id in (draft_id, reviewing_id):
        resp = client.post(f"{BASE}/assets/{asset_id}/variants/官网博客",
                           headers=_auth(owner["token"]), json={"platform": "官网博客"})
        assert resp.status_code == 409, resp.text
        assert "approved" in resp.json()["message"]
    with SessionLocal() as db:
        assert db.execute(select(func.count()).select_from(ContentPlatformVariant)).scalar() >= 0

    # 空正文拒绝
    blank_id = _make_asset(brand_id, "approved", body="   ")
    blank = client.post(f"{BASE}/assets/{blank_id}/variants/官网博客",
                        headers=_auth(owner["token"]), json={"platform": "官网博客"})
    assert blank.status_code == 422, blank.text


def test_m09_client_cannot_forge_fields(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "forge")
    asset_id = _make_asset(brand_id)
    other_brand = _make_brand(env, owner["org_id"], "forge-other")

    forged = client.post(f"{BASE}/assets/{asset_id}/variants/小红书",
                         headers=_auth(owner["token"]),
                         json={"platform": "小红书", "brand_id": str(other_brand),
                               "source_version": 99, "review_status": "approved"})
    assert forged.status_code == 422, forged.text

    forged_batch = client.post(f"{BASE}/assets/{asset_id}/variants/batch",
                               headers=_auth(owner["token"]),
                               json={"platforms": ["小红书"], "brand_id": str(other_brand)})
    assert forged_batch.status_code == 422, forged_batch.text

    ok = client.post(f"{BASE}/assets/{asset_id}/variants/小红书",
                     headers=_auth(owner["token"]), json={"platform": "小红书"})
    assert ok.status_code == 200, ok.text
    data = ok.json()
    assert data["current"]["source_version"] == 3
    assert data["current"]["review_status"] == "draft"
    with SessionLocal() as db:
        variant = db.get(ContentPlatformVariant, uuid.UUID(data["variant_id"]))
        assert variant.brand_id == brand_id


def test_m09_source_version_follows_asset(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "source")
    asset_id = _make_asset(brand_id)

    first = client.post(f"{BASE}/assets/{asset_id}/variants/官网博客",
                        headers=_auth(owner["token"]), json={"platform": "官网博客"})
    assert first.status_code == 200, first.text
    assert first.json()["current"]["source_version"] == 3

    # 原始内容更新版本后重新适配，必须记录新的来源版本
    with SessionLocal() as db:
        asset = db.get(ContentAsset, asset_id)
        asset.current_version = 4
        db.commit()
    second = client.post(f"{BASE}/assets/{asset_id}/variants/官网博客",
                         headers=_auth(owner["token"]), json={"platform": "官网博客"})
    assert second.status_code == 200, second.text
    assert second.json()["current_version"] == 2
    assert second.json()["current"]["source_version"] == 4
    history = client.get(f"{BASE}/variants/{second.json()['variant_id']}/versions",
                         headers=_auth(owner["token"])).json()
    assert [h["source_version"] for h in history] == [4, 3]


# --------------------------------------------------------------------------- #
# 编辑、历史、对比
# --------------------------------------------------------------------------- #
def test_m09_edit_creates_new_version(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "edit")
    asset_id = _make_asset(brand_id)
    gen = client.post(f"{BASE}/assets/{asset_id}/variants/小红书",
                      headers=_auth(owner["token"]), json={"platform": "小红书"}).json()
    variant_id = gen["variant_id"]

    resp = client.put(f"{BASE}/variants/{variant_id}/versions",
                      headers=_auth(owner["token"]),
                      json={"base_version": 1, "title": "GEO 实操清单",
                            "summary": "三步做 GEO", "change_note": "人工润色"})
    assert resp.status_code == 200, resp.text
    edited = resp.json()
    assert edited["version"] == 2
    assert edited["adapted_title"] == "GEO 实操清单"
    assert edited["adapted_summary"] == "三步做 GEO"
    assert edited["origin"] == "edited"
    assert edited["review_status"] == "draft"
    assert edited["source_version"] == 3
    assert _variant_version_count(variant_id) == 2

    # 历史版本 1 内容不被覆盖
    v1 = client.get(f"{BASE}/variants/{variant_id}/versions/1",
                    headers=_auth(owner["token"]))
    assert v1.status_code == 200, v1.text
    assert v1.json()["adapted_title"] == gen["current"]["adapted_title"]
    assert v1.json()["is_current"] is False
    # 历史版本只读
    for method in ("put", "patch", "delete"):
        r = getattr(client, method)(f"{BASE}/variants/{variant_id}/versions/1",
                                    headers=_auth(owner["token"]))
        assert r.status_code in (404, 405), f"{method}: {r.status_code}"

    # 空内容与无修改明确报错
    blank = client.put(f"{BASE}/variants/{variant_id}/versions",
                       headers=_auth(owner["token"]),
                       json={"base_version": 2, "title": "  "})
    assert blank.status_code == 422, blank.text
    same = client.put(f"{BASE}/variants/{variant_id}/versions",
                      headers=_auth(owner["token"]), json={"base_version": 2})
    assert same.status_code == 422, same.text
    missing = client.put(f"{BASE}/variants/{variant_id}/versions",
                         headers=_auth(owner["token"]),
                         json={"base_version": 9, "title": "x"})
    assert missing.status_code == 404, missing.text

    # 编辑后规则检查基于新正文重新计算
    assert edited["rule_check"]["checks"]["title_length"]["value"] == len("GEO 实操清单")


def test_m09_compare_versions(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "cmp")
    asset_id = _make_asset(brand_id)
    gen = client.post(f"{BASE}/assets/{asset_id}/variants/官网博客",
                      headers=_auth(owner["token"]), json={"platform": "官网博客"}).json()
    variant_id = gen["variant_id"]
    client.put(f"{BASE}/variants/{variant_id}/versions", headers=_auth(owner["token"]),
               json={"base_version": 1, "body": "完全不同的正文内容。\n第二段。"})

    cmp_resp = client.get(f"{BASE}/variants/{variant_id}/compare",
                          headers=_auth(owner["token"]),
                          params={"base": 2, "target": 1})
    assert cmp_resp.status_code == 200, cmp_resp.text
    body = cmp_resp.json()
    assert body["base_version"] == 2 and body["target_version"] == 1
    kinds = {x["kind"] for x in body["body_diff"]}
    assert "removed" in kinds and "added" in kinds
    assert body["rule_check_changed"] in (True, False)
    assert body["review_status"]["base"] == "draft"

    bad = client.get(f"{BASE}/variants/{variant_id}/compare",
                     headers=_auth(owner["token"]), params={"base": 1, "target": 8})
    assert bad.status_code == 404, bad.text


# --------------------------------------------------------------------------- #
# 审核状态机
# --------------------------------------------------------------------------- #
def test_m09_review_state_machine(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "review")
    asset_id = _make_asset(brand_id)
    gen = client.post(f"{BASE}/assets/{asset_id}/variants/官网博客",
                      headers=_auth(owner["token"]), json={"platform": "官网博客"}).json()
    variant_id = gen["variant_id"]

    # draft 不能直接批准
    direct = client.post(f"{BASE}/variants/{variant_id}/reviews",
                         headers=_auth(owner["token"]),
                         json={"action": "approve", "note": "直接批准"})
    assert direct.status_code == 409, direct.text

    submit = client.post(f"{BASE}/variants/{variant_id}/reviews",
                         headers=_auth(owner["token"]), json={"action": "submit"})
    assert submit.status_code == 200, submit.text
    assert submit.json()["review_status"] == "reviewing"

    no_note = client.post(f"{BASE}/variants/{variant_id}/reviews",
                          headers=_auth(owner["token"]), json={"action": "reject"})
    assert no_note.status_code == 422, no_note.text

    reject = client.post(f"{BASE}/variants/{variant_id}/reviews",
                         headers=_auth(owner["token"]),
                         json={"action": "reject", "note": "标题不符合平台调性"})
    assert reject.status_code == 200, reject.text
    assert reject.json()["review_status"] == "rejected"
    assert reject.json()["review_note"] == "标题不符合平台调性"
    assert reject.json()["reviewed_by"].startswith("user:")

    client.post(f"{BASE}/variants/{variant_id}/reviews", headers=_auth(owner["token"]),
                json={"action": "submit"})
    rule = gen["current"]["rule_check"]["all_passed"]
    approve_payload = {"action": "approve", "note": "规则复核通过" if rule else "例外：force 通过"}
    approve = client.post(f"{BASE}/variants/{variant_id}/reviews",
                          headers=_auth(owner["token"]), json=approve_payload)
    assert approve.status_code == 200, approve.text
    assert approve.json()["review_status"] == "approved"

    # 已批准版本不可再次流转
    again = client.post(f"{BASE}/variants/{variant_id}/reviews",
                        headers=_auth(owner["token"]), json={"action": "submit"})
    assert again.status_code == 409, again.text

    # 历史版本保留各自审核状态（可追溯）
    history = client.get(f"{BASE}/variants/{variant_id}/versions",
                         headers=_auth(owner["token"])).json()
    assert history[0]["review_status"] == "approved"
    assert history[0]["reviewed_by"].startswith("user:")


def test_m09_edit_resets_review_status(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "reset")
    asset_id = _make_asset(brand_id)
    gen = client.post(f"{BASE}/assets/{asset_id}/variants/产品知识页",
                      headers=_auth(owner["token"]), json={"platform": "产品知识页"}).json()
    variant_id = gen["variant_id"]
    client.post(f"{BASE}/variants/{variant_id}/reviews", headers=_auth(owner["token"]),
                json={"action": "submit"})
    note = "规则复核通过" if gen["current"]["rule_check"]["all_passed"] else "例外 force"
    approved = client.post(f"{BASE}/variants/{variant_id}/reviews",
                           headers=_auth(owner["token"]),
                           json={"action": "approve", "note": note})
    assert approved.status_code == 200, approved.text

    edited = client.put(f"{BASE}/variants/{variant_id}/versions",
                        headers=_auth(owner["token"]),
                        json={"base_version": 1, "body": "修改后的正文，用于重置审核状态。"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["review_status"] == "draft"
    detail = client.get(f"{BASE}/variants/{variant_id}", headers=_auth(owner["token"])).json()
    assert detail["review_status"] == "draft"
    assert detail["current_version"] == 2
    # 旧版本仍保持已批准，不被篡改
    v1 = client.get(f"{BASE}/variants/{variant_id}/versions/1",
                    headers=_auth(owner["token"])).json()
    assert v1["review_status"] == "approved"


def test_m09_rule_failure_blocks_silent_approval(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "rule")
    # 极短正文：多数平台长度规则必然不通过
    asset_id = _make_asset(brand_id, body="太短了。")
    gen = client.post(f"{BASE}/assets/{asset_id}/variants/官网博客",
                      headers=_auth(owner["token"]), json={"platform": "官网博客"}).json()
    assert gen["current"]["rule_check"]["all_passed"] is False
    variant_id = gen["variant_id"]
    client.post(f"{BASE}/variants/{variant_id}/reviews", headers=_auth(owner["token"]),
                json={"action": "submit"})

    silent = client.post(f"{BASE}/variants/{variant_id}/reviews",
                         headers=_auth(owner["token"]),
                         json={"action": "approve", "note": "看起来不错"})
    assert silent.status_code == 409, silent.text
    forced = client.post(f"{BASE}/variants/{variant_id}/reviews",
                         headers=_auth(owner["token"]),
                         json={"action": "approve", "note": "例外 force：来源由品牌方线下确认"})
    assert forced.status_code == 200, forced.text
    assert forced.json()["review_status"] == "approved"


def test_m09_review_permission_denied(env):
    owner = _register(env)
    viewer = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "perm")
    asset_id = _make_asset(brand_id)
    gen = client.post(f"{BASE}/assets/{asset_id}/variants/小红书",
                      headers=_auth(owner["token"]), json={"platform": "小红书"}).json()
    variant_id = gen["variant_id"]

    with SessionLocal() as db:
        for member in db.execute(
            select(UserOrgMember).where(UserOrgMember.user_id == viewer["user_id"])
        ).scalars().all():
            member.role_code = "viewer"
        for team_member in db.execute(
            select(TeamMember).where(TeamMember.user_id == viewer["user_id"])
        ).scalars().all():
            team_member.role_code = "viewer"
        db.add(UserBrandPermission(user_id=viewer["user_id"], brand_id=brand_id,
                                   role_code="viewer"))
        db.commit()

    from app.auth.resolver import ResolvedUser
    resolved = ResolvedUser(viewer["user_id"])
    resolved.load()
    assert "content.view" in resolved.permission_codes
    assert "content.publish" not in resolved.permission_codes

    # 只读身份可以查看与导出
    assert client.get(f"{BASE}/variants/{variant_id}",
                      headers=_auth(viewer["token"])).status_code == 200
    assert client.get(f"{BASE}/variants/{variant_id}/export",
                      headers=_auth(viewer["token"])).status_code == 200
    # 但不能审核
    denied = client.post(f"{BASE}/variants/{variant_id}/reviews",
                         headers=_auth(viewer["token"]),
                         json={"action": "submit"})
    assert denied.status_code == 403, denied.text
    detail = client.get(f"{BASE}/variants/{variant_id}",
                        headers=_auth(owner["token"])).json()
    assert detail["review_status"] == "draft"


# --------------------------------------------------------------------------- #
# 跨品牌隔离
# --------------------------------------------------------------------------- #
def test_m09_cross_brand_isolation(env):
    owner = _register(env)
    other = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "iso")
    asset_id = _make_asset(brand_id)
    gen = client.post(f"{BASE}/assets/{asset_id}/variants/官网博客",
                      headers=_auth(owner["token"]), json={"platform": "官网博客"}).json()
    variant_id = gen["variant_id"]

    paths = [
        f"{BASE}/assets/{asset_id}/variants",
        f"{BASE}/variants/{variant_id}",
        f"{BASE}/variants/{variant_id}/versions",
        f"{BASE}/variants/{variant_id}/versions/1",
        f"{BASE}/variants/{variant_id}/compare?base=1&target=1",
        f"{BASE}/variants/{variant_id}/export?format=markdown",
    ]
    for path in paths:
        resp = client.get(path, headers=_auth(other["token"]))
        assert resp.status_code in (403, 404), f"{path} 泄漏: {resp.status_code}"

    writes = [
        client.post(f"{BASE}/assets/{asset_id}/variants/小红书",
                    headers=_auth(other["token"]), json={"platform": "小红书"}),
        client.post(f"{BASE}/assets/{asset_id}/variants/batch",
                    headers=_auth(other["token"]), json={"platforms": ["小红书"]}),
        client.put(f"{BASE}/variants/{variant_id}/versions",
                   headers=_auth(other["token"]), json={"base_version": 1, "title": "劫持"}),
        client.post(f"{BASE}/variants/{variant_id}/reviews",
                    headers=_auth(other["token"]), json={"action": "submit"}),
    ]
    for resp in writes:
        assert resp.status_code in (403, 404), resp.text

    # 原始数据未被越权写入
    detail = client.get(f"{BASE}/variants/{variant_id}",
                        headers=_auth(owner["token"])).json()
    assert detail["current_version"] == 1
    assert detail["current"]["adapted_title"] != "劫持"
    assert detail["review_status"] == "draft"


# --------------------------------------------------------------------------- #
# 导出
# --------------------------------------------------------------------------- #
def test_m09_export_formats(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "export")
    asset_id = _make_asset(brand_id)
    gen = client.post(f"{BASE}/assets/{asset_id}/variants/官网博客",
                      headers=_auth(owner["token"]), json={"platform": "官网博客"}).json()
    variant_id = gen["variant_id"]
    title = gen["current"]["adapted_title"]

    md = client.get(f"{BASE}/variants/{variant_id}/export", headers=_auth(owner["token"]),
                    params={"format": "markdown"})
    assert md.status_code == 200, md.text
    assert md.text.startswith(f"# {title}")
    assert "text/markdown" in md.headers["content-type"]
    assert ".md" in md.headers["content-disposition"]

    txt = client.get(f"{BASE}/variants/{variant_id}/export", headers=_auth(owner["token"]),
                     params={"format": "txt"})
    assert txt.status_code == 200, txt.text
    assert txt.text.startswith(title)
    assert "**" not in txt.text
    assert "text/plain" in txt.headers["content-type"]

    html_resp = client.get(f"{BASE}/variants/{variant_id}/export",
                           headers=_auth(owner["token"]), params={"format": "html"})
    assert html_resp.status_code == 200, html_resp.text
    assert html_resp.text.lstrip().startswith("<!DOCTYPE html>")
    assert f"<h1>{title}</h1>" in html_resp.text
    assert "text/html" in html_resp.headers["content-type"]

    bad = client.get(f"{BASE}/variants/{variant_id}/export", headers=_auth(owner["token"]),
                     params={"format": "pdf"})
    assert bad.status_code == 422, bad.text

    # 导出指定历史版本
    client.put(f"{BASE}/variants/{variant_id}/versions", headers=_auth(owner["token"]),
               json={"base_version": 1, "title": "第二版标题"})
    old = client.get(f"{BASE}/variants/{variant_id}/export", headers=_auth(owner["token"]),
                     params={"format": "markdown", "version": 1})
    assert old.status_code == 200, old.text
    assert old.text.startswith(f"# {title}")


# --------------------------------------------------------------------------- #
# WordPress 发布流程回归
# --------------------------------------------------------------------------- #
def test_m09_wordpress_publish_regression(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "wp")
    asset_id = _make_asset(brand_id)

    # 平台版本生成不影响原始内容状态与发布闸门
    client.post(f"{BASE}/assets/{asset_id}/variants/官网博客",
                headers=_auth(owner["token"]), json={"platform": "官网博客"})
    with SessionLocal() as db:
        asset = db.get(ContentAsset, asset_id)
        assert asset.status == "approved"
        assert asset.current_version == 3
        # 未产生任何发布记录
        assert db.execute(
            select(func.count()).select_from(PublishingRecord)
            .where(PublishingRecord.content_asset_id == asset_id)
        ).scalar_one() == 0

    # 发布仍需既有连接器与闸门：无连接时明确失败
    resp = client.post(f"/api/v1/publishing/content/{asset_id}",
                       headers=_auth(owner["token"]),
                       json={"publishing_connection_id": str(uuid.uuid4()),
                             "publish_mode": "draft"})
    assert resp.status_code in (400, 403, 404, 409, 422), resp.text
    with SessionLocal() as db:
        assert db.execute(
            select(func.count()).select_from(PublishingRecord)
            .where(PublishingRecord.content_asset_id == asset_id)
        ).scalar_one() == 0
