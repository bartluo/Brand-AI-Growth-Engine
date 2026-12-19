"""P1-10F：API Key 异步任务可信身份闭环专项测试（风险编号 U11）。

背景：P1-10 前置审计确认，持有合法品牌作用域的 API Key 发起异步 API 请求时，
入队参数被写成 source="user" + user_id=None，Worker 执行期无法识别该身份，
导致五类异步任务全部被拒（可用性缺陷，且不能通过关闭授权校验修复）。

本阶段建立第三种可信 source：api_key
- 入队：source 由已认证 AuthContext 推导，api_key_id 只来自 ctx.api_key_id；
- 执行：Worker 用独立 Session 重新加载 ApiKey 记录，按数据库当前状态重新授权；
- Redis 参数中的 org_id / role_code / scoped_brand_ids 等快照不得作为授权依据。

测试覆盖：
  A. T6-T9    入队参数（JWT / API Key / 伪 system / 未知 source）
  B. T10-T21  Worker 身份验证（restricted / organization_all / 撤销 / 过期 /
              scope 外 / 组织不匹配 / 实体品牌不一致 / 缺 api_key_id /
              不存在 api_key_id / 未知 brand_scope_mode / JWT 撤权回归 / system 回归）
  C. T22-T26  五类任务端到端（真实路由 + 真实 enqueue 参数 + 真实 Worker 授权）

安全约束：仅本地回环 PostgreSQL；拒绝 production；独立前缀 p1f10；
Redis 入队用 spy 隔离（不连生产队列）；业务 pipeline 全部 spy；
模块结束物理清理本阶段创建的所有用户/组织/品牌/API Key/异步实体。
"""
from __future__ import annotations

import asyncio
import importlib
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.auth.api_key_service import authenticate_db_key, create_api_key, revoke_api_key
from app.auth.password import hash_password
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    AIPlatform,
    AITestRun,
    AgentRun,
    ApiKey,
    Brand,
    ContentAsset,
    ContentTopic,
    KnowledgeDocument,
    Organization,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
    WebsiteAudit,
)
from app.worker import queue as queue_module

PREFIX = "p1f10"
PASSWORD = "P1F10@2026!Strong"

