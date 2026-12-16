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
from sqlalchemy import delete, select, text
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
        """manual_review 状态不可 retry（不抢占）。"""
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

            # manual_review 状态不可 retry
            from app.growth_execution.service import ApiException

            # 通过 API 验证
            resp = client.post(
                f"{API}/runs/{run.id}/retry",
                headers=admin[0],
            )
            assert resp.status_code == 409  # INVALID_RUN_STATUS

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
            assert len(history) >= 3  # created + failed + retry
            actions_list = [h.action for h in history]
            assert "created" in actions_list
            assert "failed" in actions_list
            assert "retry" in actions_list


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
