"""P1-08 Growth 审批跨品牌绑定与执行门隔离测试。

覆盖风险：
- P1-05-R4：POST /api/v1/growth/approvals 不校验 task_id 的真实归属品牌，
  可生成「A 品牌审批 + B 品牌任务」的跨品牌审批，并被 B 品牌任务执行器采信。

覆盖范围（T1-T12）：
- 审批创建：跨品牌任务、同品牌合法、不存在任务、伪造动作、跨品牌权限、无任务审批；
- 审批审核：历史异常审批 fail-closed；
- 执行器最终门：跨品牌历史审批、动作不一致、合法审批、缺失审批、无需审批任务。

约束（沿用 P0/P1/P1-04/P1-05/P1-06/P1-07）：
- 仅本地回环隔离 PostgreSQL；production / is_production 直接拒绝；
- 身份/组织/品牌统一 p1a8 前缀，模块结束物理清理；
- 真实 API + 真实 DB 副作用断言，不 mock 授权函数；
- 仅在执行器最终门测试中替换 call_tool 以统计工具调用次数。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.auth.password import hash_password
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    ApprovalRequest,
    Brand,
    GrowthRetest,
    GrowthTask,
    Organization,
    TaskLog,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
)
from tool_context_factory import make_tool_context

PREFIX = "p1a8"
PASSWORD = "P1A8@2026!Strong"

client = TestClient(app)


def _ctx(user_id: uuid.UUID, *brand_ids: uuid.UUID) -> object:
    return make_tool_context(
        brand_ids=[str(brand_id) for brand_id in brand_ids],
        actor_id=str(user_id),
    )


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-08 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "tasks": [], "approvals": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["approvals"]:
            db.execute(delete(ApprovalRequest).where(ApprovalRequest.id.in_(registry["approvals"])))
        if registry["tasks"]:
            db.execute(delete(TaskLog).where(TaskLog.task_id.in_(registry["tasks"])))
            db.execute(delete(GrowthRetest).where(GrowthRetest.task_id.in_(registry["tasks"])))
            db.execute(delete(ApprovalRequest).where(ApprovalRequest.task_id.in_(registry["tasks"])))
            db.execute(delete(GrowthTask).where(GrowthTask.id.in_(registry["tasks"])))
        if registry["brands"]:
            db.execute(delete(GrowthRetest).where(GrowthRetest.brand_id.in_(registry["brands"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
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


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _register(env: dict) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@p1a8.test.local",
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


def _make_user(env: dict, org_id: uuid.UUID, org_role: str,
               brand_perms: list[tuple[uuid.UUID, str]] | None = None) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        user = User(
            username=uname, email=f"{uname}@p1a8.test.local",
            hashed_password=hash_password(PASSWORD), full_name=uname, status="active",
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
    tok = client.post("/api/v1/auth/login", json={"username": uname, "password": PASSWORD})
    assert tok.status_code == 200, tok.text
    return {"username": uname, "user_id": user_id, "org_id": org_id,
            "token": tok.json()["access_token"]}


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


def _make_task(env: dict, brand_id: uuid.UUID, label: str, *,
               action: str = "manual_website_fix",
               requires_approval: bool = True,
               status: str = "open") -> uuid.UUID:
    with SessionLocal() as db:
        task = GrowthTask(
            brand_id=brand_id,
            title=f"{PREFIX} task {label} {uuid.uuid4().hex[:6]}",
            category="website",
            source_module="audit",
            source_ref={},
            impact=3, confidence=3, urgency=3, effort=3,
            priority_score=9, score_reasons={},
            suggested_action=action,
            action_payload={"note": PREFIX},
            requires_approval=requires_approval,
            status=status,
            acceptance_criteria=[],
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        task_id = task.id
    env["tasks"].append(task_id)
    return task_id


def _make_approval(env: dict, brand_id: uuid.UUID, task_id: uuid.UUID | None,
                   action: str, status: str = "pending",
                   reviewer: str | None = None) -> uuid.UUID:
    with SessionLocal() as db:
        row = ApprovalRequest(
            brand_id=brand_id, task_id=task_id, action_type=action,
            reason=f"{PREFIX} 历史异常审批复现", status=status,
            reviewer=reviewer,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        approval_id = row.id
    env["approvals"].append(approval_id)
    return approval_id


def _count(model, **filters) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(model)
        for key, value in filters.items():
            stmt = stmt.where(getattr(model, key) == value)
        return db.execute(stmt).scalar_one()


def _task_row(task_id: uuid.UUID) -> GrowthTask | None:
    with SessionLocal() as db:
        return db.get(GrowthTask, task_id)


def _approval_row(approval_id: uuid.UUID) -> ApprovalRequest | None:
    with SessionLocal() as db:
        return db.get(ApprovalRequest, approval_id)


def _log_events(task_id: uuid.UUID) -> list[str]:
    with SessionLocal() as db:
        return list(db.execute(
            select(TaskLog.event).where(TaskLog.task_id == task_id)
        ).scalars().all())


def _stub_tool(monkeypatch) -> list[tuple[str, dict]]:
    calls: list[tuple[str, dict]] = []

    def _fake_call_tool(name: str, payload: dict, execution_context=None) -> dict:
        calls.append((name, payload))
        return {"ok": True, "tool": name, "data": {"stub": True}, "error": None}

    monkeypatch.setattr("app.growth.executor.call_tool", _fake_call_tool)
    return calls


# =========================================================================== #
# T1：跨品牌审批创建攻击
# =========================================================================== #
def test_t1_cross_brand_approval_creation_rejected(env) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t1-a")
    brand_v = _make_brand(env, victim["org_id"], "t1-v")
    task_v = _make_task(env, brand_v, "t1")

    before = _count(ApprovalRequest)
    resp = client.post(
        "/api/v1/growth/approvals",
        json={
            "brand_id": str(brand_a),
            "task_id": str(task_v),
            "action_type": "manual_website_fix",
            "reason": "P1-08 T1 跨品牌审批注入",
        },
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 422, f"T1 预期 422，实际 {resp.status_code} {resp.text}"
    assert _count(ApprovalRequest) == before, "T1 拒绝后仍新增审批记录"
    assert _count(ApprovalRequest, task_id=task_v) == 0
    assert _task_row(task_v).status == "open", "T1 拒绝创建却改变了任务状态"
    assert _log_events(task_v) == [], "T1 拒绝创建却写入任务日志"


# =========================================================================== #
# T2：同品牌任务合法审批创建
# =========================================================================== #
def test_t2_same_brand_approval_created(env) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t2")
    task = _make_task(env, brand, "t2")
    spoofed_reviewer = str(uuid.uuid4())

    resp = client.post(
        "/api/v1/growth/approvals",
        json={
            "brand_id": str(brand),
            "task_id": str(task),
            "action_type": "manual_website_fix",
            "reason": "P1-08 T2 同品牌合法审批",
            "reviewer": spoofed_reviewer,
        },
        headers=_auth(owner["token"]),
    )

    assert resp.status_code == 201, f"T2 合法审批创建失败: {resp.status_code} {resp.text}"
    body = resp.json()
    approval_id = uuid.UUID(body["id"])
    env["approvals"].append(approval_id)
    assert uuid.UUID(str(body["brand_id"])) == brand
    assert uuid.UUID(str(body["task_id"])) == task
    assert body["action_type"] == "manual_website_fix"
    assert body["status"] == "pending"

    with SessionLocal() as db:
        row = db.get(ApprovalRequest, approval_id)
        task_row = db.get(GrowthTask, task)
    assert row.brand_id == task_row.brand_id == brand
    assert row.task_id == task_row.id == task
    assert row.action_type == task_row.suggested_action == "manual_website_fix"
    assert row.reviewer != spoofed_reviewer, "请求体 reviewer 不得覆盖审核主体"

    spoofed_review_reviewer = str(uuid.uuid4())
    reviewed = client.post(
        f"/api/v1/growth/approvals/{approval_id}/review",
        json={
            "status": "approved",
            "reviewer": spoofed_review_reviewer,
            "review_note": "P1-10E-R1 reviewer 绑定验证",
        },
        headers=_auth(owner["token"]),
    )
    assert reviewed.status_code == 200, reviewed.text
    with SessionLocal() as db:
        reviewed_row = db.get(ApprovalRequest, approval_id)
    assert reviewed_row.reviewer == f"user:{owner['user_id']}"
    assert reviewed_row.reviewer != spoofed_review_reviewer


# =========================================================================== #
# T3：不存在的 task_id
# =========================================================================== #
def test_t3_missing_task_returns_404_without_side_effect(env) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t3")
    missing_task = uuid.uuid4()

    before = _count(ApprovalRequest)
    resp = client.post(
        "/api/v1/growth/approvals",
        json={
            "brand_id": str(brand),
            "task_id": str(missing_task),
            "action_type": "manual_website_fix",
            "reason": "P1-08 T3 不存在任务",
        },
        headers=_auth(owner["token"]),
    )

    assert resp.status_code == 404, f"T3 预期 404，实际 {resp.status_code} {resp.text}"
    assert _count(ApprovalRequest) == before
    assert _count(ApprovalRequest, task_id=missing_task) == 0


# =========================================================================== #
# T4：伪造 action_type
# =========================================================================== #
def test_t4_forged_action_type_rejected(env) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t4")
    task = _make_task(env, brand, "t4", action="manual_website_fix")

    before = _count(ApprovalRequest)
    resp = client.post(
        "/api/v1/growth/approvals",
        json={
            "brand_id": str(brand),
            "task_id": str(task),
            "action_type": "external_publish",
            "reason": "P1-08 T4 伪造动作类型",
        },
        headers=_auth(owner["token"]),
    )

    assert resp.status_code == 422, f"T4 预期 422，实际 {resp.status_code} {resp.text}"
    assert _count(ApprovalRequest) == before, "T4 动作不一致仍创建审批"
    assert _count(ApprovalRequest, task_id=task) == 0
    assert _task_row(task).status == "open"


# =========================================================================== #
# T5：跨品牌品牌权限拒绝
# =========================================================================== #
def test_t5_cross_brand_permission_denied(env) -> None:
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t5-a")
    brand_b = _make_brand(env, owner["org_id"], "t5-b")
    attacker = _make_user(env, owner["org_id"], "viewer", [(brand_a, "brand_manager")])
    task_b = _make_task(env, brand_b, "t5")

    before = _count(ApprovalRequest)
    resp = client.post(
        "/api/v1/growth/approvals",
        json={
            "brand_id": str(brand_b),
            "task_id": str(task_b),
            "action_type": "manual_website_fix",
            "reason": "P1-08 T5 跨品牌权限",
        },
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 403, f"T5 预期 403，实际 {resp.status_code} {resp.text}"
    assert _count(ApprovalRequest) == before, "T5 拒绝后仍新增审批记录"
    assert _count(ApprovalRequest, task_id=task_b) == 0
    assert _task_row(task_b).status == "open"


# =========================================================================== #
# T6：无 task_id 的审批保留品牌级授权
# =========================================================================== #
def test_t6_approval_without_task_keeps_brand_scope(env) -> None:
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t6-a")
    brand_b = _make_brand(env, owner["org_id"], "t6-b")
    manager = _make_user(env, owner["org_id"], "viewer", [(brand_a, "brand_manager")])

    ok = client.post(
        "/api/v1/growth/approvals",
        json={
            "brand_id": str(brand_a),
            "action_type": "external_publish",
            "reason": "P1-08 T6 无任务合法审批",
        },
        headers=_auth(manager["token"]),
    )
    assert ok.status_code == 201, f"T6 有品牌权限仍被拒绝: {ok.status_code} {ok.text}"
    approval_id = uuid.UUID(ok.json()["id"])
    env["approvals"].append(approval_id)
    with SessionLocal() as db:
        row = db.get(ApprovalRequest, approval_id)
    assert row.brand_id == brand_a and row.task_id is None
    assert row.action_type == "external_publish"

    before = _count(ApprovalRequest)
    denied = client.post(
        "/api/v1/growth/approvals",
        json={
            "brand_id": str(brand_b),
            "action_type": "external_publish",
            "reason": "P1-08 T6 无任务跨品牌审批",
        },
        headers=_auth(manager["token"]),
    )
    assert denied.status_code == 403, f"T6 无品牌权限未被拒绝: {denied.status_code} {denied.text}"
    assert _count(ApprovalRequest) == before
    assert _count(ApprovalRequest, brand_id=brand_b) == 0


# =========================================================================== #
# T7：审批审核时关联任务品牌不一致
# =========================================================================== #
def test_t7_review_rejects_brand_mismatch(env) -> None:
    owner_a = _register(env)
    owner_b = _register(env)
    brand_a = _make_brand(env, owner_a["org_id"], "t7-a")
    brand_b = _make_brand(env, owner_b["org_id"], "t7-b")
    task_b = _make_task(env, brand_b, "t7")
    legacy = _make_approval(env, brand_a, task_b, "manual_website_fix", status="pending")

    resp = client.post(
        f"/api/v1/growth/approvals/{legacy}/review",
        json={"status": "approved", "review_note": "p1a8"},
        headers=_auth(owner_a["token"]),
    )

    assert resp.status_code == 422, f"T7 预期 422，实际 {resp.status_code} {resp.text}"
    with SessionLocal() as db:
        row = db.get(ApprovalRequest, legacy)
    assert row.status == "pending", "T7 审核被拒后审批状态被改写"
    assert row.reviewer is None and row.reviewed_at is None
    assert _task_row(task_b).status == "open"


# =========================================================================== #
# T8：执行器拒绝跨品牌历史审批
# =========================================================================== #
def test_t8_executor_rejects_cross_brand_legacy_approval(env, monkeypatch) -> None:
    owner_a = _register(env)
    owner_b = _register(env)
    brand_a = _make_brand(env, owner_a["org_id"], "t8-a")
    brand_b = _make_brand(env, owner_b["org_id"], "t8-b")
    task_b = _make_task(env, brand_b, "t8", action="manual_website_fix")
    approval = _make_approval(
        env, brand_a, task_b, "manual_website_fix", status="approved",
        reviewer=str(owner_a["user_id"]),
    )
    calls = _stub_tool(monkeypatch)

    from app.growth.executor import execute_task

    result = execute_task(
        str(task_b),
        approved=True,
        execution_context=_ctx(owner_a["user_id"], brand_a, brand_b),
    )

    assert result.get("status") == "blocked", f"T8 未 blocked: {result}"
    assert calls == [], "T8 跨品牌审批仍触发工具调用"
    assert _task_row(task_b).status == "blocked"
    assert _count(GrowthRetest, task_id=task_b) == 0, "T8 拒绝执行却创建复测"
    events = _log_events(task_b)
    assert "start" not in events and "success" not in events
    assert _approval_row(approval).status == "approved"  # 执行器不篡改审批记录


# =========================================================================== #
# T9：执行器拒绝动作类型不一致的审批
# =========================================================================== #
def test_t9_executor_rejects_action_mismatch(env, monkeypatch) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t9")
    task = _make_task(env, brand, "t9", action="manual_website_fix")
    _make_approval(
        env, brand, task, "external_publish", status="approved",
        reviewer=str(owner["user_id"]),
    )
    calls = _stub_tool(monkeypatch)

    from app.growth.executor import execute_task

    result = execute_task(
        str(task),
        approved=True,
        execution_context=_ctx(owner["user_id"], brand),
    )

    assert result.get("status") == "blocked", f"T9 未 blocked: {result}"
    assert calls == [], "T9 动作不一致审批仍触发工具调用"
    assert _task_row(task).status == "blocked"
    assert _count(GrowthRetest, task_id=task) == 0
    assert "start" not in _log_events(task)


# =========================================================================== #
# T10：合法审批执行
# =========================================================================== #
def test_t10_valid_approval_executes_once(env, monkeypatch) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t10")
    task = _make_task(env, brand, "t10", action="website_audit", requires_approval=True)
    approval = _make_approval(
        env, brand, task, "website_audit", status="approved",
        reviewer=str(owner["user_id"]),
    )
    calls = _stub_tool(monkeypatch)

    from app.growth.executor import execute_task

    result = execute_task(
        str(task),
        approved=True,
        execution_context=_ctx(owner["user_id"], brand),
    )

    assert result.get("status") == "done", f"T10 合法审批未执行: {result}"
    assert len(calls) == 1, f"T10 工具调用次数异常: {calls}"
    assert calls[0][0] == "website_audit"
    row = _task_row(task)
    assert row.status == "done"
    assert row.result_summary
    events = _log_events(task)
    assert "start" in events and "success" in events
    assert _approval_row(approval).status == "approved"
    assert _count(GrowthRetest, task_id=task) == 1, "T10 正常执行后未按设计创建复测"
    assert "retest_scheduled" in events


# =========================================================================== #
# T11：缺少审批
# =========================================================================== #
def test_t11_missing_approval_blocked(env, monkeypatch) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t11")
    task = _make_task(env, brand, "t11", action="manual_website_fix")
    calls = _stub_tool(monkeypatch)

    from app.growth.executor import execute_task

    result = execute_task(
        str(task),
        approved=True,
        execution_context=_ctx(owner["user_id"], brand),
    )

    assert result.get("status") == "blocked", f"T11 未 blocked: {result}"
    assert calls == []
    assert _task_row(task).status == "blocked"
    assert _count(GrowthRetest, task_id=task) == 0
    assert "start" not in _log_events(task)


# =========================================================================== #
# T12：无审批任务正常执行
# =========================================================================== #
def test_t12_task_without_approval_executes(env, monkeypatch) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t12")
    task = _make_task(
        env, brand, "t12", action="generate_geo_content", requires_approval=False,
    )
    calls = _stub_tool(monkeypatch)

    from app.growth.executor import execute_task

    result = execute_task(
        str(task),
        approved=False,
        execution_context=_ctx(owner["user_id"], brand),
    )

    assert result.get("status") == "done", f"T12 普通任务被误伤: {result}"
    assert len(calls) == 1 and calls[0][0] == "growth_plan"
    row = _task_row(task)
    assert row.status == "done"
    assert "start" in _log_events(task) and "success" in _log_events(task)
    assert _count(GrowthRetest, task_id=task) == 1, "T12 正常执行后复测流程被破坏"
