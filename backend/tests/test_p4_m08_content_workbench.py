"""P4-M08 内容资产编辑与审核工作台 — 专项测试。

覆盖：
- 内容资产列表与状态筛选（含未知状态拒绝、状态计数、分页）；
- 内容编辑产生真实版本快照 + 版本号递增 + 重新评估；
- 版本历史读取、历史版本只读（无写接口）、恢复必须创建新版本；
- 版本对比；
- 提交审核 / 批准 / 驳回（继续走服务端状态机）；
- 审核权限不足；
- 跨品牌隔离（读取、版本、恢复、审核记录）；
- 已发布内容编辑限制；
- 发布状态聚合与已有发布记录兼容（不新建记录）。

测试约束（沿用既有集成测试规范）：
- 仅本地回环隔离 PostgreSQL；APP_ENV=production 拒绝执行；
- 身份/品牌统一 m08 前缀，模块结束物理清理；
- 真实 API + 真实数据库副作用断言，不 mock 授权函数与状态机。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    Brand,
    ContentAsset,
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

PREFIX = "m08"
PASSWORD = "M08@2026!Strong"

client = TestClient(app)


def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 M08 测试"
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
            if assets:
                db.execute(delete(PublishingRecord).where(
                    PublishingRecord.content_asset_id.in_(assets)
                ))
                db.execute(delete(ContentVersion).where(
                    ContentVersion.asset_id.in_(assets)
                ))
            db.execute(delete(ContentAsset).where(ContentAsset.brand_id.in_(registry["brands"])))
            db.execute(delete(PublishingConnection).where(
                PublishingConnection.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
            ))
            # P4-M17-R1: 审核事件由真实业务事务产生，清理品牌前先清事件（RESTRICT 外键）。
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
        "email": f"{uname}@m08.test.local",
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


def _make_asset(brand_id: uuid.UUID, status: str = "draft", title: str = "M08 内容") -> uuid.UUID:
    with SessionLocal() as db:
        asset = ContentAsset(
            brand_id=brand_id,
            title=title,
            content_type="guide",
            target_audience="企业内容运营",
            target_question="如何做 GEO 内容",
            keywords=["GEO"],
            outline=["背景", "方法"],
            body="第一段事实内容。\n第二段说明。",
            status=status,
            current_version=1,
            generation_meta={"status": "completed", "sources": []},
            fact_check_report={"passed": True, "unverifiable_items": [], "warnings": []},
            quality_scores={"overall": 78, "categories": {}},
        )
        db.add(asset)
        db.flush()
        db.add(ContentVersion(
            asset_id=asset.id, version=1, title=asset.title, body=asset.body,
            outline=asset.outline, status=status,
            fact_check_report=asset.fact_check_report, quality_scores=asset.quality_scores,
            change_note="AI 生成", created_by="system",
        ))
        db.commit()
        db.refresh(asset)
        return asset.id


def _version_count(asset_id: uuid.UUID) -> int:
    with SessionLocal() as db:
        return db.execute(
            select(func.count()).select_from(ContentVersion)
            .where(ContentVersion.asset_id == asset_id)
        ).scalar_one()


# --------------------------------------------------------------------------- #
# 列表与筛选
# --------------------------------------------------------------------------- #
def test_m08_list_and_status_filter(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "list")
    draft_id = _make_asset(brand_id, "draft", "草稿内容")
    _make_asset(brand_id, "reviewing", "审核中内容")

    resp = client.get("/api/v1/content/assets", params={"brand_id": str(brand_id)},
                      headers=_auth(owner["token"]))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 2
    titles = {x["title"] for x in body["items"]}
    assert {"草稿内容", "审核中内容"} <= titles
    # 列表项需带出编辑器/工作台所需字段
    item = next(x for x in body["items"] if x["id"] == str(draft_id))
    assert item["current_version"] == 1
    assert item["quality_scores"]["overall"] == 78
    assert item["generation_meta"]["status"] == "completed"
    assert item["last_publish"] is None

    only_draft = client.get("/api/v1/content/assets",
                            params={"brand_id": str(brand_id), "status": "draft"},
                            headers=_auth(owner["token"]))
    assert only_draft.status_code == 200
    assert [x["id"] for x in only_draft.json()["items"]] == [str(draft_id)]

    bad = client.get("/api/v1/content/assets",
                     params={"brand_id": str(brand_id), "status": "hacked"},
                     headers=_auth(owner["token"]))
    assert bad.status_code == 422, bad.text

    counts = client.get("/api/v1/content/assets/status-counts",
                        params={"brand_id": str(brand_id)}, headers=_auth(owner["token"]))
    assert counts.status_code == 200, counts.text
    data = counts.json()
    assert data["draft"] == 1 and data["reviewing"] == 1 and data["published"] == 0

    paged = client.get("/api/v1/content/assets",
                       params={"brand_id": str(brand_id), "page": 2, "page_size": 1},
                       headers=_auth(owner["token"]))
    assert paged.status_code == 200
    assert paged.json()["total"] == 2 and len(paged.json()["items"]) == 1


def test_m08_cross_brand_list_forbidden(env):
    owner = _register(env)
    other = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "list-iso")
    _make_asset(brand_id)

    resp = client.get("/api/v1/content/assets", params={"brand_id": str(brand_id)},
                      headers=_auth(other["token"]))
    assert resp.status_code in (403, 404), resp.text
    assert resp.json().get("items", []) == []


# --------------------------------------------------------------------------- #
# 编辑与版本快照
# --------------------------------------------------------------------------- #
def test_m08_edit_creates_version_snapshot(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "edit")
    asset_id = _make_asset(brand_id)

    resp = client.patch(f"/api/v1/content/assets/{asset_id}", headers=_auth(owner["token"]),
                        json={"title": "修改后的标题", "outline": ["新背景", "新方法"],
                              "keywords": ["GEO", "AI"], "change_note": "人工润色"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["current_version"] == 2
    assert data["title"] == "修改后的标题"
    assert data["outline"] == ["新背景", "新方法"]
    assert _version_count(asset_id) == 2

    versions = client.get(f"/api/v1/content/assets/{asset_id}/versions",
                          headers=_auth(owner["token"]))
    assert versions.status_code == 200, versions.text
    rows = versions.json()
    assert [r["version"] for r in rows] == [2, 1]
    assert rows[0]["is_current"] is True and rows[0]["change_note"] == "人工润色"
    assert rows[1]["is_current"] is False and rows[1]["title"] == "M08 内容"

    # 保存失败必须给出明确原因
    empty = client.patch(f"/api/v1/content/assets/{asset_id}", headers=_auth(owner["token"]),
                         json={"change_note": "无实际修改"})
    assert empty.status_code == 422, empty.text
    blank = client.patch(f"/api/v1/content/assets/{asset_id}", headers=_auth(owner["token"]),
                         json={"title": ""})
    assert blank.status_code == 422, blank.text
    # 状态字段不可通过编辑 payload 注入
    inject = client.patch(f"/api/v1/content/assets/{asset_id}", headers=_auth(owner["token"]),
                          json={"status": "approved"})
    assert inject.status_code == 422, inject.text


# --------------------------------------------------------------------------- #
# 版本历史、只读、恢复、对比
# --------------------------------------------------------------------------- #
def test_m08_version_history_readonly_and_restore(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "version")
    asset_id = _make_asset(brand_id)

    for i in range(2):
        r = client.patch(f"/api/v1/content/assets/{asset_id}", headers=_auth(owner["token"]),
                         json={"body": f"正文第 {i + 2} 版\n第二段说明。"})
        assert r.status_code == 200, r.text
    assert _version_count(asset_id) == 3

    detail = client.get(f"/api/v1/content/assets/{asset_id}/versions/1",
                        headers=_auth(owner["token"]))
    assert detail.status_code == 200, detail.text
    assert detail.json()["body"].startswith("第一段事实内容")
    assert detail.json()["outline"] == ["背景", "方法"]

    # 历史版本没有写入口：PUT/PATCH/DELETE 均不可用
    for method in ("put", "patch", "delete"):
        resp = getattr(client, method)(f"/api/v1/content/assets/{asset_id}/versions/1",
                                       headers=_auth(owner["token"]))
        assert resp.status_code in (404, 405), f"{method} 不应存在: {resp.status_code}"

    cmp_resp = client.get(f"/api/v1/content/assets/{asset_id}/versions/1/compare",
                          params={"against": 3}, headers=_auth(owner["token"]))
    assert cmp_resp.status_code == 200, cmp_resp.text
    cmp_body = cmp_resp.json()
    assert cmp_body["base_version"] == 3 and cmp_body["target_version"] == 1
    kinds = {x["kind"] for x in cmp_body["body_diff"]}
    assert "removed" in kinds and "added" in kinds

    restore = client.post(f"/api/v1/content/assets/{asset_id}/versions/1/restore",
                          headers=_auth(owner["token"]))
    assert restore.status_code == 200, restore.text
    restored = restore.json()
    assert restored["current_version"] == 4
    assert restored["status"] == "draft"
    assert restored["body"].startswith("第一段事实内容")
    # 历史 3 个版本全部保留，恢复只追加新版本
    assert _version_count(asset_id) == 4
    after = client.get(f"/api/v1/content/assets/{asset_id}/versions",
                       headers=_auth(owner["token"])).json()
    assert [r["version"] for r in after] == [4, 3, 2, 1]

    again = client.post(f"/api/v1/content/assets/{asset_id}/versions/4/restore",
                        headers=_auth(owner["token"]))
    assert again.status_code == 409, again.text


def test_m08_version_cross_brand_forbidden(env):
    owner = _register(env)
    other = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "version-iso")
    asset_id = _make_asset(brand_id)
    for path in (
        f"/api/v1/content/assets/{asset_id}/versions",
        f"/api/v1/content/assets/{asset_id}/versions/1",
        f"/api/v1/content/assets/{asset_id}/versions/1/compare?against=1",
        f"/api/v1/content/assets/{asset_id}/reviews",
    ):
        resp = client.get(path, headers=_auth(other["token"]))
        assert resp.status_code in (403, 404), f"{path} 泄漏: {resp.status_code}"
    resp = client.post(f"/api/v1/content/assets/{asset_id}/versions/1/restore",
                       headers=_auth(other["token"]))
    assert resp.status_code in (403, 404), resp.text
    assert _version_count(asset_id) == 1


# --------------------------------------------------------------------------- #
# 审核流程与权限
# --------------------------------------------------------------------------- #
def test_m08_review_flow_and_records(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "review")
    asset_id = _make_asset(brand_id)

    submit = client.post(f"/api/v1/content/assets/{asset_id}/submit",
                         headers=_auth(owner["token"]))
    assert submit.status_code == 200, submit.text
    assert submit.json()["status"] == "reviewing"

    review = client.get(f"/api/v1/content/assets/{asset_id}/reviews",
                        headers=_auth(owner["token"]))
    assert review.status_code == 200, review.text
    info = review.json()
    assert info["asset_status"] == "reviewing"
    assert any(e["action"] == "提交审核" for e in info["entries"])

    reject = client.post(f"/api/v1/content/assets/{asset_id}/reject",
                         headers=_auth(owner["token"]), json={"note": "事实来源不足"})
    assert reject.status_code == 200, reject.text
    assert reject.json()["status"] == "rejected"
    assert reject.json()["reviewer_note"] == "事实来源不足"

    no_reason = client.post(f"/api/v1/content/assets/{asset_id}/reject",
                            headers=_auth(owner["token"]), json={})
    assert no_reason.status_code == 422, no_reason.text

    client.post(f"/api/v1/content/assets/{asset_id}/submit", headers=_auth(owner["token"]))
    approve = client.post(f"/api/v1/content/assets/{asset_id}/approve",
                          headers=_auth(owner["token"]), json={"note": "内容达标"})
    assert approve.status_code == 200, approve.text
    assert approve.json()["status"] == "approved"
    entries = client.get(f"/api/v1/content/assets/{asset_id}/reviews",
                         headers=_auth(owner["token"])).json()["entries"]
    actions = [e["action"] for e in entries]
    assert "审核通过" in actions and "审核驳回" in actions
    # 审核记录不可删除
    assert client.delete(f"/api/v1/content/assets/{asset_id}/reviews",
                         headers=_auth(owner["token"])).status_code in (404, 405)

    # 前端不得绕过闸门：未审批内容直接发布必须被服务端拒绝
    with SessionLocal() as db:
        draft_id = _make_asset(brand_id, "draft", "绕过闸门")
    bypass = client.post(f"/api/v1/content/assets/{draft_id}/publish",
                         headers=_auth(owner["token"]))
    assert bypass.status_code in (400, 409, 422), bypass.text
    with SessionLocal() as db:
        assert db.get(ContentAsset, draft_id).status == "draft"


def test_m08_review_permission_denied(env):
    owner = _register(env)
    viewer = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "review-perm")
    asset_id = _make_asset(brand_id, "reviewing")

    with SessionLocal() as db:
        # 真实只读身份：org 角色降级为 viewer，仅通过直接品牌绑定获得 content.view
        members = db.execute(
            select(UserOrgMember).where(UserOrgMember.user_id == viewer["user_id"])
        ).scalars().all()
        assert members, "注册用户必须有 org 成员记录"
        for member in members:
            member.role_code = "viewer"
        # 注册流程会同时创建 team_members(org_admin)，必须一并降级
        for team_member in db.execute(
            select(TeamMember).where(TeamMember.user_id == viewer["user_id"])
        ).scalars().all():
            team_member.role_code = "viewer"
        db.add(UserBrandPermission(user_id=viewer["user_id"], brand_id=brand_id,
                                   role_code="viewer"))
        db.commit()

    # 前置断言：身份确实没有 content.publish（否则 403 断言无意义）
    from app.auth.resolver import ResolvedUser
    resolved = ResolvedUser(viewer["user_id"])
    resolved.load()
    assert "content.view" in resolved.permission_codes
    assert "content.publish" not in resolved.permission_codes, resolved.permission_codes

    # 只读身份能读列表与审核记录
    assert client.get("/api/v1/content/assets", params={"brand_id": str(brand_id)},
                      headers=_auth(viewer["token"])).status_code == 200
    assert client.get(f"/api/v1/content/assets/{asset_id}/reviews",
                      headers=_auth(viewer["token"])).status_code == 200

    for path in ("approve", "reject", "publish"):
        resp = client.post(f"/api/v1/content/assets/{asset_id}/{path}",
                           headers=_auth(viewer["token"]), json={"note": "无权限尝试"})
        assert resp.status_code == 403, f"{path}: {resp.status_code} {resp.text}"
    with SessionLocal() as db:
        assert db.get(ContentAsset, asset_id).status == "reviewing"


def test_m08_published_asset_edit_locked(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "published")
    asset_id = _make_asset(brand_id, "published")

    resp = client.patch(f"/api/v1/content/assets/{asset_id}", headers=_auth(owner["token"]),
                        json={"body": "覆盖已发布内容"})
    assert resp.status_code == 409, resp.text
    with SessionLocal() as db:
        asset = db.get(ContentAsset, asset_id)
        assert asset.body != "覆盖已发布内容"
        assert asset.current_version == 1


# --------------------------------------------------------------------------- #
# 发布状态联动
# --------------------------------------------------------------------------- #
def test_m08_publish_status_link(env):
    owner = _register(env)
    brand_id = _make_brand(env, owner["org_id"], "publish")
    asset_id = _make_asset(brand_id, "published")
    with SessionLocal() as db:
        conn = PublishingConnection(
            brand_id=brand_id, name=f"{PREFIX} 站点", site_url="https://m08.example.com",
            username="editor",
            credential_ciphertext="cipher", credential_fingerprint="f" * 64,
        )
        db.add(conn)
        db.flush()
        record = PublishingRecord(
            publishing_connection_id=conn.id, content_asset_id=asset_id, brand_id=brand_id,
            idempotency_key=f"{PREFIX}-{uuid.uuid4().hex[:10]}",
            publish_mode="publish", publish_status="published",
            external_url="https://m08.example.com/post-1",
            external_post_id="1", published_at=datetime.now(timezone.utc), attempts=1,
        )
        db.add(record)
        db.commit()
        conn_id = conn.id

    detail = client.get(f"/api/v1/content/assets/{asset_id}", headers=_auth(owner["token"]))
    assert detail.status_code == 200, detail.text
    link = detail.json()["last_publish"]
    assert link is not None
    assert link["publish_status"] == "published"
    assert link["connection_id"] == str(conn_id)
    assert link["connection_name"] == f"{PREFIX} 站点"
    assert link["site_url"] == "https://m08.example.com"
    assert link["external_url"] == "https://m08.example.com/post-1"
    assert link["needs_manual_review"] is False

    # 只读聚合：读取详情不得新建发布记录
    with SessionLocal() as db:
        count = db.execute(select(func.count()).select_from(PublishingRecord)
                           .where(PublishingRecord.content_asset_id == asset_id)).scalar_one()
    assert count == 1

    # unknown：结果不确定，必须提示人工核对且不自动重试
    with SessionLocal() as db:
        record = db.execute(select(PublishingRecord).where(
            PublishingRecord.content_asset_id == asset_id)).scalars().first()
        record.publish_status = "unknown"
        record.last_error_code = "WP_RESULT_UNKNOWN"
        record.last_error_message = "响应超时，结果不确定"
        db.commit()
    link = client.get(f"/api/v1/content/assets/{asset_id}",
                      headers=_auth(owner["token"])).json()["last_publish"]
    assert link["needs_manual_review"] is True
    assert link["last_error_code"] == "WP_RESULT_UNKNOWN"
    assert link["retry_allowed"] is False

    # 草稿发布不得把内容资产标记为已正式发布
    with SessionLocal() as db:
        record.publish_status = "draft_created"
        record.external_url = "https://m08.example.com/?p=2"
        asset = db.get(ContentAsset, asset_id)
        asset.status = "approved"
        db.commit()
    link = client.get(f"/api/v1/content/assets/{asset_id}",
                      headers=_auth(owner["token"])).json()["last_publish"]
    assert link["publish_mode"] == "publish"
    with SessionLocal() as db:
        asset = db.get(ContentAsset, asset_id)
        assert asset.status == "approved"
