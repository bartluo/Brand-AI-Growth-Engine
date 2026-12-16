"""P4-M18 规则只读仿真与安全发布专项测试。

覆盖：
仿真  —— 正常匹配 / 不匹配 / 事件类型不匹配 / 结构化条件不匹配 / 前置条件不满足 /
         版本快照一致性 / 规则更新后旧仿真不变 / 仿真失败记录 /
         不创建真实任务 / 不创建运行实例 / 不产生真实动作回执
风险  —— 非法动作类型 / 缺少必要参数 / 过宽匹配条件 / 高频触发 /
         高风险与严重风险分级 / 暂停识别 / 近期失败识别
发布  —— 未仿真不得发布 / 版本不一致需重新仿真 / high-critical 不得发布 /
         人工授权成功 / 未授权 403 / 跨品牌拒绝 / 暂停不得被解除 / 历史记录
API   —— 401 / 403 / 品牌隔离
所有断言均基于真实数据库读写，不使用 Mock 代替业务成功判定。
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
    GrowthAutomationEvent,
    GrowthAutomationPause,
    GrowthAutomationRule,
    GrowthAutomationRuleRelease,
    GrowthAutomationRuleVersion,
    GrowthAutomationRun,
    GrowthAutomationSimulation,
    GrowthAutomationSimulationResult,
    GrowthDecision,
    TeamMember,
    UserBrandPermission,
    UserOrgMember,
)
from app.models.growth_execution import GrowthExecutionPlan, GrowthExecutionTask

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


def error_code(resp) -> str:
    """兼容既有错误响应结构，提取业务错误码。"""
    body = resp.json()
    detail = body.get("detail")
    if isinstance(detail, dict):
        return str(detail.get("code") or "")
    if isinstance(detail, str):
        return detail
    return str(body.get("code") or "")


def register(client: TestClient, env, name: str):
    email = f"p4m18-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M18 {name} Org",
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
    return register(client, env, "仿真主账号")


@pytest.fixture(scope="module")
def outsider(client, env):
    """另一个组织的主账号（用于跨品牌隔离验证）。"""
    return register(client, env, "外部组织账号")


@pytest.fixture(scope="module")
def analyst(client, env, admin):
    """同品牌只读角色（analyst），用于权限隔离验证。"""
    auth_user, user_id = register(client, env, "仿真只读员")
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
            slug=f"p4m18-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][auth["Authorization"].split()[1]],
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_plan(brand_id: uuid.UUID, name: str = "M18 测试计划") -> uuid.UUID:
    """创建已具备一个已完成任务的执行计划（满足 all_tasks_completed 前置条件）。"""
    with SessionLocal() as db:
        decision = GrowthDecision(
            brand_id=brand_id,
            decision_type="increase_investment",
            recommendation="仿真测试用决策",
            status="approved",
            created_by="test",
        )
        db.add(decision)
        db.flush()
        plan = GrowthExecutionPlan(
            brand_id=brand_id,
            decision_id=decision.id,
            plan_name=name,
            objective="仿真测试计划",
            status="draft",
            created_by="test",
        )
        db.add(plan)
        db.flush()
        db.add(GrowthExecutionTask(
            brand_id=brand_id,
            execution_plan_id=plan.id,
            task_type="other",
            title="已完成任务",
            status="completed",
            created_by="test",
        ))
        db.commit()
        db.refresh(plan)
        return plan.id


def create_rule(
    db: Session,
    brand_id: uuid.UUID,
    event_type: str = "task.completed",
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

        def has_permission(self, code):
            return True

    rule = schemas.create_rule(
        db,
        FakeAuth(),
        {
            "brand_id": str(brand_id),
            "name": kwargs.get("name", f"仿真规则-{uuid.uuid4().hex[:8]}"),
            "description": "M18 仿真测试规则",
            "trigger_event_type": event_type,
            "trigger_conditions": kwargs.get("trigger_conditions", {"payload": {"status": "done"}}),
            "precondition": kwargs.get("precondition", {}),
            "action_type": action_type,
            "action_params": kwargs.get("action_params", {}),
            "priority": 100,
            "status": status,
        },
    )
    return db.get(GrowthAutomationRule, uuid.UUID(rule["id"]))


def sample(event_type="task.completed", payload=None, object_id=None, object_type="task"):
    return {
        "event_type": event_type,
        "object_type": object_type,
        "object_id": object_id or str(uuid.uuid4()),
        "payload": payload if payload is not None else {"status": "done"},
    }


class SysAuth:
    """直接调用服务层时使用的系统身份（拥有发布权限）。"""

    user_id = None
    api_key_id = None
    role_code = "system"
    org_id = None
    is_super_admin = True

    def can_access_brand(self, brand_id):
        return True

    def has_permission(self, code):
        return True


def count_rows(db: Session, model) -> int:
    return int(db.scalar(select(func.count()).select_from(model)) or 0)


def side_effect_counts(brand_id: uuid.UUID) -> dict[str, int]:
    """统计品牌下的真实业务副作用对象数量（仿真前后必须完全一致）。"""
    with SessionLocal() as db:
        return {
            "runs": int(db.scalar(
                select(func.count()).select_from(GrowthAutomationRun).where(
                    GrowthAutomationRun.brand_id == brand_id
                )
            ) or 0),
            "receipts": int(db.scalar(
                select(func.count()).select_from(GrowthAutomationActionReceipt).where(
                    GrowthAutomationActionReceipt.brand_id == brand_id
                )
            ) or 0),
            "tasks": int(db.scalar(
                select(func.count()).select_from(GrowthExecutionTask).where(
                    GrowthExecutionTask.brand_id == brand_id
                )
            ) or 0),
            "events": int(db.scalar(
                select(func.count()).select_from(GrowthAutomationEvent).where(
                    GrowthAutomationEvent.brand_id == brand_id
                )
            ) or 0),
        }


# ============================================================
# 仿真引擎
# ============================================================

class TestSimulation:
    def test_sim_01_matched(self, admin, env):
        """正常匹配：条件满足 → matched，且给出预计动作与任务数。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "仿真匹配品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id,
                action_params={"execution_plan_id": str(plan_id), "title": "匹配任务"},
            )
            result = simulation.run_simulation(
                db, SysAuth(), rule.id,
                {"rule_version": rule.current_version, "samples": [sample()]},
            )
            assert result["simulation_status"] == "completed"
            assert result["matched_count"] == 1
            assert result["unmatched_count"] == 0
            assert result["expected_task_count"] == 1
            assert result["results"][0]["matched"] is True
            assert result["results"][0]["planned_action"]["action_type"] == "create_task"
            assert result["is_simulation"] is True

    def test_sim_02_not_matched_payload(self, admin, env):
        """结构化条件不匹配 → 未匹配并给出原因码。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "仿真不匹配品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, action_params={"execution_plan_id": str(uuid.uuid4())})
            result = simulation.run_simulation(
                db, SysAuth(), rule.id,
                {"samples": [sample(payload={"status": "blocked"})]},
            )
            assert result["matched_count"] == 0
            assert result["unmatched_count"] == 1
            assert result["results"][0]["reason_code"] == "PAYLOAD_EQUALS_MISMATCH"
            assert result["expected_task_count"] == 0

    def test_sim_03_event_type_mismatch(self, admin, env):
        """事件类型不匹配 → EVENT_TYPE_MISMATCH。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "仿真事件类型品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, event_type="task.completed")
            result = simulation.run_simulation(
                db, SysAuth(), rule.id,
                {"samples": [sample(event_type="task.blocked")]},
            )
            assert result["results"][0]["reason_code"] == "EVENT_TYPE_MISMATCH"
            assert result["results"][0]["checks"]["event_type"]["passed"] is False

    def test_sim_04_precondition_not_satisfied(self, admin, env):
        """前置条件不满足 → PRECONDITION_NOT_SATISFIED，且不产生任务。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "仿真前置品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            task = GrowthExecutionTask(
                brand_id=brand_id,
                execution_plan_id=plan_id,
                task_type="other",
                title="未完成任务",
                status="pending",
                created_by="test",
            )
            db.add(task)
            db.commit()
            rule = create_rule(
                db, brand_id,
                precondition={"type": "all_tasks_completed", "execution_plan_id": str(plan_id)},
                action_params={"execution_plan_id": str(plan_id)},
            )
            result = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            assert result["matched_count"] == 0
            assert result["results"][0]["reason_code"] == "PRECONDITION_NOT_SATISFIED"
            assert result["results"][0]["checks"]["preconditions"]["passed"] is False
            assert db.get(GrowthExecutionTask, task.id).status == "pending"

    def test_sim_05_version_snapshot_frozen(self, admin, env):
        """指定版本仿真：使用 v1 快照，即使当前已是 v2 也不得读取新版本替代。"""
        from app.growth_automation import schemas, simulation

        brand_id = create_brand(env, admin[0], "仿真版本品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id,
                trigger_conditions={"payload": {"status": "done"}},
                action_params={"execution_plan_id": str(plan_id)},
            )
            v1 = rule.current_version
            schemas.update_rule(
                db, SysAuth(), rule.id,
                {"trigger_conditions": {"payload": {"status": "v2-only"}}},
            )
            db.refresh(rule)
            assert rule.current_version == v1 + 1

            old = simulation.run_simulation(db, SysAuth(), rule.id, {
                "rule_version": v1,
                "samples": [sample(payload={"status": "done"})],
            })
            new = simulation.run_simulation(db, SysAuth(), rule.id, {
                "rule_version": rule.current_version,
                "samples": [sample(payload={"status": "done"})],
            })
            assert old["rule_version"] == v1
            assert old["matched_count"] == 1
            assert old["rule_snapshot"]["trigger_conditions"] == {"payload": {"status": "done"}}
            assert new["matched_count"] == 0
            assert new["results"][0]["reason_code"] == "PAYLOAD_EQUALS_MISMATCH"

    def test_sim_06_history_immutable_after_update(self, admin, env):
        """规则更新后，历史仿真记录与其快照保持不变。"""
        from app.growth_automation import schemas, simulation

        brand_id = create_brand(env, admin[0], "仿真历史不变品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id, action_params={"execution_plan_id": str(plan_id)}
            )
            sim = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            before_snapshot = dict(sim["rule_snapshot"])

            schemas.update_rule(db, SysAuth(), rule.id, {"name": "更新后的规则名称"})
            db.refresh(rule)

            row = db.get(GrowthAutomationSimulation, uuid.UUID(sim["simulation_id"]))
            assert row.rule_snapshot == before_snapshot
            assert row.rule_version == sim["rule_version"]
            assert row.rule_snapshot["name"] != rule.name

    def test_sim_07_failure_recorded(self, admin, env):
        """非法版本仿真失败：必须记录明确失败原因。"""
        from app.growth_automation import simulation
        from app.growth_execution.service import ApiException

        brand_id = create_brand(env, admin[0], "仿真失败品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            with pytest.raises(ApiException) as exc:
                simulation.run_simulation(db, SysAuth(), rule.id, {"rule_version": 999, "samples": []})
            assert exc.value.status_code == 404

            failed = db.scalars(
                select(GrowthAutomationSimulation).where(
                    GrowthAutomationSimulation.rule_id == rule.id,
                    GrowthAutomationSimulation.simulation_status == "failed",
                )
            ).all()
            assert len(failed) == 1
            assert failed[0].failure_reason
            assert failed[0].finished_at is not None

    def test_sim_08_invalid_sample_recorded_failed(self, admin, env):
        """非法样本：仿真失败并记录原因码。"""
        from app.growth_automation import simulation
        from app.growth_execution.service import ApiException

        brand_id = create_brand(env, admin[0], "仿真非法样本品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            with pytest.raises(ApiException) as exc:
                simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [{"payload": {}}]})
            assert exc.value.code == "SAMPLE_INVALID"
            failed = db.scalars(
                select(GrowthAutomationSimulation).where(
                    GrowthAutomationSimulation.rule_id == rule.id
                )
            ).all()
            assert any("SAMPLE_INVALID" in (r.failure_reason or "") for r in failed)

    def test_sim_09_no_side_effects(self, admin, env):
        """仿真不创建真实任务 / 运行实例 / 动作回执，也不写事件。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "仿真无副作用品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id,
                action_params={"execution_plan_id": str(plan_id), "title": "不该被创建"},
            )
            before = side_effect_counts(brand_id)
            result = simulation.run_simulation(db, SysAuth(), rule.id, {
                "samples": [sample() for _ in range(5)]
            })
            after = side_effect_counts(brand_id)

        assert result["matched_count"] == 5
        assert result["expected_task_count"] == 5
        assert before == after, f"仿真产生了业务副作用：{before} -> {after}"
        # 计划初始化时创建的 1 个已完成任务保持不变，仿真没有新增任何任务
        assert after["tasks"] == 1
        assert after["runs"] == 0
        assert after["receipts"] == 0

        with SessionLocal() as db:
            sim = db.get(GrowthAutomationSimulation, uuid.UUID(result["simulation_id"]))
            results = db.scalars(
                select(GrowthAutomationSimulationResult).where(
                    GrowthAutomationSimulationResult.simulation_id == sim.id
                )
            ).all()
            assert len(results) == 5
            assert all(r.matched for r in results)
            # 仿真结果独立存储，不是真实回执
            assert count_rows(db, GrowthAutomationActionReceipt) == 0

    def test_sim_10_simulation_not_in_runs(self, admin, env):
        """仿真记录不出现在真实运行实例查询中。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "仿真隔离查询品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, action_params={"execution_plan_id": str(uuid.uuid4())})
            simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            runs = db.scalars(
                select(GrowthAutomationRun).where(GrowthAutomationRun.brand_id == brand_id)
            ).all()
            sims = db.scalars(
                select(GrowthAutomationSimulation).where(
                    GrowthAutomationSimulation.brand_id == brand_id
                )
            ).all()
            assert runs == []
            assert len(sims) == 1

    def test_sim_11_global_pause_blocks(self, admin, env):
        """全局暂停期间仿真不匹配（不得绕过暂停）。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "仿真全局暂停品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, action_params={"execution_plan_id": str(uuid.uuid4())})
            pause = GrowthAutomationPause(
                scope="global", scope_id=None, reason="全局演练暂停", paused_by="test"
            )
            db.add(pause)
            db.commit()
            try:
                result = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
                assert result["matched_count"] == 0
                assert result["results"][0]["reason_code"] == "GLOBALLY_PAUSED"
            finally:
                db.delete(pause)
                db.commit()


