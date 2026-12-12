"""P1-10D-R2：t_content_generate 资源品牌一致性防御专项测试。

必须真实调用 call_tool("content_generate", payload)，不得只测辅助函数。
覆盖 T01-T11：同品牌合法生成、同组织不同品牌攻击、跨组织攻击、伪造声明品牌、
缺失/非法 brand_id、非法 topic_id、不存在 Topic、零副作用验证、
_parse_uuid 非法输入回归、现有工具回归。

安全边界：本测试只验证"资源归属一致性"，不验证调用者身份授权
（call_tool 不接收 AuthContext）。仅本地回环 PostgreSQL；独立前缀 p1d10r2；
模块结束物理清理本阶段创建的所有实体。
"""
from __future__ import annotations

import logging
import uuid

import pytest
from sqlalchemy import delete, select

from app.auth.password import hash_password
from app.core.config import settings
from app.db.session import SessionLocal
from app.growth import tools as tools_module
from app.growth.tools import _parse_uuid, call_tool
from app.models import (
    AgentRun,
    ApprovalRequest,
    Brand,
    ContentAsset,
    ContentTopic,
    ContentVersion,
    GrowthDiagnosis,
    GrowthStrategy,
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

PREFIX = "p1d10r2"
PASSWORD = "P1D10R2@2026!Strong"


def _ctx(scenario: dict[str, uuid.UUID], actor_id: str = PREFIX) -> object:
    return make_tool_context(
        brand_ids=[scenario[key] for key in ("brand_a", "brand_a2", "brand_b")],
        actor_id=actor_id,
    )


# --------------------------------------------------------------------------- #
# 隔离闸门
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-10D-R2 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "content_assets": [],
        "content_topics": [], "growth_tasks": [], "growth_diagnoses": [], "approvals": [],
    }
    yield registry
    with SessionLocal() as db:
        brand_ids = set(registry["brands"])
        asset_ids = set(registry["content_assets"])
        if brand_ids:
            asset_ids |= set(db.execute(
                select(ContentAsset.id).where(ContentAsset.brand_id.in_(list(brand_ids)))
            ).scalars().all())
        if asset_ids:
            db.execute(delete(ContentVersion).where(ContentVersion.asset_id.in_(list(asset_ids))))
        if registry["approvals"]:
            db.execute(delete(ApprovalRequest).where(
                ApprovalRequest.id.in_(registry["approvals"])))
        if registry["growth_tasks"]:
            db.execute(delete(ApprovalRequest).where(
                ApprovalRequest.task_id.in_(registry["growth_tasks"])))
            db.execute(delete(TaskLog).where(TaskLog.task_id.in_(registry["growth_tasks"])))
            db.execute(delete(GrowthTask).where(GrowthTask.id.in_(registry["growth_tasks"])))
        if brand_ids:
            db.execute(delete(GrowthStrategy).where(
                GrowthStrategy.brand_id.in_(list(brand_ids))))
            db.execute(delete(GrowthDiagnosis).where(
                GrowthDiagnosis.brand_id.in_(list(brand_ids))))
            db.execute(delete(AgentRun).where(AgentRun.brand_id.in_(list(brand_ids))))
            db.execute(delete(ContentAsset).where(ContentAsset.brand_id.in_(list(brand_ids))))
            db.execute(delete(ContentTopic).where(ContentTopic.brand_id.in_(list(brand_ids))))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(list(brand_ids))))
            db.execute(delete(Brand).where(Brand.id.in_(list(brand_ids))))
        if registry["users"]:
            db.execute(delete(TeamMember).where(TeamMember.user_id.in_(registry["users"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.user_id.in_(registry["users"])))
            db.execute(delete(User).where(User.id.in_(registry["users"])))
        if registry["orgs"]:
            db.execute(delete(Team).where(Team.org_id.in_(registry["orgs"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.org_id.in_(registry["orgs"])))
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        db.commit()


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
def _make_org(env: dict, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        org = Organization(
            name=f"{PREFIX} {label} Org {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            status="active",
        )
        db.add(org)
        db.commit()
        oid = org.id
    env["orgs"].append(oid)
    return oid


def _make_brand(env: dict, org_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=f"{PREFIX} {label} Brand {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            org_id=org_id,
            status="active",
        )
        db.add(brand)
        db.commit()
        bid = brand.id
    env["brands"].append(bid)
    return bid


def _make_topic(env: dict, brand_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        topic = ContentTopic(
            brand_id=brand_id,
            title=f"{PREFIX} {label} topic {uuid.uuid4().hex[:6]}",
            content_type="blog",
            target_audience=f"{PREFIX} audience",
            target_question=f"{PREFIX} question?",
            search_intent="informational",
            keywords=[], outline=[],
            expected_effect=f"{PREFIX} effect",
            status="planned",
        )
        db.add(topic)
        db.commit()
        tid = topic.id
    env["content_topics"].append(tid)
    return tid


def _make_asset(env: dict, brand_id: uuid.UUID, topic_id: uuid.UUID,
                label: str) -> uuid.UUID:
    with SessionLocal() as db:
        asset = ContentAsset(
            brand_id=brand_id, topic_id=topic_id,
            title=f"{PREFIX} {label} asset {uuid.uuid4().hex[:6]}",
            content_type="blog",
            target_audience=f"{PREFIX} audience",
            target_question=f"{PREFIX} question?",
            keywords=[], outline=[], body=f"{PREFIX} body with 42% claim [1]",
            status="draft",
            generation_meta={"status": "ready", "sources": []},
            fact_check_report={"verdict": "ok"},
            quality_scores={"overall": 80},
        )
        db.add(asset)
        db.commit()
        aid = asset.id
    env["content_assets"].append(aid)
    return aid


# --------------------------------------------------------------------------- #
# Spy 隔离（真实 call_tool，隔离 pipeline / embedding / LLM / queue 外部副作用）
# --------------------------------------------------------------------------- #
class Spy:
    def __init__(self):
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        return None


@pytest.fixture()
def pipeline_spy(monkeypatch) -> dict[str, Spy]:
    import app.content_factory.pipeline as pipeline_module
    import app.worker.queue as queue_module

    spies: dict[str, Spy] = {}

    # 1) tools.py 顶层导入的 generate_asset_for_topic：async wrapper，调用原 pipeline
    original_generate = tools_module.generate_asset_for_topic
    generate_spy = Spy()

    async def generate_wrapper(asset_id):
        generate_spy.calls += 1
        return await original_generate(asset_id)

    monkeypatch.setattr(tools_module, "generate_asset_for_topic", generate_wrapper)
    spies["generate_asset_for_topic"] = generate_spy

    # 2) pipeline 内部的 embedding / LLM / 评分：stub 计次，避免真实外部调用
    def _stub(module, name: str, value) -> Spy:
        s = Spy()

        def wrapper(*args, **kwargs):
            s.calls += 1
            return value

        monkeypatch.setattr(module, name, wrapper)
        return s

    spies["build_generation_context"] = _stub(
        pipeline_module, "build_generation_context",
        {"context_text": f"{PREFIX} context", "sources": [],
         "retrieval_model": "spy"},
    )
    spies["generate_content"] = _stub(
        pipeline_module, "generate_content",
        {"content": f"{PREFIX} generated content", "error": None,
         "model": "spy", "usage": {}},
    )
    spies["evaluate_asset"] = _stub(
        pipeline_module, "evaluate_asset",
        ({"verdict": "ok", "unverifiable_items": []}, {"overall": 80}),
    )

    # 3) arq 队列副作用计次
    spies["create_pool"] = _stub(queue_module, "create_pool", None)
    return spies


# --------------------------------------------------------------------------- #
# 断言助手
# --------------------------------------------------------------------------- #
def _assert_rejected(result: dict, *, label: str = "") -> str:
    assert result.get("ok") is False, f"[{label}] 未拒绝: {result}"
    assert result.get("data") is None, f"[{label}] data 非空: {result.get('data')}"
    err = result.get("error") or ""
    assert isinstance(err, str) and err.strip(), f"[{label}] error 缺失: {result}"
    assert "NameError" not in err, f"[{label}] 出现 NameError（logging 未导入）: {err}"
    return err


def _db_state(env: dict, spies: dict) -> dict:
    """统一 DB 快照 + 外部调用计数，用于拒绝路径零副作用验证。"""
    with SessionLocal() as db:
        brand_ids = list(env["brands"])
        topic_ids = list(env["content_topics"])
        asset_ids = list(env["content_assets"])
        if brand_ids:
            assets = db.execute(
                select(ContentAsset.id, ContentAsset.brand_id, ContentAsset.status)
                .where(ContentAsset.brand_id.in_(brand_ids))
            ).all()
        else:
            assets = []
        if asset_ids:
            versions = db.execute(
                select(ContentVersion.id).where(ContentVersion.asset_id.in_(asset_ids))
            ).scalars().all()
        else:
            versions = []
        if topic_ids:
            topics = db.execute(
                select(ContentTopic.id, ContentTopic.status)
                .where(ContentTopic.id.in_(topic_ids))
            ).all()
        else:
            topics = []
    return {
        "assets": sorted((str(a[0]), str(a[1]), a[2]) for a in assets),
        "versions": sorted(str(v) for v in versions),
        "topics": sorted((str(t[0]), t[1]) for t in topics),
        "calls": tuple(spies[k].calls for k in (
            "generate_asset_for_topic", "build_generation_context",
            "generate_content", "create_pool",
        )),
    }


def _assert_spies_quiet(spies: dict, *, label: str = "") -> None:
    for name in ("generate_asset_for_topic", "build_generation_context",
                 "generate_content", "create_pool"):
        assert spies[name].calls == 0, f"[{label}] {name} 被调用 {spies[name].calls} 次"


# --------------------------------------------------------------------------- #
# 场景夹具
# --------------------------------------------------------------------------- #
@pytest.fixture()
def scenario(env):
    """准备同组织两品牌 + 跨组织品牌，以及各品牌下的真实 Topic。"""
    org_x = _make_org(env, "X")
    org_y = _make_org(env, "Y")
    brand_a = _make_brand(env, org_x, "A")
    brand_a2 = _make_brand(env, org_x, "A2")  # 同组织不同品牌
    brand_b = _make_brand(env, org_y, "B")    # 跨组织品牌
    return {
        "brand_a": brand_a,
        "brand_a2": brand_a2,
        "brand_b": brand_b,
        "topic_a": _make_topic(env, brand_a, "A"),
        "topic_a2": _make_topic(env, brand_a2, "A2"),
        "topic_b": _make_topic(env, brand_b, "B"),
    }


# =========================================================================== #
# T01：同品牌合法生成
# =========================================================================== #
def test_t01_same_brand_generation_allowed(env, scenario, pipeline_spy) -> None:
    result = call_tool(
        "content_generate",
        {
            "brand_id": str(scenario["brand_a"]),
            "topic_id": str(scenario["topic_a"]),
        },
        execution_context=_ctx(scenario),
    )
    assert result["ok"] is True, f"T01 同品牌合法路径被拒: {result}"
    with SessionLocal() as db:
        assets = db.execute(
            select(ContentAsset).where(ContentAsset.topic_id == scenario["topic_a"])
        ).scalars().all()
    assert len(assets) == 1, f"T01 应创建 1 个 ContentAsset，实际 {len(assets)}"
    assert assets[0].brand_id == scenario["brand_a"], (
        f"T01 资产品牌应使用 topic.brand_id，实际 {assets[0].brand_id}"
    )
    assert pipeline_spy["generate_asset_for_topic"].calls == 1, "T01 pipeline 未被调用"
    assert pipeline_spy["build_generation_context"].calls >= 1, "T01 未触发上下文构建"
    assert pipeline_spy["generate_content"].calls >= 1, "T01 未触发 LLM 生成"


# =========================================================================== #
# T02：同组织不同品牌攻击
# =========================================================================== #
def test_t02_same_org_cross_brand_rejected(env, scenario, pipeline_spy) -> None:
    before = _db_state(env, pipeline_spy)
    result = call_tool(
        "content_generate",
        {
            "brand_id": str(scenario["brand_a"]),
            "topic_id": str(scenario["topic_a2"]),
        },
        execution_context=_ctx(scenario),
    )
    _assert_rejected(result, label="T02 同组织不同品牌")
    assert _db_state(env, pipeline_spy) == before, "T02 拒绝后 DB 或外部调用发生变化"
    _assert_spies_quiet(pipeline_spy, label="T02 同组织不同品牌")


# =========================================================================== #
# T03：跨组织攻击
# =========================================================================== #
def test_t03_cross_org_attack_rejected(env, scenario, pipeline_spy) -> None:
    before = _db_state(env, pipeline_spy)
    result = call_tool(
        "content_generate",
        {
            "brand_id": str(scenario["brand_a"]),
            "topic_id": str(scenario["topic_b"]),
        },
        execution_context=_ctx(scenario),
    )
    _assert_rejected(result, label="T03 跨组织攻击")
    assert _db_state(env, pipeline_spy) == before, "T03 拒绝后 DB 或外部调用发生变化"
    _assert_spies_quiet(pipeline_spy, label="T03 跨组织攻击")


# =========================================================================== #
# T04：伪造声明品牌（合法 UUID 但不等于 Topic 真实品牌）
# =========================================================================== #
def test_t04_forged_brand_declaration_rejected(env, scenario, pipeline_spy) -> None:
    fake_brand_id = uuid.uuid4()  # 格式合法，但不是 topic_a 的真实品牌
    before = _db_state(env, pipeline_spy)
    result = call_tool(
        "content_generate",
        {
            "brand_id": str(fake_brand_id),
            "topic_id": str(scenario["topic_a"]),
        },
        execution_context=_ctx(scenario),
    )
    _assert_rejected(result, label="T04 伪造声明品牌")
    assert _db_state(env, pipeline_spy) == before, "T04 拒绝后 DB 或外部调用发生变化"
    _assert_spies_quiet(pipeline_spy, label="T04 伪造声明品牌")


# =========================================================================== #
# T05：缺失 brand_id
# =========================================================================== #
def test_t05_missing_brand_id_rejected(env, scenario, pipeline_spy) -> None:
    before = _db_state(env, pipeline_spy)
    result = call_tool(
        "content_generate",
        {"topic_id": str(scenario["topic_a"])},
        execution_context=_ctx(scenario),
    )
    err = _assert_rejected(result, label="T05 缺失 brand_id")
    assert "brand_id" in err, f"T05 错误应指明缺少 brand_id: {err}"
    assert _db_state(env, pipeline_spy) == before, "T05 拒绝后 DB 或外部调用发生变化"
    _assert_spies_quiet(pipeline_spy, label="T05 缺失 brand_id")


# =========================================================================== #
# T06：非法 brand_id（不得抛 logging NameError）
# =========================================================================== #
def test_t06_invalid_brand_id_rejected(env, scenario, pipeline_spy, caplog) -> None:
    before = _db_state(env, pipeline_spy)
    with caplog.at_level(logging.WARNING, logger="agent.tools"):
        result = call_tool(
            "content_generate",
            {
                "brand_id": "not-a-uuid",
                "topic_id": str(scenario["topic_a"]),
            },
            execution_context=_ctx(scenario),
        )
    err = _assert_rejected(result, label="T06 非法 brand_id")
    assert "brand_id" in err, f"T06 错误应指明非法 brand_id: {err}"
    assert any("非法 UUID" in r.message for r in caplog.records), (
        "T06 logging 分支未执行（警告日志缺失）"
    )
    assert _db_state(env, pipeline_spy) == before, "T06 拒绝后 DB 或外部调用发生变化"
    _assert_spies_quiet(pipeline_spy, label="T06 非法 brand_id")


# =========================================================================== #
# T07：非法 topic_id
# =========================================================================== #
def test_t07_invalid_topic_id_rejected(env, scenario, pipeline_spy) -> None:
    before = _db_state(env, pipeline_spy)
    result = call_tool(
        "content_generate",
        {
            "brand_id": str(scenario["brand_a"]),
            "topic_id": "not-a-uuid",
        },
        execution_context=_ctx(scenario),
    )
    err = _assert_rejected(result, label="T07 非法 topic_id")
    assert "topic_id" in err, f"T07 错误应指明非法 topic_id: {err}"
    assert _db_state(env, pipeline_spy) == before, "T07 拒绝后 DB 或外部调用发生变化"
    _assert_spies_quiet(pipeline_spy, label="T07 非法 topic_id")


# =========================================================================== #
# T08：不存在的 Topic
# =========================================================================== #
def test_t08_nonexistent_topic_rejected(env, scenario, pipeline_spy) -> None:
    before = _db_state(env, pipeline_spy)
    result = call_tool(
        "content_generate",
        {
            "brand_id": str(scenario["brand_a"]),
            "topic_id": str(uuid.uuid4()),
        },
        execution_context=_ctx(scenario),
    )
    _assert_rejected(result, label="T08 不存在的 Topic")
    assert "选题不存在" in result["error"], f"T08 应保持既有失败语义: {result}"
    assert _db_state(env, pipeline_spy) == before, "T08 拒绝后 DB 或外部调用发生变化"
    _assert_spies_quiet(pipeline_spy, label="T08 不存在的 Topic")


# =========================================================================== #
# T09：零副作用验证（集中覆盖全部拒绝场景）
# =========================================================================== #
def test_t09_all_rejection_paths_zero_side_effects(env, scenario, pipeline_spy) -> None:
    cases = [
        ("同组织不同品牌", {"brand_id": str(scenario["brand_a"]),
                       "topic_id": str(scenario["topic_a2"])}),
        ("跨组织", {"brand_id": str(scenario["brand_a"]),
                  "topic_id": str(scenario["topic_b"])}),
        ("伪造声明品牌", {"brand_id": str(uuid.uuid4()),
                    "topic_id": str(scenario["topic_a"])}),
        ("缺失 brand_id", {"topic_id": str(scenario["topic_a"])}),
        ("非法 brand_id", {"brand_id": "not-a-uuid",
                       "topic_id": str(scenario["topic_a"])}),
        ("非法 topic_id", {"brand_id": str(scenario["brand_a"]),
                       "topic_id": "not-a-uuid"}),
        ("不存在 Topic", {"brand_id": str(scenario["brand_a"]),
                       "topic_id": str(uuid.uuid4())}),
    ]
    for label, payload in cases:
        before = _db_state(env, pipeline_spy)
        result = call_tool(
            "content_generate", payload, execution_context=_ctx(scenario)
        )
        _assert_rejected(result, label=f"T09 {label}")
        after = _db_state(env, pipeline_spy)
        assert after["assets"] == before["assets"], f"T09 {label}: ContentAsset 数量变化"
        assert after["versions"] == before["versions"], f"T09 {label}: ContentVersion 数量变化"
        assert after["topics"] == before["topics"], f"T09 {label}: Topic 状态变化"
        assert after["calls"] == before["calls"] == (0, 0, 0, 0), (
            f"T09 {label}: pipeline/embedding/LLM/queue 调用非 0: {after['calls']}"
        )


# =========================================================================== #
# T10：_parse_uuid 非法输入回归
# =========================================================================== #
def test_t10_parse_uuid_invalid_input_regression(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="agent.tools"):
        parsed = _parse_uuid("not-a-uuid", "p1d10r2", "payload.test")
    assert parsed is None, "T10 非法 UUID 应返回 None"
    assert any("非法 UUID" in r.message for r in caplog.records), (
        "T10 日志分支未执行"
    )
    assert not any("NameError" in r.message for r in caplog.records), (
        "T10 logging 未导入导致 NameError"
    )
    # 合法输入仍返回 UUID 对象，不影响已有调用方
    valid = uuid.uuid4()
    assert _parse_uuid(str(valid), "p1d10r2", "payload.test") == valid


# =========================================================================== #
# T11：现有工具回归（content_validate / task_execute / growth_strategies）
# =========================================================================== #
def test_t11_existing_tools_regression(env, scenario, pipeline_spy) -> None:
    # (1) content_validate 合法路径不受 logging 导入影响
    asset_id = _make_asset(env, scenario["brand_a"], scenario["topic_a"], "t11")
    validate_result = call_tool(
        "content_validate",
        {
            "brand_id": str(scenario["brand_a"]),
            "asset_id": str(asset_id),
        },
        execution_context=_ctx(scenario),
    )
    assert validate_result["ok"] is True, f"T11 content_validate 合法路径被误伤: {validate_result}"

    # (2) 三个工具的非法 brand_id 路径：结构化失败，且不得出现 NameError
    assert "brand_id" in _assert_rejected(call_tool(
        "content_validate",
        {
            "brand_id": "not-a-uuid",
            "asset_id": str(asset_id),
        },
        execution_context=_ctx(scenario),
    ), label="T11 content_validate 非法 brand_id")
    assert "brand_id" in _assert_rejected(call_tool(
        "task_execute",
        {
            "brand_id": "not-a-uuid",
            "task_id": str(uuid.uuid4()),
        },
        execution_context=_ctx(scenario),
    ), label="T11 task_execute 非法 brand_id")
    assert "brand_id" in _assert_rejected(call_tool(
        "growth_strategies",
        {
            "brand_id": "not-a-uuid",
        },
        execution_context=_ctx(scenario),
    ), label="T11 growth_strategies 非法 brand_id")

    # (3) 合法 brand_id + 非法 resource_id：保持既有语义，不抛 NameError
    assert _assert_rejected(call_tool(
        "task_execute",
        {
            "brand_id": str(scenario["brand_a"]),
            "task_id": "not-a-uuid",
        },
        execution_context=_ctx(scenario),
    ), label="T11 task_execute 非法 task_id")
    assert call_tool(
        "growth_strategies",
        {
            "brand_id": str(scenario["brand_a"]),
            "diagnosis_id": "not-a-uuid",
        },
        execution_context=_ctx(scenario),
    )["ok"] is False, "T11 growth_strategies 非法 diagnosis_id 应失败"