client = TestClient(app)


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-10F 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "api_keys": [], "platforms": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["brands"]:
            brand_ids = list(registry["brands"])
            db.execute(delete(KnowledgeDocument).where(
                KnowledgeDocument.brand_id.in_(brand_ids)
            ))
            db.execute(delete(WebsiteAudit).where(WebsiteAudit.brand_id.in_(brand_ids)))
            db.execute(delete(AITestRun).where(AITestRun.brand_id.in_(brand_ids)))
            db.execute(delete(ContentAsset).where(ContentAsset.brand_id.in_(brand_ids)))
            db.execute(delete(ContentTopic).where(ContentTopic.brand_id.in_(brand_ids)))
            db.execute(delete(AgentRun).where(AgentRun.brand_id.in_(brand_ids)))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(brand_ids)
            ))
            db.execute(delete(Brand).where(Brand.id.in_(brand_ids)))
        if registry["api_keys"]:
            db.execute(delete(ApiKey).where(ApiKey.id.in_(registry["api_keys"])))
        if registry["platforms"]:
            db.execute(delete(AIPlatform).where(AIPlatform.id.in_(registry["platforms"])))
        if registry["users"]:
            db.execute(delete(TeamMember).where(TeamMember.user_id.in_(registry["users"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.user_id.in_(registry["users"])
            ))
            db.execute(delete(UserOrgMember).where(
                UserOrgMember.user_id.in_(registry["users"])
            ))
            db.execute(delete(User).where(User.id.in_(registry["users"])))
        if registry["orgs"]:
            db.execute(delete(ApiKey).where(ApiKey.org_id.in_(registry["orgs"])))
            db.execute(delete(Team).where(Team.org_id.in_(registry["orgs"])))
            db.execute(delete(UserOrgMember).where(
                UserOrgMember.org_id.in_(registry["orgs"])
            ))
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        db.commit()


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    """知识文档上传使用独立临时目录，避免污染仓库。"""
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    return tmp_path


# --------------------------------------------------------------------------- #
# 队列与业务 pipeline 隔离
# --------------------------------------------------------------------------- #
class QueueSink:
    """隔离 ARQ 入队依赖：记录真实 _build_job_params 产生的任务参数。"""

    def __init__(self) -> None:
        self.jobs: list[tuple[str, dict]] = []

    async def enqueue_job(self, name: str, params: dict):
        self.jobs.append((name, params))
        # 真实 ARQ 的 job_id 全局唯一；P4-M26 起持久化到 automation_job_records
        # 带唯一约束，故 mock 也须返回唯一 ID，避免跨用例重复。
        import uuid
        return f"job-{PREFIX}-{len(self.jobs)}-{uuid.uuid4().hex[:12]}"

    async def aclose(self) -> None:
        return None


@pytest.fixture()
def queue_sink(monkeypatch) -> QueueSink:
    sink = QueueSink()

    async def _create_pool(_redis_settings):
        return sink

    monkeypatch.setattr(queue_module, "create_pool", _create_pool)
    return sink


PIPELINE_TARGETS: dict[str, tuple[str, str, bool]] = {
    # task_key: (module, function, is_async)
    "knowledge": ("app.knowledge.pipeline", "process_document", False),
    "audit": ("app.audits.pipeline", "run_audit", True),
    "ai_test": ("app.ai_visibility.pipeline", "run_ai_test", True),
    "content": ("app.content_factory.pipeline", "generate_asset_for_topic", True),
    "agent": ("app.growth.orchestrator", "run_agent", False),
}

WORKERS = {
    "knowledge": queue_module.process_document,
    "audit": queue_module.run_website_audit,
    "ai_test": queue_module.run_ai_test_task,
    "content": queue_module.generate_content_asset,
    "agent": queue_module.run_growth_agent,
}


class PipelineSpy:
    """业务 pipeline spy：授权通过才会被调用，用于证明拒绝路径无副作用。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def install(self, monkeypatch, task_key: str) -> None:
        module_name, func_name, is_async = PIPELINE_TARGETS[task_key]
        module = importlib.import_module(module_name)
        calls = self.calls

        if is_async:
            async def _spy(entity_id, *args, **kwargs):
                calls.append((task_key, str(entity_id)))
                return {"status": "ok", "pipeline": func_name}
        else:
            def _spy(entity_id, *args, **kwargs):
                calls.append((task_key, str(entity_id)))
                return {"status": "ok", "pipeline": func_name}

        monkeypatch.setattr(module, func_name, _spy)


@pytest.fixture()
def pipeline_spy(monkeypatch) -> PipelineSpy:
    spy = PipelineSpy()
    for task_key in PIPELINE_TARGETS:
        spy.install(monkeypatch, task_key)
    return spy


def _run_worker(task_key: str, params: dict) -> dict:
    return asyncio.run(WORKERS[task_key]({}, params))


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _api_key_headers(plaintext: str) -> dict:
    return {"X-API-Key": plaintext}


def _login(username: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert resp.status_code == 200, f"登录失败: {resp.status_code} {resp.text}"
    return resp.json()["access_token"]


def _register(env: dict) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@{PREFIX}.test.local",
        "password": PASSWORD,
        "full_name": uname,
        "org_name": f"{PREFIX} Org {uname}",
    })
    assert resp.status_code == 200, f"注册失败: {resp.status_code} {resp.text}"
    token = resp.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers=_auth(token))
    assert me.status_code == 200, me.text
    user_id = uuid.UUID(me.json()["user"]["id"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    assert org_id is not None
    env["users"].append(user_id)
    env["orgs"].append(org_id)
    return {"username": uname, "token": token, "user_id": user_id, "org_id": org_id}


def _make_user(env: dict, label: str) -> dict:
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
        db.commit()
        user_id = user.id
    env["users"].append(user_id)
    return {"username": uname, "user_id": user_id, "token": _login(uname)}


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


def _add_brand_role(env: dict, user_id: uuid.UUID, brand_id: uuid.UUID,
                    role_code: str = "brand_manager") -> uuid.UUID:
    with SessionLocal() as db:
        row = UserBrandPermission(
            user_id=user_id, brand_id=brand_id, role_code=role_code, granted_by=user_id,
        )
        db.add(row)
        db.commit()
        return row.id


def _remove_brand_role(permission_id: uuid.UUID) -> None:
    with SessionLocal() as db:
        row = db.get(UserBrandPermission, permission_id)
        if row is not None:
            db.delete(row)
            db.commit()


def _api_key(env: dict, org_id: uuid.UUID, created_by: uuid.UUID | None, *,
             scoped: list[uuid.UUID] | None = None,
             mode: str = "restricted",
             role_code: str = "org_admin",
             expires_at: datetime | None = None) -> tuple[uuid.UUID, str]:
    with SessionLocal() as db:
        record, plaintext = create_api_key(
            db,
            name=f"{PREFIX}-key-{uuid.uuid4().hex[:10]}",
            org_id=org_id,
            created_by=created_by,
            role_code=role_code,
            scoped_brand_ids=scoped,
            brand_scope_mode=mode,
            expires_at=expires_at,
        )
        key_id = record.id
    env["api_keys"].append(key_id)
    return key_id, plaintext


def _revoke(key_id: uuid.UUID) -> None:
    with SessionLocal() as db:
        assert revoke_api_key(db, key_id) is True


def _expire(key_id: uuid.UUID) -> None:
    with SessionLocal() as db:
        record = db.get(ApiKey, key_id)
        assert record is not None
        record.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()


def _set_scope_mode(key_id: uuid.UUID, mode: str) -> None:
    with SessionLocal() as db:
        record = db.get(ApiKey, key_id)
        assert record is not None
        record.brand_scope_mode = mode
        db.commit()


def _ensure_platform(env: dict, code: str = "manual-chatgpt") -> uuid.UUID:
    with SessionLocal() as db:
        row = db.execute(select(AIPlatform).where(AIPlatform.code == code)).scalar_one_or_none()
        if row is not None:
            return row.id
        platform = AIPlatform(
            code=code,
            name=f"{PREFIX} {code}",
            vendor="p1f10",
            adapter_key="manual-input",
            status="active",
        )
        db.add(platform)
        db.commit()
        platform_id = platform.id
    env["platforms"].append(platform_id)
    return platform_id


def _make_document(brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        doc = KnowledgeDocument(
            brand_id=brand_id,
            title=f"{PREFIX} doc {uuid.uuid4().hex[:8]}",
            doc_type="markdown",
            source_uri=f"/tmp/{PREFIX}-{uuid.uuid4().hex}.md",
            source_type="upload",
            content_hash="",
            status="pending",
            meta={},
        )
        db.add(doc)
        db.commit()
        return doc.id


def _make_audit(brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        audit = WebsiteAudit(
            brand_id=brand_id,
            target_url=f"https://{PREFIX}-{uuid.uuid4().hex[:8]}.example.com/",
            root_domain=f"{PREFIX}-{uuid.uuid4().hex[:8]}.example.com",
            status="queued",
        )
        db.add(audit)
        db.commit()
        return audit.id


def _make_ai_run(env: dict, brand_id: uuid.UUID) -> uuid.UUID:
    platform_id = _ensure_platform(env)
    with SessionLocal() as db:
        run = AITestRun(
            brand_id=brand_id,
            platform_id=platform_id,
            test_type="visibility",
            trigger_type="manual",
            status="queued",
            config={},
            metrics={},
        )
        db.add(run)
        db.commit()
        return run.id


def _make_topic(brand_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        topic = ContentTopic(
            brand_id=brand_id,
            title=f"{PREFIX} topic {label} {uuid.uuid4().hex[:6]}",
            content_type="blog",
            target_audience="p1f10 audience",
            target_question="p1f10 question",
            search_intent="informational",
            keywords=[],
            outline=[],
            expected_effect="p1f10",
            status="planned",
        )
        db.add(topic)
        db.commit()
        return topic.id


def _make_asset(brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        asset = ContentAsset(
            brand_id=brand_id,
            title=f"{PREFIX} asset {uuid.uuid4().hex[:6]}",
            content_type="blog",
            status="draft",
            generation_meta={"status": "queued"},
        )
        db.add(asset)
        db.commit()
        return asset.id


def _make_agent_run(brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        run = AgentRun(
            brand_id=brand_id,
            mode="GROWTH",
            goal=f"{PREFIX} goal {uuid.uuid4().hex[:6]}",
            status="queued",
        )
        db.add(run)
        db.commit()
        return run.id


ENTITY_FACTORY = {
    "knowledge": lambda env, brand_id: _make_document(brand_id),
    "audit": lambda env, brand_id: _make_audit(brand_id),
    "ai_test": lambda env, brand_id: _make_ai_run(env, brand_id),
    "content": lambda env, brand_id: _make_asset(brand_id),
    "agent": lambda env, brand_id: _make_agent_run(brand_id),
}


# --------------------------------------------------------------------------- #
# 路由入队与 Worker 参数构造
# --------------------------------------------------------------------------- #
def _entity_id_from(resp) -> str:
    return str(resp.json()["id"])


def _enqueue_via_route(task_key: str, plaintext: str, env: dict,
                       brand_id: uuid.UUID) -> str:
    """通过真实 API 路由 + 真实 API Key 认证触发异步任务，返回实体 id。"""
    headers = _api_key_headers(plaintext)
    if task_key == "knowledge":
        resp = client.post(
            "/api/v1/knowledge/documents",
            data={"brand_id": str(brand_id)},
            files={"file": ("p1f10.md", b"# P1-10F document\n", "text/markdown")},
            headers=headers,
        )
    elif task_key == "audit":
        resp = client.post(
            "/api/v1/website-audits",
            json={"brand_id": str(brand_id), "target_url": "https://93.184.216.34/"},
            headers=headers,
        )
    elif task_key == "ai_test":
        _ensure_platform(env)
        resp = client.post(
            "/api/v1/ai-tests/runs",
            json={"brand_id": str(brand_id), "platform_code": "manual-chatgpt"},
            headers=headers,
        )
    elif task_key == "content":
        topic_id = _make_topic(brand_id, task_key)
        resp = client.post(
            "/api/v1/content/assets/generate",
            json={"topic_id": str(topic_id)},
            headers=headers,
        )
    elif task_key == "agent":
        resp = client.post(
            "/api/v1/growth/runs",
            json={"brand_id": str(brand_id), "mode": "GROWTH",
                  "goal": "p1f10 增长目标校验"},
            headers=headers,
        )
    else:  # pragma: no cover
        raise AssertionError(f"未知 task_key={task_key}")

    assert resp.status_code == 202, (
        f"[{task_key}] API Key 合法异步请求未被接受: {resp.status_code} {resp.text}"
    )
    return _entity_id_from(resp)


_MISSING = object()


def _job_payload(task_key: str, entity_id: str, brand_id: uuid.UUID, *,
                 source: str = "api_key",
                 api_key_id=_MISSING) -> dict:
    """构造 Worker 任务参数（模拟队列内容，用于拒绝路径验证）。"""
    params = {
        "entity_id": str(entity_id),
        "brand_id": str(brand_id),
        "source": source,
        "enqueued_at": datetime.utcnow().isoformat(),
    }
    if api_key_id is not _MISSING:
        params["api_key_id"] = api_key_id
    if source == "user":
        params["user_id"] = None
    return params


def _assert_rejected(task_key: str, params: dict, spy: PipelineSpy, label: str) -> dict:
    before = len(spy.calls)
    result = _run_worker(task_key, params)
    assert result.get("status") == "rejected", f"[{label}] Worker 未拒绝: {result}"
    assert len(spy.calls) == before, f"[{label}] 拒绝路径仍调用了业务 pipeline"
    return result


# =========================================================================== #
# A. 入队参数
# =========================================================================== #
def test_t6_jwt_enqueue_keeps_user_identity(env, queue_sink) -> None:
    """T6：JWT 入队保持 source=user + 真实 user_id，不产生 api_key 身份。"""
    user = _register(env)
    brand = _make_brand(env, user["org_id"], "t6")
    _add_brand_role(env, user["user_id"], brand, "brand_manager")

    resp = client.post(
        "/api/v1/knowledge/documents",
        data={"brand_id": str(brand)},
        files={"file": ("p1f10.md", b"# JWT\n", "text/markdown")},
        headers=_auth(user["token"]),
    )
    assert resp.status_code == 202, f"T6 JWT 入队失败: {resp.status_code} {resp.text}"
    assert len(queue_sink.jobs) == 1
    job_name, params = queue_sink.jobs[0]
    assert job_name == "process_document"
    assert params["source"] == "user"
    assert params["user_id"] == str(user["user_id"])
    assert params["brand_id"] == str(brand)
    assert not params.get("api_key_id"), "T6 JWT 入队出现 api_key_id 身份冒充"


def test_t7_api_key_enqueue_carries_db_key_id(env, queue_sink) -> None:
    """T7：API Key 入队携带数据库 Key ID，且不含任何明文/Hash 凭据。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t7")
    key_id, plaintext = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand])

    entity_id = _enqueue_via_route("content", plaintext, env, brand)

    assert len(queue_sink.jobs) == 1
    job_name, params = queue_sink.jobs[0]
    assert job_name == "generate_content_asset"
    assert params["source"] == "api_key", f"T7 入队 source 错误: {params['source']}"
    assert params["api_key_id"] == str(key_id), "T7 api_key_id 与数据库记录不一致"
    assert params["entity_id"] == entity_id
    assert params["brand_id"] == str(brand)
    serialized = json.dumps(params, ensure_ascii=False)
    assert plaintext not in serialized, "T7 队列参数泄漏明文 API Key"
    with SessionLocal() as db:
        key_hash = db.get(ApiKey, key_id).key_hash
    assert key_hash not in serialized, "T7 队列参数泄漏 Key Hash"
    assert "secret" not in serialized.lower() and "password" not in serialized.lower()


