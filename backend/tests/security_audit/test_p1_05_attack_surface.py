"""P1-05 全后端多租户攻击面 — 已确认候选攻击测试。

本文件只包含 P1-05 审计中「代码层已确认存在越权路径」的候选，逐一以真实 API
调用复现并验证真实数据库副作用。审计结论详见：

    docs/audits/PHASE_P1_05_FULL_BACKEND_AUDIT/04_CONFIRMED_VULNERABILITIES_AND_ATTACK_EVIDENCE.md

覆盖的已确认风险：
- P1-05-R1：POST /api/v1/content/assets/generate 仅凭 body.topic_id 创建内容资产，
  未校验 ContentTopic.brand_id 归属 → 跨品牌写入（JWT 与 API Key 均适用）。
- P1-05-R2：POST /api/v1/rbac/brands/{path_brand_id}/members 只校验组织归属，
  且全局中间件采信 body.brand_id → body/path 品牌不一致时可给任意同组织品牌授权。
- P1-05-R3：DELETE /api/v1/rbac/brands/{brand_id}/members/{user_id} 只校验组织归属，
  无 body、path 也不在中间件品牌前缀内 → 可跨品牌撤销同组织其他品牌成员。
- P1-05-R4：POST /api/v1/growth/approvals 不校验 body.task_id 的真实归属品牌，
  可生成「A 品牌审批 + B 品牌任务」的跨品牌审批记录，绕过执行器的审批门。

约束（沿用 P0/P1/P1-04 口径）：
- 仅本地回环隔离 PostgreSQL，APP_ENV != production；
- 身份/组织/品牌统一 p1a5 前缀，模块结束物理清理；
- 不打印 token / 明文 Key / 连接串；
- 真实调用 API 并断言数据库副作用，不 mock 授权函数。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.auth.api_key_service import create_api_key
from app.auth.password import hash_password
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    ApiKey,
    ApprovalRequest,
    Brand,
    ContentAsset,
    ContentTopic,
    GrowthTask,
    Organization,
    TaskLog,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
)

PREFIX = "p1a5"
PASSWORD = "P1A5@2026!Strong"

# 通用异常处理器会把未捕获的 PermissionError 收敛为 500；
# 这里关闭 TestClient 的异常重抛，以便观察「HTTP 失败但仍落库」的真实副作用。
client = TestClient(app, raise_server_exceptions=False)


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-05 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "api_keys": [],
        "topics": [], "tasks": [], "approvals": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["approvals"]:
            db.execute(delete(ApprovalRequest).where(ApprovalRequest.id.in_(registry["approvals"])))
        if registry["tasks"]:
            db.execute(delete(TaskLog).where(TaskLog.task_id.in_(registry["tasks"])))
            db.execute(delete(ApprovalRequest).where(ApprovalRequest.task_id.in_(registry["tasks"])))
            db.execute(delete(GrowthTask).where(GrowthTask.id.in_(registry["tasks"])))
        if registry["brands"]:
            db.execute(delete(ContentAsset).where(ContentAsset.brand_id.in_(registry["brands"])))
            db.execute(delete(ContentTopic).where(ContentTopic.brand_id.in_(registry["brands"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(Brand).where(Brand.id.in_(registry["brands"])))
        if registry["api_keys"]:
            db.execute(delete(ApiKey).where(ApiKey.id.in_(registry["api_keys"])))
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
            db.execute(delete(ApiKey).where(ApiKey.org_id.in_(registry["orgs"])))
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        db.commit()


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _register(env: dict) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@p1a5.test.local",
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
    return {"username": uname, "token": token, "user_id": user_id, "org_id": org_id}


def _login(username: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert resp.status_code == 200, f"登录失败: {resp.status_code} {resp.text}"
    return resp.json()["access_token"]


def _make_user(env: dict, org_id: uuid.UUID, org_role: str,
               brand_perms: list[tuple[uuid.UUID, str]] | None = None) -> dict:
    """直接在库内建一个只属于单一组织的用户（避免多组织导致 ctx.org_id 不确定）。"""
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        user = User(
            username=uname,
            email=f"{uname}@p1a5.test.local",
            hashed_password=hash_password(PASSWORD),
            full_name=uname,
            status="active",
        )
        db.add(user)
        db.flush()
        db.add(UserOrgMember(org_id=org_id, user_id=user.id, role_code=org_role))
        for brand_id, role_code in (brand_perms or []):
            db.add(UserBrandPermission(
                user_id=user.id, brand_id=brand_id, role_code=role_code, granted_by=user.id,
            ))
        db.commit()
        user_id = user.id
    env["users"].append(user_id)
    return {"username": uname, "user_id": user_id, "org_id": org_id, "token": _login(uname)}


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


def _make_topic(env: dict, brand_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        topic = ContentTopic(
            brand_id=brand_id,
            title=f"{PREFIX} topic {label}",
            content_type="blog",
            target_audience="测试受众",
            target_question="测试问题",
            search_intent="informational",
            keywords=["GEO"],
            outline=["一", "二"],
            expected_effect="测试效果",
            status="planned",
        )
        db.add(topic)
        db.commit()
        db.refresh(topic)
        topic_id = topic.id
    env["topics"].append(topic_id)
    return topic_id


def _make_task(env: dict, brand_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        task = GrowthTask(
            brand_id=brand_id,
            title=f"{PREFIX} task {label}",
            category="website",
            source_module="audit",
            suggested_action="manual_website_fix",
            requires_approval=True,
            status="open",
            action_payload={"note": "p1a5"},
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        task_id = task.id
    env["tasks"].append(task_id)
    return task_id


def _api_key(env: dict, org_id: uuid.UUID, created_by: uuid.UUID,
             scoped: list[uuid.UUID]) -> str:
    with SessionLocal() as db:
        record, plaintext = create_api_key(
            db, name=f"{PREFIX}-key-{uuid.uuid4().hex[:6]}", org_id=org_id,
            created_by=created_by, role_code="org_admin", scoped_brand_ids=scoped,
        )
        env["api_keys"].append(record.id)
    return plaintext


def _count(model, **filters) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(model)
        for key, value in filters.items():
            stmt = stmt.where(getattr(model, key) == value)
        return db.execute(stmt).scalar_one()


# =========================================================================== #
# R1：POST /api/v1/content/assets/generate 跨品牌写入
# =========================================================================== #
def test_content_generate_cross_brand_topic_creates_asset_jwt(env) -> None:
    """JWT 用户用他品牌 topic_id 触发生成：请求失败但 ContentAsset 已落库到受害品牌。"""
    attacker = _register(env)
    victim = _register(env)
    victim_brand = _make_brand(env, victim["org_id"], "cg-v")
    topic = _make_topic(env, victim_brand, "harm")

    before = _count(ContentAsset, brand_id=victim_brand)
    resp = client.post(
        "/api/v1/content/assets/generate",
        json={"topic_id": str(topic)},
        headers=_auth(attacker["token"]),
    )

    # 越权请求当前不会返回 403；写入发生在授权判定之前（enqueue 才失败）
    assert resp.status_code != 403, (
        f"R1 跨品牌 topic 未被资源级拦截: {resp.status_code} {resp.text}"
    )
    after = _count(ContentAsset, brand_id=victim_brand)
    assert after == before + 1, "R1 未复现：预期受害品牌被写入 1 条 ContentAsset"
    with SessionLocal() as db:
        created = db.execute(
            select(ContentAsset).where(ContentAsset.brand_id == victim_brand)
            .order_by(ContentAsset.created_at.desc())
        ).scalars().first()
        assert created is not None and str(created.topic_id) == str(topic)
        assert created.status == "draft"
        topic_row = db.get(ContentTopic, topic)
        assert topic_row.status == "generating", "R1 附带副作用：受害选题状态被越权修改"


def test_content_generate_cross_brand_topic_creates_asset_api_key(env) -> None:
    """API Key（仅授权 A 品牌）同样可借他品牌 topic_id 写入受害品牌。"""
    owner = _register(env)
    victim = _register(env)
    own_brand = _make_brand(env, owner["org_id"], "ck-a")
    victim_brand = _make_brand(env, victim["org_id"], "ck-v")
    topic = _make_topic(env, victim_brand, "api-key")
    plaintext = _api_key(env, owner["org_id"], owner["user_id"], [own_brand])

    before = _count(ContentAsset, brand_id=victim_brand)
    resp = client.post(
        "/api/v1/content/assets/generate",
        json={"topic_id": str(topic)},
        headers={"X-API-Key": plaintext},
    )
    assert resp.status_code != 403, (
        f"R1 API Key 跨品牌 topic 未被资源级拦截: {resp.status_code} {resp.text}"
    )
    assert _count(ContentAsset, brand_id=victim_brand) == before + 1, (
        "R1（API Key）未复现：预期受害品牌被写入 1 条 ContentAsset"
    )


# =========================================================================== #
# R2：POST /api/v1/rbac/brands/{path_brand}/members body/path 品牌不一致
# =========================================================================== #
def test_rbac_grant_brand_member_body_path_mismatch_escalates(env) -> None:
    """攻击者仅拥有品牌 A：body.brand_id=A 骗过中间件，path 指向 B 完成自我授权。"""
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "rg-a")
    brand_b = _make_brand(env, owner["org_id"], "rg-b")
    attacker = _make_user(env, owner["org_id"], "viewer", [(brand_a, "brand_manager")])

    # 攻击前：攻击者不能访问同组织品牌 B
    deny_before = client.get(f"/api/v1/brands/{brand_b}", headers=_auth(attacker["token"]))
    assert deny_before.status_code == 403, "前置条件失败：攻击者不应已能访问品牌 B"

    resp = client.post(
        f"/api/v1/rbac/brands/{brand_b}/members",
        json={
            "brand_id": str(brand_a),          # 让全局中间件校验通过
            "user_id": str(attacker["user_id"]),
            "role_code": "brand_manager",
        },
        headers=_auth(attacker["token"]),
    )
    assert resp.status_code == 200, (
        f"R2 未复现：预期 body/path 不一致时仍执行授权，实际 {resp.status_code} {resp.text}"
    )
    assert _count(UserBrandPermission, user_id=attacker["user_id"], brand_id=brand_b) == 1, (
        "R2 未复现：预期攻击者获得品牌 B 的 UserBrandPermission"
    )

    # 自我授权后立即取得品牌 B 的访问能力（Resolver 实时查库）
    after = client.get(f"/api/v1/brands/{brand_b}", headers=_auth(attacker["token"]))
    assert after.status_code == 200, (
        f"R2 提权链未闭合成访问：授权后仍无法访问品牌 B（{after.status_code}）"
    )


def test_rbac_grant_own_brand_positive_control(env) -> None:
    """正向对照：拥有品牌 A 管理权的用户对品牌 A 授权成员应成功。"""
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "rg-ok")
    target = _make_user(env, owner["org_id"], "viewer", [(brand_a, "brand_manager")])
    resp = client.post(
        f"/api/v1/rbac/brands/{brand_a}/members",
        json={"brand_id": str(brand_a), "user_id": str(target["user_id"]),
              "role_code": "content_editor"},
        headers=_auth(target["token"]),
    )
    assert resp.status_code == 200, f"合法品牌成员授权被误伤: {resp.status_code} {resp.text}"


# =========================================================================== #
# R3：DELETE /api/v1/rbac/brands/{brand}/members/{user} 跨品牌撤销
# =========================================================================== #
def test_rbac_revoke_brand_member_cross_brand(env) -> None:
    """拥有品牌 A 管理权的用户可撤销同组织品牌 B 的成员授权（破坏性跨品牌写入）。"""
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "rv-a")
    brand_b = _make_brand(env, owner["org_id"], "rv-b")
    attacker = _make_user(env, owner["org_id"], "viewer", [(brand_a, "brand_manager")])
    victim = _make_user(env, owner["org_id"], "viewer", [(brand_b, "content_editor")])
    assert _count(UserBrandPermission, user_id=victim["user_id"], brand_id=brand_b) == 1

    resp = client.request(
        "DELETE",
        f"/api/v1/rbac/brands/{brand_b}/members/{victim['user_id']}",
        headers=_auth(attacker["token"]),
    )
    assert resp.status_code == 200, (
        f"R3 请求语义与预期不符: {resp.status_code} {resp.text}"
    )
    assert _count(UserBrandPermission, user_id=victim["user_id"], brand_id=brand_b) == 0, (
        "R3 未复现：预期同组织品牌 B 的成员授权被越权删除"
    )

    # 受害人对品牌 B 的访问被切断（真实业务影响）
    logon = _login(victim["username"])
    denied = client.get(f"/api/v1/brands/{brand_b}", headers=_auth(logon))
    assert denied.status_code == 403, "R3 业务影响未生效：受害人仍可访问品牌 B"


# =========================================================================== #
# R4：POST /api/v1/growth/approvals 跨品牌审批记录 + 审批门绕过
# =========================================================================== #
def test_growth_approval_cross_brand_task_reference_bypasses_gate(env) -> None:
    """A 品牌审批人可提交 task_id 指向 B 品牌任务的审批，并被 B 任务执行器采信。"""
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "ap-a")
    victim_brand = _make_brand(env, victim["org_id"], "ap-v")
    victim_task = _make_task(env, victim_brand, "gate")

    resp = client.post(
        "/api/v1/growth/approvals",
        json={
            "brand_id": str(brand_a),
            "task_id": str(victim_task),
            "action_type": "manual_website_fix",
            "reason": "P1-05 跨品牌审批注入验证",
        },
        headers=_auth(attacker["token"]),
    )
    assert resp.status_code == 201, (
        f"R4 前置失败：跨品牌审批未被创建: {resp.status_code} {resp.text}"
    )
    body = resp.json()
    approval_id = uuid.UUID(body["id"])
    env["approvals"].append(approval_id)
    assert uuid.UUID(str(body["brand_id"])) == brand_a
    assert uuid.UUID(str(body["task_id"])) == victim_task, "R4 未复现：审批未绑定他品牌任务"

    approved = client.post(
        f"/api/v1/growth/approvals/{approval_id}/review",
        json={"status": "approved", "review_note": "p1a5"},
        headers=_auth(attacker["token"]),
    )
    assert approved.status_code == 200, f"R4 审批失败: {approved.status_code} {approved.text}"

    # 执行器的审批门按 task_id 查 approved，不校验审批所属品牌：
    # 该跨品牌审批会被 B 品牌任务当作合法审批采信。
    from app.growth.executor import execute_task

    result = execute_task(str(victim_task), approved=True)
    assert result.get("status") != "blocked", (
        f"R4 未复现：预期跨品牌审批被采信并放行执行，实际 {result}"
    )
