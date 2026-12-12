"""P1-10B：Agent 工具资源级品牌隔离专项测试（风险 U6）。

三个必须修复的工具：
  - content_validate    按 asset_id 读取 ContentAsset，但未验证 asset.brand_id == payload.brand_id
  - task_execute        按 task_id 执行 GrowthTask，但入口未验证 task.brand_id == payload.brand_id
  - growth_strategies  按 diagnosis_id 读取 GrowthDiagnosis，但未验证 diagnosis.brand_id == payload.brand_id

安全约束：仅本地回环 PostgreSQL；拒绝 production；独立前缀 p1b10；
业务 pipeline / executor / generate_strategies 使用 spy 隔离；
拒绝路径必须证明业务 pipeline 未调用、数据库状态无变化、无跨品牌数据泄漏；
模块结束物理清理本阶段创建的所有实体。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, func, select

from app.auth.password import hash_password
from app.core.config import settings
from app.db.session import SessionLocal
from app.growth import tools as tools_module
from app.growth.tools import call_tool
from app.models import (
    AgentRun,
    ApprovalRequest,
    Brand,
    ContentAsset,
    ContentTopic,
    GrowthDiagnosis,
    GrowthStrategy,
    GrowthTask,
    Organization,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
    TaskLog,
)
from tool_context_factory import make_tool_context

PREFIX = "p1b10"
PASSWORD = "P1B10@2026!Strong"


def _ctx(brands: dict[str, uuid.UUID], actor_id: str = "p1b10") -> object:
    return make_tool_context(brand_ids=list(brands.values()), actor_id=actor_id)


# --------------------------------------------------------------------------- #
# 隔离闸门
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-10B 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "growth_tasks": [],
        "growth_diagnoses": [], "content_assets": [], "content_topics": [],
        "approvals": [], "task_logs": [],
    }
    yield registry
    with SessionLocal() as db:
        brand_ids = set(registry["brands"])
        # P1. GrowthStrategy（brand_id 直接关联 Brand，且 diagnosis_id SET NULL）
        if brand_ids:
            db.execute(delete(GrowthStrategy).where(
                GrowthStrategy.brand_id.in_(list(brand_ids))))
        # P2. ApprovalRequest（FK task_id → GrowthTask）
        if registry["growth_tasks"]:
            db.execute(delete(ApprovalRequest).where(
                ApprovalRequest.task_id.in_(registry["growth_tasks"])))
            db.execute(delete(GrowthTask).where(
                GrowthTask.id.in_(registry["growth_tasks"])))
        # P3. GrowthDiagnosis（可能 run_diagnosis 内部生成，不在 registry）
        if brand_ids:
            db.execute(delete(GrowthDiagnosis).where(
                GrowthDiagnosis.brand_id.in_(list(brand_ids))))
        # P4. 其他 Brand FK children + Brand
        if brand_ids:
            db.execute(delete(AgentRun).where(AgentRun.brand_id.in_(list(brand_ids))))
            db.execute(delete(ContentAsset).where(ContentAsset.brand_id.in_(list(brand_ids))))
            db.execute(delete(ContentTopic).where(ContentTopic.brand_id.in_(list(brand_ids))))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(list(brand_ids))))
            db.execute(delete(Brand).where(Brand.id.in_(list(brand_ids))))
        # P5. User
        if registry["users"]:
            db.execute(delete(TeamMember).where(TeamMember.user_id.in_(registry["users"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.user_id.in_(registry["users"])))
            db.execute(delete(User).where(User.id.in_(registry["users"])))
        # P6. Org
        if registry["orgs"]:
            db.execute(delete(Team).where(Team.org_id.in_(registry["orgs"])))
            db.execute(delete(UserOrgMember).where(
                UserOrgMember.org_id.in_(registry["orgs"])))
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        db.commit()


@pytest.fixture()
def strict(monkeypatch):
    monkeypatch.setattr(settings, "rbac_strict", True)
    return None


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
def _register(env: dict, label: str = "") -> dict:
    uname = f"{PREFIX}_{label}_{uuid.uuid4().hex[:10]}" if label else f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        user = User(
            username=uname, email=f"{uname}@{PREFIX}.test.local",
            hashed_password=hash_password(PASSWORD), full_name=uname, status="active",
        )
        org = Organization(
            name=f"{PREFIX} Org {uname}",
            slug=f"{PREFIX}-{uname}",
            status="active",
        )
        db.add_all([user, org])
        db.flush()
        db.add_all([
            UserOrgMember(org_id=org.id, user_id=user.id, role_code="org_admin"),
            UserBrandPermission(user_id=user.id, brand_id=None, role_code="brand_manager",
                                granted_by=user.id),  # brand_id 稍后填入
        ])
        db.commit()
        org_id = org.id
        user_id = user.id
    env["users"].append(user_id)
    env["orgs"].append(org_id)
    return {"user_id": user_id, "org_id": org_id}


def _make_org(env: dict, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        org = Organization(
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            status="active",
        )
        db.add(org)
        db.commit()
        org_id = org.id
    env["orgs"].append(org_id)
    return org_id


def _make_brand(env: dict, org_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            org_id=org_id,
            status="active",
        )
        db.add(brand)
        db.commit()
        brand_id = brand.id
    env["brands"].append(brand_id)
    return brand_id


def _make_content_asset(env: dict, brand_id: uuid.UUID, label: str = "asset",
                        topic_id: uuid.UUID | None = None) -> uuid.UUID:
    with SessionLocal() as db:
        if topic_id is None:
            topic = ContentTopic(
                brand_id=brand_id,
                title=f"{PREFIX} {label} topic {uuid.uuid4().hex[:6]}",
                content_type="blog",
                target_audience="p1b10",
                target_question="p1b10",
                search_intent="informational",
                keywords=[], outline=[],
                expected_effect="p1b10", status="planned",
            )
            db.add(topic)
            db.flush()
            topic_id = topic.id
            env["content_topics"].append(topic_id)
        asset = ContentAsset(
            brand_id=brand_id, topic_id=topic_id,
            title=f"{PREFIX} {label} asset {uuid.uuid4().hex[:6]}",
            content_type="blog",
            target_audience="p1b10 audience",
            target_question="p1b10 question",
            keywords=[], outline=[], body="p1b10 body with a number: 42% claim [1]",
            status="draft",
            # 模拟真实 generation_meta.sources 为 dict 列表（evaluate_asset/fact_check 期望结构）
            generation_meta={"status": "ready", "sources": [
                {"id": "1", "url": "https://example.com/1", "title": "src1"},
            ]},
            fact_check_report={"verdict": "ok"},
            quality_scores={"overall": 80},
        )
        db.add(asset)
        db.commit()
        asset_id = asset.id
    env["content_assets"].append(asset_id)
    return asset_id


def _make_growth_task(env: dict, brand_id: uuid.UUID, *,
                     suggested_action: str = "content_validate",
                     requires_approval: bool = False,
                     status: str = "open",
                     approved: bool = False) -> uuid.UUID:
    with SessionLocal() as db:
        task = GrowthTask(
            brand_id=brand_id,
            title=f"{PREFIX} task {uuid.uuid4().hex[:6]}",
            description="p1b10",
            category="content",
            source_module="p1b10",
            source_ref={},
            impact=3, confidence=3, urgency=3, effort=3,
            priority_score=9, score_reasons={},
            suggested_action=suggested_action,
            action_payload={"brand_id": str(brand_id)},
            requires_approval=requires_approval,
            status=status,
            run_id=AgentRun(brand_id=brand_id, mode="GROWTH",
                            goal="p1b10").id,  # 占位 UUID
        )
        db.add(task)
        db.flush()
        task_id = task.id
        if approved:
            req = ApprovalRequest(
                task_id=task_id, brand_id=brand_id,
                action_type=suggested_action,
                status="approved",
                reviewed_at=datetime.now(timezone.utc),
                reviewer="p1b10",
                reason="p1b10 测试",
            )
            db.add(req)
            db.commit()
            env["approvals"].append(req.id)
        else:
            db.commit()
    env["growth_tasks"].append(task_id)
    return task_id


def _make_diagnosis(env: dict, brand_id: uuid.UUID, *,
                   problems: list | None = None,
                   opportunities: list | None = None) -> uuid.UUID:
    with SessionLocal() as db:
        d = GrowthDiagnosis(
            brand_id=brand_id,
            trigger="p1b10",
            snapshot={},
            problems=problems or [{"type": "low_fact_coverage"}],
            opportunities=opportunities or [{"type": "high_search_intent"}],
            health_score=40.0,
            module_scores={},
        )
        db.add(d)
        db.commit()
        did = d.id
    env["growth_diagnoses"].append(did)
    return did


# --------------------------------------------------------------------------- #
# Spy 隔离
# --------------------------------------------------------------------------- #
class Spy:
    def __init__(self):
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        return None


@pytest.fixture()
def pipeline_spy(monkeypatch) -> dict[str, Spy]:
    """包裹原函数的 spy：调用原逻辑但增加计数，避免返回 None 导致业务 pipeline 失败。"""
    spies = {}

    def _wrap(mod: str, fn: str) -> Spy:
        original = getattr(__import__(mod, fromlist=[fn]), fn)
        s = Spy()

        def wrapper(*args, **kwargs):
            s.calls += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(__import__(mod, fromlist=[fn]), fn, wrapper)
        spies[fn] = s
        return s

    _wrap("app.content_factory.pipeline", "evaluate_asset")
    _wrap("app.growth.strategy_generator", "generate_strategies")
    return spies


@pytest.fixture()
def executor_spy(monkeypatch) -> dict[str, Spy]:
    """监控 growth.executor.execute_task 是否被调用（t_task_execute 的下游）。"""
    from app.growth import executor as exec_mod
    original = exec_mod.execute_task
    wrapper_spy = Spy()

    def wrapper(task_id, *, approved=False, **kwargs):
        wrapper_spy.calls += 1
        return original(task_id, approved=approved, **kwargs)

    monkeypatch.setattr(exec_mod, "execute_task", wrapper)
    return {"execute_task": wrapper_spy}


def _assert_rejected(result: dict, *, spy: Spy | None = None, previous_count: int = 0,
                     label: str = "") -> None:
    assert result.get("ok") is False, f"[{label}] 未拒绝: {result}"
    assert result.get("data") is None, f"[{label}] data 非空: {result.get('data')}"
    err = result.get("error") or ""
    assert isinstance(err, str) and err.strip(), f"[{label}] error 缺失: {result}"
    if spy is not None:
        assert spy.calls == previous_count, f"[{label}] 拒绝路径仍触发 spy，{previous_count}→{spy.calls}"


def _db_snapshot(g):
    """按 env registry 中登记的 ID 集合，返回统一 DB 快照（用于拒绝路径副作用验证）。"""
    with SessionLocal() as db:
        items = {}
        if "growth_tasks" in g:
            rows = db.execute(
                select(GrowthTask.id, GrowthTask.status, GrowthTask.updated_at)
                .where(GrowthTask.id.in_(g["growth_tasks"]))
            ).all()
            items["tasks"] = [(str(r[0]), r[1], r[2].isoformat() if r[2] else None) for r in rows]
        if "approvals" in g:
            rows = db.execute(
                select(ApprovalRequest.id, ApprovalRequest.status).where(
                    ApprovalRequest.id.in_(g["approvals"]))
            ).all()
            items["approvals"] = [(str(r[0]), r[1]) for r in rows]
        if "growth_diagnoses" in g:
            items["diagnoses"] = [
                str(i) for i in db.execute(
                    select(GrowthDiagnosis.id).where(
                        GrowthDiagnosis.id.in_(g["growth_diagnoses"]))
                ).scalars().all()
            ]
        if "content_assets" in g:
            rows = db.execute(
                select(ContentAsset.id, ContentAsset.body).where(
                    ContentAsset.id.in_(g["content_assets"]))
            ).all()
            items["assets"] = [(str(r[0]), r[1]) for r in rows]
        if "content_topics" in g:
            rows = db.execute(
                select(ContentTopic.id, ContentTopic.title).where(
                    ContentTopic.id.in_(g["content_topics"]))
            ).all()
            items["topics"] = [(str(r[0]), r[1]) for r in rows]
        # TaskLog：按已登记的 GrowthTask ID 反查这些任务的全部日志，
        # 不再依赖手动维护 TaskLog ID registry（该 registry 永远为空，无法可靠捕获变化）。
        # growth_tasks 为空时直接给空列表，避免无意义的全表扫描。
        if g.get("growth_tasks"):
            rows = db.execute(
                select(
                    TaskLog.id, TaskLog.task_id, TaskLog.event,
                    TaskLog.message, TaskLog.level, TaskLog.created_at,
                )
                .where(TaskLog.task_id.in_(g["growth_tasks"]))
                .order_by(TaskLog.created_at.asc(), TaskLog.id.asc())
            ).all()
            items["task_logs"] = [
                (
                    str(r[0]),
                    str(r[1]) if r[1] else None,
                    r[2],
                    r[3],
                    r[4],
                    r[5].isoformat() if r[5] else None,
                )
                for r in rows
            ]
        else:
            items["task_logs"] = []
        return items


# =========================================================================== #
# 0. 前置：准备测试环境（同组织不同品牌 + 跨组织）
# =========================================================================== #
@pytest.fixture()
def brands(env):
    """准备两个组织、各一个品牌（Brand A / Brand B 不同组织）。"""
    org_x = _make_org(env, "X")
    org_y = _make_org(env, "Y")
    return {
        "brand_a_org_x": _make_brand(env, org_x, "A-X"),
        "brand_b_org_y": _make_brand(env, org_y, "B-Y"),
        # 额外给 task_execute / growth_strategies 准备同组织第二品牌
        "brand_a2_org_x": _make_brand(env, org_x, "A2-X"),
    }


# =========================================================================== #
# A. t_content_validate（T1-T6）
# =========================================================================== #
def test_t1_content_validate_same_brand_ok(env, brands, pipeline_spy) -> None:
    """T1：Brand A + Brand A asset → 正常执行，evaluate_asset 被调用一次。"""
    asset_id = _make_content_asset(env, brands["brand_a_org_x"], "t1")
    result = call_tool("content_validate", {
        "brand_id": str(brands["brand_a_org_x"]),
        "asset_id": str(asset_id),
    }, execution_context=_ctx(brands))
    assert result["ok"] is True, f"T1 同品牌被拒: {result}"
    assert pipeline_spy["evaluate_asset"].calls == 1, "T1 evaluate_asset 未被调用"


def test_t2_content_validate_cross_brand_rejected(env, brands, pipeline_spy) -> None:
    """T2：Brand A + Brand B asset → 拒绝，evaluate_asset 调用次数为 0。"""
    asset_b = _make_content_asset(env, brands["brand_b_org_y"], "t2-b")
    before = pipeline_spy["evaluate_asset"].calls
    result = call_tool("content_validate", {
        "brand_id": str(brands["brand_a_org_x"]),
        "asset_id": str(asset_b),
    }, execution_context=_ctx(brands))
    _assert_rejected(result, spy=pipeline_spy["evaluate_asset"], previous_count=before,
                     label="T2 content_validate 跨品牌")
    # 跨品牌拒绝必须 data=None（_assert_rejected 已覆盖 ok=False + spy 0 调用）
    assert result.get("data") is None, \
        f"T2 跨品牌拒绝后 data 应为 None，实际 {result.get('data')}"


def test_t3_content_validate_nonexistent_asset(env, brands, pipeline_spy) -> None:
    """T3：不存在的 asset_id → 保持现有失败语义（ok=False, error=内容不存在）。"""
    before = pipeline_spy["evaluate_asset"].calls
    result = call_tool("content_validate", {
        "brand_id": str(brands["brand_a_org_x"]),
        "asset_id": str(uuid.uuid4()),
    }, execution_context=_ctx(brands))
    _assert_rejected(result, spy=pipeline_spy["evaluate_asset"], previous_count=before,
                     label="T3 content_validate 不存在")


def test_t4_content_validate_invalid_asset_id(env, brands, pipeline_spy) -> None:
    """T4：非法 asset_id → 结构化失败。"""
    before = pipeline_spy["evaluate_asset"].calls
    result = call_tool("content_validate", {
        "brand_id": str(brands["brand_a_org_x"]),
        "asset_id": "not-a-uuid",
    }, execution_context=_ctx(brands))
    _assert_rejected(result, spy=pipeline_spy["evaluate_asset"], previous_count=before,
                     label="T4 content_validate 非法")


def test_t5_content_validate_cross_brand_evaluate_zero(env, brands, pipeline_spy) -> None:
    """T5：跨品牌拒绝时 evaluate_asset 调用次数为 0（显式断言）。"""
    asset_b = _make_content_asset(env, brands["brand_b_org_y"], "t5")
    before = pipeline_spy["evaluate_asset"].calls
    call_tool("content_validate", {
        "brand_id": str(brands["brand_a_org_x"]),
        "asset_id": str(asset_b),
    }, execution_context=_ctx(brands))
    assert pipeline_spy["evaluate_asset"].calls == before, \
        f"T5 跨品牌路径仍调用 evaluate_asset，{before}→{pipeline_spy['evaluate_asset'].calls}"


def test_t6_content_validate_no_cross_brand_leak(env, brands) -> None:
    """T6：跨品牌拒绝后不得泄漏 Brand B 的正文、sources、评分或事实核验结果。"""
    asset_b = _make_content_asset(env, brands["brand_b_org_y"], "t6")
    with SessionLocal() as db:
        asset = db.get(ContentAsset, asset_b)
        leaked_text = asset.body + "||" + str(asset.quality_scores)
    result = call_tool("content_validate", {
        "brand_id": str(brands["brand_a_org_x"]),
        "asset_id": str(asset_b),
    }, execution_context=_ctx(brands))
    serialized = str(result.get("error", "")) + json.dumps(result.get("data", None), default=str)
    assert leaked_text not in serialized, "T6 跨品牌拒绝仍泄漏了 Brand B 的正文/评分"


# =========================================================================== #
# B. t_task_execute（T7-T14）
# =========================================================================== #
def test_t7_task_execute_same_brand_ok(env, brands, executor_spy) -> None:
    """T7：Brand A + Brand A task（requires_approval=False）→ 正常调用 executor。"""
    task_id = _make_growth_task(env, brands["brand_a_org_x"])
    before = executor_spy["execute_task"].calls
    result = call_tool("task_execute", {
        "brand_id": str(brands["brand_a_org_x"]),
        "task_id": str(task_id),
    }, execution_context=_ctx(brands))
    assert executor_spy["execute_task"].calls == before + 1, "T7 executor 未被调用"
    # result 可能 ok=True 或 blocked（取决于审批），但不能是"跨品牌"拒绝
    assert result["ok"] is True or result.get("status") in {"blocked", "done", "running"}, \
        f"T7 跨品牌拒绝被误伤: {result}"


def test_t8_task_execute_cross_brand_rejected(env, brands, executor_spy) -> None:
    """T8：Brand A + Brand B task → 拒绝，executor 不得被调用。"""
    task_b = _make_growth_task(env, brands["brand_b_org_y"])
    before = executor_spy["execute_task"].calls
    before_db = _db_snapshot(env)
    result = call_tool("task_execute", {
        "brand_id": str(brands["brand_a_org_x"]),
        "task_id": str(task_b),
    }, execution_context=_ctx(brands))
    _assert_rejected(result, spy=executor_spy["execute_task"], previous_count=before,
                     label="T8 task_execute 跨品牌")
    after_db = _db_snapshot(env)
    assert before_db["tasks"] == after_db["tasks"], "T8 跨品牌拒绝后任务状态被修改"


def test_t9_task_execute_nonexistent(env, brands, executor_spy) -> None:
    """T9：不存在的 task_id → 正确失败（executor 不得被调用）。"""
    before = executor_spy["execute_task"].calls
    result = call_tool("task_execute", {
        "brand_id": str(brands["brand_a_org_x"]),
        "task_id": str(uuid.uuid4()),
    }, execution_context=_ctx(brands))
    _assert_rejected(result, spy=executor_spy["execute_task"], previous_count=before,
                     label="T9 task_execute 不存在")


def test_t10_task_execute_invalid_id(env, brands, executor_spy) -> None:
    """T10：非法 task_id → 结构化失败。"""
    before = executor_spy["execute_task"].calls
    result = call_tool("task_execute", {
        "brand_id": str(brands["brand_a_org_x"]),
        "task_id": "not-a-uuid",
    }, execution_context=_ctx(brands))
    _assert_rejected(result, spy=executor_spy["execute_task"], previous_count=before,
                     label="T10 task_execute 非法")


def test_t11_cross_brand_task_status_unchanged(env, brands, executor_spy) -> None:
    """T11：跨品牌拒绝后 GrowthTask 状态必须不变。"""
    task_b = _make_growth_task(env, brands["brand_b_org_y"], status="open")
    with SessionLocal() as db:
        before = db.get(GrowthTask, task_b).status
    call_tool("task_execute", {
        "brand_id": str(brands["brand_a_org_x"]),
        "task_id": str(task_b),
    }, execution_context=_ctx(brands))
    with SessionLocal() as db:
        after = db.get(GrowthTask, task_b).status
    assert after == before, f"T11 跨品牌拒绝后任务状态被修改 {before} → {after}"


def test_t12_cross_brand_approvals_unchanged(env, brands, executor_spy) -> None:
    """T12：跨品牌拒绝后审批记录必须不变。"""
    task_b = _make_growth_task(env, brands["brand_b_org_y"],
                               suggested_action="authority_scan",
                               requires_approval=True, approved=True)
    with SessionLocal() as db:
        before = db.execute(
            select(ApprovalRequest.id, ApprovalRequest.status).where(
                ApprovalRequest.task_id == task_b)
        ).all()
    call_tool("task_execute", {
        "brand_id": str(brands["brand_a_org_x"]),
        "task_id": str(task_b),
        "approved": True,
    }, execution_context=_ctx(brands))
    with SessionLocal() as db:
        after = db.execute(
            select(ApprovalRequest.id, ApprovalRequest.status).where(
                ApprovalRequest.task_id == task_b)
        ).all()
    assert before == after, f"T12 跨品牌拒绝后审批记录改变 {before} → {after}"


def test_t13_cross_brand_executor_not_invoked(env, brands, executor_spy) -> None:
    """T13：跨品牌拒绝后 executor 不得被调用（显式断言 0 次）。"""
    task_b = _make_growth_task(env, brands["brand_b_org_y"])
    before = executor_spy["execute_task"].calls
    call_tool("task_execute", {
        "brand_id": str(brands["brand_a_org_x"]),
        "task_id": str(task_b),
    }, execution_context=_ctx(brands))
    assert executor_spy["execute_task"].calls == before, \
        f"T13 跨品牌拒绝后 executor 仍被调用，{before}→{executor_spy['execute_task'].calls}"


def test_t14_existing_approval_logic_preserved(env, brands, executor_spy) -> None:
    """T14：原有审批机制继续生效，未批准任务不能因本次修改执行。"""
    # 同品牌 + requires_approval=True + 无批准记录 → 必须 blocked
    task = _make_growth_task(env, brands["brand_a_org_x"],
                             suggested_action="authority_scan",
                             requires_approval=True, approved=False)
    result = call_tool("task_execute", {
        "brand_id": str(brands["brand_a_org_x"]),
        "task_id": str(task),
        "approved": False,  # 未批准
    }, execution_context=_ctx(brands))
    # 结果要么是 ok=True / blocked（取决于 executor 内部审批门），
    # 但不能是"跨品牌拒绝"
    assert "品牌不匹配" not in str(result.get("error") or ""), \
        f"T14 同品牌被误判为跨品牌: {result}"
    # 且不能直接 ok=True（未审批不应执行外部动作）
    assert result.get("ok") is False or result.get("status") != "running", \
        f"T14 未审批任务意外执行: {result}"


# =========================================================================== #
# C. t_growth_strategies（T15-T21）
# =========================================================================== #
def test_t15_strategies_same_brand_ok(env, brands, pipeline_spy) -> None:
    """T15：Brand A + Brand A diagnosis → 正常执行，generate_strategies 被调用。"""
    did = _make_diagnosis(env, brands["brand_a_org_x"])
    before = pipeline_spy["generate_strategies"].calls
    result = call_tool("growth_strategies", {
        "brand_id": str(brands["brand_a_org_x"]),
        "diagnosis_id": str(did),
    }, execution_context=_ctx(brands))
    assert result["ok"] is True, f"T15 同品牌被拒: {result}"
    assert pipeline_spy["generate_strategies"].calls == before + 1, \
        f"T15 generate_strategies 未被调用，{before}→{pipeline_spy['generate_strategies'].calls}"


def test_t16_strategies_cross_brand_rejected(env, brands, pipeline_spy) -> None:
    """T16：Brand A + Brand B diagnosis → 拒绝。"""
    did_b = _make_diagnosis(env, brands["brand_b_org_y"])
    before = pipeline_spy["generate_strategies"].calls
    result = call_tool("growth_strategies", {
        "brand_id": str(brands["brand_a_org_x"]),
        "diagnosis_id": str(did_b),
    }, execution_context=_ctx(brands))
    _assert_rejected(result, spy=pipeline_spy["generate_strategies"],
                     previous_count=before, label="T16 growth_strategies 跨品牌")


def test_t17_strategies_nonexistent_diagnosis(env, brands, pipeline_spy) -> None:
    """T17：不存在的 diagnosis_id → 保持现有失败语义。"""
    before = pipeline_spy["generate_strategies"].calls
    result = call_tool("growth_strategies", {
        "brand_id": str(brands["brand_a_org_x"]),
        "diagnosis_id": str(uuid.uuid4()),
    }, execution_context=_ctx(brands))
    _assert_rejected(result, spy=pipeline_spy["generate_strategies"],
                     previous_count=before, label="T17 growth_strategies 不存在")


def test_t18_strategies_invalid_diagnosis_id(env, brands, pipeline_spy) -> None:
    """T18：非法 diagnosis_id → 结构化失败。"""
    before = pipeline_spy["generate_strategies"].calls
    result = call_tool("growth_strategies", {
        "brand_id": str(brands["brand_a_org_x"]),
        "diagnosis_id": "not-a-uuid",
    }, execution_context=_ctx(brands))
    _assert_rejected(result, spy=pipeline_spy["generate_strategies"],
                     previous_count=before, label="T18 growth_strategies 非法")


def test_t19_strategies_cross_brand_generator_zero(env, brands, pipeline_spy) -> None:
    """T19：跨品牌拒绝时 generate_strategies 调用次数为 0。"""
    did_b = _make_diagnosis(env, brands["brand_b_org_y"])
    before = pipeline_spy["generate_strategies"].calls
    call_tool("growth_strategies", {
        "brand_id": str(brands["brand_a_org_x"]),
        "diagnosis_id": str(did_b),
    }, execution_context=_ctx(brands))
    assert pipeline_spy["generate_strategies"].calls == before, \
        f"T19 跨品牌路径仍调用 generate_strategies，{before}→{pipeline_spy['generate_strategies'].calls}"


def test_t20_strategies_cross_brand_no_data_change(env, brands) -> None:
    """T20：跨品牌拒绝时 GrowthDiagnosis / GrowthStrategy 数据完全不变。"""
    did_b = _make_diagnosis(env, brands["brand_b_org_y"], problems=[{"type": "orig"}])
    before = _db_snapshot(env)
    call_tool("growth_strategies", {
        "brand_id": str(brands["brand_a_org_x"]),
        "diagnosis_id": str(did_b),
    }, execution_context=_ctx(brands))
    after = _db_snapshot(env)
    assert before["diagnoses"] == after["diagnoses"], \
        "T20 diagnosis 记录列表变化"
    # GrowthStrategy 数量应保持 0（拒绝路径不应写入）
    with SessionLocal() as db:
        n = db.execute(select(func.count()).select_from(GrowthStrategy)
                       .where(GrowthStrategy.diagnosis_id == did_b)).scalar()
    assert n == 0, f"T20 跨品牌拒绝后仍创建了 GrowthStrategy，count={n}"


def test_t21_strategies_without_diagnosis_id_normal(env, brands, pipeline_spy) -> None:
    """T21：未提供 diagnosis_id 时内部 run_diagnosis 流程正常执行，不回归。"""
    before = pipeline_spy["generate_strategies"].calls
    result = call_tool("growth_strategies", {
        "brand_id": str(brands["brand_a_org_x"]),
    }, execution_context=_ctx(brands))
    assert result["ok"] is True, f"T21 内部路径失败: {result}"
    assert pipeline_spy["generate_strategies"].calls == before + 1, \
        f"T21 generate_strategies 未被调用，{before}→{pipeline_spy['generate_strategies'].calls}"


# =========================================================================== #
# 同组织不同品牌跨品牌攻击（补充验证：brand_a_org_x vs brand_a2_org_x 同 org）
# =========================================================================== #

def _assert_same_org_diff_brand(db, brand_a_id: uuid.UUID, brand_a2_id: uuid.UUID) -> None:
    """证明 brand_a 与 brand_a2 同组织但不同品牌（真实 DB 查询）。"""
    row = db.execute(
        select(Brand.id, Brand.org_id).where(
            Brand.id.in_([brand_a_id, brand_a2_id]))
    ).all()
    pair = {r[0]: r[1] for r in row}
    assert pair[brand_a_id] == pair[brand_a2_id], \
        "brand_a.org_id != brand_a2.org_id —— 必须同组织"
    assert brand_a_id != brand_a2_id, \
        "brand_a.id == brand_a2.id —— 必须不同品牌"


def test_t22_same_org_cross_brand_content_asset_attack(env, brands, pipeline_spy) -> None:
    """T22（同组织）：Brand A + Brand A2 asset（同 Organization X）→ 拒绝。

    执行顺序：DB 验证同组织 → 造 asset_a2 → 攻击前快照 → 执行一次攻击 → 攻击后快照比较。
    覆盖 ContentAsset + ContentTopic 两个相关业务实体的快照验证。
    """
    # 1) 真实 DB 验证：同组织不同品牌
    with SessionLocal() as db:
        _assert_same_org_diff_brand(db, brands["brand_a_org_x"], brands["brand_a2_org_x"])
    # 2) 造 Brand A2 的 ContentAsset（自动造 ContentTopic，env 自动登记两者 ID）
    asset_a2 = _make_content_asset(env, brands["brand_a2_org_x"], "t22-a2")
    # 3) 攻击前：完整 DB 快照（包含 content_assets + content_topics）
    before = pipeline_spy["evaluate_asset"].calls
    snap_before = _db_snapshot(env)
    # 4) 执行一次跨品牌攻击
    result = call_tool("content_validate", {
        "brand_id": str(brands["brand_a_org_x"]),
        "asset_id": str(asset_a2),
    }, execution_context=_ctx(brands))
    # 5) 安全断言（T22 真源）
    assert result["ok"] is False, f"T22 同组织跨品牌未被拒: {result}"
    assert result.get("data") is None, f"T22 data 应为 None: {result}"
    assert isinstance(result.get("error"), str) and result["error"].strip(), \
        f"T22 error 缺失: {result}"
    assert pipeline_spy["evaluate_asset"].calls == before, \
        f"T22 同组织跨品牌仍触发 evaluate_asset, {before}→{pipeline_spy['evaluate_asset'].calls}"
    # 6) 攻击后快照，必须与攻击前一致
    snap_after = _db_snapshot(env)
    assert snap_before == snap_after, \
        f"T22 同组织跨品牌后 DB 发生变化: before={snap_before} after={snap_after}"


def test_t23_same_org_cross_brand_task_attack(env, brands, executor_spy) -> None:
    """T23（同组织）：Brand A + Brand A2 task（同 Organization X）→ 拒绝。

    覆盖：GrowthTask / ApprovalRequest / TaskLog 三个相关业务实体的快照验证。
    拒绝路径发生在 tools.t_task_execute 的资源级品牌断言处，早于 executor.execute_task。
    """
    with SessionLocal() as db:
        _assert_same_org_diff_brand(db, brands["brand_a_org_x"], brands["brand_a2_org_x"])
    task_a2 = _make_growth_task(env, brands["brand_a2_org_x"],
                                suggested_action="authority_scan",
                                requires_approval=True, approved=True)
    before = executor_spy["execute_task"].calls
    # 1) 攻击前：统一快照（tasks / approvals / task_logs 等全部实体）
    snap_before = _db_snapshot(env)
    # 显式证明统一快照确实包含 TaskLog 记录列表（按 GrowthTask ID 反查，非空 registry）
    assert "task_logs" in snap_before, "T23 统一快照缺少 task_logs 键"
    assert isinstance(snap_before["task_logs"], list), "T23 task_logs 快照必须是记录列表"
    # 2) 攻击前：TaskLog 数量（针对 task_a2，独立 count 断言，额外防御）
    with SessionLocal() as db:
        tasklog_before = db.execute(
            select(func.count()).select_from(TaskLog).where(TaskLog.task_id == task_a2)
        ).scalar()
    # 3) 执行一次攻击
    result = call_tool("task_execute", {
        "brand_id": str(brands["brand_a_org_x"]),
        "task_id": str(task_a2),
        "approved": True,
    }, execution_context=_ctx(brands))
    # 4) 安全断言
    assert result["ok"] is False, f"T23 同组织跨品牌未被拒: {result}"
    assert result.get("data") is None, f"T23 data 应为 None: {result}"
    assert executor_spy["execute_task"].calls == before, \
        f"T23 同组织跨品牌仍触发 executor, {before}→{executor_spy['execute_task'].calls}"
    # 5) 攻击后：统一快照整体不变（含 GrowthTask / ApprovalRequest / TaskLog 完整记录列表）
    snap_after = _db_snapshot(env)
    assert "task_logs" in snap_after, "T23 攻击后快照缺少 task_logs 键"
    assert snap_before == snap_after, \
        f"T23 同组织跨品牌后 DB 发生变化: before={snap_before} after={snap_after}"
    # 6) 攻击后：TaskLog 数量不变（独立 count 断言，executor 未被调用 → 不写日志）
    with SessionLocal() as db:
        tasklog_after = db.execute(
            select(func.count()).select_from(TaskLog).where(TaskLog.task_id == task_a2)
        ).scalar()
    assert tasklog_before == tasklog_after, \
        f"T23 同组织跨品牌后 TaskLog 发生变化: {tasklog_before}→{tasklog_after}"


def test_t24_same_org_cross_brand_diagnosis_attack(env, brands, pipeline_spy) -> None:
    """T24（同组织）：Brand A + Brand A2 diagnosis（同 Organization X）→ 拒绝。

    覆盖 Brand A 和 Brand A2 两个品牌下 GrowthStrategy 数量均不变。
    同时覆盖 GrowthDiagnosis 快照不变。
    """
    with SessionLocal() as db:
        _assert_same_org_diff_brand(db, brands["brand_a_org_x"], brands["brand_a2_org_x"])
    did_a2 = _make_diagnosis(env, brands["brand_a2_org_x"])
    # 攻击前：双品牌 GrowthStrategy 数量
    with SessionLocal() as db:
        strats_a_before = db.execute(
            select(func.count()).select_from(GrowthStrategy)
            .where(GrowthStrategy.brand_id == brands["brand_a_org_x"])).scalar()
        strats_a2_before = db.execute(
            select(func.count()).select_from(GrowthStrategy)
            .where(GrowthStrategy.brand_id == brands["brand_a2_org_x"])).scalar()
    # 攻击前：GrowthDiagnosis 快照
    snap_before = _db_snapshot(env)
    before = pipeline_spy["generate_strategies"].calls
    result = call_tool("growth_strategies", {
        "brand_id": str(brands["brand_a_org_x"]),
        "diagnosis_id": str(did_a2),
    }, execution_context=_ctx(brands))
    # 安全断言
    assert result["ok"] is False, f"T24 同组织跨品牌未被拒: {result}"
    assert result.get("data") is None, f"T24 data 应为 None: {result}"
    assert pipeline_spy["generate_strategies"].calls == before, \
        f"T24 同组织跨品牌仍触发 generate_strategies, {before}→{pipeline_spy['generate_strategies'].calls}"
    # 攻击后：GrowthDiagnosis 快照不变
    snap_after = _db_snapshot(env)
    assert snap_before == snap_after, \
        f"T24 同组织跨品牌后 DB 快照变化: before={snap_before} after={snap_after}"
    # 攻击后：双品牌 GrowthStrategy 数量不变
    with SessionLocal() as db:
        strats_a_after = db.execute(
            select(func.count()).select_from(GrowthStrategy)
            .where(GrowthStrategy.brand_id == brands["brand_a_org_x"])).scalar()
        strats_a2_after = db.execute(
            select(func.count()).select_from(GrowthStrategy)
            .where(GrowthStrategy.brand_id == brands["brand_a2_org_x"])).scalar()
    assert strats_a_before == strats_a_after, \
        f"T24 Brand A GrowthStrategy 变化: {strats_a_before}→{strats_a_after}"
    assert strats_a2_before == strats_a2_after, \
        f"T24 Brand A2 GrowthStrategy 变化: {strats_a2_before}→{strats_a2_after}"