def test_t8_api_key_cannot_enqueue_system_source(env, queue_sink) -> None:
    """T8：API Key 不得通过调用参数把自己伪装成 system。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t8")
    key_id, plaintext = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand])
    doc_id = _make_document(brand)

    ctx = authenticate_db_key(plaintext)
    assert ctx is not None and ctx.auth_type == "api_key" and ctx.api_key_id == key_id

    with pytest.raises(PermissionError):
        asyncio.run(queue_module.enqueue_document_processing(
            str(doc_id), brand_id=brand, ctx=ctx, source="system",
        ))

    assert queue_sink.jobs == [], "T8 API Key 冒充 system 仍产生了入队参数"

    # 反证：同一 Key 走正常路径只能得到 source=api_key，不存在任何 system 入队参数
    await_ok = asyncio.run(queue_module.enqueue_document_processing(
        str(doc_id), brand_id=brand, ctx=ctx,
    ))
    assert await_ok is None
    assert len(queue_sink.jobs) == 1
    assert queue_sink.jobs[0][1]["source"] == "api_key"


def test_t9_unknown_source_rejected(env, queue_sink) -> None:
    """T9：未知 source 在入队与 Worker 两处都必须拒绝。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t9")
    _, plaintext = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand])
    doc_id = _make_document(brand)
    ctx = authenticate_db_key(plaintext)
    assert ctx is not None

    with pytest.raises(PermissionError):
        asyncio.run(queue_module.enqueue_document_processing(
            str(doc_id), brand_id=brand, ctx=ctx, source="batch",
        ))
    assert queue_sink.jobs == [], "T9 未知 source 仍产生入队参数"

    result = _run_worker("knowledge", _job_payload(
        "knowledge", str(doc_id), brand, source="batch",
    ))
    assert result.get("status") == "rejected", f"T9 Worker 未拒绝未知 source: {result}"


