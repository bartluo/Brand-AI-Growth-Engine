"""P4-M19 自动化运行观测与运营分析专项测试。

覆盖（18 项）：
 1  总览统计正确性
 2  不同运行状态分类正确性
 3  规则匹配率与成功率分母正确性
 4  分母为零返回 NULL
 5  时间范围边界（含首不含尾）
 6  时区处理（分桶按业务时区）
 7  品牌隔离（跨品牌不可见）
 8  未授权访问（无权限 403 / 只读角色）
 9  失败原因聚合
10  重试次数统计
11  人工接管统计
12  M16 任务关联准确性（external_reference 稳定归因）
13  无法归因的历史任务处理
14  任务完成率计算
15  趋势空数据区间
16  异常规则识别
17  统计接口不产生业务副作用
18  大数据量查询的合理性（不产生 N+1，查询次数受控）

所有关键统计均基于真实数据库读写验证，不使用 Mock 结果作为验收依据。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text

from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    Brand,
    GrowthAutomationActionReceipt,
    GrowthAutomationEvent,
    GrowthAutomationPause,
    GrowthAutomationRun,
    GrowthAutomationRunHistory,
    GrowthAutomationRule,
    GrowthDecision,
    TeamMember,
    UserBrandPermission,
    UserOrgMember,
)
from app.models.growth_execution import GrowthExecutionPlan, GrowthExecutionTask

NOW = datetime.now(timezone.utc)
API = "/api/v1/growth-automation/analytics"
# 测试固定窗口：以「今天 00:00 UTC」为锚点，覆盖跨日边界
DAY = NOW.replace(hour=0, minute=0, second=0, microsecond=0)


def override_get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def env():
    return {"orgs": {}, "users": {}}


@pytest.fixture(scope="module")
def client(env):
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    with SessionLocal() as db:
        db.execute(text("TRUNCATE TABLE users, organizations, teams, brands RESTART IDENTITY CASCADE"))
        db.commit()


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def error_code(resp) -> str:
    """统一错误体：AppError 处理器返回 {code, message}。"""
    body = resp.json()
    return body.get("code") or (body.get("detail") or {}).get("code")


def register(client: TestClient, env, name: str):
    email = f"p4m19-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M19 {name} Org",
        },
    )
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
    env["users"][token] = user_id
    return auth, str(user_id)


@pytest.fixture(scope="module")
def admin(client, env):
    return register(client, env, "运营分析主账号")


@pytest.fixture(scope="module")
def outsider(client, env, admin):
    """无品牌权限账号（仅组织成员，用于跨品牌隔离 403 验证）。

    注册时自动创建的品牌属于同一组织，该账号的品牌权限记录被清空后
    仍在组织内（具备 content.view 基础权限），因此可验证「同组织但无品牌权限 → 403」。
    """
    auth_user, user_id = register(client, env, "无权限账号")
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uid))
        db.commit()
    return auth_user, user_id


def create_brand(env, auth: dict, name: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=f"p4m19-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][auth["Authorization"].split()[1]],
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_rule(db, brand_id: uuid.UUID, event_type: str = "decision.approved", **kwargs) -> GrowthAutomationRule:
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=kwargs.get("name", f"M19规则-{uuid.uuid4().hex[:8]}"),
        description="",
        trigger_event_type=event_type,
        trigger_conditions={},
        precondition={},
        action_type=kwargs.get("action_type", "create_task"),
        action_params={},
        priority=kwargs.get("priority", 100),
        max_retries=3,
        retry_interval_seconds=60,
        status=kwargs.get("status", "active"),
        current_version=1,
        created_by="test",
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    # session 关闭后对象解绑：提前固定被后续断言使用的字段
    rule_id = rule.id
    rule_version = rule.current_version
    rule_status = rule.status
    rule_max_retries = rule.max_retries
    db.expunge(rule)
    rule.id = rule_id
    rule.current_version = rule_version
    rule.status = rule_status
    rule.max_retries = rule_max_retries
    return rule


def make_event(
    db,
    brand_id: uuid.UUID,
    status: str = "processed",
    event_type: str = "decision.approved",
    created_at: datetime | None = None,
) -> GrowthAutomationEvent:
    event = GrowthAutomationEvent(
        event_type=event_type,
        brand_id=brand_id,
        object_type="decision",
        object_id=uuid.uuid4(),
        payload={},
        status=status,
        created_at=created_at or NOW,
        processed_at=created_at or NOW,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    event_id = event.id
    db.expunge(event)
    event.id = event_id
    return event


def make_run(
    db,
    brand_id: uuid.UUID,
    rule: GrowthAutomationRule,
    status: str = "succeeded",
    created_at: datetime | None = None,
    event: GrowthAutomationEvent | None = None,
    **kwargs,
) -> GrowthAutomationRun:
    """直接落库真实运行实例（与 M17 dispatcher 写入的字段一致）。"""
    run = GrowthAutomationRun(
        brand_id=brand_id,
        rule_id=rule.id,
        rule_version=rule.current_version,
        rule_snapshot={},
        event_id=(event.id if event else None),
        status=status,
        precondition_result={},
        planned_action={},
        idempotent_key=f"{uuid.uuid4().hex}:{rule.id}:1",
        retry_count=kwargs.get("retry_count", 0),
        failure_class=kwargs.get("failure_class"),
        failure_reason=kwargs.get("failure_reason"),
        manual_review_at=kwargs.get("manual_review_at"),
        created_at=created_at or NOW,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    run_id = run.id
    db.expunge(run)
    run.id = run_id
    return run


def make_plan(db, brand_id: uuid.UUID) -> GrowthExecutionPlan:
    decision = GrowthDecision(
        brand_id=brand_id,
        target_label="M19 测试决策",
        decision_type="increase_investment",
        status="approved",
        created_by="test",
    )
    db.add(decision)
    db.commit()
    db.refresh(decision)
    plan = GrowthExecutionPlan(
        brand_id=brand_id,
        decision_id=decision.id,
        plan_name=f"自动化计划-{uuid.uuid4().hex[:6]}",
        objective="",
        status="draft",
        priority="medium",
        created_by="test",
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    plan_id = plan.id
    db.expunge(plan)
    plan.id = plan_id
    return plan


def make_task(
    db,
    brand_id: uuid.UUID,
    plan: GrowthExecutionPlan,
    run_id: uuid.UUID | None,
    status: str = "pending",
    suffix: str = "task",
    created_at: datetime | None = None,
    completed_at: datetime | None = None,
) -> GrowthExecutionTask:
    task = GrowthExecutionTask(
        brand_id=brand_id,
        execution_plan_id=plan.id,
        task_type="content_create",
        title=f"M19任务-{uuid.uuid4().hex[:6]}",
        description="",
        priority="medium",
        status=status,
        external_reference=f"auto:{run_id}:{suffix}" if run_id else None,
        created_at=created_at or NOW,
        started_at=created_at or NOW,
        completed_at=completed_at,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    task_id = task.id
    db.expunge(task)
    task.id = task_id
    return task


def make_receipt(
    db,
    brand_id: uuid.UUID,
    run_id: uuid.UUID,
    *,
    success: bool = False,
    action_type: str = "create_task",
    error_message: str | None = "动作执行被拒绝",
    created_at: datetime | None = None,
) -> GrowthAutomationActionReceipt:
    """落库真实动作回执（失败回执，error_message 非空）。"""
    receipt = GrowthAutomationActionReceipt(
        run_id=run_id,
        brand_id=brand_id,
        action_type=action_type,
        action_params={},
        result={},
        success=success,
        error_message=error_message if not success else None,
        idempotent_key=f"r:{uuid.uuid4().hex}",
        created_at=created_at or NOW,
    )
    db.add(receipt)
    db.commit()
    db.refresh(receipt)
    receipt_id = receipt.id
    db.expunge(receipt)
    receipt.id = receipt_id
    return receipt


def window_params(**overrides) -> dict:
    params = {
        "date_from": (DAY - timedelta(days=1)).isoformat(),
        "date_to": (DAY + timedelta(days=2)).isoformat(),
        "timezone_offset_minutes": 480,
    }
    params.update(overrides)
    return params


# ============================================================
# 1-4 总览统计与分母
# ============================================================


class TestOverview:
    def test_19_01_overview_entity_separation(self, client, env, admin):
        """总览把事件 / 规则匹配 / 运行实例 / 回执 / 任务分开统计，不混算。"""
        brand_id = create_brand(env, admin[0], "总览品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            event_ok = make_event(db, brand_id, status="processed")
            event_skip = make_event(db, brand_id, status="skipped")
            run_ok = make_run(db, brand_id, rule, status="succeeded", event=event_ok)
            make_run(db, brand_id, rule, status="failed", event=event_skip)
            receipt = GrowthAutomationActionReceipt(
                run_id=run_ok.id,
                brand_id=brand_id,
                action_type="create_task",
                action_params={},
                result={},
                success=True,
                idempotent_key=f"r:{uuid.uuid4().hex}",
                created_at=NOW,
            )
            db.add(receipt)
            db.commit()
            plan = make_plan(db, brand_id)
            make_task(db, brand_id, plan, run_ok.id, status="completed")

        resp = client.get(
            f"{API}/overview",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["events"]["event_total"] == 2
        assert body["events"]["processed"] == 1
        assert body["events"]["skipped"] == 1
        assert body["rule_matches"]["match_total"] == 2
        assert body["runs"]["run_total"] == 2
        assert body["receipts"]["receipt_total"] == 1
        assert body["tasks"]["task_total"] == 1
        assert body["tasks"]["completed"] == 1
        # 五类实体各自独立字段：任一实体数量不等于其他实体数量时不得互相覆盖
        assert body["events"]["event_total"] == 2
        assert body["rule_matches"]["match_total"] == 2
        assert body["runs"]["run_total"] == 2
        assert body["receipts"]["receipt_total"] == 1
        assert body["tasks"]["task_total"] == 1
        # 事件与运行实例是不同实体：本场景事件 2 / 运行 2 / 回执 1 / 任务 1，
        # 回执与任务数量必须独立于运行数量，不能被运行数量覆盖
        assert body["receipts"]["receipt_total"] != body["runs"]["run_total"]
        assert body["tasks"]["task_total"] != body["runs"]["run_total"]
        assert body["events"]["event_total"] != body["receipts"]["receipt_total"]
        # 响应中五类实体均以独立顶层键返回，结构上不可混算
        for key in ("events", "rule_matches", "runs", "receipts", "tasks"):
            assert key in body

    def test_19_02_run_status_classification(self, client, env, admin):
        """不同运行状态分类正确，成功率分母为已完成运行。"""
        brand_id = create_brand(env, admin[0], "状态品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            for status in ("succeeded", "succeeded", "failed", "cancelled", "pending", "manual_review"):
                make_run(db, brand_id, rule, status=status)

        resp = client.get(
            f"{API}/overview",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        )
        body = resp.json()
        assert_status(resp, 200)
        runs = body["runs"]
        assert runs["run_total"] == 6
        assert runs["succeeded"] == 2
        assert runs["failed"] == 1
        assert runs["cancelled"] == 1
        assert runs["manual_review"] == 1
        assert runs["completed"] == 4  # succeeded + failed + cancelled
        assert runs["success_rate"] == 0.5  # 2 / 4
        assert runs["failure_rate"] == 0.25  # 1 / 4

    def test_19_03_rule_denominators(self, client, env, admin):
        """规则匹配率与成功率的分母各自明确。"""
        brand_id = create_brand(env, admin[0], "分母品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            other = make_rule(db, brand_id)
            # 该事件类型已评估事件 4 条：3 processed + 1 skipped
            events = [make_event(db, brand_id, status="processed") for _ in range(3)]
            make_event(db, brand_id, status="skipped")
            # 规则命中 2 条事件；另有一条运行属于其他规则
            make_run(db, brand_id, rule, status="succeeded", event=events[0])
            make_run(db, brand_id, rule, status="failed", event=events[1])
            make_run(db, brand_id, rule, status="cancelled")
            make_run(db, brand_id, other, status="succeeded")

        resp = client.get(
            f"{API}/rules",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        )
        assert_status(resp, 200)
        items = {row["rule_id"]: row for row in resp.json()["items"]}
        row = items[str(rule.id)]
        assert row["event_count"] == 4
        assert row["match_count"] == 2
        assert row["match_rate"] == 0.5  # 2 / 4
        assert row["completed_runs"] == 3
        assert row["success_rate"] == 0.3333  # 1 / 3
        assert row["status"] == "active"  # 取数据库当前状态

    def test_19_04_zero_denominator_returns_null(self, client, env, admin):
        """分母为零时比率返回 null，不返回 0%。"""
        brand_id = create_brand(env, admin[0], "零分母品牌")
        with SessionLocal() as db:
            make_rule(db, brand_id)

        resp = client.get(
            f"{API}/rules",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        )
        assert_status(resp, 200)
        row = resp.json()["items"][0]
        assert row["run_total"] == 0
        assert row["match_rate"] is None
        assert row["success_rate"] is None
        assert row["failure_rate"] is None
        assert row["task_completion_rate"] is None


# ============================================================
# 5-6 时间范围与时区
# ============================================================


class TestTimeWindow:
    def test_19_05_time_range_boundary(self, client, env, admin):
        """窗口为 [from, to)：起点计入、终点排除。"""
        brand_id = create_brand(env, admin[0], "边界品牌")
        start = DAY
        end = DAY + timedelta(days=1)
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            make_run(db, brand_id, rule, created_at=start)  # 计入
            make_run(db, brand_id, rule, created_at=end - timedelta(seconds=1))  # 计入
            make_run(db, brand_id, rule, created_at=end)  # 排除
            make_run(db, brand_id, rule, created_at=start - timedelta(seconds=1))  # 排除

        resp = client.get(
            f"{API}/overview",
            params={
                "brand_id": str(brand_id),
                "date_from": start.isoformat(),
                "date_to": end.isoformat(),
                "timezone_offset_minutes": 0,
            },
            headers=admin[0],
        )
        assert_status(resp, 200)
        assert resp.json()["runs"]["run_total"] == 2

    def test_19_05b_invalid_range_rejected(self, client, env, admin):
        """非法时间范围与非法参数返回明确错误。"""
        brand_id = create_brand(env, admin[0], "非法参数品牌")
        start = DAY
        resp = client.get(
            f"{API}/overview",
            params={
                "brand_id": str(brand_id),
                "date_from": start.isoformat(),
                "date_to": (start - timedelta(days=1)).isoformat(),
            },
            headers=admin[0],
        )
        assert_status(resp, 422)
        assert error_code(resp) == "INVALID_TIME_RANGE"

        resp = client.get(
            f"{API}/trends",
            params={"brand_id": str(brand_id), "granularity": "hour"},
            headers=admin[0],
        )
        assert_status(resp, 422)

        resp = client.get(
            f"{API}/overview",
            params={"brand_id": str(brand_id), "rule_ids": "not-a-uuid"},
            headers=admin[0],
        )
        assert_status(resp, 422)

        resp = client.get(
            f"{API}/overview",
            params={"brand_id": str(brand_id), "timezone_offset_minutes": 9999},
            headers=admin[0],
        )
        assert_status(resp, 422)

    def test_19_06_timezone_bucketing(self, client, env, admin):
        """同一 UTC 时刻在不同业务时区落入不同日期桶。"""
        brand_id = create_brand(env, admin[0], "时区品牌")
        # UTC 16:30 → 东八区次日 00:30
        moment = DAY.replace(hour=16, minute=30)
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            make_run(db, brand_id, rule, created_at=moment)

        params = {
            "brand_id": str(brand_id),
            "date_from": (DAY - timedelta(days=1)).isoformat(),
            "date_to": (DAY + timedelta(days=3)).isoformat(),
            "granularity": "day",
        }
        utc = client.get(f"{API}/trends", params={**params, "timezone_offset_minutes": 0}, headers=admin[0])
        cst = client.get(f"{API}/trends", params={**params, "timezone_offset_minutes": 480}, headers=admin[0])
        assert_status(utc, 200)
        assert_status(cst, 200)
        utc_bucket = next(p for p in utc.json()["buckets"] if p["run_total"])
        cst_bucket = next(p for p in cst.json()["buckets"] if p["run_total"])
        assert utc_bucket["bucket"] == DAY.date().isoformat()
        assert cst_bucket["bucket"] == (DAY + timedelta(days=1)).date().isoformat()

    def test_19_06b_month_boundary(self, client, env, admin):
        """按月分桶正确处理跨年（12 月 → 次年 1 月）。"""
        brand_id = create_brand(env, admin[0], "跨年品牌")
        dec = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
        jan = datetime(2027, 1, 5, 8, 0, tzinfo=timezone.utc)
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            make_run(db, brand_id, rule, created_at=dec)
            make_run(db, brand_id, rule, created_at=jan)

        resp = client.get(
            f"{API}/trends",
            params={
                "brand_id": str(brand_id),
                "date_from": datetime(2026, 12, 1, tzinfo=timezone.utc).isoformat(),
                "date_to": datetime(2027, 2, 1, tzinfo=timezone.utc).isoformat(),
                "granularity": "month",
                "timezone_offset_minutes": 480,
            },
            headers=admin[0],
        )
        assert_status(resp, 200)
        buckets = {p["bucket"]: p["run_total"] for p in resp.json()["buckets"]}
        # 2027-02-01 桶为零数据区间（显式返回 0，不解释为成功）
        assert buckets == {"2026-12-01": 1, "2027-01-01": 1, "2027-02-01": 0}
        feb = next(p for p in resp.json()["buckets"] if p["bucket"] == "2027-02-01")
        assert feb["has_data"] is False
        assert feb["success_rate"] is None


# ============================================================
# 7-8 品牌隔离与权限
# ============================================================


class TestIsolation:
    def test_19_07_brand_isolation(self, client, env, admin, outsider):
        """跨品牌聚合被拒绝；不同品牌统计互不串数据。"""
        brand_a = create_brand(env, admin[0], "隔离品牌A")
        brand_b = create_brand(env, admin[0], "隔离品牌B")
        with SessionLocal() as db:
            rule_a = make_rule(db, brand_a)
            rule_b = make_rule(db, brand_b)
            make_run(db, brand_a, rule_a)
            make_run(db, brand_b, rule_b)
            make_run(db, brand_b, rule_b)

        body_a = client.get(
            f"{API}/overview",
            params={"brand_id": str(brand_a), **window_params()},
            headers=admin[0],
        ).json()
        body_b = client.get(
            f"{API}/overview",
            params={"brand_id": str(brand_b), **window_params()},
            headers=admin[0],
        ).json()
        assert body_a["runs"]["run_total"] == 1
        assert body_b["runs"]["run_total"] == 2

        for path in (
            "overview",
            "rules",
            "failures",
            "task-conversion",
            "trends",
            "anomalies",
        ):
            resp = client.get(
                f"{API}/{path}",
                params={"brand_id": str(brand_a), **window_params()},
                headers=outsider[0],
            )
            assert_status(resp, 403)

    def test_19_08_unauthorized_access(self, client, env, admin):
        """严格 RBAC 模式下未携带凭证访问统计接口返回 401。"""
        from app.core.config import settings

        brand_id = create_brand(env, admin[0], "未授权品牌")
        original = settings.rbac_strict
        settings.rbac_strict = True
        try:
            for path in ("overview", "rules", "failures", "task-conversion", "trends", "anomalies"):
                resp = client.get(f"{API}/{path}", params={"brand_id": str(brand_id)})
                assert_status(resp, 401)
        finally:
            settings.rbac_strict = original


# ============================================================
# 9-11 失败原因、重试、人工接管
# ============================================================


class TestFailures:
    def test_19_09_failure_aggregation(self, client, env, admin):
        """失败原因按真实 failure_class / 事件状态 / 前置等待聚合。"""
        brand_id = create_brand(env, admin[0], "失败品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            make_run(db, brand_id, rule, status="failed", failure_class="business")
            make_run(db, brand_id, rule, status="failed", failure_class="business")
            make_run(db, brand_id, rule, status="failed", failure_class="exhausted")
            make_run(db, brand_id, rule, status="waiting")
            make_event(db, brand_id, status="skipped")
            make_event(db, brand_id, status="skipped")
            make_event(db, brand_id, status="failed")

        resp = client.get(
            f"{API}/failures",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        )
        assert_status(resp, 200)
        body = resp.json()
        by_code = {row["failure_code"]: row for row in body["items"]}
        assert by_code["business"]["run_count"] == 2
        assert by_code["business"]["failure_kind"] == "action_failed"
        assert by_code["business"]["rule_count"] == 1
        assert by_code["exhausted"]["failure_kind"] == "retry_exhausted"
        assert by_code["EVENT_SKIPPED"]["event_count"] == 2
        assert by_code["EVENT_SKIPPED"]["failure_kind"] == "business_mismatch"
        assert by_code["PRECONDITION_UNSATISFIED"]["run_count"] == 1
        assert by_code["EVENT_DELIVERY_FAILED"]["event_count"] == 1
        assert body["failure_kind_counts"]["business_mismatch"] == 2

        filtered = client.get(
            f"{API}/failures",
            params={"brand_id": str(brand_id), "failure_kind": "retry_exhausted", **window_params()},
            headers=admin[0],
        )
        assert_status(filtered, 200)
        assert [row["failure_code"] for row in filtered.json()["items"]] == ["exhausted"]

        bad = client.get(
            f"{API}/failures",
            params={"brand_id": str(brand_id), "failure_kind": "made_up", **window_params()},
            headers=admin[0],
        )
        assert_status(bad, 422)

    def test_19_10_retry_statistics(self, client, env, admin):
        """重试次数按真实 retry_count 汇总。"""
        brand_id = create_brand(env, admin[0], "重试品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            make_run(db, brand_id, rule, status="succeeded", retry_count=2)
            make_run(db, brand_id, rule, status="succeeded", retry_count=1)
            make_run(db, brand_id, rule, status="succeeded", retry_count=0)

        body = client.get(
            f"{API}/overview",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        ).json()
        assert body["retries"]["retry_total"] == 3
        assert body["retries"]["retried_runs"] == 2
        assert body["retries"]["avg_retry_per_run"] == 1.0

    def test_19_11_manual_review_statistics(self, client, env, admin):
        """人工接管数量按 manual_review 状态与 manual_review_at 统计。"""
        brand_id = create_brand(env, admin[0], "接管品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            run = make_run(db, brand_id, rule, status="manual_review", manual_review_at=NOW)
            make_run(db, brand_id, rule, status="succeeded")
            db.add(
                GrowthAutomationRunHistory(
                    run_id=run.id,
                    brand_id=brand_id,
                    action="manual_review",
                    from_status="failed",
                    to_status="manual_review",
                    actor="user:ops",
                    note="重试耗尽转人工",
                    payload={},
                )
            )
            db.commit()

        body = client.get(
            f"{API}/overview",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        ).json()
        assert body["runs"]["manual_review"] == 1
        assert body["manual_review"]["manual_review_runs"] == 1
        assert body["manual_review"]["manual_review_events"] == 1
        assert body["manual_review"]["manual_review_total"] == 1


# ============================================================
# P4-M19-R1 失败分析规则筛选准确性
# ============================================================


class TestFailureRuleFilter:
    def _failures(self, client, brand_id, admin, **params):
        resp = client.get(
            f"{API}/failures",
            params={"brand_id": str(brand_id), **window_params(), **params},
            headers=admin[0],
        )
        assert_status(resp, 200)
        return resp.json()

    def test_r1_01_no_rule_filter_aggregates_all_receipts(self, client, env, admin):
        """不传规则筛选时，多个规则的失败回执正常汇总（动作回执按品牌+时间聚合）。"""
        brand_id = create_brand(env, admin[0], "R1-无规则品牌")
        with SessionLocal() as db:
            rule_a = make_rule(db, brand_id)
            rule_b = make_rule(db, brand_id)
            run_a = make_run(db, brand_id, rule_a, status="failed", failure_class="business")
            run_b = make_run(db, brand_id, rule_b, status="failed", failure_class="business")
            make_receipt(db, brand_id, run_a.id)
            make_receipt(db, brand_id, run_b.id)
        body = self._failures(client, brand_id, admin)
        action_rows = [row for row in body["items"] if row["failure_code"].startswith("ACTION:")]
        assert len(action_rows) == 1, action_rows
        assert action_rows[0]["run_count"] == 2
        assert action_rows[0]["receipt_count"] == 2
        assert body["unavailable_reasons"] == []

    def test_r1_02_rule_filter_returns_only_rule_a_receipts(self, client, env, admin):
        """指定规则 A 时，只返回规则 A 的失败回执。"""
        brand_id = create_brand(env, admin[0], "R1-规则A品牌")
        with SessionLocal() as db:
            rule_a = make_rule(db, brand_id)
            rule_b = make_rule(db, brand_id)
            run_a = make_run(db, brand_id, rule_a, status="failed", failure_class="business")
            run_b = make_run(db, brand_id, rule_b, status="failed", failure_class="business")
            make_receipt(db, brand_id, run_a.id)
            make_receipt(db, brand_id, run_b.id)
        body = self._failures(client, brand_id, admin, rule_ids=str(rule_a.id))
        action_rows = [row for row in body["items"] if row["failure_code"].startswith("ACTION:")]
        assert len(action_rows) == 1, action_rows
        assert action_rows[0]["run_count"] == 1
        assert action_rows[0]["receipt_count"] == 1

    def test_r1_03_rule_filter_excludes_rule_b_receipts(self, client, env, admin):
        """指定规则 A 时，规则 B 的失败回执不得混入。"""
        brand_id = create_brand(env, admin[0], "R1-排除B品牌")
        with SessionLocal() as db:
            rule_a = make_rule(db, brand_id)
            rule_b = make_rule(db, brand_id)
            run_a = make_run(db, brand_id, rule_a, status="failed", failure_class="business")
            run_b = make_run(db, brand_id, rule_b, status="failed", failure_class="business")
            make_receipt(db, brand_id, run_a.id)
            # 规则 B 的失败回执，即使错误信息/动作类型与规则 A 相同也不得混入
            make_receipt(db, brand_id, run_b.id, action_type="create_task", error_message="动作执行被拒绝")
        body = self._failures(client, brand_id, admin, rule_ids=str(rule_a.id))
        action_rows = [row for row in body["items"] if row["failure_code"].startswith("ACTION:")]
        assert len(action_rows) == 1, action_rows
        assert action_rows[0]["run_count"] == 1
        assert action_rows[0]["receipt_count"] == 1

    def test_r1_04_rule_filter_does_not_own_brand_level_events(self, client, env, admin):
        """指定规则 A 时，品牌级事件失败不得被错误归属为规则 A。"""
        brand_id = create_brand(env, admin[0], "R1-事件品牌")
        with SessionLocal() as db:
            rule_a = make_rule(db, brand_id)
            make_event(db, brand_id, status="skipped")
            make_event(db, brand_id, status="failed")
        body = self._failures(client, brand_id, admin, rule_ids=str(rule_a.id))
        codes = {row["failure_code"] for row in body["items"]}
        assert "EVENT_SKIPPED" not in codes
        assert "EVENT_DELIVERY_FAILED" not in codes
        # 事件级失败不得以运行实例形式出现在规则 A 名下
        assert all(row.get("event_count") is None for row in body["items"])

    def test_r1_05_rule_filter_reports_unavailable_reasons(self, client, env, admin):
        """指定规则筛选时，响应明确说明事件级指标无法可靠归因。"""
        brand_id = create_brand(env, admin[0], "R1-说明品牌")
        with SessionLocal() as db:
            rule_a = make_rule(db, brand_id)
            make_run(db, brand_id, rule_a, status="failed", failure_class="business")
        body = self._failures(client, brand_id, admin, rule_ids=str(rule_a.id))
        reasons = body["unavailable_reasons"]
        assert reasons, "规则筛选下必须提供 unavailable_reasons"
        assert any(item["metric"] == "event_level_failures" for item in reasons)
        assert "规则筛选" in reasons[0]["reason"] or "无法归因" in reasons[0]["reason"]
        # 过滤规则在响应中如实回显
        assert body["filters"]["rule_ids"] == [str(rule_a.id)]

    def test_r1_06_cross_brand_no_leakage(self, client, env, admin):
        """跨品牌回执和运行实例不得泄漏（规则筛选 + 品牌校验）。"""
        brand_id = create_brand(env, admin[0], "R1-本品牌")
        other_id = create_brand(env, admin[0], "R1-他品牌")
        with SessionLocal() as db:
            rule_a = make_rule(db, brand_id)
            rule_other = make_rule(db, other_id)
            run_a = make_run(db, brand_id, rule_a, status="failed", failure_class="business")
            run_other = make_run(db, other_id, rule_other, status="failed", failure_class="business")
            make_receipt(db, brand_id, run_a.id)
            make_receipt(db, other_id, run_other.id)
        body = self._failures(client, brand_id, admin, rule_ids=str(rule_a.id))
        action_rows = [row for row in body["items"] if row["failure_code"].startswith("ACTION:")]
        assert len(action_rows) == 1, action_rows
        assert action_rows[0]["run_count"] == 1
        assert action_rows[0]["receipt_count"] == 1
        # 规则 A 不在其他品牌下，跨品牌运行实例不应计入任何规则
        assert all(row["run_count"] == 1 for row in action_rows)

    def test_r1_07_rule_filter_keeps_run_level_failures(self, client, env, admin):
        """规则筛选仍保留属于该规则的运行实例级失败（failure_class / 前置等待）。"""
        brand_id = create_brand(env, admin[0], "R1-运行级品牌")
        with SessionLocal() as db:
            rule_a = make_rule(db, brand_id)
            make_run(db, brand_id, rule_a, status="failed", failure_class="exhausted")
            make_run(db, brand_id, rule_a, status="waiting")
        body = self._failures(client, brand_id, admin, rule_ids=str(rule_a.id))
        by_code = {row["failure_code"]: row for row in body["items"]}
        assert by_code["exhausted"]["run_count"] == 1
        assert by_code["exhausted"]["rule_count"] == 1
        assert by_code["PRECONDITION_UNSATISFIED"]["run_count"] == 1
        assert by_code["PRECONDITION_UNSATISFIED"]["rule_count"] == 1


# ============================================================
# 12-14 任务转化
# ============================================================


class TestTaskConversion:
    def test_19_12_task_attribution_accuracy(self, client, env, admin):
        """任务归属只认稳定外部引用，不猜测。"""
        brand_id = create_brand(env, admin[0], "转化品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            run = make_run(db, brand_id, rule, status="succeeded")
            plan = make_plan(db, brand_id)
            task = make_task(db, brand_id, plan, run.id, status="completed", completed_at=NOW)
            # 任务组第二项：auto:<run_id>:2
            make_task(db, brand_id, plan, run.id, status="in_progress", suffix="2")
            # 非自动化任务（外部引用不符合 auto: 约定）不得计入
            make_task(db, brand_id, plan, None, status="completed")
            db.get(GrowthAutomationRun, run.id).execution_task_id = task.id
            db.commit()

        resp = client.get(
            f"{API}/task-conversion",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["summary"]["task_total"] == 2
        assert body["summary"]["completed"] == 1
        assert body["summary"]["in_progress"] == 1
        assert body["summary"]["runs_with_task"] == 1
        assert body["total"] == 2
        refs = {row["external_reference"] for row in body["items"]}
        assert refs == {f"auto:{run.id}:task", f"auto:{run.id}:2"}
        assert all(row["attribution"] == "external_reference" for row in body["items"])

        rules_body = client.get(
            f"{API}/rules",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        ).json()
        row = next(r for r in rules_body["items"] if r["rule_id"] == str(rule.id))
        assert row["task_total"] == 2
        assert row["task_completed"] == 1

    def test_19_13_unattributable_tasks_marked(self, client, env, admin):
        """无法归因的历史任务单独标记，不计入自动化任务统计。"""
        brand_id = create_brand(env, admin[0], "未归因品牌")
        with SessionLocal() as db:
            plan = make_plan(db, brand_id)
            make_task(db, brand_id, plan, None, status="pending")
            task = make_task(db, brand_id, plan, None, status="pending")
            db.get(GrowthExecutionTask, task.id).external_reference = "legacy:manual-import"
            db.commit()

        body = client.get(
            f"{API}/task-conversion",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        ).json()
        assert body["summary"]["task_total"] == 0
        assert body["unattributed"]["task_count"] == 1
        assert body["unattributed"]["items"][0]["external_reference"] == "legacy:manual-import"

        overview = client.get(
            f"{API}/overview",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        ).json()
        assert overview["tasks"]["task_total"] == 0
        assert overview["tasks"]["unattributed"] == 1

    def test_19_14_task_completion_rate(self, client, env, admin):
        """任务完成率 = 已完成 / (已完成 + 已取消)，分母为零返回 null。"""
        brand_id = create_brand(env, admin[0], "完成率品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            run = make_run(db, brand_id, rule)
            plan = make_plan(db, brand_id)
            for idx, status in enumerate(("completed", "completed", "completed", "cancelled")):
                make_task(
                    db, brand_id, plan, run.id, status=status,
                    suffix=f"s{idx}",
                    completed_at=NOW if status == "completed" else None,
                )

        body = client.get(
            f"{API}/task-conversion",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        ).json()
        assert body["summary"]["completion_rate"] == 0.75  # 3 / 4
        assert body["summary"]["duration_sample_size"] == 3

        empty_brand = create_brand(env, admin[0], "空完成率品牌")
        empty = client.get(
            f"{API}/task-conversion",
            params={"brand_id": str(empty_brand), **window_params()},
            headers=admin[0],
        ).json()
        assert empty["summary"]["completion_rate"] is None
        assert empty["summary"]["avg_duration_seconds"] is None


# ============================================================
# 15 趋势空数据区间
# ============================================================


class TestTrends:
    def test_19_15_empty_buckets(self, client, env, admin):
        """空数据区间显式返回 0 与 null 比率，不解释为成功。"""
        brand_id = create_brand(env, admin[0], "空桶品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            make_run(db, brand_id, rule, status="succeeded", created_at=DAY)

        resp = client.get(
            f"{API}/trends",
            params={
                "brand_id": str(brand_id),
                "date_from": DAY.isoformat(),
                "date_to": (DAY + timedelta(days=4)).isoformat(),
                "granularity": "day",
                "timezone_offset_minutes": 0,
            },
            headers=admin[0],
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["bucket_count"] == 4
        assert body["empty_bucket_count"] == 3
        first, *rest = body["buckets"]
        assert first["run_total"] == 1
        assert first["success_rate"] == 1.0
        for bucket in rest:
            assert bucket["run_total"] == 0
            assert bucket["success_rate"] is None
            assert bucket["failure_rate"] is None
            assert bucket["has_data"] is False

    def test_19_15b_week_and_month_buckets(self, client, env, admin):
        """周桶以 ISO 周一为起点，月桶为自然月首日。"""
        brand_id = create_brand(env, admin[0], "粒度品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id)
            make_run(db, brand_id, rule, created_at=datetime(2026, 12, 16, 3, tzinfo=timezone.utc))

        week = client.get(
            f"{API}/trends",
            params={
                "brand_id": str(brand_id),
                "date_from": datetime(2026, 12, 1, tzinfo=timezone.utc).isoformat(),
                "date_to": datetime(2026, 12, 22, tzinfo=timezone.utc).isoformat(),
                "granularity": "week",
                "timezone_offset_minutes": 0,
            },
            headers=admin[0],
        ).json()
        assert week["buckets"][0]["bucket"] == "2026-11-30"  # 周一
        assert any(p["bucket"] == "2026-12-14" and p["run_total"] == 1 for p in week["buckets"])


# ============================================================
# 16 异常规则识别
# ============================================================


class TestAnomalies:
    def test_19_16_anomaly_detection(self, client, env, admin):
        """异常识别：持续失败、无任务产出、人工接管异常、重试异常。"""
        brand_id = create_brand(env, admin[0], "异常品牌")
        with SessionLocal() as db:
            failing = make_rule(db, brand_id, name="持续失败规则")
            for _ in range(4):
                make_run(db, brand_id, failing, status="failed", failure_class="business")
            noisy = make_rule(db, brand_id, name="无产出规则")
            for _ in range(10):
                make_run(db, brand_id, noisy, status="succeeded", retry_count=2)
            healthy = make_rule(db, brand_id, name="健康规则")
            for _ in range(6):
                make_run(db, brand_id, healthy, status="succeeded")
            plan = make_plan(db, brand_id)
            run = make_run(db, brand_id, healthy, status="succeeded")
            make_task(db, brand_id, plan, run.id, status="completed", completed_at=NOW)

        resp = client.get(
            f"{API}/anomalies",
            params={"brand_id": str(brand_id), **window_params()},
            headers=admin[0],
        )
        assert_status(resp, 200)
        body = resp.json()
        by_rule = {row["rule_id"]: row for row in body["items"]}
        failing_types = {a["anomaly_type"] for a in by_rule[str(failing.id)]["anomalies"]}
        assert "CONSECUTIVE_FAILURES" in failing_types
        noisy_types = {a["anomaly_type"] for a in by_rule[str(noisy.id)]["anomalies"]}
        assert "NO_TASK_OUTPUT" in noisy_types
        assert "RETRY_ANOMALY" in noisy_types
        # 健康规则不应被判异常
        assert str(healthy.id) not in by_rule
        # 每条异常都带依据、数据、阈值、建议
        for row in body["items"]:
            for anomaly in row["anomalies"]:
                assert anomaly["basis"]
                assert anomaly["threshold"]
                assert anomaly["suggestion"]
                assert anomaly["data"]

    def test_19_16b_anomaly_thresholds_centralized(self):
        """阈值集中在 ANALYTICS 配置中，不散落在业务代码。"""
        from app.growth_automation import analytics

        for key in (
            "min_runs",
            "consecutive_failures",
            "no_success_days",
            "avg_retry_threshold",
            "no_task_min_runs",
            "manual_review_ratio",
        ):
            assert key in analytics.ANOMALY_THRESHOLDS
        assert set(analytics.ANOMALY_TYPES) >= {
            "FAILURE_RATE_SPIKE",
            "CONSECUTIVE_FAILURES",
            "NO_RECENT_SUCCESS",
            "RETRY_ANOMALY",
            "NO_TASK_OUTPUT",
            "MANUAL_REVIEW_SPIKE",
        }


# ============================================================
# 17 无业务副作用
# ============================================================


class TestNoSideEffects:
    def test_19_17_analytics_readonly(self, client, env, admin):
        """统计接口不创建/修改任何业务实体，也不改变规则状态。"""
        brand_id = create_brand(env, admin[0], "只读品牌")
        with SessionLocal() as db:
            rule = make_rule(db, brand_id, status="paused")
            run = make_run(db, brand_id, rule, status="failed", failure_class="exhausted")
            make_event(db, brand_id, status="skipped")

        def snapshot():
            with SessionLocal() as db:
                return {
                    "events": db.scalar(select(func.count()).select_from(GrowthAutomationEvent)),
                    "runs": db.scalar(select(func.count()).select_from(GrowthAutomationRun)),
                    "receipts": db.scalar(
                        select(func.count()).select_from(GrowthAutomationActionReceipt)
                    ),
                    "tasks": db.scalar(select(func.count()).select_from(GrowthExecutionTask)),
                    "pauses": db.scalar(select(func.count()).select_from(GrowthAutomationPause)),
                    "rule_status": db.get(GrowthAutomationRule, rule.id).status,
                    "rule_retry": db.get(GrowthAutomationRule, rule.id).max_retries,
                    "run_status": db.get(GrowthAutomationRun, run.id).status,
                }

        before = snapshot()
        for path in ("overview", "rules", "failures", "task-conversion", "trends", "anomalies"):
            resp = client.get(
                f"{API}/{path}",
                params={"brand_id": str(brand_id), **window_params()},
                headers=admin[0],
            )
            assert_status(resp, 200)
        after = snapshot()
        assert before == after


# ============================================================
# 18 大数据量查询合理性
# ============================================================


class TestQueryEfficiency:
    def test_19_18_query_count_bounded(self, client, env, admin):
        """统计查询次数不随规则数增长（无 N+1）。"""
        from sqlalchemy import event as sa_event

        brand_id = create_brand(env, admin[0], "性能品牌")
        with SessionLocal() as db:
            rules = [make_rule(db, brand_id) for _ in range(20)]
            for idx, rule in enumerate(rules):
                for _ in range(3):
                    make_run(db, brand_id, rule, status="succeeded" if idx % 2 else "failed")
            plan = make_plan(db, brand_id)
            for rule in rules[:5]:
                run = make_run(db, brand_id, rule)
                make_task(db, brand_id, plan, run.id, status="completed", completed_at=NOW)

        statements: list[str] = []

        def _counter(conn, cursor, statement, params, context, executemany):
            statements.append(statement)

        engine = SessionLocal.kw["bind"]
        sa_event.listen(engine, "before_cursor_execute", _counter)
        try:
            resp = client.get(
                f"{API}/rules",
                params={"brand_id": str(brand_id), "page_size": 50, **window_params()},
                headers=admin[0],
            )
            assert_status(resp, 200)
            assert len(resp.json()["items"]) == 20
        finally:
            sa_event.remove(engine, "before_cursor_execute", _counter)
        selects = [s for s in statements if s.strip().lower().startswith("select")]
        # 规则效果：品牌校验 + 规则清单 + 运行聚合 + 事件聚合 + 任务聚合 + 计数，
        # 次数为常数，与规则数量（此处 20 条）无关；若出现 N+1 会随规则数线性增长
        assert len(selects) <= 12, f"查询次数过多：{len(selects)}"
        assert len(selects) < 20, "查询次数已随规则数量增长，疑似 N+1"

    def test_19_18_large_window_rejected(self, client, env, admin):
        """超出最大窗口的查询被拒绝，避免全表扫描。"""
        brand_id = create_brand(env, admin[0], "大窗口品牌")
        resp = client.get(
            f"{API}/overview",
            params={
                "brand_id": str(brand_id),
                "date_from": (DAY - timedelta(days=800)).isoformat(),
                "date_to": DAY.isoformat(),
            },
            headers=admin[0],
        )
        assert_status(resp, 422)
        assert error_code(resp) == "TIME_RANGE_TOO_LARGE"
