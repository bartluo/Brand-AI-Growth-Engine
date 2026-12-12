"""P1-10E-R1：可信工具执行上下文与统一授权门专项测试。

覆盖授权基线的 18 项必测场景，并补充 authority_scan 审批、
website_audit/ai_test_run 零副作用、growth_retest 资源品牌、
knowledge_search 跨品牌块等高风险路径。

安全约束：仅本地回环 PostgreSQL；拒绝 production；独立前缀 p1e10r1；
外部 HTTP / LLM / Embedding / 队列 / orchestrator 全部用 spy 隔离；
拒绝路径必须证明无业务写入、无外部调用、有明确审计记录。
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select

from app.adapters import embedding as embedding_module
from app.auth import tool_context as tool_context_module
from app.auth.api_key_service import create_api_key, revoke_api_key
from app.auth.context import AuthContext
from app.auth.password import hash_password
from app.auth.tool_authorization import TOOL_PERMISSIONS, TOOL_POLICIES, authorize_tool
from app.auth.tool_context import (
    ToolExecutionContext,
    bind_execution_source,
    context_for_http,
    context_for_system,
    context_for_worker,
    derive_context,
    trust_level,
)
from app.content_factory import pipeline as content_pipeline
from app.core.config import settings
from app.db.session import SessionLocal
from app.growth import orchestrator as orchestrator_module
from app.growth import tools as tools_module
from app.growth.executor import execute_task
from app.growth.tools import call_tool
from app.models import (
    AITestRun,
    AgentRun,
    ApiKey,
    ApprovalRequest,
    AuthoritySource,
    Brand,
    ContentAsset,
    ContentTopic,
    ContentVersion,
    GrowthRetest,
    GrowthTask,
    KnowledgeChunk,
    KnowledgeDocument,
    Organization,
    SourceCheck,
    TaskLog,
    User,
    UserBrandPermission,
    UserOrgMember,
    WebsiteAudit,
)
from app.worker import queue as queue_module
from tool_context_factory import all_tool_permissions, make_tool_context

PREFIX = "p1e10r1"
PASSWORD = "P1E10R1@2026!Strong"
AUDIT_LOGGER = "auth.tool.authorization"


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-10E-R1 安全测试"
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
        "topics": [], "assets": [], "sources": [], "retests": [],
        "tasks": [], "approvals": [], "runs": [], "task_logs": [],
        "docs": [], "chunks": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["chunks"]:
            db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.id.in_(registry["chunks"])))
        if registry["docs"]:
            db.execute(delete(KnowledgeDocument).where(KnowledgeDocument.id.in_(registry["docs"])))
        if registry["assets"]:
            db.execute(delete(ContentVersion).where(ContentVersion.asset_id.in_(registry["assets"])))
            db.execute(delete(ContentAsset).where(ContentAsset.id.in_(registry["assets"])))
        if registry["topics"]:
            db.execute(delete(ContentTopic).where(ContentTopic.id.in_(registry["topics"])))
        if registry["sources"]:
            db.execute(delete(SourceCheck).where(SourceCheck.source_id.in_(registry["sources"])))
            db.execute(delete(AuthoritySource).where(AuthoritySource.id.in_(registry["sources"])))
        if registry["approvals"]:
            db.execute(delete(ApprovalRequest).where(ApprovalRequest.id.in_(registry["approvals"])))
        if registry["retests"]:
            db.execute(delete(GrowthRetest).where(GrowthRetest.id.in_(registry["retests"])))
        if registry["task_logs"]:
            db.execute(delete(TaskLog).where(TaskLog.id.in_(registry["task_logs"])))
        if registry["runs"]:
            db.execute(delete(AgentRun).where(AgentRun.id.in_(registry["runs"])))
        if registry["tasks"]:
            db.execute(delete(GrowthTask).where(GrowthTask.id.in_(registry["tasks"])))
        if registry["brands"]:
            db.execute(delete(WebsiteAudit).where(WebsiteAudit.brand_id.in_(registry["brands"])))
            db.execute(delete(AITestRun).where(AITestRun.brand_id.in_(registry["brands"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(Brand).where(Brand.id.in_(registry["brands"])))
        if registry["api_keys"]:
            db.execute(delete(ApiKey).where(ApiKey.id.in_(registry["api_keys"])))
        if registry["users"]:
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.user_id.in_(registry["users"])
            ))
            db.execute(delete(UserOrgMember).where(UserOrgMember.user_id.in_(registry["users"])))
            db.execute(delete(User).where(User.id.in_(registry["users"])))
        if registry["orgs"]:
            db.execute(delete(UserOrgMember).where(UserOrgMember.org_id.in_(registry["orgs"])))
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        db.commit()


# --------------------------------------------------------------------------- #
# 外部调用 / 队列 / Agent spy
# --------------------------------------------------------------------------- #
class ExternalSpies:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def http(self, label: str):
        def _spy(*args, **kwargs):
            self.calls.append((label, str(args[0]) if args else ""))
            return {"ok": True, "spy": label}
        return _spy

    async def _async_spy(self, label: str, *args, **kwargs):
        self.calls.append((label, str(args[0]) if args else ""))
        return {"ok": True, "spy": label}

    def install(self, monkeypatch) -> None:
        monkeypatch.setattr(tools_module, "run_audit", self.http("website_http"))
        monkeypatch.setattr(tools_module, "run_ai_test", self.http("ai_test_llm"))
        monkeypatch.setattr(tools_module, "check_source", self.http("authority_http"))
        monkeypatch.setattr(tools_module, "generate_asset_for_topic",
                            lambda *a, **k: self._async_spy("content_llm", *a, **k))
        monkeypatch.setattr(content_pipeline, "evaluate_asset", self.http("content_evaluate"))
        monkeypatch.setattr(embedding_module, "get_embedding_adapter", self._adapter)

    def _adapter(self):
        spies = self

        class _Adapter:
            name = "spy"
            model = "spy-model"

            def embed_texts(self, texts):
                spies.calls.append(("embedding", str(texts)))
                return [[0.0] * settings.embedding_dim for _ in texts]

        return _Adapter()


@pytest.fixture()
def spies(monkeypatch) -> ExternalSpies:
    spy = ExternalSpies()
    spy.install(monkeypatch)
    return spy


class QueueSink:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, dict]] = []

    async def enqueue_job(self, name: str, params: dict):
        self.jobs.append((name, params))
        return f"job-{len(self.jobs)}"

    async def aclose(self) -> None:
        return None


@pytest.fixture()
def queue_sink(monkeypatch) -> QueueSink:
    sink = QueueSink()

    async def _create_pool(_settings):
        return sink

    monkeypatch.setattr(queue_module, "create_pool", _create_pool)
    return sink


@pytest.fixture()
def agent_spy(monkeypatch):
    calls: list[tuple[str, object]] = []

    def _spy(run_id: str, context):
        calls.append((run_id, context))
        return {"status": "ok", "spy": "orchestrator"}

    monkeypatch.setattr(orchestrator_module, "run_agent", _spy)
    return calls


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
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


def _make_user(env: dict, label: str, org_id: uuid.UUID, *,
               org_role: str = "viewer",
               brand_roles: dict[uuid.UUID, str] | None = None) -> dict:
    uname = f"{PREFIX}_{label}_{uuid.uuid4().hex[:10]}"
    with SessionLocal() as db:
        user = User(
            username=uname,
            email=f"{uname}@{PREFIX}.test.local",
            hashed_password=hash_password(PASSWORD),
            full_name=uname,
            status="active",
        )
        db.add(user)
        db.flush()
        db.add(UserOrgMember(org_id=org_id, user_id=user.id, role_code=org_role))
        brand_permission_ids: list[uuid.UUID] = []
        for brand_id, role_code in (brand_roles or {}).items():
            perm = UserBrandPermission(
                user_id=user.id, brand_id=brand_id, role_code=role_code,
                granted_by=user.id,
            )
            db.add(perm)
            db.flush()
            brand_permission_ids.append(perm.id)
        db.commit()
        user_id = user.id
    env["users"].append(user_id)
    return {"user_id": user_id, "brand_permission_ids": brand_permission_ids}


def _http_ctx(user: dict, org_id: uuid.UUID, *, request_id: str | None = None):
    return context_for_http(
        AuthContext(auth_type="jwt", user_id=str(user["user_id"]), org_id=str(org_id)),
        request_id=request_id,
    )


def _api_key(env: dict, org_id: uuid.UUID, created_by: uuid.UUID,
             brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        record, _ = create_api_key(
            db,
            name=f"{PREFIX}-key-{uuid.uuid4().hex[:10]}",
            org_id=org_id,
            created_by=created_by,
            role_code="org_admin",
            scoped_brand_ids=[brand_id],
            brand_scope_mode="restricted",
        )
        key_id = record.id
    env["api_keys"].append(key_id)
    return key_id


def _make_agent_run(env: dict, brand_id: uuid.UUID, job_id: str) -> uuid.UUID:
    with SessionLocal() as db:
        run = AgentRun(
            brand_id=brand_id,
            mode="GROWTH",
            goal=f"{PREFIX} worker identity chain",
            status="running",
            triggered_by=f"{PREFIX}-test",
            results={"fencing_token": job_id},
        )
        db.add(run)
        db.commit()
        run_id = run.id
    env["runs"].append(run_id)
    return run_id


def _make_authority_source(env: dict, brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        source = AuthoritySource(
            brand_id=brand_id,
            name=f"{PREFIX} source",
            url="https://example.test/source",
            domain="example.test",
            source_type="media",
            trust_level=0.8,
            status="active",
        )
        db.add(source)
        db.commit()
        source_id = source.id
    env["sources"].append(source_id)
    return source_id


def _make_topic(env: dict, brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        topic = ContentTopic(
            brand_id=brand_id,
            title=f"{PREFIX} topic",
            content_type="blog",
            target_audience="p1e10r1",
            target_question="p1e10r1 question",
            search_intent="informational",
            keywords=[],
            outline=[],
            expected_effect="p1e10r1",
            status="planned",
        )
        db.add(topic)
        db.commit()
        topic_id = topic.id
    env["topics"].append(topic_id)
    return topic_id


def _make_asset(env: dict, brand_id: uuid.UUID, topic_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        asset = ContentAsset(
            brand_id=brand_id,
            topic_id=topic_id,
            title=f"{PREFIX} asset",
            content_type="blog",
            target_audience="p1e10r1",
            target_question="p1e10r1 question",
            keywords=[],
            outline=[],
            body="p1e10r1 body with claim 42%",
            status="draft",
        )
        db.add(asset)
        db.commit()
        asset_id = asset.id
    env["assets"].append(asset_id)
    return asset_id


def _make_task(env: dict, brand_id: uuid.UUID, *, action: str = "custom") -> uuid.UUID:
    with SessionLocal() as db:
        task = GrowthTask(
            brand_id=brand_id,
            title=f"{PREFIX} task",
            category="test",
            source_module="test",
            source_ref={},
            suggested_action=action,
            action_payload={},
            requires_approval=True,
            status="open",
        )
        db.add(task)
        db.commit()
        task_id = task.id
    env["tasks"].append(task_id)
    return task_id


def _make_approval(env: dict, brand_id: uuid.UUID, action_type: str,
                   reviewer: str, *, task_id: uuid.UUID | None = None) -> uuid.UUID:
    with SessionLocal() as db:
        approval = ApprovalRequest(
            brand_id=brand_id,
            task_id=task_id,
            action_type=action_type,
            target_ref={},
            payload={},
            reason=f"{PREFIX} approval",
            status="approved",
            reviewer=reviewer,
            reviewed_at=datetime.now(timezone.utc),
        )
        db.add(approval)
        db.commit()
        approval_id = approval.id
    env["approvals"].append(approval_id)
    return approval_id


def _make_cross_brand_knowledge(env: dict, chunk_brand_id: uuid.UUID,
                                doc_brand_id: uuid.UUID) -> None:
    with SessionLocal() as db:
        doc = KnowledgeDocument(
            brand_id=doc_brand_id,
            title=f"{PREFIX} cross brand doc",
            doc_type="manual",
            source_uri=f"{PREFIX}://cross-brand",
            source_type="upload",
            content_hash=uuid.uuid4().hex,
            status="ready",
            meta={},
        )
        db.add(doc)
        db.flush()
        chunk = KnowledgeChunk(
            document_id=doc.id,
            brand_id=chunk_brand_id,
            chunk_index=0,
            content=f"{PREFIX} cross brand chunk",
            chunk_hash=uuid.uuid4().hex,
            embedding=[0.0] * settings.embedding_dim,
            meta={},
        )
        db.add(chunk)
        db.commit()
        env["docs"].append(doc.id)
        env["chunks"].append(chunk.id)


def _make_retest(env: dict, brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        retest = GrowthRetest(
            brand_id=brand_id,
            retest_type="custom",
            trigger="manual",
            before_data={},
            after_data={},
            delta={},
            test_conditions={},
            status="pending",
        )
        db.add(retest)
        db.commit()
        retest_id = retest.id
    env["retests"].append(retest_id)
    return retest_id


# --------------------------------------------------------------------------- #
# 副作用快照
# --------------------------------------------------------------------------- #
SIDE_EFFECT_MODELS = (
    WebsiteAudit, AITestRun, SourceCheck, ContentAsset, GrowthTask,
    AgentRun, TaskLog, ApprovalRequest, KnowledgeDocument,
)


def _snapshot() -> tuple[int, ...]:
    with SessionLocal() as db:
        return tuple(
            int(db.scalar(select(func.count()).select_from(model)) or 0)
            for model in SIDE_EFFECT_MODELS
        )


def _assert_no_side_effects(before: tuple[int, ...], *, spies: ExternalSpies | None = None,
                            queue_sink: QueueSink | None = None) -> None:
    assert _snapshot() == before, "拒绝路径产生了业务数据库写入"
    if spies is not None:
        assert spies.calls == [], f"拒绝路径触发外部调用: {spies.calls}"
    if queue_sink is not None:
        assert queue_sink.jobs == [], f"拒绝路径新增队列任务: {queue_sink.jobs}"


def _deny_result(result: dict, *, keyword: str | None = None) -> None:
    assert result["ok"] is False, result
    assert result["data"] is None, result
    assert result["error"], result
    if keyword:
        assert keyword in result["error"], result


def _audit_records(caplog) -> list[logging.LogRecord]:
    return [
        record for record in caplog.records
        if record.name == AUDIT_LOGGER and getattr(record, "tool", None)
    ]


# --------------------------------------------------------------------------- #
# 00：17 个工具策略与统一入口完整性
# --------------------------------------------------------------------------- #
def test_00_all_17_tools_have_policy_and_guarded_impl():
    assert len(tools_module.IMPL) == 17
    assert set(tools_module.IMPL) == set(TOOL_PERMISSIONS) == set(TOOL_POLICIES)
    for name, policy in TOOL_POLICIES.items():
        assert policy.required_permission, name
        assert policy.brand_source, name
        assert policy.side_effect is not None, name
        assert policy.requires_approval is not None, name
        assert policy.allowed_execution_sources, name


# --------------------------------------------------------------------------- #
# 01-07：JWT 用户身份、品牌与权限
# --------------------------------------------------------------------------- #
def test_01_authorized_jwt_user_brand_scan_allowed(env, spies, queue_sink, caplog):
    org_id = _make_org(env, "org-allowed")
    brand_id = _make_brand(env, org_id, "brand-allowed")
    owner = _make_user(env, "owner", org_id, org_role="org_admin")
    ctx = _http_ctx(owner, org_id, request_id="req-p1e10r1-01")

    before = _snapshot()
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)

    assert result["ok"] is True, result
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    records = _audit_records(caplog)
    assert any(
        record.__dict__.get("tool") == "brand_scan"
        and record.__dict__.get("allowed") is True
        and record.__dict__.get("actor_type") == "user"
        and record.__dict__.get("actor_id") == str(owner["user_id"])
        and record.__dict__.get("auth_type") == "jwt"
        and record.__dict__.get("brand_id") == str(brand_id)
        and record.__dict__.get("permission") == TOOL_PERMISSIONS["brand_scan"]
        and record.__dict__.get("execution_source") == "http"
        and record.__dict__.get("request_id") == "req-p1e10r1-01"
        for record in records
    ), records


def test_02_same_org_unauthorized_brand_denied(env, spies, queue_sink, caplog):
    org_id = _make_org(env, "org-same")
    brand_owned = _make_brand(env, org_id, "brand-owned")
    brand_other = _make_brand(env, org_id, "brand-unowned")
    viewer = _make_user(env, "viewer-same", org_id, brand_roles={brand_owned: "brand_manager"})
    ctx = _http_ctx(viewer, org_id)

    before = _snapshot()
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    result = call_tool("brand_scan", {"brand_id": str(brand_other)}, execution_context=ctx)

    _deny_result(result, keyword="授权范围")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    assert any(
        record.__dict__.get("tool") == "brand_scan"
        and record.__dict__.get("allowed") is False
        and record.__dict__.get("brand_id") == str(brand_other)
        for record in _audit_records(caplog)
    )


def test_03_cross_org_brand_denied(env, spies, queue_sink):
    org_a = _make_org(env, "org-a")
    org_b = _make_org(env, "org-b")
    brand_b = _make_brand(env, org_b, "brand-b")
    owner_a = _make_user(env, "owner-a", org_a, org_role="org_admin")
    ctx = _http_ctx(owner_a, org_a)

    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(brand_b)}, execution_context=ctx)

    _deny_result(result)
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_04_anonymous_cannot_create_execution_context(env):
    with pytest.raises(PermissionError, match="anonymous"):
        context_for_http(AuthContext())


def test_05_call_tool_without_execution_context_fails_closed(env, spies, queue_sink):
    org_id = _make_org(env, "org-no-ctx")
    brand_id = _make_brand(env, org_id, "brand-no-ctx")
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)})

    _deny_result(result, keyword="ToolExecutionContext")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_06_payload_brand_spoof_cannot_change_authorization_scope(env, spies, queue_sink):
    org_id = _make_org(env, "org-spoof")
    brand_allowed = _make_brand(env, org_id, "brand-spoof-allowed")
    brand_denied = _make_brand(env, org_id, "brand-spoof-denied")
    viewer = _make_user(env, "viewer-spoof", org_id,
                        brand_roles={brand_allowed: "brand_manager"})
    ctx = _http_ctx(viewer, org_id)
    before = _snapshot()

    payload = {
        "brand_id": str(brand_denied),
        "triggered_by": str(viewer["user_id"]),
    }
    result = call_tool("brand_scan", payload, execution_context=ctx)

    _deny_result(result)
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_07_missing_tool_permission_denied(env, spies, queue_sink):
    org_id = _make_org(env, "org-perm")
    brand_id = _make_brand(env, org_id, "brand-perm")
    allowed_permissions = [p for p in all_tool_permissions() if p != TOOL_PERMISSIONS["brand_init"]]
    ctx = make_tool_context(brand_ids=[brand_id], permission_codes=allowed_permissions)
    before = _snapshot()

    result = call_tool("brand_init", {"brand_id": str(brand_id)}, execution_context=ctx)

    _deny_result(result, keyword="权限码")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


# --------------------------------------------------------------------------- #
# 08-11：API Key 排队任务、Worker 委托链与任务完整性
# --------------------------------------------------------------------------- #
def _api_key_ctx(key_id: uuid.UUID, org_id: uuid.UUID) -> AuthContext:
    return AuthContext(auth_type="api_key", api_key_id=str(key_id), org_id=str(org_id))


def test_08_revoked_api_key_queued_task_denied(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-key-revoked")
    brand_id = _make_brand(env, org_id, "brand-key-revoked")
    owner = _make_user(env, "owner-key-revoked", org_id, org_role="org_admin")
    key_id = _api_key(env, org_id, owner["user_id"], brand_id)
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    params = queue_module._build_job_params(
        str(run_id), brand_id, _api_key_ctx(key_id, org_id),
        source="api_key", entity_label="test",
    )
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = params["job_id"]
        run.results = results
        db.commit()
    with SessionLocal() as db:
        revoke_api_key(db, key_id)
    before = _snapshot()

    result = asyncio.run(queue_module.run_growth_agent({}, params))

    assert result["status"] == "rejected", result
    assert "revoked" in result["reason"] or "撤销" in result["reason"], result
    assert agent_spy == [], "撤销后的 API Key 任务仍触发了 orchestrator"
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_09_expired_api_key_queued_task_denied(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-key-expired")
    brand_id = _make_brand(env, org_id, "brand-key-expired")
    owner = _make_user(env, "owner-key-expired", org_id, org_role="org_admin")
    key_id = _api_key(env, org_id, owner["user_id"], brand_id)
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    params = queue_module._build_job_params(
        str(run_id), brand_id, _api_key_ctx(key_id, org_id),
        source="api_key", entity_label="test",
    )
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = params["job_id"]
        run.results = results
        db.commit()
    with SessionLocal() as db:
        record = db.get(ApiKey, key_id)
        record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    before = _snapshot()

    result = asyncio.run(queue_module.run_growth_agent({}, params))

    assert result["status"] == "rejected", result
    assert "已过期" in result["reason"], result
    assert agent_spy == [], "过期的 API Key 任务仍触发了 orchestrator"
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_10_legal_worker_delegation_preserves_identity_chain(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-worker-ok")
    brand_id = _make_brand(env, org_id, "brand-worker-ok")
    owner = _make_user(env, "owner-worker-ok", org_id, org_role="org_admin")
    ctx_auth = AuthContext(auth_type="jwt", user_id=str(owner["user_id"]), org_id=str(org_id))
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    params = queue_module._build_job_params(
        str(run_id), brand_id, ctx_auth, source="user", entity_label="test",
    )
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = params["job_id"]
        run.results = results
        db.commit()
    before = _snapshot()

    result = asyncio.run(queue_module.run_growth_agent({}, params))

    assert result["status"] == "ok", result
    assert len(agent_spy) == 1
    passed_run_id, passed_context = agent_spy[0]
    assert passed_run_id == str(run_id)
    assert trust_level(passed_context) == "production"
    assert passed_context.actor_type == "delegated"
    assert passed_context.actor_id == str(owner["user_id"])
    assert passed_context.auth_type == "jwt"
    assert passed_context.execution_source == "worker_user"
    assert passed_context.delegated_by == f"jwt:{owner['user_id']}"
    assert passed_context.originating_run_id == run_id
    assert passed_context.job_id == params["job_id"]
    assert passed_context.fencing_token != params["job_id"]

    with SessionLocal() as db:
        claimed_run = db.get(AgentRun, run_id)
    claimed_token = (claimed_run.results or {}).get("fencing_token")
    assert claimed_token and passed_context.fencing_token == claimed_token
    assert claimed_run.results.get("claimed_job_id") == params["job_id"]

    replay_result = asyncio.run(queue_module.run_growth_agent({}, params))
    assert replay_result.get("status") == "rejected", replay_result
    assert "fencing" in replay_result.get("reason", ""), replay_result
    assert len(agent_spy) == 1, "重放任务不得再次进入可信 Agent"

    decision = authorize_tool("brand_scan", {"brand_id": str(brand_id)}, passed_context)
    assert decision.allowed is True, decision
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_11_tampered_job_params_or_signature_rejected(env, spies, agent_spy):
    org_id = _make_org(env, "org-tamper")
    brand_id = _make_brand(env, org_id, "brand-tamper")
    owner = _make_user(env, "owner-tamper", org_id, org_role="org_admin")
    other = _make_user(env, "other-tamper", org_id, org_role="org_admin")
    ctx_auth = AuthContext(auth_type="jwt", user_id=str(owner["user_id"]), org_id=str(org_id))
    params = queue_module._build_job_params(
        str(uuid.uuid4()), brand_id, ctx_auth, source="user", entity_label="test",
    )
    before = _snapshot()

    tampered_actor = dict(params)
    tampered_actor["user_id"] = str(other["user_id"])
    with pytest.raises(PermissionError, match="签名"):
        queue_module._validate_job_params(tampered_actor, "run_growth_agent")

    tampered_signature = dict(params)
    tampered_signature["signature"] = "0" * 64
    with pytest.raises(PermissionError, match="签名"):
        queue_module._validate_job_params(tampered_signature, "run_growth_agent")

    assert agent_spy == []
    _assert_no_side_effects(before, spies=spies)


# --------------------------------------------------------------------------- #
# 12-14：运行期撤权、system 默认拒绝、直接实现调用拦截
# --------------------------------------------------------------------------- #
def test_12_disabled_user_or_revoked_brand_role_denied_on_next_call(env, spies, queue_sink):
    org_id = _make_org(env, "org-runtime-revoke")
    brand_id = _make_brand(env, org_id, "brand-runtime-revoke")
    viewer = _make_user(env, "viewer-runtime", org_id,
                        brand_roles={brand_id: "brand_manager"})
    ctx = _http_ctx(viewer, org_id)
    before = _snapshot()

    assert call_tool("brand_scan", {"brand_id": str(brand_id)},
                     execution_context=ctx)["ok"] is True

    with SessionLocal() as db:
        perm = db.get(UserBrandPermission, viewer["brand_permission_ids"][0])
        db.delete(perm)
        db.commit()
    _deny_result(call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx))

    with SessionLocal() as db:
        user = db.get(User, viewer["user_id"])
        user.status = "disabled"
        db.commit()
    _deny_result(call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx))

    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_13_system_identity_denied(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-system")
    brand_id = _make_brand(env, org_id, "brand-system")
    before = _snapshot()

    ctx = context_for_system()
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)
    _deny_result(result, keyword="system")

    params = queue_module._build_job_params(
        str(uuid.uuid4()), brand_id, None, source="system", entity_label="test",
    )
    worker_result = asyncio.run(queue_module.run_growth_agent({}, params))
    assert worker_result["status"] == "rejected", worker_result
    assert worker_result["reason"] == "system_agent_tool_execution_denied"
    assert agent_spy == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_14_direct_t_impl_or_impl_calls_cannot_bypass_gate(env, spies, queue_sink):
    org_id = _make_org(env, "org-direct")
    brand_id = _make_brand(env, org_id, "brand-direct")
    before = _snapshot()

    direct_t = tools_module.t_brand_scan({"brand_id": str(brand_id)})
    direct_impl = tools_module.IMPL["brand_scan"]({"brand_id": str(brand_id)})

    _deny_result(direct_t, keyword="绕过")
    _deny_result(direct_impl, keyword="绕过")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


# --------------------------------------------------------------------------- #
# 15-18：审批、资源品牌、payload 注入与审计
# --------------------------------------------------------------------------- #
def test_15_approval_reviewer_mismatch_denied_and_approved_flag_forgery_blocked(
    env, spies, queue_sink
):
    org_id = _make_org(env, "org-approval")
    brand_id = _make_brand(env, org_id, "brand-approval")
    owner = _make_user(env, "owner-approval", org_id, org_role="org_admin")
    task_id = _make_task(env, brand_id, action="custom")
    _make_approval(env, brand_id, "custom", reviewer="someone-else", task_id=task_id)
    ctx = _http_ctx(owner, org_id)
    before = _snapshot()

    result = call_tool(
        "task_execute",
        {"brand_id": str(brand_id), "task_id": str(task_id), "approved": True},
        execution_context=ctx,
    )
    _deny_result(result, keyword="审批")

    # 执行器对授权拒绝采用历史 blocked 语义：不进入 running、不调用工具。
    denied = execute_task(str(task_id), approved=True, execution_context=ctx)
    assert denied["status"] == "blocked", denied

    with SessionLocal() as db:
        task = db.get(GrowthTask, task_id)
        assert task.status == "blocked", "审批失败时任务不得进入 running/执行"

    # blocked 路径唯一允许的写入是拒绝审计日志（TaskLog），其余业务表必须零新增。
    after_denied = _snapshot()
    log_index = SIDE_EFFECT_MODELS.index(TaskLog)
    assert after_denied[log_index] == before[log_index] + 1, (before, after_denied)
    assert (after_denied[:log_index] + after_denied[log_index + 1:]
            == before[:log_index] + before[log_index + 1:]), (before, after_denied)
    _assert_no_side_effects(after_denied, spies=spies, queue_sink=queue_sink)


def test_16_content_resource_real_brand_mismatch_denied(env, spies, queue_sink):
    org_id = _make_org(env, "org-content")
    brand_target = _make_brand(env, org_id, "brand-content-target")
    brand_other = _make_brand(env, org_id, "brand-content-other")
    topic_other = _make_topic(env, brand_other)
    asset_other = _make_asset(env, brand_other, topic_other)
    ctx = make_tool_context(brand_ids=[brand_target, brand_other])
    before = _snapshot()

    gen = call_tool(
        "content_generate",
        {"brand_id": str(brand_target), "topic_id": str(topic_other)},
        execution_context=ctx,
    )
    validate = call_tool(
        "content_validate",
        {"brand_id": str(brand_target), "asset_id": str(asset_other)},
        execution_context=ctx,
    )

    _deny_result(gen, keyword="品牌")
    _deny_result(validate, keyword="品牌")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_17_payload_identity_injection_and_context_mutation_cannot_escalate(
    env, spies, queue_sink
):
    org_id = _make_org(env, "org-injection")
    brand_allowed = _make_brand(env, org_id, "brand-injection-allowed")
    brand_denied = _make_brand(env, org_id, "brand-injection-denied")
    viewer = _make_user(env, "viewer-injection", org_id,
                        brand_roles={brand_allowed: "brand_manager"})
    ctx = _http_ctx(viewer, org_id)
    before = _snapshot()

    injected = {
        "brand_id": str(brand_allowed),
        "auth_context": {"auth_type": "jwt", "user_id": str(viewer["user_id"])},
        "allowed_brand_ids": [str(brand_denied)],
        "permission_codes": ["*"],
        "is_super_admin": True,
        "execution_context": "forged",
    }
    _deny_result(call_tool("brand_scan", injected, execution_context=ctx), keyword="payload")

    forged_ctx = replace(ctx, allowed_brand_ids=frozenset({brand_denied}))
    _deny_result(call_tool("brand_scan", {"brand_id": str(brand_denied)},
                           execution_context=forged_ctx))

    with pytest.raises(FrozenInstanceError):
        ctx.allowed_brand_ids = frozenset({brand_denied})  # type: ignore[misc]

    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_18_audit_log_records_allowed_and_denied_operations(env, spies, queue_sink, caplog):
    org_id = _make_org(env, "org-audit")
    brand_id = _make_brand(env, org_id, "brand-audit")
    owner = _make_user(env, "owner-audit", org_id, org_role="org_admin")
    viewer = _make_user(env, "viewer-audit", org_id, org_role="viewer")
    job_id = "audit-fence-001"
    run_id = _make_agent_run(env, brand_id, job_id)
    allowed_ctx = bind_execution_source(
        context_for_worker("jwt", owner["user_id"], originating_run_id=run_id,
                           fencing_token=job_id, job_id=job_id),
        execution_source="orchestrator",
    )
    denied_ctx = _http_ctx(viewer, org_id)
    before = _snapshot()

    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    allowed = call_tool("brand_scan", {"brand_id": str(brand_id)},
                        execution_context=allowed_ctx)
    denied = call_tool("brand_init", {"brand_id": str(brand_id)},
                       execution_context=denied_ctx)

    assert allowed["ok"] is True
    _deny_result(denied)
    records = _audit_records(caplog)
    assert any(
        record.__dict__.get("allowed") is True
        and record.__dict__.get("actor_id") == str(owner["user_id"])
        and record.__dict__.get("brand_id") == str(brand_id)
        and record.__dict__.get("permission") == TOOL_PERMISSIONS["brand_scan"]
        and record.__dict__.get("originating_run_id")
        and record.__dict__.get("fencing_token") == job_id
        and record.__dict__.get("execution_source") == "orchestrator"
        for record in records
    ), records
    assert any(
        record.__dict__.get("allowed") is False
        and record.__dict__.get("actor_id") == str(viewer["user_id"])
        and record.__dict__.get("brand_id") == str(brand_id)
        and record.__dict__.get("permission") == TOOL_PERMISSIONS["brand_init"]
        and record.__dict__.get("execution_source") == "http"
        for record in records
    ), records
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


# --------------------------------------------------------------------------- #
# 19-22：高风险工具专项补充
# --------------------------------------------------------------------------- #
def test_19_authority_scan_requires_real_approval_before_external_call(
    env, spies, queue_sink
):
    org_id = _make_org(env, "org-authority")
    brand_id = _make_brand(env, org_id, "brand-authority")
    owner = _make_user(env, "owner-authority", org_id, org_role="org_admin")
    source_id = _make_authority_source(env, brand_id)
    ctx = _http_ctx(owner, org_id)
    payload = {"brand_id": str(brand_id), "source_id": str(source_id)}
    before = _snapshot()

    denied = call_tool("authority_scan", payload, execution_context=ctx)
    _deny_result(denied, keyword="审批")
    assert spies.calls == []
    assert _snapshot() == before, "拒绝路径产生业务数据库写入"

    _make_approval(env, brand_id, "authority_scan", reviewer=str(owner["user_id"]))
    # 审批由测试自身写入，重新取快照后再验证授权通过路径不产生额外副作用。
    before = _snapshot()
    allowed = call_tool("authority_scan", payload, execution_context=ctx)
    assert allowed["ok"] is True, allowed
    assert ("authority_http", str(source_id)) in spies.calls
    _assert_no_side_effects(before, spies=None, queue_sink=queue_sink)


def test_20_website_audit_and_ai_test_run_denied_before_write_or_external_call(
    env, spies, queue_sink
):
    org_id = _make_org(env, "org-external")
    brand_id = _make_brand(env, org_id, "brand-external")
    ctx = make_tool_context(
        brand_ids=[brand_id],
        permission_codes=["brand.view", "brand.edit", "growth.run"],
    )
    before = _snapshot()

    audit = call_tool(
        "website_audit",
        {"brand_id": str(brand_id), "target_url": "https://example.test", "max_depth": 1},
        execution_context=ctx,
    )
    ai_test = call_tool(
        "ai_test_run",
        {"brand_id": str(brand_id), "platform_id": str(uuid.uuid4())},
        execution_context=ctx,
    )

    _deny_result(audit, keyword="权限码")
    _deny_result(ai_test, keyword="权限码")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_21_growth_retest_resolves_brand_from_resource(env, spies, queue_sink, caplog):
    org_id = _make_org(env, "org-retest")
    brand_target = _make_brand(env, org_id, "brand-retest-target")
    brand_resource = _make_brand(env, org_id, "brand-retest-resource")
    retest_id = _make_retest(env, brand_resource)
    restricted_ctx = make_tool_context(brand_ids=[brand_target])
    both_ctx = make_tool_context(brand_ids=[brand_target, brand_resource])
    before = _snapshot()

    denied = call_tool(
        "growth_retest",
        {"brand_id": str(brand_target), "retest_id": str(retest_id)},
        execution_context=restricted_ctx,
    )
    _deny_result(denied)

    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    allowed = call_tool(
        "growth_retest",
        {"brand_id": str(brand_target), "retest_id": str(retest_id)},
        execution_context=both_ctx,
    )
    assert allowed["ok"] is True, allowed
    assert any(
        record.__dict__.get("tool") == "growth_retest"
        and record.__dict__.get("allowed") is True
        and record.__dict__.get("brand_id") == str(brand_resource)
        for record in _audit_records(caplog)
    ), _audit_records(caplog)
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_22_knowledge_cross_brand_chunk_denied_before_embedding(env, spies, queue_sink):
    org_id = _make_org(env, "org-knowledge")
    brand_target = _make_brand(env, org_id, "brand-knowledge-target")
    brand_doc = _make_brand(env, org_id, "brand-knowledge-doc")
    _make_cross_brand_knowledge(env, brand_target, brand_doc)
    ctx = make_tool_context(brand_ids=[brand_target, brand_doc])
    before = _snapshot()

    result = call_tool(
        "knowledge_search",
        {"brand_id": str(brand_target), "query": "p1e10r1", "top_k": 5},
        execution_context=ctx,
    )

    _deny_result(result, keyword="品牌")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_23_api_key_permission_revocation_takes_effect_on_next_tool_call(
    env, spies, queue_sink
):
    org_id = _make_org(env, "org-key-perm-change")
    brand_id = _make_brand(env, org_id, "brand-key-perm-change")
    owner = _make_user(env, "owner-key-perm-change", org_id, org_role="org_admin")
    key_id = _api_key(env, org_id, owner["user_id"], brand_id)
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    ctx = context_for_worker(
        "api_key", key_id,
        originating_run_id=run_id, fencing_token="pending-binding",
        job_id="pending-binding",
    )
    before = _snapshot()

    assert authorize_tool("brand_scan", {"brand_id": str(brand_id)}, ctx).allowed is True

    with SessionLocal() as db:
        record = db.get(ApiKey, key_id)
        record.role_code = "viewer"
        record.permission_codes = ["dashboard.view"]
        db.commit()

    decision = authorize_tool("brand_scan", {"brand_id": str(brand_id)}, ctx)
    assert decision.allowed is False, decision
    assert "权限码" in decision.reason, decision
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


# --------------------------------------------------------------------------- #
# P1-10E-R1-H1：可信构造器与派生权限加固
# --------------------------------------------------------------------------- #
def _impl_spy(monkeypatch, name: str = "brand_scan") -> list[dict]:
    """替换 IMPL 以证明拒绝路径没有真正执行工具实现。"""
    calls: list[dict] = []

    def _spy(payload: dict, *, execution_context=None) -> dict:
        calls.append(payload)
        return {"ok": True, "data": {"spy": name}, "error": None}

    monkeypatch.setitem(tools_module.IMPL, name, _spy)
    return calls


def _direct_context(brand_id: uuid.UUID, **overrides) -> ToolExecutionContext:
    """直接实例化：不经过任何服务端工厂，也不提供信任标记/签发令牌。"""
    now = datetime.now(timezone.utc)
    fields = dict(
        actor_type="user",
        actor_id=str(uuid.uuid4()),
        auth_type="jwt",
        api_key_id=None,
        org_id=None,
        allowed_brand_ids=frozenset({brand_id}),
        permission_codes=all_tool_permissions(),
        execution_source="http",
        authorization_timestamp=now,
        expires_at=now + timedelta(minutes=5),
    )
    fields.update(overrides)
    return ToolExecutionContext(**fields)


def test_h1_01_direct_instantiation_has_no_trust(env):
    org_id = _make_org(env, "org-h1-direct")
    brand_id = _make_brand(env, org_id, "brand-h1-direct")

    ctx = _direct_context(brand_id)

    assert trust_level(ctx) is None, "直接实例化不得获得生产信任"
    assert ctx.is_valid_at() is True


def test_h1_02_direct_instantiation_call_tool_denied(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h1-direct-call")
    brand_id = _make_brand(env, org_id, "brand-h1-direct-call")
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool(
        "brand_scan", {"brand_id": str(brand_id)}, execution_context=_direct_context(brand_id)
    )

    _deny_result(result, keyword="可信工厂")
    assert impl_calls == [], "拒绝路径不得执行 IMPL"
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h1_03_missing_trust_marker_denied(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h1-marker")
    brand_id = _make_brand(env, org_id, "brand-h1-marker")
    ctx = make_tool_context(brand_ids=[brand_id])
    stripped = replace(ctx, _trust=None)
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=stripped)

    assert trust_level(stripped) is None
    _deny_result(result, keyword="可信工厂")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h1_04_forged_production_marker_cannot_bypass_factory(
    env, spies, queue_sink, monkeypatch
):
    org_id = _make_org(env, "org-h1-forge")
    brand_id = _make_brand(env, org_id, "brand-h1-forge")
    ctx = make_tool_context(brand_ids=[brand_id])
    forged = replace(ctx, _trust=object(), _issuer=object())
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=forged)

    assert trust_level(forged) is None
    _deny_result(result, keyword="可信工厂")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    assert not hasattr(tool_context_module, "PRODUCTION_TRUST"), (
        "生产信任标记不得作为公开构造参数暴露"
    )


def test_h1_05_test_trust_rejected_for_production_source(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h1-test-source")
    brand_id = _make_brand(env, org_id, "brand-h1-test-source")
    ctx = make_tool_context(brand_ids=[brand_id])
    escalated = replace(ctx, execution_source="http")
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=escalated)

    assert trust_level(escalated) == "test"
    _deny_result(result, keyword="测试信任标记")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


@pytest.mark.parametrize(
    "field_name, value",
    [
        ("actor_id", "p1e10r1-forged-actor"),
        ("allowed_brand_ids", frozenset({uuid.UUID(int=0)})),
        ("permission_codes", frozenset({"dashboard.view"})),
    ],
)
def test_h1_06_08_derive_cannot_change_identity_fields(env, field_name, value):
    org_id = _make_org(env, "org-h1-derive-identity")
    brand_id = _make_brand(env, org_id, "brand-h1-derive-identity")
    base = make_tool_context(brand_ids=[brand_id])

    with pytest.raises(PermissionError):
        derive_context(base, **{field_name: value})

    assert trust_level(base) == "test"
    assert base.actor_id == "p1-10e-r1-test"
    assert base.allowed_brand_ids == frozenset({brand_id})


def test_h1_09_derive_cannot_extend_expiry(env):
    org_id = _make_org(env, "org-h1-derive-expiry")
    brand_id = _make_brand(env, org_id, "brand-h1-derive-expiry")
    base = make_tool_context(brand_ids=[brand_id])

    with pytest.raises(PermissionError):
        derive_context(base, expires_at=base.expires_at + timedelta(hours=4))
    with pytest.raises(PermissionError):
        derive_context(base, authorization_timestamp=datetime.now(timezone.utc))


def test_h1_10_derive_cannot_change_execution_source(env):
    org_id = _make_org(env, "org-h1-derive-source")
    brand_id = _make_brand(env, org_id, "brand-h1-derive-source")
    base = make_tool_context(brand_ids=[brand_id])

    with pytest.raises(PermissionError):
        derive_context(base, execution_source="http")


def test_h1_11_derive_cannot_replace_fencing_token(env):
    org_id = _make_org(env, "org-h1-derive-fencing")
    brand_id = _make_brand(env, org_id, "brand-h1-derive-fencing")
    base = make_tool_context(brand_ids=[brand_id])

    with pytest.raises(PermissionError):
        derive_context(base, fencing_token="forged-token")
    with pytest.raises(PermissionError):
        derive_context(base, _trust=object())


def test_h1_12_legal_run_binding_still_works(env):
    org_id = _make_org(env, "org-h1-legal-binding")
    brand_id = _make_brand(env, org_id, "brand-h1-legal-binding")
    owner = _make_user(env, "owner-h1-legal-binding", org_id, org_role="org_admin")
    http_ctx = _http_ctx(owner, org_id)
    run_id = _make_agent_run(env, brand_id, "h1-legal-binding")

    derived = derive_context(http_ctx, originating_run_id=run_id, request_id="req-h1")

    assert derived.originating_run_id == run_id
    assert derived.request_id == "req-h1"
    assert derived.actor_id == http_ctx.actor_id
    assert derived.permission_codes == http_ctx.permission_codes
    assert derived.expires_at == http_ctx.expires_at
    assert trust_level(derived) == "production"

    bound = bind_execution_source(http_ctx, execution_source="orchestrator",
                                  originating_run_id=run_id)
    assert bound.execution_source == "orchestrator"
    assert bound.originating_run_id == run_id
    assert bound.expires_at == http_ctx.expires_at
    assert trust_level(bound) == "production"

    with pytest.raises(PermissionError):
        bind_execution_source(http_ctx, execution_source="worker_api_key")
    with pytest.raises(PermissionError):
        bind_execution_source(make_tool_context(brand_ids=[brand_id]),
                              execution_source="orchestrator")


def test_h1_13_http_factory_still_creates_valid_context(env, spies, queue_sink):
    org_id = _make_org(env, "org-h1-http")
    brand_id = _make_brand(env, org_id, "brand-h1-http")
    owner = _make_user(env, "owner-h1-http", org_id, org_role="org_admin")
    ctx = _http_ctx(owner, org_id, request_id="req-h1-http")

    assert trust_level(ctx) == "production"
    assert ctx.execution_source == "http"
    assert ctx.request_id == "req-h1-http"
    assert ctx.is_valid_at() is True

    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)
    assert result["ok"] is True, result
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h1_14_worker_factory_still_creates_valid_context(env, spies, queue_sink):
    org_id = _make_org(env, "org-h1-worker")
    brand_id = _make_brand(env, org_id, "brand-h1-worker")
    owner = _make_user(env, "owner-h1-worker", org_id, org_role="org_admin")
    key_id = _api_key(env, org_id, owner["user_id"], brand_id)
    run_id = _make_agent_run(env, brand_id, "h1-worker-binding")
    ctx = context_for_worker(
        "api_key", key_id,
        originating_run_id=run_id, fencing_token="h1-worker-binding",
        job_id="h1-worker-binding",
    )

    assert trust_level(ctx) == "production"
    assert ctx.execution_source == "worker_api_key"
    assert ctx.originating_run_id == run_id
    assert ctx.fencing_token == "h1-worker-binding"

    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)
    assert result["ok"] is True, result
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h1_15_expired_context_still_fail_closed(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h1-expired")
    brand_id = _make_brand(env, org_id, "brand-h1-expired")
    owner = _make_user(env, "owner-h1-expired", org_id, org_role="org_admin")
    http_ctx = _http_ctx(owner, org_id)
    expired = replace(http_ctx, expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=expired)

    assert trust_level(expired) == "production"
    _deny_result(result, keyword="过期")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h1_16_direct_impl_and_t_star_calls_still_blocked(env):
    org_id = _make_org(env, "org-h1-bypass")
    brand_id = _make_brand(env, org_id, "brand-h1-bypass")
    payload = {"brand_id": str(brand_id)}

    direct = tools_module.IMPL["brand_scan"](
        payload, execution_context=make_tool_context(brand_ids=[brand_id]))
    assert direct["ok"] is False, direct
    assert "绕过" in direct["error"], direct

    t_star = tools_module.t_brand_scan(payload)
    assert t_star["ok"] is False, t_star
    assert "绕过" in t_star["error"], t_star

    no_context = tools_module.IMPL["brand_scan"](payload)
    assert no_context["ok"] is False, no_context
    assert "绕过" in no_context["error"], no_context


# --------------------------------------------------------------------------- #
# P1-10E-R1-H2：封闭 with_run_binding 对 fencing token 的绕过路径
# --------------------------------------------------------------------------- #
def _worker_bound_ctx(user: dict, run_id: uuid.UUID, job_id: str) -> ToolExecutionContext:
    """生产 Worker 工厂上下文：fencing token 只能由任务领取流程提供。"""
    return context_for_worker(
        "jwt", user["user_id"],
        originating_run_id=run_id, fencing_token=job_id, job_id=job_id,
    )


def test_h2_01_http_context_cannot_set_fencing_token(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-http-fence")
    brand_id = _make_brand(env, org_id, "brand-h2-http-fence")
    owner = _make_user(env, "owner-h2-http-fence", org_id, org_role="org_admin")
    http_ctx = _http_ctx(owner, org_id)
    impl_calls = _impl_spy(monkeypatch)

    assert not hasattr(ToolExecutionContext, "with_run_binding"), (
        "可以任意设置 fencing token 的公开方法必须删除"
    )
    assert http_ctx.fencing_token is None
    forged = replace(http_ctx, fencing_token="forged-fence")
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=forged)

    assert trust_level(forged) == "production"
    _deny_result(result, keyword="fencing token 缺少 run 绑定")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_02_worker_context_cannot_replace_fencing_token(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-replace-fence")
    brand_id = _make_brand(env, org_id, "brand-h2-replace-fence")
    owner = _make_user(env, "owner-h2-replace-fence", org_id, org_role="org_admin")
    job_id = "h2-claim-001"
    run_id = _make_agent_run(env, brand_id, job_id)
    worker_ctx = _worker_bound_ctx(owner, run_id, job_id)
    impl_calls = _impl_spy(monkeypatch)

    with pytest.raises(PermissionError):
        derive_context(worker_ctx, fencing_token="rotated-by-caller")

    forged = replace(worker_ctx, fencing_token="forged-fence")
    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=forged)

    _deny_result(result, keyword="fencing token 与 AgentRun 绑定不一致")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_03_cannot_replace_bound_job_id(env):
    org_id = _make_org(env, "org-h2-job-id")
    brand_id = _make_brand(env, org_id, "brand-h2-job-id")
    owner = _make_user(env, "owner-h2-job-id", org_id, org_role="org_admin")
    job_id = "h2-claim-002"
    run_id = _make_agent_run(env, brand_id, job_id)
    worker_ctx = _worker_bound_ctx(owner, run_id, job_id)
    http_ctx = _http_ctx(owner, org_id)

    with pytest.raises(PermissionError):
        derive_context(worker_ctx, job_id="replaced-job")
    with pytest.raises(PermissionError):
        derive_context(http_ctx, job_id="")

    first_bound = derive_context(http_ctx, job_id="first-job")
    assert first_bound.job_id == "first-job"
    assert first_bound.fencing_token is None
    assert trust_level(first_bound) == "production"


def test_h2_04_cannot_rebind_originating_run_id(env):
    org_id = _make_org(env, "org-h2-rebind-run")
    brand_id = _make_brand(env, org_id, "brand-h2-rebind-run")
    owner = _make_user(env, "owner-h2-rebind-run", org_id, org_role="org_admin")
    job_id = "h2-claim-003"
    run_a = _make_agent_run(env, brand_id, job_id)
    run_b = _make_agent_run(env, brand_id, "h2-claim-003b")
    worker_ctx = _worker_bound_ctx(owner, run_a, job_id)
    http_ctx = _http_ctx(owner, org_id)

    with pytest.raises(PermissionError):
        derive_context(worker_ctx, originating_run_id=run_b)
    with pytest.raises(PermissionError):
        bind_execution_source(worker_ctx, execution_source="orchestrator",
                              originating_run_id=run_b)

    bound = bind_execution_source(http_ctx, execution_source="orchestrator",
                                  originating_run_id=run_a)
    with pytest.raises(PermissionError):
        bind_execution_source(bound, execution_source="executor",
                              originating_run_id=run_b)


def test_h2_05_test_context_cannot_escalate_to_production(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-escalate")
    brand_id = _make_brand(env, org_id, "brand-h2-escalate")
    run_id = _make_agent_run(env, brand_id, "h2-claim-004")
    test_ctx = make_tool_context(brand_ids=[brand_id])
    impl_calls = _impl_spy(monkeypatch)

    with pytest.raises(PermissionError):
        bind_execution_source(test_ctx, execution_source="orchestrator",
                              originating_run_id=run_id)
    derived = derive_context(test_ctx, originating_run_id=run_id)
    assert trust_level(derived) == "test", "测试上下文不得通过派生升级为生产信任"

    escalated = replace(test_ctx, execution_source="worker_user")
    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=escalated)

    _deny_result(result, keyword="测试信任标记不能用于生产来源")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_06_no_leftover_with_run_binding_call_sites():
    app_dir = Path(__file__).resolve().parents[1] / "app"
    offenders = sorted(
        str(path.relative_to(app_dir))
        for path in app_dir.rglob("*.py")
        if "with_run_binding" in path.read_text(encoding="utf-8")
    )

    assert offenders == [], f"生产代码仍残留 with_run_binding 调用: {offenders}"
    assert not hasattr(ToolExecutionContext, "with_run_binding")


def test_h2_07_worker_factory_still_binds_fencing_token(env, spies, queue_sink, caplog):
    org_id = _make_org(env, "org-h2-worker-fence")
    brand_id = _make_brand(env, org_id, "brand-h2-worker-fence")
    owner = _make_user(env, "owner-h2-worker-fence", org_id, org_role="org_admin")
    job_id = "h2-claim-005"
    run_id = _make_agent_run(env, brand_id, job_id)
    ctx = _worker_bound_ctx(owner, run_id, job_id)
    before = _snapshot()

    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)

    assert result["ok"] is True, result
    assert ctx.fencing_token == job_id
    assert ctx.execution_source == "worker_user"
    records = _audit_records(caplog)
    assert any(
        record.__dict__.get("allowed") is True
        and record.__dict__.get("fencing_token") == job_id
        and record.__dict__.get("execution_source") == "worker_user"
        for record in records
    ), records
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_08_legal_worker_claim_path_unaffected(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-h2-claim")
    brand_id = _make_brand(env, org_id, "brand-h2-claim")
    owner = _make_user(env, "owner-h2-claim", org_id, org_role="org_admin")
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    ctx_auth = AuthContext(auth_type="jwt", user_id=str(owner["user_id"]), org_id=str(org_id))
    params = queue_module._build_job_params(
        str(run_id), brand_id, ctx_auth, source="user", entity_label="test",
    )
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = params["job_id"]
        run.results = results
        db.commit()

    result = asyncio.run(queue_module.run_growth_agent({}, params))

    assert result["status"] == "ok", result
    assert len(agent_spy) == 1
    passed_run_id, passed_context = agent_spy[0]
    assert passed_run_id == str(run_id)
    assert trust_level(passed_context) == "production"
    assert passed_context.job_id == params["job_id"]
    assert passed_context.fencing_token != params["job_id"], (
        "执行期 fencing token 必须是领取后轮换的新值"
    )
    with SessionLocal() as db:
        claimed = db.get(AgentRun, run_id)
    assert passed_context.fencing_token == claimed.results.get("fencing_token")

    before = _snapshot()
    tool_result = call_tool("brand_scan", {"brand_id": str(brand_id)},
                            execution_context=passed_context)
    assert tool_result["ok"] is True, tool_result
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_09_expired_worker_context_still_rejected(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-expired")
    brand_id = _make_brand(env, org_id, "brand-h2-expired")
    owner = _make_user(env, "owner-h2-expired", org_id, org_role="org_admin")
    job_id = "h2-claim-006"
    run_id = _make_agent_run(env, brand_id, job_id)
    worker_ctx = _worker_bound_ctx(owner, run_id, job_id)
    expired = replace(worker_ctx, expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=expired)

    assert trust_level(expired) == "production"
    _deny_result(result, keyword="过期")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_10_direct_construction_and_forged_markers_still_rejected(env, spies, queue_sink,
                                                                    monkeypatch):
    org_id = _make_org(env, "org-h2-direct")
    brand_id = _make_brand(env, org_id, "brand-h2-direct")
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    direct = call_tool("brand_scan", {"brand_id": str(brand_id)},
                       execution_context=_direct_context(brand_id))
    _deny_result(direct, keyword="可信工厂")

    forged = replace(make_tool_context(brand_ids=[brand_id]), _trust=object(), _issuer=object())
    forged_result = call_tool("brand_scan", {"brand_id": str(brand_id)},
                              execution_context=forged)
    _deny_result(forged_result, keyword="可信工厂")

    t_star = tools_module.t_brand_scan({"brand_id": str(brand_id)})
    assert t_star["ok"] is False, t_star
    assert "绕过" in t_star["error"], t_star

    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_11_fencing_mismatch_rejected(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-mismatch")
    brand_id = _make_brand(env, org_id, "brand-h2-mismatch")
    owner = _make_user(env, "owner-h2-mismatch", org_id, org_role="org_admin")
    job_id = "h2-claim-007"
    run_id = _make_agent_run(env, brand_id, job_id)
    worker_ctx = _worker_bound_ctx(owner, run_id, job_id)
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = "h2-rotated-by-worker"
        run.results = results
        db.commit()
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=worker_ctx)

    _deny_result(result, keyword="fencing token 与 AgentRun 绑定不一致")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_12_all_fencing_rejections_have_no_side_effects(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-matrix")
    brand_id = _make_brand(env, org_id, "brand-h2-matrix")
    owner = _make_user(env, "owner-h2-matrix", org_id, org_role="org_admin")
    job_id = "h2-claim-008"
    run_id = _make_agent_run(env, brand_id, job_id)
    http_ctx = _http_ctx(owner, org_id)
    worker_ctx = _worker_bound_ctx(owner, run_id, job_id)
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    payload = {"brand_id": str(brand_id)}
    cases = [
        (replace(http_ctx, fencing_token="forged"), "fencing token 缺少 run 绑定"),
        (replace(worker_ctx, fencing_token="forged"), "fencing token 与 AgentRun 绑定不一致"),
        (replace(make_tool_context(brand_ids=[brand_id]), execution_source="worker_api_key"),
         "测试信任标记不能用于生产来源"),
        (_direct_context(brand_id), "可信工厂"),
    ]
    for ctx, keyword in cases:
        _deny_result(call_tool("brand_scan", payload, execution_context=ctx), keyword=keyword)

    assert impl_calls == [], "拒绝路径不得执行 IMPL"
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