# =========================================================================== #
# B. Worker API Key 身份验证
# =========================================================================== #
def test_t10_restricted_key_worker_authorized(env, queue_sink, pipeline_spy) -> None:
    """T10：restricted Key 且目标品牌在作用域内 → Worker 认证通过并执行 pipeline。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t10")
    key_id, plaintext = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand])

    entity_id = _enqueue_via_route("content", plaintext, env, brand)
    _, params = queue_sink.jobs[0]

    result = _run_worker("content", params)
    assert result.get("status") == "ok", f"T10 合法 restricted Key 被拒: {result}"
    assert pipeline_spy.calls == [("content", entity_id)]
    with SessionLocal() as db:
        assert db.get(ApiKey, key_id) is not None


def test_t11_organization_all_key_worker_authorized(env, queue_sink, pipeline_spy) -> None:
    """T11：organization_all Key 且 Brand 属于同一组织 → Worker 认证通过。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t11")
    _, plaintext = _api_key(env, owner["org_id"], owner["user_id"], mode="organization_all")

    entity_id = _enqueue_via_route("content", plaintext, env, brand)
    _, params = queue_sink.jobs[0]

    result = _run_worker("content", params)
    assert result.get("status") == "ok", f"T11 organization_all Key 被拒: {result}"
    assert pipeline_spy.calls == [("content", entity_id)]


