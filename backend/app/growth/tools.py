"""主控 Agent 统一工具接口。

关键约束：工具只调用各模块已实现的 service/管道或通过内部 HTTP，
**不允许**绕过模块接口直接写业务表（Agent 自身的 run/task/log 表除外）。
每个工具返回统一结构：{ok, tool, data, error}。
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Callable

from sqlalchemy import select

from app.auth.tool_authorization import authorize_tool
from app.auth.tool_context import ToolExecutionContext
from app.auth import invocation_lease
from app.audits.pipeline import run_audit
from app.ai_visibility.pipeline import run_ai_test
from app.authority.checker import check_source
from app.content_factory.pipeline import generate_asset_for_topic
from app.db.session import SessionLocal
from app.models import (
    AITestRun,
    AIPlatform,
    ApprovalRequest,
    BrandFact,
    AuthoritySource,
    Brand,
    ContentAsset,
    ContentTopic,
    Competitor,
    GrowthDiagnosis,
    GrowthStrategy,
    GrowthTask,
    KnowledgeChunk,
    KnowledgeDocument,
    QueryQuestion,
    WebsiteAudit,
)


@dataclass
class ToolSpec:
    name: str
    description: str
    required: tuple[str, ...]
    side_effect: str  # read / write / external
    requires_approval: bool = False


TOOL_SPECS: dict[str, ToolSpec] = {
    "brand_init": ToolSpec("brand_init", "初始化品牌档案与默认结构", ("brand_id",), "write"),
    "brand_scan": ToolSpec("brand_scan", "盘点品牌资产完整度", ("brand_id",), "read"),
    "website_audit": ToolSpec("website_audit", "触发官网技术诊断", ("brand_id", "target_url"), "write"),
    "knowledge_search": ToolSpec("knowledge_search", "检索品牌知识库", ("brand_id", "query"), "read"),
    "content_generate": ToolSpec("content_generate", "基于选题生成 GEO 内容", ("brand_id", "topic_id"), "write"),
    "content_validate": ToolSpec("content_validate", "重新事实核验与评分", ("brand_id", "asset_id"), "read"),
    "authority_scan": ToolSpec("authority_scan", "检查单个公开信源", ("brand_id", "source_id"), "external", True),
    "ai_test_run": ToolSpec("ai_test_run", "触发 AI 可见性测试", ("brand_id", "platform_code"), "external"),
    "competitor_scan": ToolSpec("competitor_scan", "盘点竞品并计算对比", ("brand_id",), "read"),
    "growth_plan": ToolSpec("growth_plan", "根据最新信号生成增长任务", ("brand_id",), "write"),
    "task_execute": ToolSpec("task_execute", "执行单个增长任务（外部影响需审批）",
                             ("brand_id", "task_id"), "external", True),
    "growth_report": ToolSpec("growth_report", "汇总跨模块增长报告", ("brand_id",), "read"),
    # —— M13 新增工具 ——
    "growth_diagnose": ToolSpec("growth_diagnose", "品牌增长诊断（12 类问题 + 8 类机会）",
                                ("brand_id",), "read"),
    "growth_strategies": ToolSpec("growth_strategies", "基于诊断生成 8 类优化策略",
                                  ("brand_id",), "write"),
    "growth_plan_create": ToolSpec("growth_plan_create", "创建 7/30/90 天增长计划",
                                    ("brand_id", "horizon"), "write"),
    "growth_retest": ToolSpec("growth_retest", "执行复测（before/after 对比）",
                               ("retest_id",), "read"),
    "growth_cockpit": ToolSpec("growth_cockpit", "增长驾驶舱快照",
                                ("brand_id",), "read"),
}


def _ok(tool: str, data: Any) -> dict:
    return {"ok": True, "tool": tool, "data": data, "error": None}


def _fail(tool: str, message: str) -> dict:
    return {"ok": False, "tool": tool, "data": None, "error": message}


def _validate(tool: str, payload: dict) -> str | None:
    spec = TOOL_SPECS[tool]
    missing = [key for key in spec.required if not payload.get(key)]
    if missing:
        return f"缺少必填参数: {', '.join(missing)}"
    return None


def _parse_uuid(value: Any, label: str, entity_label: str) -> uuid.UUID | None:
    """把 payload 中的字符串解析为 UUID；非法格式返回 None（调用方返回 _fail）。"""
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        logger = logging.getLogger("agent.tools")
        logger.warning("[%s] %s 非法 UUID: %r", label, entity_label, value)
        return None


def _verify_resource_brand(resource_brand_id: uuid.UUID | None,
                           expected_brand_id: uuid.UUID | None,
                           entity_label: str, tool: str) -> str | None:
    """比较资源真实 brand_id 与 payload.brand_id；不一致返回 _fail 消息。

    调用方须保证两个值都是 UUID 对象（调用前用 _parse_uuid 归一）。
    """
    if resource_brand_id is None or expected_brand_id is None:
        # 资源已不存在/brand_id 未提供 —— 不存在错误在调用方处理；此处不吞
        return None
    if resource_brand_id != expected_brand_id:
        return (f"{entity_label} 所属品牌与 payload.brand_id 不匹配："
                f"资源品牌 {resource_brand_id} != 目标品牌 {expected_brand_id}")
    return None


# ---------- 各工具实现（只调用模块公开能力） ----------

def t_brand_init(payload: dict) -> dict:
    with SessionLocal() as db:
        brand = db.get(Brand, uuid.UUID(payload["brand_id"]))
        if not brand:
            return _fail("brand_init", "品牌不存在")
        question_count = db.execute(
            select(QueryQuestion).where(QueryQuestion.brand_id == brand.id)
        ).scalars().all()
        return _ok("brand_init", {
            "brand": brand.name,
            "has_website": bool(brand.website_url),
            "question_count": len(question_count),
            "next_action": "补齐官网/产品/事实，或执行 brand_scan",
        })


def t_brand_scan(payload: dict) -> dict:
    with SessionLocal() as db:
        brand = db.get(Brand, uuid.UUID(payload["brand_id"]))
        gaps = []
        if not brand.website_url:
            gaps.append("缺少官网 URL")
        if not brand.industry:
            gaps.append("缺少行业")
        facts = db.execute(
            select(BrandFact).where(BrandFact.brand_id == brand.id)
        ).scalars().all()
        docs = db.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.brand_id == brand.id, KnowledgeDocument.status == "ready"
            )).scalars().all()
        if not facts:
            gaps.append("品牌事实库为空")
        if not docs:
            gaps.append("没有已就绪知识文档")
        return _ok("brand_scan", {
            "facts": len(facts), "ready_docs": len(docs), "gaps": gaps,
            "completeness": round(max(0, 1 - len(gaps) / 4), 2),
        })


def t_website_audit(payload: dict) -> dict:
    with SessionLocal() as db:
        audit = WebsiteAudit(
            brand_id=uuid.UUID(payload["brand_id"]),
            target_url=payload["target_url"],
            root_domain=payload["target_url"].split("/")[2],
            max_depth=payload.get("max_depth", 1),
            max_pages=payload.get("max_pages", 10),
            status="queued",
        )
        db.add(audit)
        db.commit()
        audit_id = str(audit.id)
    result = run_audit(audit_id)  # 调用 M04 模块管道
    return _ok("website_audit", result)


def t_knowledge_search(payload: dict) -> dict:
    from app.adapters.embedding import get_embedding_adapter

    vector = get_embedding_adapter().embed_texts([payload["query"]])[0]
    with SessionLocal() as db:
        distance = KnowledgeChunk.embedding.cosine_distance(vector).label("d")
        rows = db.execute(
            select(KnowledgeChunk, KnowledgeDocument, distance)
            .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
            .where(KnowledgeChunk.brand_id == uuid.UUID(payload["brand_id"]),
                   KnowledgeDocument.status == "ready")
            .order_by(distance).limit(payload.get("top_k", 5))
        ).all()
    return _ok("knowledge_search", [
        {"document": d.title, "chunk": c.chunk_index, "similarity": round(1 - float(dist), 4),
         "content": c.content[:300]}
        for c, d, dist in rows
    ])


def t_content_generate(payload: dict) -> dict:
    # —— P1-10D-R2：先归一并校验两个 UUID，再查真实资源、再断言资源品牌一致性 ——
    brand_uuid = _parse_uuid(payload.get("brand_id"), "content_generate", "payload.brand_id")
    if brand_uuid is None:
        return _fail("content_generate", "brand_id 非法")
    topic_uuid = _parse_uuid(payload.get("topic_id"), "content_generate", "payload.topic_id")
    if topic_uuid is None:
        return _fail("content_generate", "topic_id 非法")

    with SessionLocal() as db:
        topic = db.get(ContentTopic, topic_uuid)
        if not topic:
            return _fail("content_generate", "选题不存在")
        # —— 资源级品牌断言：必须先于任何写入（db.add/commit）与外部调用 ——
        mismatch = _verify_resource_brand(
            topic.brand_id, brand_uuid, "ContentTopic", "content_generate"
        )
        if mismatch:
            return _fail("content_generate", mismatch)
        asset = ContentAsset(
            brand_id=topic.brand_id, topic_id=topic.id, product_id=topic.product_id,
            title=topic.title, content_type=topic.content_type,
            target_audience=topic.target_audience, target_question=topic.target_question,
            keywords=topic.keywords, outline=topic.outline, status="draft",
            generation_meta={"status": "queued", "triggered_by": "agent"},
        )
        db.add(asset)
        db.commit()
        asset_id = str(asset.id)
    result = asyncio.run(generate_asset_for_topic(asset_id))
    return _ok("content_generate", result)


def t_content_validate(payload: dict) -> dict:
    from app.content_factory.pipeline import evaluate_asset

    brand_uuid = _parse_uuid(payload.get("brand_id"), "content_validate", "payload.brand_id")
    asset_uuid = _parse_uuid(payload.get("asset_id"), "content_validate", "payload.asset_id")
    if asset_uuid is None:
        return _fail("content_validate", "asset_id 非法")
    if brand_uuid is None:
        return _fail("content_validate", "brand_id 非法")

    with SessionLocal() as db:
        asset = db.get(ContentAsset, asset_uuid)
        if not asset:
            return _fail("content_validate", "内容不存在")
        # —— P1-10B 新增：资源级品牌断言 ——
        mismatch = _verify_resource_brand(asset.brand_id, brand_uuid,
                                          "ContentAsset", "content_validate")
        if mismatch:
            return _fail("content_validate", mismatch)

        sources = asset.generation_meta.get("sources", [])
        existing = db.execute(select(ContentAsset.body).where(
            ContentAsset.brand_id == asset.brand_id, ContentAsset.id != asset.id)).scalars().all()
    fact_report, scores = evaluate_asset(asset, sources, list(existing))
    return _ok("content_validate", {"fact_check": fact_report, "scores": scores})


def t_authority_scan(payload: dict) -> dict:
    return _ok("authority_scan", check_source(payload["source_id"]))


def t_ai_test_run(payload: dict) -> dict:
    with SessionLocal() as db:
        platform = db.execute(
            select(AIPlatform).where(AIPlatform.code == payload["platform_code"])
        ).scalar_one()
        run = AITestRun(
            brand_id=uuid.UUID(payload["brand_id"]), platform_id=platform.id,
            language=payload.get("language", "zh-CN"),
            web_search=payload.get("web_search", False),
            config={"question_limit": payload.get("question_limit", 5),
                    "triggered_by": "agent"},
        )
        db.add(run)
        db.commit()
        run_id = str(run.id)
    return _ok("ai_test_run", asyncio.run(run_ai_test(run_id)))


def t_competitor_scan(payload: dict) -> dict:
    from app.competitor.compare import compare_competitors

    return _ok("competitor_scan", compare_competitors(payload["brand_id"]))


def t_growth_plan(payload: dict) -> dict:
    from app.growth.signals import generate_growth_tasks

    return _ok("growth_plan", generate_growth_tasks(payload["brand_id"]))


def t_task_execute(payload: dict, execution_context: ToolExecutionContext | None = None) -> dict:
    from app.growth.executor import execute_task

    if execution_context is None:
        return _fail("task_execute", "缺少可信执行上下文")
    brand_uuid = _parse_uuid(payload.get("brand_id"), "task_execute", "payload.brand_id")
    task_uuid = _parse_uuid(payload.get("task_id"), "task_execute", "payload.task_id")
    if task_uuid is None:
        return _fail("task_execute", "task_id 非法")
    if brand_uuid is None:
        return _fail("task_execute", "brand_id 非法")

    # —— P1-10B 新增：资源级品牌断言（先于 executor 任何审批/状态操作）——
    with SessionLocal() as db:
        task = db.get(GrowthTask, task_uuid)
        if not task:
            return _fail("task_execute", "任务不存在")
        mismatch = _verify_resource_brand(task.brand_id, brand_uuid,
                                          "GrowthTask", "task_execute")
        if mismatch:
            return _fail("task_execute", mismatch)

    # approved 只能由统一授权门确认真实审批后传入，payload.approved 不具备可信性。
    return _ok("task_execute",
               execute_task(str(task_uuid), approved=True,
                            expected_brand_id=brand_uuid,
                            execution_context=execution_context))


def t_growth_report(payload: dict) -> dict:
    from app.growth.report import build_growth_report

    return _ok("growth_report", build_growth_report(payload["brand_id"]))


# —— M13 新增工具 ——

def t_growth_diagnose(payload: dict) -> dict:
    from app.growth.diagnoser import run_diagnosis
    result = run_diagnosis(str(payload["brand_id"]), persist=True, trigger="agent")
    return _ok("growth_diagnose", result)


def t_growth_strategies(payload: dict) -> dict:
    from app.growth.diagnoser import run_diagnosis
    from app.growth.strategy_generator import generate_strategies

    brand_uuid = _parse_uuid(payload.get("brand_id"), "growth_strategies", "payload.brand_id")
    if brand_uuid is None:
        return _fail("growth_strategies", "brand_id 非法")
    brand_id_str = str(brand_uuid)

    diagnosis_id = payload.get("diagnosis_id")
    if not diagnosis_id:
        # 无 diagnosis_id → 内部 run_diagnosis，run_diagnosis 本身以 brand_id 入参，
        # 生成的 GrowthDiagnosis.brand_id 自然是目标品牌；此路径不读外部 diagnosis，安全
        diag = run_diagnosis(brand_id_str, persist=True, trigger="agent_strategies")
        problems, opportunities = diag["problems"], diag["opportunities"]
        diagnosis_id = diag.get("diagnosis_id")
    else:
        # —— P1-10B 新增：先查真实 GrowthDiagnosis，再做品牌断言 ——
        diag_uuid = _parse_uuid(diagnosis_id, "growth_strategies", "payload.diagnosis_id")
        if diag_uuid is None:
            return _fail("growth_strategies", "diagnosis_id 非法")
        with SessionLocal() as db:
            d = db.get(GrowthDiagnosis, diag_uuid)
            if not d:
                return _fail("growth_strategies", f"诊断不存在: {diagnosis_id}")
            mismatch = _verify_resource_brand(d.brand_id, brand_uuid,
                                               "GrowthDiagnosis", "growth_strategies")
            if mismatch:
                return _fail("growth_strategies", mismatch)
            problems, opportunities = d.problems or [], d.opportunities or []

    drafts = generate_strategies(brand_id_str, problems, opportunities,
                                  diagnosis_id=str(diagnosis_id), persist=True)
    return _ok("growth_strategies",
               {"strategies_count": len(drafts), "diagnosis_id": diagnosis_id})


def t_growth_plan_create(payload: dict) -> dict:
    from app.growth.planner import generate_plan
    return _ok("growth_plan_create", generate_plan(str(payload["brand_id"]), str(payload.get("horizon", "30d"))))


def t_growth_retest(payload: dict) -> dict:
    from app.growth.retest import run_retest
    return _ok("growth_retest", run_retest(str(payload["retest_id"])))


def t_growth_cockpit(payload: dict) -> dict:
    from app.growth.cockpit import build_cockpit
    return _ok("growth_cockpit", build_cockpit(str(payload["brand_id"])))


# 只允许 call_tool 在授权通过后调用实现；防止直接调用 t_* / IMPL 绕过统一授权门。
_IN_AUTHORIZED_DISPATCH: ContextVar[bool] = ContextVar(
    "tool_authorized_dispatch", default=False
)


def _guarded_impl(name: str, fn: Callable[..., dict]) -> Callable[..., dict]:
    def wrapper(payload: dict, execution_context: ToolExecutionContext | None = None) -> dict:
        if not _IN_AUTHORIZED_DISPATCH.get():
            return _fail(name, "禁止绕过 call_tool 直接调用工具实现")
        if execution_context is None:
            return _fail(name, "缺少可信 ToolExecutionContext，拒绝执行工具")
        if name == "task_execute":
            return fn(payload, execution_context=execution_context)
        return fn(payload)

    wrapper.__name__ = getattr(fn, "__name__", name)
    return wrapper


IMPL: dict[str, Callable[..., dict]] = {
    "brand_init": _guarded_impl("brand_init", t_brand_init),
    "brand_scan": _guarded_impl("brand_scan", t_brand_scan),
    "website_audit": _guarded_impl("website_audit", t_website_audit),
    "knowledge_search": _guarded_impl("knowledge_search", t_knowledge_search),
    "content_generate": _guarded_impl("content_generate", t_content_generate),
    "content_validate": _guarded_impl("content_validate", t_content_validate),
    "authority_scan": _guarded_impl("authority_scan", t_authority_scan),
    "ai_test_run": _guarded_impl("ai_test_run", t_ai_test_run),
    "competitor_scan": _guarded_impl("competitor_scan", t_competitor_scan),
    "growth_plan": _guarded_impl("growth_plan", t_growth_plan),
    "task_execute": _guarded_impl("task_execute", t_task_execute),
    "growth_report": _guarded_impl("growth_report", t_growth_report),
    "growth_diagnose": _guarded_impl("growth_diagnose", t_growth_diagnose),
    "growth_strategies": _guarded_impl("growth_strategies", t_growth_strategies),
    "growth_plan_create": _guarded_impl("growth_plan_create", t_growth_plan_create),
    "growth_retest": _guarded_impl("growth_retest", t_growth_retest),
    "growth_cockpit": _guarded_impl("growth_cockpit", t_growth_cockpit),
}

# 同步覆盖模块级 t_* 名称，直接调用 t_brand_scan(...) 也会被统一拦截。
for _tool_name, _guarded in IMPL.items():
    globals()[f"t_{_tool_name}"] = _guarded


def call_tool(
    name: str,
    payload: dict,
    *,
    execution_context: ToolExecutionContext | None = None,
    invocation_id: uuid.UUID | str | None = None,
) -> dict:
    """统一工具执行入口：授权通过后才能调用 IMPL。"""
    if name not in TOOL_SPECS:
        return _fail(name, f"未知工具: {name}")
    if execution_context is None:
        return _fail(name, "缺少可信 ToolExecutionContext，拒绝执行工具")

    decision = authorize_tool(name, payload, execution_context)
    if not decision.allowed:
        return _fail(name, f"授权拒绝: {decision.reason}")

    error = _validate(name, payload)
    if error:
        return _fail(name, error)

    lease: invocation_lease.InvocationLease | None = None
    result: dict | None = None
    try:
        lease = invocation_lease.activate_invocation(
            execution_context,
            tool=name,
            invocation_id=invocation_id,
            brand_id=decision.brand_id,
        )
        with invocation_lease.invocation_scope(lease):
            invocation_lease.checkpoint_invocation(lease)
            token = _IN_AUTHORIZED_DISPATCH.set(True)
            try:
                result = IMPL[name](payload, execution_context=execution_context)
            finally:
                _IN_AUTHORIZED_DISPATCH.reset(token)
        return result
    except Exception as exc:  # 工具异常不外泄堆栈，统一结构化
        result = _fail(name, f"{exc.__class__.__name__}: {str(exc)[:200]}")
        return result
    finally:
        if lease is not None:
            invocation_lease.release_invocation(
                lease,
                outcome="completed" if result is not None and result.get("ok") else "failed",
            )