# ============================================================
# 风险检查
# ============================================================

class TestRiskCheck:
    def test_risk_01_invalid_action_type_critical(self, admin, env):
        """非法动作类型 → critical。"""
        from app.growth_automation import risk

        brand_id = create_brand(env, admin[0], "风险动作品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            snapshot = dict(rule.__dict__)
            snapshot.update({"action_type": "launch_ads", "trigger_event_type": "task.completed"})
            result = risk.check_rule(db, rule, snapshot)
            codes = {f["code"] for f in result["findings"]}
            assert "INVALID_ACTION_TYPE" in codes
            assert result["risk_level"] == "critical"
            assert result["blocking"] is True
            assert all(f["suggestion"] for f in result["findings"])

    def test_risk_02_missing_params_high(self, admin, env):
        """缺少必要参数 → high。"""
        from app.growth_automation import risk

        brand_id = create_brand(env, admin[0], "风险参数品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            snapshot = {
                "version": rule.current_version,
                "trigger_event_type": "task.completed",
                "trigger_conditions": {"payload": {"status": "done"}},
                "action_type": "create_task",
                "action_params": {},
            }
            result = risk.check_rule(db, rule, snapshot)
            codes = {f["code"] for f in result["findings"]}
            assert "ACTION_PARAMS_INVALID" in codes
            assert result["risk_level"] == "high"
            assert result["blocking"] is True

    def test_risk_03_too_broad_conditions(self, admin, env):
        """空条件 → EMPTY_CONDITIONS(high)；仅对象类型 → TOO_BROAD(medium)。"""
        from app.growth_automation import risk

        brand_id = create_brand(env, admin[0], "风险条件品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            base = {
                "version": rule.current_version,
                "trigger_event_type": "task.completed",
                "action_type": "remind_owner",
                "action_params": {},
                "precondition": {"type": "no_blocked_tasks"},
            }
            empty = risk.check_rule(db, rule, {**base, "trigger_conditions": {}})
            assert "EMPTY_CONDITIONS" in {f["code"] for f in empty["findings"]}
            assert empty["risk_level"] == "high"

            broad = risk.check_rule(
                db, rule, {**base, "trigger_conditions": {"object_type": "task"}}
            )
            codes = {f["code"] for f in broad["findings"]}
            assert "TOO_BROAD_CONDITIONS" in codes
            assert broad["risk_level"] == "medium"
            assert broad["blocking"] is False

    def test_risk_04_high_frequency(self, admin, env):
        """高频触发风险 → HIGH_FREQUENCY_TRIGGER(high)。"""
        from app.growth_automation import risk

        brand_id = create_brand(env, admin[0], "风险高频品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            snapshot = {
                "version": rule.current_version,
                "trigger_event_type": "task.completed",
                "trigger_conditions": {"payload": {"status": "done"}},
                "action_type": "remind_owner",
                "action_params": {},
                "precondition": {"type": "no_blocked_tasks"},
            }
            result = risk.check_rule(
                db, rule, snapshot,
                simulation_stats={
                    "matched_count": 60,
                    "window_hours": 1.0,
                    "expected_task_count": 0,
                },
            )
            codes = {f["code"] for f in result["findings"]}
            assert "HIGH_FREQUENCY_TRIGGER" in codes
            assert result["risk_level"] == "high"

    def test_risk_05_no_precondition_for_high_impact(self, admin, env):
        """高影响动作缺少前置条件 → NO_PRECONDITION_FOR_HIGH_IMPACT(high)。"""
        from app.growth_automation import risk

        brand_id = create_brand(env, admin[0], "风险前置品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, action_params={"execution_plan_id": str(uuid.uuid4())})
            snapshot = {
                "version": rule.current_version,
                "trigger_event_type": "task.completed",
                "trigger_conditions": {"payload": {"status": "done"}},
                "action_type": "create_task",
                "action_params": {"execution_plan_id": str(uuid.uuid4())},
                "precondition": {},
            }
            result = risk.check_rule(db, rule, snapshot)
            codes = {f["code"] for f in result["findings"]}
            assert "NO_PRECONDITION_FOR_HIGH_IMPACT" in codes
            assert result["risk_level"] == "high"

    def test_risk_06_version_mismatch(self, admin, env):
        """快照版本与当前版本不一致 → VERSION_MISMATCH(high)。"""
        from app.growth_automation import risk

        brand_id = create_brand(env, admin[0], "风险版本品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            snapshot = {
                "version": rule.current_version - 1,
                "trigger_event_type": "task.completed",
                "trigger_conditions": {"payload": {"status": "done"}},
                "action_type": "remind_owner",
                "action_params": {},
                "precondition": {"type": "no_blocked_tasks"},
            }
            result = risk.check_rule(db, rule, snapshot)
            assert "VERSION_MISMATCH" in {f["code"] for f in result["findings"]}

    def test_risk_07_pause_detected(self, admin, env):
        """暂停状态识别：规则级 medium、品牌级 high、全局 critical。"""
        from app.growth_automation import risk, rulespec

        brand_id = create_brand(env, admin[0], "风险暂停品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            snapshot = {
                "version": rule.current_version,
                "trigger_event_type": "task.completed",
                "trigger_conditions": {"payload": {"status": "done"}},
                "action_type": "remind_owner",
                "action_params": {},
                "precondition": {"type": "no_blocked_tasks"},
            }
            rule_pause = GrowthAutomationPause(
                scope="rule", scope_id=rule.id, reason="规则维护", paused_by="test"
            )
            db.add(rule_pause)
            db.commit()
            flags = rulespec.pause_flags(db, brand_id, rule.id)
            assert flags["rule"] is True
            r = risk.check_rule(db, rule, snapshot, pause=flags)
            assert "RULE_PAUSE_ACTIVE" in {f["code"] for f in r["findings"]}
            db.delete(rule_pause)

            brand_pause = GrowthAutomationPause(
                scope="brand", scope_id=brand_id, reason="品牌维护", paused_by="test"
            )
            db.add(brand_pause)
            db.commit()
            r = risk.check_rule(db, rule, snapshot)
            assert "BRAND_PAUSE_ACTIVE" in {f["code"] for f in r["findings"]}
            assert r["risk_level"] == "high"
            db.delete(brand_pause)

            global_pause = GrowthAutomationPause(
                scope="global", scope_id=None, reason="全局维护", paused_by="test"
            )
            db.add(global_pause)
            db.commit()
            try:
                r = risk.check_rule(db, rule, snapshot)
                assert "GLOBAL_PAUSE_ACTIVE" in {f["code"] for f in r["findings"]}
                assert r["risk_level"] == "critical"
            finally:
                db.delete(global_pause)
                db.commit()

    def test_risk_08_recent_failures(self, admin, env):
        """近期同规则大量失败 → RECENT_RUN_FAILURES(high)。"""
        from app.growth_automation import risk

        brand_id = create_brand(env, admin[0], "风险失败品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            for idx in range(3):
                db.add(GrowthAutomationRun(
                    brand_id=brand_id,
                    rule_id=rule.id,
                    rule_version=rule.current_version,
                    rule_snapshot={},
                    event_id=None,
                    idempotent_key=f"m18-fail-{rule.id}-{idx}",
                    status="failed",
                    failure_reason="测试失败",
                ))
            db.commit()
            snapshot = {
                "version": rule.current_version,
                "trigger_event_type": "task.completed",
                "trigger_conditions": {"payload": {"status": "done"}},
                "action_type": "remind_owner",
                "action_params": {},
                "precondition": {"type": "no_blocked_tasks"},
            }
            result = risk.check_rule(db, rule, snapshot)
            assert "RECENT_RUN_FAILURES" in {f["code"] for f in result["findings"]}
            assert result["recent_failures"]["run_failed"] >= 3

    def test_risk_09_low_when_clean(self, admin, env):
        """结构良好规则 → low 且不阻塞。"""
        from app.growth_automation import risk

        brand_id = create_brand(env, admin[0], "风险低等级品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id,
                trigger_conditions={"payload": {"status": "done", "priority": {"in": ["high"]}}},
                precondition={"type": "all_tasks_completed", "execution_plan_id": str(plan_id)},
                action_params={"execution_plan_id": str(plan_id)},
            )
            snapshot = {
                "version": rule.current_version,
                "trigger_event_type": "task.completed",
                "trigger_conditions": dict(rule.trigger_conditions),
                "action_type": "create_task",
                "action_params": dict(rule.action_params),
                "precondition": dict(rule.precondition),
            }
            result = risk.check_rule(db, rule, snapshot)
            assert result["risk_level"] == "low"
            assert result["blocking"] is False

    def test_risk_10_never_modifies_rule(self, admin, env):
        """风险检查只给建议，绝不修改规则。"""
        from app.growth_automation import risk

        brand_id = create_brand(env, admin[0], "风险只读品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            before = (rule.name, rule.status, rule.current_version,
                      dict(rule.trigger_conditions), dict(rule.action_params))
            snapshot = {
                "version": rule.current_version,
                "trigger_event_type": "invalid.event",
                "trigger_conditions": {},
                "action_type": "launch_ads",
                "action_params": {},
            }
            risk.check_rule(db, rule, snapshot)
            db.refresh(rule)
            after = (rule.name, rule.status, rule.current_version,
                     dict(rule.trigger_conditions), dict(rule.action_params))
            assert before == after


# ============================================================
# 安全发布
# ============================================================

def _publish_ready_rule(db: Session, brand_id: uuid.UUID) -> GrowthAutomationRule:
    plan_id = make_plan(brand_id)
    return create_rule(
        db, brand_id,
        trigger_conditions={"payload": {"status": "done"}},
        precondition={"type": "all_tasks_completed", "execution_plan_id": str(plan_id)},
        action_params={"execution_plan_id": str(plan_id)},
    )


class TestSafeRelease:
    def test_rel_01_no_simulation_cannot_publish(self, admin, env):
        """未仿真不得发布。"""
        from app.growth_automation import release
        from app.growth_execution.service import ApiException

        brand_id = create_brand(env, admin[0], "发布未仿真品牌")
        with SessionLocal() as db:
            rule = _publish_ready_rule(db, brand_id)
            check = release.evaluate_release(db, SysAuth(), rule.id)
            assert check["can_release"] is False
            assert "SIMULATION_REQUIRED" in {b["code"] for b in check["blocking"]}

            with pytest.raises(ApiException) as exc:
                release.publish_rule(db, SysAuth(), rule.id, {
                    "authorized": True, "authorization_note": "人工确认",
                })
            assert exc.value.status_code == 409
            assert exc.value.code == "SIMULATION_REQUIRED"

    def test_rel_02_version_mismatch_requires_resim(self, admin, env):
        """规则更新后旧版本仿真不能作为新版本凭据。"""
        from app.growth_automation import release, schemas, simulation
        from app.growth_execution.service import ApiException

        brand_id = create_brand(env, admin[0], "发布版本品牌")
        with SessionLocal() as db:
            rule = _publish_ready_rule(db, brand_id)
            sim = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            assert sim["matched_count"] == 1

            schemas.update_rule(db, SysAuth(), rule.id, {"description": "变更后需重新仿真"})
            db.refresh(rule)

            check = release.evaluate_release(db, SysAuth(), rule.id)
            assert check["can_release"] is False
            assert "SIMULATION_REQUIRED" in {b["code"] for b in check["blocking"]}

            with pytest.raises(ApiException) as exc:
                release.publish_rule(db, SysAuth(), rule.id, {
                    "authorized": True,
                    "authorization_note": "人工确认",
                    "simulation_id": sim["simulation_id"],
                })
            assert exc.value.code == "SIMULATION_VERSION_MISMATCH"
            assert exc.value.status_code == 409

    def test_rel_03_high_risk_blocked(self, admin, env):
        """high / critical 风险不得发布。"""
        from app.growth_automation import release, simulation
        from app.growth_execution.service import ApiException

        brand_id = create_brand(env, admin[0], "发布高风险品牌")
        with SessionLocal() as db:
            plan_id = make_plan(brand_id)
            # 无触发条件 + 高影响动作 + 无前置条件 → high
            rule = create_rule(
                db, brand_id,
                trigger_conditions={},
                precondition={},
                action_params={"execution_plan_id": str(plan_id)},
            )
            sim = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            assert sim["risk_level"] in ("high", "critical")

            with pytest.raises(ApiException) as exc:
                release.publish_rule(db, SysAuth(), rule.id, {
                    "authorized": True, "authorization_note": "人工确认",
                })
            assert exc.value.code == "RELEASE_RISK_BLOCKED"
            assert exc.value.status_code == 409

            db.refresh(rule)
            assert rule.status == "active"
            assert db.scalar(
                select(func.count()).select_from(GrowthAutomationRuleRelease).where(
                    GrowthAutomationRuleRelease.rule_id == rule.id
                )
            ) == 0

    def test_rel_04_authorized_publish_success(self, admin, env):
        """人工授权成功发布：记录版本、仿真、操作者与风险快照。"""
        from app.growth_automation import release, simulation

        brand_id = create_brand(env, admin[0], "发布成功品牌")
        with SessionLocal() as db:
            rule = _publish_ready_rule(db, brand_id)
            sim = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            assert sim["risk_level"] == "low"

            check = release.evaluate_release(db, SysAuth(), rule.id)
            assert check["can_release"] is True, check["blocking"]

            result = release.publish_rule(db, SysAuth(), rule.id, {
                "authorized": True,
                "authorization_note": "已完成仿真评审，同意发布",
                "simulation_id": sim["simulation_id"],
            })
            assert result["rule_version"] == rule.current_version
            assert result["simulation_id"] == sim["simulation_id"]
            assert result["authorized"] is True
            assert result["released_by"]
            assert result["release_status"] == "released"
            assert result["to_status"] == "active"

            db.refresh(rule)
            assert rule.status == "active"
            history = release.list_releases(db, SysAuth(), rule.id)
            assert len(history) == 1
            assert history[0]["authorization_note"].startswith("已完成仿真评审")

    def test_rel_05_publish_requires_authorization(self, admin, env):
        """未显式授权 → 403。"""
        from app.growth_automation import release, simulation
        from app.growth_execution.service import ApiException

        brand_id = create_brand(env, admin[0], "发布未授权品牌")
        with SessionLocal() as db:
            rule = _publish_ready_rule(db, brand_id)
            simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            with pytest.raises(ApiException) as exc:
                release.publish_rule(db, SysAuth(), rule.id, {"authorization_note": "无授权"})
            assert exc.value.status_code == 403
            assert exc.value.code == "RELEASE_NOT_AUTHORIZED"

            with pytest.raises(ApiException) as exc2:
                release.publish_rule(db, SysAuth(), rule.id, {"authorized": True})
            assert exc2.value.code == "AUTHORIZATION_NOTE_REQUIRED"

    def test_rel_06_publish_forbidden_without_permission(self, admin, env):
        """无发布权限（content.publish）→ 403。"""
        from app.growth_automation import release, simulation
        from app.growth_execution.service import ApiException

        class NoPublishAuth(SysAuth):
            def has_permission(self, code):
                return code != "content.publish"

        brand_id = create_brand(env, admin[0], "发布权限品牌")
        with SessionLocal() as db:
            rule = _publish_ready_rule(db, brand_id)
            simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            with pytest.raises(ApiException) as exc:
                release.publish_rule(db, NoPublishAuth(), rule.id, {
                    "authorized": True, "authorization_note": "越权尝试",
                })
            assert exc.value.status_code == 403
            assert exc.value.code == "RELEASE_FORBIDDEN"

    def test_rel_07_cross_brand_rejected(self, env, admin, outsider):
        """跨品牌发布与查询被拒绝。"""
        from app.growth_automation import release, simulation
        from app.growth_execution.service import ApiException

        brand_id = create_brand(env, admin[0], "发布跨品牌品牌")
        with SessionLocal() as db:
            rule = _publish_ready_rule(db, brand_id)
            simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})

            class ForeignAuth(SysAuth):
                def can_access_brand(self, bid):
                    return False

            with pytest.raises(ApiException) as exc:
                release.publish_rule(db, ForeignAuth(), rule.id, {
                    "authorized": True, "authorization_note": "跨品牌",
                })
            assert exc.value.status_code == 403
            assert exc.value.code == "BRAND_FORBIDDEN"

    def test_rel_08_pause_not_lifted(self, admin, env):
        """发布操作不得解除暂停：规则级 / 品牌级暂停保持原状。"""
        from app.growth_automation import release, simulation

        brand_id = create_brand(env, admin[0], "发布暂停保持品牌")
        with SessionLocal() as db:
            rule = _publish_ready_rule(db, brand_id)
            simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})

            rule_pause = GrowthAutomationPause(
                scope="rule", scope_id=rule.id, reason="临时停用", paused_by="test"
            )
            db.add(rule_pause)
            db.commit()
            try:
                result = release.publish_rule(db, SysAuth(), rule.id, {
                    "authorized": True, "authorization_note": "暂停期间发布",
                })
                assert result["pause_snapshot"]["rule"] is True
                db.refresh(rule_pause)
                assert rule_pause.resumed_at is None
                assert db.get(GrowthAutomationPause, rule_pause.id) is not None
            finally:
                db.delete(rule_pause)
                db.commit()

    def test_rel_09_paused_rule_stays_paused(self, admin, env):
        """paused 规则发布后仍为 paused（发布不自动启用）。"""
        from app.growth_automation import release, simulation

        brand_id = create_brand(env, admin[0], "发布暂停规则品牌")
        with SessionLocal() as db:
            plan_id = make_plan(brand_id)
            rule = create_rule(
                db, brand_id, status="active",
                trigger_conditions={"payload": {"status": "done"}},
                precondition={"type": "all_tasks_completed", "execution_plan_id": str(plan_id)},
                action_params={"execution_plan_id": str(plan_id)},
            )
            simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            rule.status = "paused"
            db.commit()

            result = release.publish_rule(db, SysAuth(), rule.id, {
                "authorized": True, "authorization_note": "暂停状态发布",
            })
            assert result["from_status"] == "paused"
            assert result["to_status"] == "paused"
            db.refresh(rule)
            assert rule.status == "paused"

    def test_rel_10_global_pause_kept(self, admin, env):
        """全局暂停期间发布不解除暂停，且发布记录保留暂停快照。"""
        from app.growth_automation import release, simulation
        from app.growth_execution.service import ApiException

        brand_id = create_brand(env, admin[0], "发布全局暂停品牌")
        with SessionLocal() as db:
            rule = _publish_ready_rule(db, brand_id)
            simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            pause = GrowthAutomationPause(
                scope="global", scope_id=None, reason="全局演练", paused_by="test"
            )
            db.add(pause)
            db.commit()
            try:
                with pytest.raises(ApiException) as exc:
                    release.publish_rule(db, SysAuth(), rule.id, {
                        "authorized": True, "authorization_note": "全局暂停发布",
                    })
                assert exc.value.code == "RELEASE_RISK_BLOCKED"
                db.refresh(pause)
                assert pause.resumed_at is None
            finally:
                db.delete(pause)
                db.commit()

    def test_rel_11_history_ordered(self, admin, env):
        """发布历史按时间倒序且包含规则版本关联。"""
        from app.growth_automation import release, schemas, simulation

        brand_id = create_brand(env, admin[0], "发布历史品牌")
        with SessionLocal() as db:
            rule = _publish_ready_rule(db, brand_id)
            simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            release.publish_rule(db, SysAuth(), rule.id, {
                "authorized": True, "authorization_note": "第一次发布",
            })
            schemas.update_rule(db, SysAuth(), rule.id, {"description": "第二版"})
            db.refresh(rule)
            simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            release.publish_rule(db, SysAuth(), rule.id, {
                "authorized": True, "authorization_note": "第二次发布",
            })

            history = release.list_releases(db, SysAuth(), rule.id)
            assert len(history) == 2
            versions = [h["rule_version"] for h in history]
            assert versions == sorted(versions, reverse=True)
            assert all(h["simulation_id"] for h in history)