def test_t12_revoked_after_enqueue_rejected(env, queue_sink, pipeline_spy) -> None:
    """T12：已入队任务在 Key 撤销后必须被拒绝，且不调用 pipeline。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t12")
    key_id, plaintext = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand])

    _enqueue_via_route("content", plaintext, env, brand)
    _, params = queue_sink.jobs[0]

    _revoke(key_id)
    _assert_rejected("content", params, pipeline_spy, "T12 撤销后")


def test_t13_expired_after_enqueue_rejected(env, queue_sink, pipeline_spy) -> None:
    """T13：已入队任务在 Key 过期后必须被拒绝，且不调用 pipeline。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t13")
    key_id, plaintext = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand])

    _enqueue_via_route("content", plaintext, env, brand)
    _, params = queue_sink.jobs[0]

    _expire(key_id)
    _assert_rejected("content", params, pipeline_spy, "T13 过期后")


def test_t14_brand_out_of_scope_rejected(env, queue_sink, pipeline_spy) -> None:
    """T14：Key 仅授权 Brand A，Worker 执行 Brand B 任务必须拒绝。"""
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t14-a")
    brand_b = _make_brand(env, owner["org_id"], "t14-b")
    key_id, _ = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand_a])
    entity_b = _make_asset(brand_b)

    _assert_rejected("content", _job_payload(
        "content", str(entity_b), brand_b, api_key_id=str(key_id),
    ), pipeline_spy, "T14 作用域外品牌")


