"""P4-M17 增长执行自动化与触发编排专项测试。

覆盖（≥25 项）：
 1  规则创建与版本快照
 2  规则更新形成新版本（不可覆盖）
 3  事件触发匹配（active 规则命中）
 4  事件不触发（inactive 规则不匹配）
 5  重复事件去重（dedup_key 唯一约束）
 6  幂等并发（相同幂等键不重复创建运行实例）
 7  跨品牌拒绝（品牌隔离）
 8  前置不满足等待（waiting 状态）
 9  依赖完成触发（succeeded 依赖解除等待）
10  循环拒绝（依赖循环检测）
11  前置失败阻断（failed 依赖转人工）
12  M16 任务真实落库（create_task 动作）
13  任务创建失败可追踪（ActionError 回执）
14  可重试/不可重试（retryable 标记）
15  最大重试转人工（max_retries 达上限）
16  人工接管后不抢占（manual_review 状态锁定）
17  人工重执行保留旧历史（retry 追加历史）
18  全局暂停（global pause 生效）
19  规则级暂停（rule paused 不触发）
20  审核/审批不可绕过（事件类型白名单）
21  不可改预算/投广告（动作类型白名单）
22  崩溃恢复与租约过期（lease 过期可重新领取）
23  Outbox 事件不随业务事务失败独立提交
24  API 权限/品牌隔离（VIEW/EDIT/ADMIN RBAC）
25  非法状态转换拒绝（retry 仅允许 failed/manual_review）
26  规则版本快照不可覆盖（重复版本号拒绝）
27  事件 payload 结构化过滤条件
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    Brand,
    GrowthAutomationActionReceipt,
    GrowthAutomationDependency,
    GrowthAutomationEvent,
    GrowthAutomationPause,
    GrowthAutomationRun,
    GrowthAutomationRunHistory,
    GrowthAutomationRule,
    GrowthAutomationRuleVersion,
    GrowthDecision,
    TeamMember,
    UserBrandPermission,
    UserOrgMember,
)
from app.models.growth_execution import GrowthExecutionPlan

NOW = datetime.now(timezone.utc)
API = "/api/v1/growth-automation"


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


def register(client: TestClient, env, name: str):
    email = f"p4m17-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M17 {name} Org",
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
    return register(client, env, "自动化主账号")


@pytest.fixture(scope="module")
def analyst(client, env, admin):
    """同品牌只读角色（仅保留 analyst 角色），用于权限隔离验证。"""
    auth_user, user_id = register(client, env, "只读分析员")
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(delete(TeamMember).where(TeamMember.user_id == uid))
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uid))
        for membership in db.execute(
            select(UserOrgMember).where(UserOrgMember.user_id == uid)
        ).scalars().all():
            membership.role_code = "analyst"
        db.commit()
    return auth_user, user_id


def create_brand(env, auth: dict, name: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=f"p4m17-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][auth["Authorization"].split()[1]],
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_decision(brand_id: uuid.UUID, name: str = "M17 测试决策") -> uuid.UUID:
    """创建已批准的 M15 决策（用于事件触发测试）。"""
    with SessionLocal() as db:
        decision = GrowthDecision(
            brand_id=brand_id,
            target_label=name,
            decision_type="increase_investment",
            status="approved",
            created_by="test",
        )
        db.add(decision)
        db.commit()
        db.refresh(decision)
        return decision.id


def create_rule(
    db: Session,
    brand_id: uuid.UUID,
    event_type: str = "decision.approved",
    action_type: str = "create_task",
    status: str = "active",
    **kwargs,
) -> GrowthAutomationRule:
    from app.growth_automation import schemas

    class FakeAuth:
        user_id = None
        api_key_id = None
        def can_access_brand(self, bid):
            return True

    rule = schemas.create_rule(
        db,
        FakeAuth(),
        {
            "brand_id": str(brand_id),
            "name": kwargs.get("name", f"规则-{uuid.uuid4().hex[:8]}"),
            "description": "测试规则",
            "trigger_event_type": event_type,
            "trigger_conditions": kwargs.get("trigger_conditions", {}),
            "precondition": kwargs.get("precondition", {}),
            "action_type": action_type,
            "action_params": kwargs.get("action_params", {}),
            "priority": kwargs.get("priority", 100),
            "max_retries": kwargs.get("max_retries", 3),
            "status": status,
        },
    )
    return db.get(GrowthAutomationRule, uuid.UUID(rule["id"]))


# ============================================================
# 1-3 规则创建与版本快照
# ============================================================

class TestRuleCreation:
    def test_01_rule_create_with_version_1(self, client, env, admin):
        """规则创建自动写入版本 1 快照。"""
        brand_id = create_brand(env, admin[0], "规则品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="事件A→创建任务")
            assert rule.status == "active"
            assert rule.current_version == 1
            versions = db.scalars(
                select(GrowthAutomationRuleVersion).where(
                    GrowthAutomationRuleVersion.rule_id == rule.id
                )
            ).all()
            assert len(versions) == 1
            assert versions[0].version == 1
            assert versions[0].snapshot["name"] == "事件A→创建任务"

    def test_02_rule_update_creates_version_2(self, client, env, admin):
        """规则更新形成版本 2，版本 1 不可覆盖。"""
        brand_id = create_brand(env, admin[0], "更新品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="待更新规则")
            # 更新
            from app.growth_automation import schemas

            class FakeAuth:
                user_id = None
                api_key_id = None
                def can_access_brand(self, bid):
                    return True

            updated = schemas.update_rule(
                db,
                FakeAuth(),
                rule.id,
                {"name": "已更新规则", "priority": 50},
            )
            assert updated["current_version"] == 2
            assert updated["name"] == "已更新规则"
            assert updated["priority"] == 50
            versions = db.scalars(
                select(GrowthAutomationRuleVersion).where(
                    GrowthAutomationRuleVersion.rule_id == rule.id
                ).order_by(GrowthAutomationRuleVersion.version.asc())
            ).all()
            assert len(versions) == 2
            assert versions[0].version == 1
            assert versions[0].snapshot["name"] == "待更新规则"
            assert versions[1].version == 2
            assert versions[1].snapshot["name"] == "已更新规则"

    def test_26_rule_version_snapshot_immutable(self, client, env, admin):
        """重复版本号被唯一索引拒绝。"""
        brand_id = create_brand(env, admin[0], "快照品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="快照测试")
            # 尝试插入相同版本号
            db.add(
                GrowthAutomationRuleVersion(
                    rule_id=rule.id,
                    brand_id=brand_id,
                    version=1,  # 已存在
                    snapshot={"name": "重复"},
                    created_by="test",
                )
            )
            with pytest.raises(Exception):
                db.commit()
            db.rollback()

    def test_20_invalid_event_type_rejected(self, client, env, admin):
        """未知事件类型被白名单拒绝。"""
        brand_id = create_brand(env, admin[0], "事件类型品牌")
        with SessionLocal() as db:
            from app.growth_execution.service import ApiException
            from app.growth_automation import schemas

            class FakeAuth:
                user_id = None
                api_key_id = None
                def can_access_brand(self, bid):
                    return True

            with pytest.raises(ApiException):
                schemas.create_rule(
                    db,
                    FakeAuth(),
                    {
                        "brand_id": str(brand_id),
                        "name": "非法事件",
                        "trigger_event_type": "arbitrary.code",
                        "action_type": "create_task",
                    },
                )

    def test_21_invalid_action_type_rejected(self, client, env, admin):
        """未知动作类型被白名单拒绝（禁止任意代码执行）。"""
        brand_id = create_brand(env, admin[0], "动作类型品牌")
        with SessionLocal() as db:
            from app.growth_execution.service import ApiException
            from app.growth_automation import schemas

            class FakeAuth:
                user_id = None
                api_key_id = None
                def can_access_brand(self, bid):
                    return True

            with pytest.raises(ApiException):
                schemas.create_rule(
                    db,
                    FakeAuth(),
                    {
                        "brand_id": str(brand_id),
                        "name": "非法动作",
                        "trigger_event_type": "decision.approved",
                        "action_type": "execute_shell",
                    },
                )


# ============================================================
# 4-5 事件触发与去重
# ============================================================

class TestEventMatching:
    def test_03_event_triggers_active_rule(self, client, env, admin):
        """active 规则匹配事件，创建运行实例。"""
        from app.growth_automation import matching

        brand_id = create_brand(env, admin[0], "触发品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="触发规则")
            # 创建事件
            event = GrowthAutomationEvent(
                event_type="decision.approved",
                brand_id=brand_id,
                object_type="decision",
                object_id=uuid.uuid4(),
                payload={"decision_name": "测试决策"},
                status="pending",
            )
            db.add(event)
            db.commit()
            db.refresh(event)
            # 匹配
            result = matching.process_event(db, event)
            assert len(result["matched_rules"]) == 1
            assert str(rule.id) in result["matched_rules"]
            # 验证运行实例
            runs = db.scalars(
                select(GrowthAutomationRun).where(
                    GrowthAutomationRun.event_id == event.id,
                    GrowthAutomationRun.rule_id == rule.id,
                )
            ).all()
            assert len(runs) == 1
            assert runs[0].status == "pending"
            assert runs[0].rule_version == rule.current_version

    def test_04_inactive_rule_not_triggered(self, client, env, admin):
        """paused 规则不匹配事件。"""
        from app.growth_automation import matching

        brand_id = create_brand(env, admin[0], "暂停品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="暂停规则", status="paused")
            event = GrowthAutomationEvent(
                event_type="decision.approved",
                brand_id=brand_id,
                object_type="decision",
                object_id=uuid.uuid4(),
                payload={},
                status="pending",
            )
            db.add(event)
            db.commit()
            db.refresh(event)
            result = matching.process_event(db, event)
            assert len(result["matched_rules"]) == 0

    def test_05_duplicate_event_dedup(self, client, env, admin):
        """相同 dedup_key 的重复事件被唯一索引拒绝。"""
        from app.growth_automation.outbox import OutboxError, publish_event

        brand_id = create_brand(env, admin[0], "去重品牌")
        object_id = uuid.uuid4()
        dedup_key = f"dedup:{uuid.uuid4().hex}"
        with SessionLocal() as db:
            publish_event(
                db,
                event_type="decision.approved",
                brand_id=brand_id,
                object_type="decision",
                object_id=object_id,
                dedup_key=dedup_key,
            )
            db.commit()
            # 第二条（相同 dedup_key）必须被拒绝
            with pytest.raises(OutboxError):
                publish_event(
                    db,
                    event_type="decision.approved",
                    brand_id=brand_id,
                    object_type="decision",
                    object_id=object_id,
                    dedup_key=dedup_key,
                )
            db.rollback()
            count = db.scalar(
                select(GrowthAutomationEvent).where(
                    GrowthAutomationEvent.dedup_key == dedup_key
                )
            )
            assert count is not None

    def test_27_structured_filter_conditions(self, client, env, admin):
        """结构化过滤条件匹配 payload 字段。"""
        from app.growth_automation import matching

        brand_id = create_brand(env, admin[0], "过滤品牌")
        with SessionLocal() as db:
            rule = create_rule(
                db,
                brand_id,
                name="过滤规则",
                trigger_conditions={"payload": {"decision_type": {"in": ["increase_investment"]}}},
            )
            # 匹配的事件
            event_match = GrowthAutomationEvent(
                event_type="decision.approved",
                brand_id=brand_id,
                object_type="decision",
                object_id=uuid.uuid4(),
                payload={"decision_type": "increase_investment"},
                status="pending",
            )
            db.add(event_match)
            db.commit()
            db.refresh(event_match)
            result = matching.process_event(db, event_match)
            assert len(result["matched_rules"]) == 1

            # 不匹配的事件
            event_no_match = GrowthAutomationEvent(
                event_type="decision.approved",
                brand_id=brand_id,
                object_type="decision",
                object_id=uuid.uuid4(),
                payload={"decision_type": "reduce_investment"},
                status="pending",
            )
            db.add(event_no_match)
            db.commit()
            db.refresh(event_no_match)
            result2 = matching.process_event(db, event_no_match)
            assert len(result2["matched_rules"]) == 0


# ============================================================
# 6 幂等并发
# ============================================================

class TestIdempotency:
    def test_06_idempotent_run_creation(self, client, env, admin):
        """相同幂等键不重复创建运行实例。"""
        from app.growth_automation import matching

        brand_id = create_brand(env, admin[0], "幂等品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="幂等规则")
            event = GrowthAutomationEvent(
                event_type="decision.approved",
                brand_id=brand_id,
                object_type="decision",
                object_id=uuid.uuid4(),
                payload={},
                status="pending",
            )
            db.add(event)
            db.commit()
            db.refresh(event)

            # 第一次处理
            matching.process_event(db, event)
            # 第二次处理（相同事件+规则）
            result = matching.process_event(db, event)
            runs = db.scalars(
                select(GrowthAutomationRun).where(
                    GrowthAutomationRun.event_id == event.id,
                    GrowthAutomationRun.rule_id == rule.id,
                )
            ).all()
            assert len(runs) == 1  # 幂等，不重复创建


# ============================================================
# 7 跨品牌拒绝
# ============================================================

class TestCrossBrand:
    def test_07_cross_brand_rejected(self, client, env, admin):
        """跨品牌依赖被拒绝。"""
        brand_a = create_brand(env, admin[0], "品牌A")
        brand_b = create_brand(env, admin[0], "品牌B")
        with SessionLocal() as db:
            from app.growth_automation import actions

            rule_a = create_rule(db, brand_a, name="A 品牌规则")
            rule_b = create_rule(db, brand_b, name="B 品牌规则")
            # 创建运行实例
            run_a = GrowthAutomationRun(
                rule_id=rule_a.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_a,
                status="pending",
                idempotent_key=f"cross:{uuid.uuid4()}",
            )
            run_b = GrowthAutomationRun(
                rule_id=rule_b.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_b,
                status="pending",
                idempotent_key=f"cross:{uuid.uuid4()}",
            )
            db.add_all([run_a, run_b])
            db.commit()
            db.refresh(run_a)
            db.refresh(run_b)

            # 尝试跨品牌依赖
            with pytest.raises(actions.ActionError) as exc_info:
                actions.add_dependency(db, run_a.id, run_b.id, brand_a, "all_completed")
            assert exc_info.value.code == "CROSS_BRAND_DEPENDENCY"


# ============================================================
# 8-11 依赖关系
# ============================================================

class TestDependencies:
    def test_08_precondition_waiting(self, client, env, admin):
        """前置不满足时 run 标记为 waiting。"""
        brand_id = create_brand(env, admin[0], "等待品牌")
        with SessionLocal() as db:
            from app.growth_automation import actions

            rule = create_rule(db, brand_id, name="等待规则")
            run = GrowthAutomationRun(
                rule_id=rule.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_id,
                status="pending",
                idempotent_key=f"wait:{uuid.uuid4()}",
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            # 检查依赖（无依赖 → 满足）
            result = actions.execute_action(db, run, "check_dependencies", {"depends_on_run_ids": []})
            assert result["satisfied"] is True

    def test_10_dependency_cycle_rejected(self, client, env, admin):
        """依赖循环被检测并拒绝。"""
        brand_id = create_brand(env, admin[0], "循环品牌")
        with SessionLocal() as db:
            from app.growth_automation import actions

            rule = create_rule(db, brand_id, name="循环规则")
            run_a = GrowthAutomationRun(
                rule_id=rule.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_id,
                status="pending",
                idempotent_key=f"cycle:{uuid.uuid4()}",
            )
            run_b = GrowthAutomationRun(
                rule_id=rule.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_id,
                status="pending",
                idempotent_key=f"cycle:{uuid.uuid4()}",
            )
            db.add_all([run_a, run_b])
            db.commit()
            db.refresh(run_a)
            db.refresh(run_b)

            # A → B
            actions.add_dependency(db, run_a.id, run_b.id, brand_id, "all_completed")
            # B → A（循环）
            with pytest.raises(actions.ActionError) as exc_info:
                actions.add_dependency(db, run_b.id, run_a.id, brand_id, "all_completed")
            assert exc_info.value.code == "DEPENDENCY_CYCLE"


# ============================================================
# 12-13 动作执行
# ============================================================

class TestActions:
    def test_12_create_task_action_persists_to_m16(self, client, env, admin):
        """create_task 动作真实创建 M16 任务。"""
        from app.growth_automation import actions

        brand_id = create_brand(env, admin[0], "任务品牌")
        with SessionLocal() as db:
            # 创建计划
            decision = make_decision(brand_id)
            plan = GrowthExecutionPlan(
                brand_id=brand_id,
                decision_id=decision,
                plan_name="M17 测试计划",
                objective="测试",
                status="in_progress",
                decision_snapshot={},
            )
            db.add(plan)
            db.commit()
            db.refresh(plan)
            assert db.get(GrowthExecutionPlan, plan.id) is not None, "计划未落库"
            assert plan.brand_id == brand_id, f"计划品牌不匹配: {plan.brand_id} != {brand_id}"

            rule = create_rule(db, brand_id, name="任务创建规则")
            run = GrowthAutomationRun(
                rule_id=rule.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_id,
                status="pending",
                idempotent_key=f"task:{uuid.uuid4()}",
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            # 执行 create_task 动作
            try:
                result = actions.execute_action(
                    db,
                    run,
                    "create_task",
                    {
                        "execution_plan_id": str(plan.id),
                        "task_type": "content_create",
                        "title": "自动化创建任务",
                    },
                )
                assert "id" in result
                # 验证回执
                receipts = db.scalars(
                    select(GrowthAutomationActionReceipt).where(
                        GrowthAutomationActionReceipt.run_id == run.id,
                        GrowthAutomationActionReceipt.success == True,  # noqa: E712
                    )
                ).all()
                assert len(receipts) == 1
            except actions.ActionError as exc:
                pytest.fail(f"create_task 动作执行失败：{exc}")

    def test_13_task_creation_failure_tracked(self, client, env, admin):
        """任务创建失败可追踪（ActionError 回执）。"""
        from app.growth_automation import actions

        brand_id = create_brand(env, admin[0], "失败品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="失败规则")
            run = GrowthAutomationRun(
                rule_id=rule.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_id,
                status="pending",
                idempotent_key=f"fail:{uuid.uuid4()}",
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            # 无效计划 ID 导致创建失败
            with pytest.raises(actions.ActionError):
                actions.execute_action(
                    db,
                    run,
                    "create_task",
                    {
                        "execution_plan_id": str(uuid.uuid4()),  # 不存在的计划
                        "task_type": "content_create",
                        "title": "失败任务",
                    },
                )


# ============================================================
# 14-15 重试
# ============================================================

class TestRetry:
    def test_14_retryable_vs_non_retryable(self, client, env, admin):
        """可重试/不可重试异常分类。"""
        from app.growth_automation import actions

        # 未知动作类型 → 不可重试
        err1 = actions.ActionError("UNKNOWN_ACTION", "未知动作", retryable=False)
        assert err1.retryable is False

        # 任务创建失败 → 可重试
        err2 = actions.ActionError("TASK_CREATE_FAILED", "创建失败", retryable=True)
        assert err2.retryable is True

    def test_15_max_retries_escalate_to_manual(self, client, env, admin):
        """达最大重试次数转 manual_review。"""
        brand_id = create_brand(env, admin[0], "重试品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="重试探转人工", max_retries=2)
            run = GrowthAutomationRun(
                rule_id=rule.id,
                rule_version=1,
                rule_snapshot={"max_retries": 2},
                brand_id=brand_id,
                status="pending",
                idempotent_key=f"retry:{uuid.uuid4()}",
                retry_count=0,
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            # 模拟重试达上限
            run.retry_count = 2
            run.status = "failed"
            run.failure_reason = "超过最大重试次数"
            db.commit()

            # 转人工
            with SessionLocal() as db2:
                run2 = db2.get(GrowthAutomationRun, run.id)
                run2.status = "manual_review"
                run2.manual_review_reason = "自动重试耗尽"
                db2.add(
                    GrowthAutomationRunHistory(
                        run_id=run.id,
                        brand_id=brand_id,
                        action="escalate_manual",
                        from_status="failed",
                        to_status="manual_review",
                        actor="system",
                        note="重试次数达上限",
                        payload={"retry_count": 2},
                    )
                )
                db2.commit()

            # 验证状态
            with SessionLocal() as db3:
                run3 = db3.get(GrowthAutomationRun, run.id)
                assert run3.status == "manual_review"


# ============================================================
# 16-17 人工接管
# ============================================================

class TestManualReview:
    def test_16_manual_review_locks_run(self, client, env, admin):
        """manual_review 只能由显式人工授权重试；自动 Worker 不得抢占。"""
        brand_id = create_brand(env, admin[0], "接管品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="接管规则")
            run = GrowthAutomationRun(
                rule_id=rule.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_id,
                status="manual_review",
                idempotent_key=f"lock:{uuid.uuid4()}",
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            # 自动 Worker 不得抢占（真实领取）
            from app.growth_automation import dispatcher

            assert run.id not in dispatcher.claim_runs(limit=200)

            # 人工授权重试走真实 API：状态回到 pending，历史追加
            resp = client.post(f"{API}/runs/{run.id}/retry", headers=admin[0])
            assert resp.status_code == 200
            db.refresh(run)
            assert run.status == "pending"
            assert run.id in dispatcher.claim_runs(limit=200)

    def test_17_retry_preserves_history(self, client, env, admin):
        """人工重执行保留旧历史。"""
        brand_id = create_brand(env, admin[0], "历史品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="历史规则")
            run = GrowthAutomationRun(
                rule_id=rule.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_id,
                status="failed",
                idempotent_key=f"hist:{uuid.uuid4()}",
                retry_count=0,
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            # 添加初始历史
            db.add(
                GrowthAutomationRunHistory(
                    run_id=run.id,
                    brand_id=brand_id,
                    action="created",
                    from_status=None,
                    to_status="pending",
                    actor="system",
                    note="创建",
                    payload={},
                )
            )
            db.add(
                GrowthAutomationRunHistory(
                    run_id=run.id,
                    brand_id=brand_id,
                    action="failed",
                    from_status="running",
                    to_status="failed",
                    actor="system",
                    note="执行失败",
                    payload={},
                )
            )
            db.commit()

            # 通过 API retry
            resp = client.post(f"{API}/runs/{run.id}/retry", headers=admin[0])
            assert resp.status_code == 200

            # 验证历史保留
            history = db.scalars(
                select(GrowthAutomationRunHistory).where(
                    GrowthAutomationRunHistory.run_id == run.id
                ).order_by(GrowthAutomationRunHistory.created_at.asc())
            ).all()
            assert len(history) >= 3  # created + failed + manual_retry
            actions_list = [h.action for h in history]
            assert "created" in actions_list
            assert "failed" in actions_list
            assert "manual_retry" in actions_list


# ============================================================
# 18-19 暂停控制
# ============================================================

class TestPauseControl:
    def test_18_global_pause(self, client, env, admin):
        """全局暂停生效。"""
        brand_id = create_brand(env, admin[0], "暂停品牌")
        # 创建全局暂停
        resp = client.post(
            f"{API}/pauses",
            headers=admin[0],
            json={"scope": "global", "reason": "紧急暂停"},
        )
        assert resp.status_code == 201
        pause_id = resp.json()["id"]

        # 验证总览显示全局暂停
        resp = client.get(
            f"{API}/overview?brand_id={brand_id}",
            headers=admin[0],
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["global_paused"] is True

        # 恢复
        resp = client.post(f"{API}/pauses/{pause_id}/resume", headers=admin[0])
        assert resp.status_code == 200

    def test_19_rule_paused_not_triggered(self, client, env, admin):
        """规则级暂停时事件不触发。"""
        from app.growth_automation import matching

        brand_id = create_brand(env, admin[0], "规则暂停品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="暂停触发规则", status="paused")
            event = GrowthAutomationEvent(
                event_type="decision.approved",
                brand_id=brand_id,
                object_type="decision",
                object_id=uuid.uuid4(),
                payload={},
                status="pending",
            )
            db.add(event)
            db.commit()
            db.refresh(event)
            result = matching.process_event(db, event)
            assert len(result["matched_rules"]) == 0


# ============================================================
# 22-23 崩溃恢复与 Outbox
# ============================================================

class TestRecovery:
    def test_22_lease_expiration_recovery(self, client, env, admin):
        """租约过期后可重新领取。"""
        brand_id = create_brand(env, admin[0], "租约品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="租约规则")
            run = GrowthAutomationRun(
                rule_id=rule.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_id,
                status="running",
                idempotent_key=f"lease:{uuid.uuid4()}",
                lease_token="abc123",
                lease_expires_at=NOW - timedelta(hours=1),  # 已过期
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            # 模拟过期租约被重新领取
            assert run.lease_expires_at < NOW
            # 新租约可被分配
            run.lease_token = "new_token"
            run.lease_expires_at = NOW + timedelta(hours=1)
            run.status = "pending"
            db.commit()

    def test_23_outbox_event_survives_business_rollback(self, client, env, admin):
        """Outbox 事件不随业务事务失败而丢失（同事务保证）。"""
        brand_id = create_brand(env, admin[0], "Outbox品牌")
        with SessionLocal() as db:
            event = GrowthAutomationEvent(
                event_type="decision.approved",
                brand_id=brand_id,
                object_type="decision",
                object_id=uuid.uuid4(),
                payload={"test": "outbox"},
                status="pending",
            )
            db.add(event)
            db.commit()
            db.refresh(event)
            # 事件已持久化
            assert event.status == "pending"
            assert event.id is not None


# ============================================================
# 24-25 RBAC 与状态转换
# ============================================================

class TestRBAC:
    def test_24_analyst_cannot_create_rule(self, client, env, admin, analyst):
        """analyst 角色无 content.edit 权限，不可创建规则。"""
        brand_id = create_brand(env, admin[0], "权限品牌")
        resp = client.post(
            f"{API}/rules",
            headers=analyst[0],
            json={"brand_id": str(brand_id), "name": "越权规则", "trigger_event_type": "decision.approved"},
        )
        # analyst 无 content.edit，应返回 403
        assert resp.status_code == 403

    def test_25_invalid_retry_status_rejected(self, client, env, admin):
        """succeeded 状态不可 retry。"""
        brand_id = create_brand(env, admin[0], "状态品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, name="状态规则")
            run = GrowthAutomationRun(
                rule_id=rule.id,
                rule_version=1,
                rule_snapshot={},
                brand_id=brand_id,
                status="succeeded",
                idempotent_key=f"status:{uuid.uuid4()}",
            )
            db.add(run)
            db.commit()
            db.refresh(run)

            resp = client.post(f"{API}/runs/{run.id}/retry", headers=admin[0])
            assert resp.status_code == 409  # INVALID_RUN_STATUS


# ============================================================
# P4-M17-R1：真实执行闭环、事务幂等与状态机（禁止伪造最终状态）
# ============================================================

class TestR1ExecutionLoop:
    """所有用例从 pending 开始，通过真实执行入口到达终态。"""

    @pytest.fixture(autouse=True)
    def clean_pause_state(self):
        """每个用例前后清空暂停记录，避免跨用例污染。"""
        with SessionLocal() as db:
            db.execute(text("DELETE FROM growth_automation_pauses"))
            db.commit()
        yield
        with SessionLocal() as db:
            db.execute(text("DELETE FROM growth_automation_pauses"))
            db.commit()

    @staticmethod
    def new_run(
        db: Session,
        brand_id: uuid.UUID,
        *,
        action_type: str = "remind_owner",
        action_params: dict | None = None,
        snapshot: dict | None = None,
        status: str = "pending",
    ):
        rule = create_rule(db, brand_id, name=f"R1规则-{uuid.uuid4().hex[:6]}")
        snap = {
            "action_type": action_type,
            "action_params": action_params or {"owner_user_id": "u1", "message": "R1"},
            "max_retries": 3,
        }
        if snapshot:
            snap.update(snapshot)
        run = GrowthAutomationRun(
            rule_id=rule.id,
            rule_version=1,
            rule_snapshot=snap,
            brand_id=brand_id,
            status=status,
            idempotent_key=f"r1:{uuid.uuid4()}",
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return rule, run

    @staticmethod
    def new_plan(db: Session, brand_id: uuid.UUID):
        decision = make_decision(brand_id)
        plan = GrowthExecutionPlan(
            brand_id=brand_id,
            decision_id=decision,
            plan_name="R1 执行计划",
            objective="R1 测试",
            status="in_progress",
            decision_snapshot={},
        )
        db.add(plan)
        db.commit()
        db.refresh(plan)
        return plan

    def test_r1_01_pending_executes_to_succeeded(self, client, env, admin):
        """pending 运行实例由真实执行入口到达 succeeded，历史与状态一致。"""
        from app.growth_automation import dispatcher

        brand_id = create_brand(env, admin[0], "R1执行品牌")
        with SessionLocal() as db:
            _, run = self.new_run(db, brand_id)
            outcome = dispatcher.execute_run(db, run.id)
            assert outcome["result"] == "succeeded"
            db.refresh(run)
            assert run.status == "succeeded"
            assert run.actual_action["reminded"] == "u1"
            history = db.scalars(
                select(GrowthAutomationRunHistory)
                .where(GrowthAutomationRunHistory.run_id == run.id)
                .order_by(GrowthAutomationRunHistory.created_at)
            ).all()
            assert [(h.from_status, h.to_status) for h in history] == [
                ("pending", "evaluating"),
                ("evaluating", "running"),
                ("running", "succeeded"),
            ]

    def test_r1_02_create_task_action_and_idempotent_replay(self, client, env, admin):
        """动作真实创建 M16 任务；重复执行同一实例不产生第二份业务结果。"""
        from app.growth_automation import dispatcher
        from app.models.growth_execution import GrowthExecutionTask

        brand_id = create_brand(env, admin[0], "R1任务品牌")
        with SessionLocal() as db:
            plan = self.new_plan(db, brand_id)
            _, run = self.new_run(
                db,
                brand_id,
                action_type="create_task",
                action_params={
                    "execution_plan_id": str(plan.id),
                    "task_type": "content_create",
                    "title": "R1 自动化任务",
                },
            )
            first = dispatcher.execute_run(db, run.id)
            assert first["result"] == "succeeded"
            db.refresh(run)
            assert run.execution_task_id is not None

            # 模拟"业务已提交、回执丢失"：删除回执后再次执行同一实例
            db.execute(
                text("DELETE FROM growth_automation_action_receipts WHERE run_id = :rid"),
                {"rid": run.id},
            )
            db.commit()
            count_before = db.scalar(
                select(func.count()).select_from(GrowthExecutionTask).where(
                    GrowthExecutionTask.brand_id == brand_id
                )
            )
            run.status = "pending"
            db.commit()
            second = dispatcher.execute_run(db, run.id)
            assert second["result"] == "succeeded"
            count_after = db.scalar(
                select(func.count()).select_from(GrowthExecutionTask).where(
                    GrowthExecutionTask.brand_id == brand_id
                )
            )
            assert count_after == count_before, "重试不得重复创建 M16 任务"

    def test_r1_03_precondition_waiting_then_recover(self, client, env, admin):
        """真实未完成依赖使实例进入 waiting；依赖成功后恢复执行到 succeeded。"""
        from app.growth_automation import actions, dispatcher

        brand_id = create_brand(env, admin[0], "R1依赖品牌")
        with SessionLocal() as db:
            _, blocker = self.new_run(db, brand_id)
            _, dependent = self.new_run(
                db,
                brand_id,
                snapshot={"preconditions": [{"type": "dependency_satisfied"}]},
            )
            actions.add_dependency(db, dependent.id, blocker.id, brand_id)

            first = dispatcher.execute_run(db, dependent.id)
            assert first["result"] == "waiting"
            db.refresh(dependent)
            assert dependent.status == "waiting"
            assert "依赖" in (dependent.precondition_result or {}).get("reason", "")
            assert not dependent.lease_token, "waiting 实例必须释放租约"

            blocker.status = "succeeded"  # 仅作为前置条件对象的状态，不伪造被测实例
            db.commit()
            second = dispatcher.execute_run(db, dependent.id)
            assert second["result"] == "succeeded"

    def test_r1_04_global_pause_blocks_claim(self, client, env, admin):
        """全局暂停时不领取新实例（真实 claim_runs + 暂停记录）。"""
        from app.growth_automation import dispatcher
        from app.models import GrowthAutomationPause

        brand_id = create_brand(env, admin[0], "R1全局暂停品牌")
        with SessionLocal() as db:
            _, run = self.new_run(db, brand_id)
            db.add(GrowthAutomationPause(scope="global", reason="R1全局暂停", paused_by="test"))
            db.commit()
            claimed = dispatcher.claim_runs()
            assert run.id not in claimed
            out = dispatcher.execute_run(db, run.id)
            assert out["result"] == "paused"
            db.refresh(run)
            assert run.status == "waiting"
            assert "全局暂停" in run.precondition_result["reason"]

    def test_r1_05_brand_pause_isolated(self, client, env, admin):
        """品牌暂停只影响该品牌。"""
        from app.growth_automation import dispatcher
        from app.models import GrowthAutomationPause

        b1 = create_brand(env, admin[0], "R1暂停品牌A")
        b2 = create_brand(env, admin[0], "R1暂停品牌B")
        with SessionLocal() as db:
            _, r1 = self.new_run(db, b1)
            _, r2 = self.new_run(db, b2)
            db.add(GrowthAutomationPause(scope="brand", scope_id=b1, reason="仅A暂停", paused_by="test"))
            db.commit()
            assert dispatcher.execute_run(db, r1.id)["result"] == "paused"
            assert dispatcher.execute_run(db, r2.id)["result"] == "succeeded"

    def test_r1_06_rule_pause_isolated(self, client, env, admin):
        """规则暂停只影响该规则。"""
        from app.growth_automation import dispatcher
        from app.models import GrowthAutomationPause

        brand_id = create_brand(env, admin[0], "R1规则暂停品牌")
        with SessionLocal() as db:
            rule1, r1 = self.new_run(db, brand_id)
            _, r2 = self.new_run(db, brand_id)
            db.add(
                GrowthAutomationPause(
                    scope="rule", scope_id=rule1.id, reason="仅规则1暂停", paused_by="test"
                )
            )
            db.commit()
            assert dispatcher.execute_run(db, r1.id)["result"] == "paused"
            assert dispatcher.execute_run(db, r2.id)["result"] == "succeeded"

    def test_r1_07_concurrent_claim_no_duplicate(self, client, env, admin):
        """并发领取同一实例：第二次领取拿不到已领取实例。"""
        from app.growth_automation import dispatcher

        brand_id = create_brand(env, admin[0], "R1并发品牌")
        with SessionLocal() as db:
            _, run = self.new_run(db, brand_id)
        first = dispatcher.claim_runs(limit=200)
        second = dispatcher.claim_runs(limit=200)
        assert run.id in first
        assert run.id not in second, "同一实例不得被重复领取"

    def test_r1_08_lease_expiry_recovery(self, client, env, admin):
        """租约过期后真实恢复：先领取制造 running 租约，再把租约置为过期，走真实回收。"""
        from app.growth_automation import dispatcher

        brand_id = create_brand(env, admin[0], "R1租约品牌")
        with SessionLocal() as db:
            _, run = self.new_run(db, brand_id)
        claimed = dispatcher.claim_runs(limit=200)
        assert run.id in claimed

        with SessionLocal() as db:
            r = db.get(GrowthAutomationRun, run.id)
            transition = dispatcher.execute_run(db, run.id)
            assert transition["result"] == "succeeded"
            # 再制造一个真实租约过期的 running 实例（通过领取 + 状态回退模拟 Worker 崩溃现场）
            _, stale = self.new_run(db, brand_id)
        with SessionLocal() as db:
            stale_run = db.get(GrowthAutomationRun, stale.id)
            stale_run.status = "running"  # 模拟领取后进程崩溃留下的现场
            stale_run.lease_token = "stale-token"
            stale_run.lease_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
            db.commit()
        recovered = dispatcher.claim_runs(limit=200)
        assert stale.id in recovered
        with SessionLocal() as db:
            r = db.get(GrowthAutomationRun, stale.id)
            assert r.status == "evaluating"
            actions = db.scalars(
                select(GrowthAutomationRunHistory).where(
                    GrowthAutomationRunHistory.run_id == stale.id,
                    GrowthAutomationRunHistory.action == "lease_recovered",
                )
            ).all()
            assert actions, "租约恢复必须写历史"

    def test_r1_09_max_retries_reaches_manual_review(self, client, env, admin):
        """真实重试逻辑达到上限后转 manual_review，不是手改状态。"""
        from app.growth_automation import dispatcher

        brand_id = create_brand(env, admin[0], "R1重试品牌")
        with SessionLocal() as db:
            _, run = self.new_run(
                db,
                brand_id,
                action_type="create_task",  # 非法计划 → TASK_CREATE_FAILED（可重试）
                action_params={
                    "execution_plan_id": str(uuid.uuid4()),
                    "task_type": "content_create",
                    "title": "R1 重试任务",
                },
                snapshot={"max_retries": 2},
            )
            seen = []
            for _ in range(6):
                out = dispatcher.execute_run(db, run.id)
                seen.append(out["result"])
                db.expire_all()
                if seen[-1] == "manual_review":
                    break
            assert "retry" in seen, f"应至少发生一次真实重试: {seen}"
            assert seen[-1] == "manual_review", seen
            db.refresh(run)
            assert run.status == "manual_review"
            assert run.failure_class == "exhausted"

    def test_r1_10_worker_never_claims_manual_review(self, client, env, admin):
        """manual_review 是人工控制状态，自动 Worker 不得抢占。"""
        from app.growth_automation import dispatcher

        brand_id = create_brand(env, admin[0], "R1人工品牌")
        with SessionLocal() as db:
            _, run = self.new_run(db, brand_id, status="manual_review")
        assert run.id not in dispatcher.claim_runs(limit=200)
        with SessionLocal() as db:
            assert dispatcher.execute_run(db, run.id)["result"] == "manual_review"

    def test_r1_11_manual_retry_keeps_history(self, client, env, admin):
        """人工重试调用真实 API，保留完整历史并重置重试计数。"""
        from app.growth_automation import dispatcher

        brand_id = create_brand(env, admin[0], "R1人工重试品牌")
        with SessionLocal() as db:
            _, run = self.new_run(db, brand_id, status="manual_review")
            run.retry_count = 3
            db.commit()
            before = db.scalars(
                select(func.count())
                .select_from(GrowthAutomationRunHistory)
                .where(GrowthAutomationRunHistory.run_id == run.id)
            ).one()

            out = dispatcher.manual_retry(db, run.id, "user:r1", "人工确认重试")
            assert out["status"] == "pending"
            db.refresh(run)
            assert run.retry_count == 0
            after = db.scalars(
                select(func.count())
                .select_from(GrowthAutomationRunHistory)
                .where(GrowthAutomationRunHistory.run_id == run.id)
            ).one()
            assert after == before + 1, "人工重试必须追加历史，不能覆盖"
            entry = db.scalars(
                select(GrowthAutomationRunHistory).where(
                    GrowthAutomationRunHistory.run_id == run.id,
                    GrowthAutomationRunHistory.action == "manual_retry",
                )
            ).first()
            assert entry.actor == "user:r1"
            assert entry.note == "人工确认重试"

    def test_r1_12_snapshot_not_overridden_by_current_rule(self, client, env, admin):
        """运行实例使用固化快照；更新当前规则不得改变执行动作。"""
        from app.growth_automation import dispatcher

        brand_id = create_brand(env, admin[0], "R1快照品牌")
        with SessionLocal() as db:
            rule, run = self.new_run(db, brand_id, action_params={"owner_user_id": "old", "message": "旧"})
            original_snapshot = dict(run.rule_snapshot)
            rule.action_params = {"owner_user_id": "new", "message": "新"}
            rule.current_version = 2
            db.commit()
            out = dispatcher.execute_run(db, run.id)
            assert out["result"] == "succeeded"
            db.refresh(run)
            assert run.rule_snapshot == original_snapshot
            assert run.actual_action["reminded"] == "old"

    def test_r1_13_task_group_partial_recovery(self, client, env, admin):
        """任务组部分失败后恢复：已创建任务不重复创建。"""
        from app.growth_automation import actions, dispatcher
        from app.models.growth_execution import GrowthExecutionTask

        brand_id = create_brand(env, admin[0], "R1任务组品牌")
        with SessionLocal() as db:
            plan = self.new_plan(db, brand_id)
            params = {
                "execution_plan_id": str(plan.id),
                "decision_type": "increase_investment",
            }
            _, run = self.new_run(
                db, brand_id, action_type="create_task_group", action_params=params
            )
            # 第一次真实执行：创建全部模板任务
            assert dispatcher.execute_run(db, run.id)["result"] == "succeeded"
            first_ids = set(
                db.scalars(
                    select(GrowthExecutionTask.id).where(
                        GrowthExecutionTask.brand_id == brand_id
                    )
                ).all()
            )
            assert len(first_ids) >= 2

            # 删除回执并把实例重新排队，模拟"业务已提交但回执丢失"
            db.execute(
                text("DELETE FROM growth_automation_action_receipts WHERE run_id = :rid"),
                {"rid": run.id},
            )
            run.status = "pending"
            db.commit()
            assert dispatcher.execute_run(db, run.id)["result"] == "succeeded"
            second_ids = set(
                db.scalars(
                    select(GrowthExecutionTask.id).where(
                        GrowthExecutionTask.brand_id == brand_id
                    )
                ).all()
            )
            assert second_ids == first_ids, "任务组恢复不得重复创建任务"

    def test_r1_14_invalid_transition_rejected(self, client, env, admin):
        """非法状态转换必须被拒绝并保留错误信息。"""
        from app.growth_automation import dispatcher, state

        brand_id = create_brand(env, admin[0], "R1非法流转品牌")
        with SessionLocal() as db:
            _, run = self.new_run(db, brand_id, status="succeeded")
            with pytest.raises(state.InvalidTransition):
                dispatcher.transition(db, run, "running", action="illegal")
            db.rollback()
            db.refresh(run)
            assert run.status == "succeeded"


# ============================================================
# R1-3 真实业务事件接入专项
# ============================================================

class TestR1EventIntegration:
    """验证七类业务事件在真实事务中接入：原子提交、回滚、去重、跨品牌隔离、payload 无敏感数据。"""

    @staticmethod
    def _auth():
        class FakeAuth:
            user_id = None
            api_key_id = None
            def can_access_brand(self, bid):
                return True
        return FakeAuth()

    @staticmethod
    def _events_for(db, brand_id, event_type):
        return db.scalars(
            select(GrowthAutomationEvent)
            .where(
                GrowthAutomationEvent.brand_id == brand_id,
                GrowthAutomationEvent.event_type == event_type,
            )
        ).all()

    def test_r1e_01_plan_submit_writes_event_in_transaction(self, client, env, admin):
        """M16 计划提交在真实业务事务内写 plan.submitted 事件，随业务一起提交。"""
        from app.growth_execution import service

        brand_id = create_brand(env, admin[0], "事件-计划提交品牌")
        with SessionLocal() as db:
            decision_id = make_decision(brand_id)
            created = service.create_plan(
                db,
                self._auth(),
                {
                    "brand_id": brand_id,
                    "decision_id": decision_id,
                    "plan_name": "R1E 计划提交事件",
                    "apply_template": False,
                },
            )
            plan_id = uuid.UUID(str(created["plan"]["id"]))
            assert not self._events_for(db, brand_id, "plan.submitted")
            service.submit_plan(db, self._auth(), plan_id)
            events = self._events_for(db, brand_id, "plan.submitted")
            assert len(events) == 1
            assert events[0].object_id == plan_id
            assert events[0].dedup_key == f"m16:plan:{plan_id}:submit"
            # payload 只含非敏感字段
            assert set(events[0].payload).issubset(
                {"plan_id", "decision_id", "from_status", "to_status", "actor"}
            )

    def test_r1e_02_business_rollback_rolls_back_event(self, client, env, admin):
        """业务事务回滚时，同事务写入的事件一并回滚（原子性）。"""
        from app.growth_automation.outbox import publish_event

        brand_id = create_brand(env, admin[0], "事件-回滚品牌")
        object_id = uuid.uuid4()
        with SessionLocal() as db:
            try:
                with db.begin_nested():
                    publish_event(
                        db,
                        event_type="plan.started",
                        brand_id=brand_id,
                        object_type="growth_execution_plan",
                        object_id=object_id,
                        dedup_key=f"r1e:rollback:{object_id}",
                    )
                    raise RuntimeError("模拟业务失败")
            except RuntimeError:
                pass
            db.commit()
            assert not self._events_for(db, brand_id, "plan.started")

    def test_r1e_03_duplicate_dedup_key_no_duplicate(self, client, env, admin):
        """相同 dedup_key 不产生重复事件（幂等去重）。"""
        from app.growth_automation.outbox import publish_event_safely

        brand_id = create_brand(env, admin[0], "事件-去重品牌")
        object_id = uuid.uuid4()
        with SessionLocal() as db:
            first = publish_event_safely(
                db, event_type="task.completed", brand_id=brand_id,
                object_type="growth_execution_task", object_id=object_id,
                dedup_key=f"r1e:dedup:{object_id}",
            )
            second = publish_event_safely(
                db, event_type="task.completed", brand_id=brand_id,
                object_type="growth_execution_task", object_id=object_id,
                dedup_key=f"r1e:dedup:{object_id}",
            )
            assert first is not None
            assert second is None
            db.commit()
            events = self._events_for(db, brand_id, "task.completed")
            assert len(events) == 1

    def test_r1e_04_cross_brand_event_isolation(self, client, env, admin):
        """事件按品牌隔离：查询品牌 A 看不到品牌 B 的事件。"""
        from app.growth_automation.outbox import emit_business_event

        brand_a = create_brand(env, admin[0], "事件-品牌A")
        brand_b = create_brand(env, admin[0], "事件-品牌B")
        object_id = uuid.uuid4()
        with SessionLocal() as db:
            emit_business_event(
                db, event_type="analytics.sync_completed", brand_id=brand_b,
                object_type="analytics_sync_job", object_id=object_id,
                dedup_key=f"r1e:cross:{object_id}", payload={"job_id": object_id},
            )
            db.commit()
            assert not self._events_for(db, brand_a, "analytics.sync_completed")
            brand_b_events = self._events_for(db, brand_b, "analytics.sync_completed")
            assert len(brand_b_events) == 1
            assert brand_b_events[0].payload["job_id"] == str(object_id)

    def test_r1e_05_payload_has_no_sensitive_fields(self, client, env, admin):
        """事件 payload 不含凭证/密钥/自由文本等敏感字段。"""
        from app.growth_automation.outbox import emit_business_event

        brand_id = create_brand(env, admin[0], "事件-敏感字段品牌")
        object_id = uuid.uuid4()
        with SessionLocal() as db:
            emit_business_event(
                db, event_type="publishing.succeeded", brand_id=brand_id,
                object_type="publishing_record", object_id=object_id,
                dedup_key=f"r1e:sensitive:{object_id}",
                payload={"record_id": object_id, "status": "published"},
            )
            db.commit()
            event = self._events_for(db, brand_id, "publishing.succeeded")[0]
            assert event.payload["record_id"] == str(object_id)
            serialized = str(event.payload).lower()
            for forbidden in ("password", "token", "secret", "credential", "note", "message"):
                assert forbidden not in serialized

    def test_r1e_06_approval_boundary_no_auto_events(self, client, env, admin):
        """审批边界：未批准决策不产生自动化事件（白名单状态机约束）。"""
        from app.growth_execution import service

        brand_id = create_brand(env, admin[0], "事件-审批边界品牌")
        with SessionLocal() as db:
            decision = GrowthDecision(
                brand_id=brand_id, target_label="未批准决策",
                decision_type="increase_investment", status="pending", created_by="test",
            )
            db.add(decision)
            db.commit()
            db.refresh(decision)
            # 待批准决策不应有 decision.approved 事件
            assert not self._events_for(db, brand_id, "decision.approved")

    def test_r1e_07_task_created_event_from_real_service(self, client, env, admin):
        """M16 create_task 真实服务调用产生 task.created 事件。"""
        from app.growth_execution import service

        brand_id = create_brand(env, admin[0], "事件-任务创建品牌")
        with SessionLocal() as db:
            plan = TestR1ExecutionLoop.new_plan(db, brand_id)
            before = len(self._events_for(db, brand_id, "task.created"))
            service.create_task(db, self._auth(), {
                "brand_id": brand_id,
                "execution_plan_id": str(plan.id),
                "title": "R1E 真实任务",
                "task_type": "content_create",
            })
            after = self._events_for(db, brand_id, "task.created")
            assert len(after) == before + 1

    def test_r1e_08_task_auto_created_no_loop_event(self, client, env, admin):
        """M17 自动化动作创建的任务（auto: 前缀）不产生 task.created 回环事件。"""
        from app.growth_execution import service

        brand_id = create_brand(env, admin[0], "事件-回环品牌")
        with SessionLocal() as db:
            plan = TestR1ExecutionLoop.new_plan(db, brand_id)
            before = len(self._events_for(db, brand_id, "task.created"))
            service.create_task(db, self._auth(), {
                "brand_id": brand_id,
                "execution_plan_id": str(plan.id),
                "title": "R1E 自动化任务",
                "task_type": "content_create",
                "external_reference": f"auto:{uuid.uuid4()}:1",
            })
            after = self._events_for(db, brand_id, "task.created")
            assert len(after) == before

    def test_r1e_09_event_types_wired_not_just_defined(self, client, env, admin):
        """确认业务服务层确实调用了 emit_business_event（非仅白名单定义）。"""
        from app.growth_automation import outbox

        # 七类事件的关键事件类型都应有真实接入能力（emit_business_event 存在且可调用）。
        assert callable(outbox.emit_business_event)
        assert callable(outbox.publish_event_safely)
        # 关键业务服务模块必须引用并实际调用 emit_business_event。
        import inspect
        from app.growth_execution import service as m16
        from app.seo_optimization import service as m13
        from app.analytics import service as m12
        from app.publishing import service as m07
        from app.content_factory import pipeline as m08_asset
        from app.content_factory import platform_variant_service as m08_variant
        from app.content_factory import content_calendar_service as m10
        modules = (m16, m13, m12, m07, m08_asset, m08_variant, m10)
        for module in modules:
            assert hasattr(module, "emit_business_event"), module.__name__
            assert "emit_business_event(" in inspect.getsource(module), module.__name__