# ============================================================
# API 与权限
# ============================================================

class TestApi:
    def test_api_01_unauthenticated_401(self, client):
        """严格 RBAC 模式下未认证请求必须返回 401（dev 宽松模式按既有设计放行）。"""
        from app.core.config import settings

        original = settings.rbac_strict
        settings.rbac_strict = True
        try:
            resp = client.post(f"{API}/rules/{uuid.uuid4()}/simulate", json={})
            assert_status(resp, 401)
            resp = client.get(f"{API}/simulations?brand_id={uuid.uuid4()}")
            assert_status(resp, 401)
            resp = client.post(f"{API}/rules/{uuid.uuid4()}/publish", json={})
            assert_status(resp, 401)
        finally:
            settings.rbac_strict = original

    def test_api_02_simulate_and_fetch(self, client, env, admin):
        """通过 API 执行仿真并读取明细（真实数据库落库）。"""
        brand_id = create_brand(env, admin[0], "API 仿真品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, action_params={"execution_plan_id": str(plan_id)})
            rule_id = rule.id
            version = rule.current_version

        resp = client.post(
            f"{API}/rules/{rule_id}/simulate",
            headers=admin[0],
            json={"rule_version": version, "samples": [sample()]},
        )
        assert_status(resp, 201)
        sim = resp.json()
        assert sim["matched_count"] == 1

        detail = client.get(f"{API}/simulations/{sim['simulation_id']}", headers=admin[0])
        assert_status(detail, 200)
        assert len(detail.json()["results"]) == 1

        listing = client.get(f"{API}/simulations?brand_id={brand_id}", headers=admin[0])
        assert_status(listing, 200)
        assert any(item["simulation_id"] == sim["simulation_id"] for item in listing.json()["items"])

    def test_api_03_risk_check_endpoint(self, client, env, admin):
        brand_id = create_brand(env, admin[0], "API 风险品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            rule_id = rule.id
        resp = client.get(f"{API}/rules/{rule_id}/risk-check", headers=admin[0])
        assert_status(resp, 200)
        assert resp.json()["risk_level"] in ("low", "medium", "high", "critical")
        assert resp.json()["findings"]

    def test_api_04_publish_endpoints(self, client, env, admin):
        brand_id = create_brand(env, admin[0], "API 发布品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id,
                trigger_conditions={"payload": {"status": "done"}},
                precondition={"type": "all_tasks_completed", "execution_plan_id": str(plan_id)},
                action_params={"execution_plan_id": str(plan_id)},
            )
            rule_id = rule.id

        sim = client.post(
            f"{API}/rules/{rule_id}/simulate", headers=admin[0], json={"samples": [sample()]}
        )
        assert_status(sim, 201)

        validate = client.post(f"{API}/rules/{rule_id}/validate-release", headers=admin[0])
        assert_status(validate, 200)
        assert validate.json()["can_release"] is True

        publish = client.post(
            f"{API}/rules/{rule_id}/publish",
            headers=admin[0],
            json={"authorized": True, "authorization_note": "API 人工确认发布"},
        )
        assert_status(publish, 200)
        assert publish.json()["rule_version"] >= 1

        history = client.get(f"{API}/rules/{rule_id}/release-history", headers=admin[0])
        assert_status(history, 200)
        assert len(history.json()["items"]) == 1

    def test_api_05_analyst_forbidden(self, client, env, admin, analyst):
        """只读角色：仿真与发布均返回 403（后端强制，不依赖前端隐藏）。"""
        brand_id = create_brand(env, admin[0], "API 只读品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            rule_id = rule.id

        resp = client.post(
            f"{API}/rules/{rule_id}/simulate", headers=analyst[0], json={"samples": [sample()]}
        )
        assert_status(resp, 403)

        publish = client.post(
            f"{API}/rules/{rule_id}/publish",
            headers=analyst[0],
            json={"authorized": True, "authorization_note": "越权"},
        )
        assert_status(publish, 403)

    def test_api_06_cross_brand_403(self, client, env, admin, outsider):
        brand_id = create_brand(env, admin[0], "API 跨品牌品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            rule_id = rule.id
        resp = client.post(
            f"{API}/rules/{rule_id}/simulate",
            headers=outsider[0],
            json={"samples": [sample()]},
        )
        assert_status(resp, 403)

        listing = client.get(f"{API}/simulations?brand_id={brand_id}", headers=outsider[0])
        assert_status(listing, 403)

    def test_api_07_invalid_version_404(self, client, env, admin):
        brand_id = create_brand(env, admin[0], "API 版本品牌")
        with SessionLocal() as db:
            rule = create_rule(db, brand_id)
            rule_id = rule.id
        resp = client.post(
            f"{API}/rules/{rule_id}/simulate",
            headers=admin[0],
            json={"rule_version": 999, "samples": [sample()]},
        )
        assert_status(resp, 404)
        assert "RULE_VERSION_NOT_FOUND" in resp.text

    def test_api_08_no_route_conflict(self):
        """新增路由不与既有路由冲突。"""
        paths = [route.path for route in app.routes]
        assert paths.count("/api/v1/growth-automation/simulations") == 1
        assert paths.count("/api/v1/growth-automation/rules/{rule_id}/publish") == 1
        assert paths.count("/api/v1/growth-automation/rules/{rule_id}/simulate") == 1


# ============================================================
# P4-M18-R1：规则生命周期状态与历史版本快照解耦
# 所有断言基于真实数据库读写，不使用 Mock 代替业务成功判定。
# ============================================================

def set_rule_status(rule_id: uuid.UUID, status: str) -> None:
    """直接更新数据库中的当前规则状态（模拟人工启用 / 暂停 / 禁用）。"""
    with SessionLocal() as db:
        rule = db.get(GrowthAutomationRule, rule_id)
        rule.status = status
        db.commit()


def make_pause(scope: str, scope_id: uuid.UUID | None, reason: str) -> uuid.UUID:
    with SessionLocal() as db:
        pause = GrowthAutomationPause(
            scope=scope, scope_id=scope_id, reason=reason, paused_by="test"
        )
        db.add(pause)
        db.commit()
        db.refresh(pause)
        return pause.id


def remove_pause(pause_id: uuid.UUID) -> None:
    with SessionLocal() as db:
        row = db.get(GrowthAutomationPause, pause_id)
        if row is not None:
            db.delete(row)
            db.commit()


class TestR1Lifecycle:
    """R1：生命周期状态取数据库当前值；draft 允许只读候选仿真。"""

    def test_r1_01_draft_candidate_simulation(self, admin, env):
        """draft 规则可以执行候选仿真，并正确展示匹配结果。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "R1 候选仿真品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id, status="draft",
                action_params={"execution_plan_id": str(plan_id), "title": "候选任务"},
            )
            result = simulation.run_simulation(
                db, SysAuth(), rule.id, {"samples": [sample()]},
            )
            assert result["simulation_status"] == "completed"
            assert result["lifecycle_status"] == "draft"
            assert result["lifecycle_mode"] == "candidate"
            assert result["candidate_only"] is True
            assert result["executable_now"] is False
            assert result["matched_count"] == 0
            assert result["candidate_matched_count"] == 1
            assert result["expected_task_count"] == 0
            assert result["projected_task_count"] == 1
            row = result["results"][0]
            assert row["matched"] is False
            assert row["reason_code"] == "CANDIDATE_ONLY"
            assert row["checks"]["rule_status"]["mode"] == "candidate"
            assert row["checks"]["rule_status"]["executable_now"] is False
            assert row["checks"]["rule_status"]["expected_after_publish"] is True
            assert row["planned_action"]["action_type"] == "create_task"
            assert row["planned_action"]["side_effects"] == "none (simulation only)"

    def test_r1_02_draft_simulation_no_real_run(self, admin, env):
        """draft 候选仿真不创建真实 GrowthAutomationRun。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "R1 候选无运行品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id, status="draft",
                action_params={"execution_plan_id": str(plan_id)},
            )
            before = side_effect_counts(brand_id)
            result = simulation.run_simulation(
                db, SysAuth(), rule.id, {"samples": [sample(), sample()]},
            )
            assert result["candidate_matched_count"] == 2
        after = side_effect_counts(brand_id)
        assert after["runs"] == before["runs"] == 0
        assert after["receipts"] == before["receipts"] == 0
        assert after["events"] == before["events"] == 0

    def test_r1_03_draft_simulation_no_task(self, admin, env):
        """draft 候选仿真不创建 GrowthExecutionTask。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "R1 候选无任务品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id, status="draft",
                action_params={"execution_plan_id": str(plan_id)},
            )
            before = side_effect_counts(brand_id)
            simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
        after = side_effect_counts(brand_id)
        assert after["tasks"] == before["tasks"]
        with SessionLocal() as db:
            created = db.scalar(
                select(func.count()).select_from(GrowthExecutionTask).where(
                    GrowthExecutionTask.brand_id == brand_id,
                    GrowthExecutionTask.external_reference.isnot(None),
                )
            )
            assert int(created or 0) == 0

    def test_r1_04_draft_passes_release_validation(self, admin, env):
        """draft 仿真成功后可以通过发布前验证，并可人工发布为 active。"""
        from app.growth_automation import release, simulation

        brand_id = create_brand(env, admin[0], "R1 候选发布品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id, status="draft",
                precondition={"type": "all_tasks_completed", "execution_plan_id": str(plan_id)},
                action_params={"execution_plan_id": str(plan_id)},
            )
            sim = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            assert sim["candidate_matched_count"] == 1

            evaluation = release.evaluate_release(db, SysAuth(), rule.id)
            assert evaluation["can_release"] is True, evaluation["blocking"]
            assert evaluation["current_status"] == "draft"
            assert evaluation["latest_valid_simulation"]["simulation_id"] == sim["simulation_id"]

            published = release.publish_rule(db, SysAuth(), rule.id, {
                "authorized": True, "authorization_note": "候选规则人工确认发布",
            })
            assert published["from_status"] == "draft"
            assert published["to_status"] == "active"
            db.refresh(rule)
            assert rule.status == "active"

    def test_r1_05_old_simulation_not_valid_for_new_version(self, admin, env):
        """仿真后规则版本变化，旧仿真不能用于新版本发布。"""
        from app.growth_automation import release, schemas, simulation

        brand_id = create_brand(env, admin[0], "R1 版本漂移品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id, status="draft",
                action_params={"execution_plan_id": str(plan_id)},
            )
            old = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            schemas.update_rule(db, SysAuth(), rule.id, {"description": "发布前调整"})
            db.refresh(rule)

            evaluation = release.evaluate_release(db, SysAuth(), rule.id)
            assert evaluation["can_release"] is False
            codes = {item["code"] for item in evaluation["blocking"]}
            assert "SIMULATION_REQUIRED" in codes
            assert evaluation["latest_valid_simulation"] is None

            with pytest.raises(Exception) as exc:
                release.publish_rule(db, SysAuth(), rule.id, {
                    "authorized": True,
                    "authorization_note": "使用旧仿真发布",
                    "simulation_id": old["simulation_id"],
                })
            message = str(exc.value)
            assert "SIMULATION_VERSION_MISMATCH" in message or "SIMULATION_STALE" in message

    def test_r1_06_active_simulation(self, admin, env):
        """active 规则仿真正确，标记为当前可执行。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "R1 启用仿真品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, action_params={"execution_plan_id": str(plan_id)})
            result = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            assert result["lifecycle_mode"] == "active"
            assert result["executable_now"] is True
            assert result["candidate_only"] is False
            assert result["matched_count"] == 1
            assert result["expected_task_count"] == 1
            assert result["candidate_matched_count"] == 0
            assert result["results"][0]["checks"]["rule_status"]["mode"] == "active"

    def test_r1_07_paused_reflected(self, admin, env):
        """active 转 paused 后，仿真反映当前暂停状态。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "R1 暂停仿真品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, action_params={"execution_plan_id": str(plan_id)})
            rule_id = rule.id
        set_rule_status(rule_id, "paused")
        with SessionLocal() as db:
            rule = db.get(GrowthAutomationRule, rule_id)
            result = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            assert result["lifecycle_status"] == "paused"
            assert result["lifecycle_mode"] == "blocked"
            assert result["executable_now"] is False
            assert result["matched_count"] == 0
            row = result["results"][0]
            assert row["reason_code"] == "RULE_NOT_ACTIVE"
            assert row["checks"]["rule_status"]["status"] == "paused"
            assert row["checks"]["rule_status"]["passed"] is False

    def test_r1_08_disabled_reflected(self, admin, env):
        """active 转 disabled 后，仿真反映当前禁用状态。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "R1 禁用仿真品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, action_params={"execution_plan_id": str(plan_id)})
            rule_id = rule.id
        set_rule_status(rule_id, "disabled")
        with SessionLocal() as db:
            rule = db.get(GrowthAutomationRule, rule_id)
            result = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
            assert result["lifecycle_status"] == "disabled"
            assert result["lifecycle_mode"] == "blocked"
            assert result["executable_now"] is False
            assert result["results"][0]["reason_code"] == "RULE_NOT_ACTIVE"
            assert "禁用" in result["lifecycle_note"]

    def test_r1_09_snapshot_status_never_overrides(self, admin, env):
        """旧版本快照中的 status 不得覆盖当前规则状态。"""
        from app.growth_automation import schemas, simulation

        brand_id = create_brand(env, admin[0], "R1 快照状态品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, action_params={"execution_plan_id": str(plan_id)})
            rule_id = rule.id
        set_rule_status(rule_id, "paused")
        with SessionLocal() as db:
            rule = db.get(GrowthAutomationRule, rule_id)
            schemas.update_rule(db, SysAuth(), rule.id, {"description": "暂停状态下的变更"})
            db.refresh(rule)
            assert rule.status == "paused"
            snapshot_v2 = db.scalar(
                select(GrowthAutomationRuleVersion).where(
                    GrowthAutomationRuleVersion.rule_id == rule.id,
                    GrowthAutomationRuleVersion.version == 2,
                )
            )
            assert snapshot_v2.snapshot["status"] == "paused"
            # 用 v1 快照仿真：v1 快照 status=active，但当前规则为 paused
            result = simulation.run_simulation(
                db, SysAuth(), rule.id, {"rule_version": 1, "samples": [sample()]},
            )
            assert result["rule_version"] == 1
            assert result["rule_snapshot"]["status"] == "active"
            assert result["lifecycle_status"] == "paused"
            assert result["matched_count"] == 0
            row = result["results"][0]
            assert row["reason_code"] == "RULE_NOT_ACTIVE"
            assert row["checks"]["rule_status"]["snapshot_status"] == "active"
            assert row["checks"]["rule_status"]["status"] == "paused"
            assert row["checks"]["rule_status"]["status_source"] == "rule.status"

    def test_r1_10_global_pause_blocks_execution(self, admin, env):
        """全局暂停仍然阻止真实执行，并在仿真中明确体现。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "R1 全局暂停品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(db, brand_id, action_params={"execution_plan_id": str(plan_id)})
            rule_id = rule.id
        pause_id = make_pause("global", None, "R1 全局演练暂停")
        try:
            with SessionLocal() as db:
                rule = db.get(GrowthAutomationRule, rule_id)
                result = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
                assert result["lifecycle_mode"] == "active"
                assert result["matched_count"] == 0
                row = result["results"][0]
                assert row["reason_code"] == "GLOBALLY_PAUSED"
                assert row["checks"]["pause"]["flags"]["global"] is True
        finally:
            remove_pause(pause_id)
        assert side_effect_counts(brand_id)["runs"] == 0

    def test_r1_11_draft_cannot_trigger_real_execution(self, admin, env):
        """draft 候选仿真不能直接触发真实执行：真实匹配只取 active 规则。"""
        from app.growth_automation import matching

        brand_id = create_brand(env, admin[0], "R1 候选不执行品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id, status="draft",
                action_params={"execution_plan_id": str(plan_id)},
            )
            matched = matching.match_rules(db, brand_id, "task.completed")
            assert all(r.id != rule.id for r in matched)
        assert side_effect_counts(brand_id)["runs"] == 0

    def test_r1_12_draft_with_rule_pause(self, admin, env):
        """draft 且规则暂停：暂停优先于候选仿真，明确标记为暂停。"""
        from app.growth_automation import simulation

        brand_id = create_brand(env, admin[0], "R1 候选暂停品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            rule = create_rule(
                db, brand_id, status="draft",
                action_params={"execution_plan_id": str(plan_id)},
            )
            rule_id = rule.id
        pause_id = make_pause("rule", rule_id, "候选期维护")
        try:
            with SessionLocal() as db:
                rule = db.get(GrowthAutomationRule, rule_id)
                result = simulation.run_simulation(db, SysAuth(), rule.id, {"samples": [sample()]})
                assert result["lifecycle_mode"] == "candidate"
                assert result["candidate_matched_count"] == 0
                assert result["results"][0]["reason_code"] == "RULE_PAUSED"
        finally:
            remove_pause(pause_id)

    def test_r1_13_m17_execution_requires_active(self, admin, env):
        """M17 真实执行语义不变：只有 active 规则参与真实匹配。"""
        from app.growth_automation import matching

        brand_id = create_brand(env, admin[0], "R1 M17 语义品牌")
        plan_id = make_plan(brand_id)
        with SessionLocal() as db:
            draft_rule = create_rule(
                db, brand_id, status="draft",
                action_params={"execution_plan_id": str(plan_id)},
            )
            active_rule = create_rule(
                db, brand_id, status="active",
                action_params={"execution_plan_id": str(plan_id)},
            )
            matched = matching.match_rules(db, brand_id, "task.completed")
            ids = {r.id for r in matched}
            assert active_rule.id in ids
            assert draft_rule.id not in ids