def test_t15_org_mismatch_rejected(env, queue_sink, pipeline_spy) -> None:
    """T15：organization_all Key 的组织与目标 Brand 的真实组织不一致 → 拒绝。"""
    owner = _register(env)
    other = _register(env)
    brand_other = _make_brand(env, other["org_id"], "t15-other")
    key_id, _ = _api_key(env, owner["org_id"], owner["user_id"], mode="organization_all")
    entity_other = _make_asset(brand_other)

    _assert_rejected("content", _job_payload(
        "content", str(entity_other), brand_other, api_key_id=str(key_id),
    ), pipeline_spy, "T15 跨组织")


def test_t16_entity_brand_mismatch_rejected(env, queue_sink, pipeline_spy) -> None:
    """T16：数据库实体属于 Brand B，任务参数声明 Brand A → 拒绝。"""
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t16-a")
    brand_b = _make_brand(env, owner["org_id"], "t16-b")
    key_id, _ = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand_a, brand_b])
    entity_b = _make_asset(brand_b)

    _assert_rejected("content", _job_payload(
        "content", str(entity_b), brand_a, api_key_id=str(key_id),
    ), pipeline_spy, "T16 实体品牌不一致")


def test_t17_missing_api_key_id_rejected(env, queue_sink, pipeline_spy) -> None:
    """T17：source=api_key 但缺少 api_key_id → 拒绝，且不得降级为 user/system。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t17")
    entity_id = _make_asset(brand)

    _assert_rejected("content", _job_payload(
        "content", str(entity_id), brand,
    ), pipeline_spy, "T17 缺少 api_key_id")


def test_t18_nonexistent_api_key_id_rejected(env, queue_sink, pipeline_spy) -> None:
    """T18：不存在的 api_key_id → 拒绝。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t18")
    entity_id = _make_asset(brand)

    _assert_rejected("content", _job_payload(
        "content", str(entity_id), brand, api_key_id=str(uuid.uuid4()),
    ), pipeline_spy, "T18 不存在 api_key_id")


def test_t19_unknown_scope_mode_rejected(env, queue_sink, pipeline_spy) -> None:
    """T19：数据库记录出现未知 brand_scope_mode → 拒绝（fail-closed）。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t19")
    key_id, _ = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand])
    entity_id = _make_asset(brand)
    _set_scope_mode(key_id, "legacy_all")

    _assert_rejected("content", _job_payload(
        "content", str(entity_id), brand, api_key_id=str(key_id),
    ), pipeline_spy, "T19 未知 scope mode")


def test_t20_jwt_revoked_brand_access_rejected(env, queue_sink, pipeline_spy) -> None:
    """T20：JWT 路径回归 —— 品牌权限撤销后 Worker 仍必须拒绝。"""
    user = _make_user(env, "t20")
    org_id = _make_org(env, "t20")
    brand = _make_brand(env, org_id, "t20")
    permission_id = _add_brand_role(env, user["user_id"], brand, "brand_manager")

    resp = client.post(
        "/api/v1/knowledge/documents",
        data={"brand_id": str(brand)},
        files={"file": ("p1f10.md", b"# T20\n", "text/markdown")},
        headers=_auth(user["token"]),
    )
    assert resp.status_code == 202, f"T20 JWT 入队失败: {resp.status_code} {resp.text}"
    _, params = queue_sink.jobs[0]
    assert params["source"] == "user"

    result = _run_worker("knowledge", params)
    assert result.get("status") == "ok", f"T20 撤权前 Worker 应可执行: {result}"
    assert len(pipeline_spy.calls) == 1

    _remove_brand_role(permission_id)
    _assert_rejected("knowledge", params, pipeline_spy, "T20 品牌权限撤销后")


def test_t21_system_path_regression(env, queue_sink, pipeline_spy) -> None:
    """T21：system 路径保持原行为；实体品牌不一致仍拒绝；未知 source 不当作 system。"""
    owner = _register(env)
    brand_a = _make_brand(env, owner["org_id"], "t21-a")
    brand_b = _make_brand(env, owner["org_id"], "t21-b")

    # 1) 既有可信 system 入队方式（ctx=None + 显式 brand_id）仍可入队
    doc_id = _make_document(brand_a)
    asyncio.run(queue_module.enqueue_document_processing(
        str(doc_id), brand_id=brand_a, ctx=None, source="system",
    ))
    assert len(queue_sink.jobs) == 1
    job_name, params = queue_sink.jobs[0]
    assert job_name == "process_document"
    assert params["source"] == "system"

    # 2) 实体 brand 一致 → 执行
    result = _run_worker("knowledge", params)
    assert result.get("status") == "ok", f"T21 system 任务被误伤: {result}"
    assert pipeline_spy.calls == [("knowledge", str(doc_id))]

    # 3) 实体 brand 不一致 → 拒绝
    mismatched = dict(params)
    mismatched["brand_id"] = str(brand_b)
    _assert_rejected("knowledge", mismatched, pipeline_spy, "T21 system 实体不一致")

    # 4) 未知 source 不得被当作 system
    unknown = dict(params)
    unknown["source"] = "cron"
    _assert_rejected("knowledge", unknown, pipeline_spy, "T21 未知 source")


# =========================================================================== #
# C. 五类任务端到端
# =========================================================================== #
def _api_key_task_e2e(task_key: str, env, queue_sink, pipeline_spy) -> None:
    """单类任务完整链路：真实路由入队 → 真实 Worker 授权 → 拒绝矩阵。"""
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], f"{task_key}-main")
    key_id, plaintext = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand])

    # 1) 合法 API Key 请求：入队成功
    entity_id = _enqueue_via_route(task_key, plaintext, env, brand)
    assert len(queue_sink.jobs) == 1, f"[{task_key}] 未产生入队任务"
    job_name, params = queue_sink.jobs[0]
    assert job_name == WORKERS[task_key].__name__, (
        f"[{task_key}] 任务名不符: {job_name}"
    )
    assert params["source"] == "api_key"
    assert params["api_key_id"] == str(key_id)
    assert params["brand_id"] == str(brand)
    assert params["entity_id"] == entity_id
    assert plaintext not in json.dumps(params, ensure_ascii=False)

    # 2) Worker 合法执行：pipeline 被调用一次
    result = _run_worker(task_key, params)
    assert result.get("status") == "ok", f"[{task_key}] 合法任务被拒: {result}"
    assert pipeline_spy.calls == [(task_key, entity_id)], (
        f"[{task_key}] pipeline 调用异常: {pipeline_spy.calls}"
    )

    # 3) 撤销后执行 → 拒绝
    _revoke(key_id)
    _assert_rejected(task_key, params, pipeline_spy, f"[{task_key}] 撤销后")

    # 4) 过期后执行 → 拒绝
    key2, plaintext2 = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand])
    entity2 = _enqueue_via_route(task_key, plaintext2, env, brand)
    assert len(queue_sink.jobs) == 2
    _, params2 = queue_sink.jobs[1]
    assert params2["api_key_id"] == str(key2)
    _expire(key2)
    _assert_rejected(task_key, params2, pipeline_spy, f"[{task_key}] 过期后")

    # 5) 作用域外品牌 → 拒绝
    key3, _ = _api_key(env, owner["org_id"], owner["user_id"], scoped=[brand])
    brand_out = _make_brand(env, owner["org_id"], f"{task_key}-out")
    entity_out = ENTITY_FACTORY[task_key](env, brand_out)
    _assert_rejected(task_key, _job_payload(
        task_key, str(entity_out), brand_out, api_key_id=str(key3),
    ), pipeline_spy, f"[{task_key}] 作用域外")

    # 6) 实体品牌与任务 brand_id 不一致 → 拒绝
    entity_wrong = ENTITY_FACTORY[task_key](env, brand_out)
    _assert_rejected(task_key, _job_payload(
        task_key, str(entity_wrong), brand, api_key_id=str(key3),
    ), pipeline_spy, f"[{task_key}] 实体品牌不一致")

    # 7) 缺失 api_key_id → 拒绝
    _assert_rejected(task_key, _job_payload(
        task_key, str(entity2), brand,
    ), pipeline_spy, f"[{task_key}] 缺少 api_key_id")


def test_t22_knowledge_document_api_key_end_to_end(env, queue_sink, pipeline_spy) -> None:
    """T22：知识文档处理 API Key 端到端。"""
    _api_key_task_e2e("knowledge", env, queue_sink, pipeline_spy)


def test_t23_website_audit_api_key_end_to_end(env, queue_sink, pipeline_spy) -> None:
    """T23：官网审计 API Key 端到端。"""
    _api_key_task_e2e("audit", env, queue_sink, pipeline_spy)


def test_t24_ai_visibility_test_api_key_end_to_end(env, queue_sink, pipeline_spy) -> None:
    """T24：AI 可见性测试 API Key 端到端。"""
    _api_key_task_e2e("ai_test", env, queue_sink, pipeline_spy)


def test_t25_content_generation_api_key_end_to_end(env, queue_sink, pipeline_spy) -> None:
    """T25：内容生成 API Key 端到端。"""
    _api_key_task_e2e("content", env, queue_sink, pipeline_spy)


def test_t26_growth_agent_api_key_end_to_end(env, queue_sink, pipeline_spy) -> None:
    """T26：增长 Agent 运行 API Key 端到端。"""
    _api_key_task_e2e("agent", env, queue_sink, pipeline_spy)
