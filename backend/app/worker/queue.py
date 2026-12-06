"""ARQ 队列配置与任务函数 — Phase P0-A 增强版。

安全加固（Phase P0-A-02）：
  1. 入队阶段：校验用户对目标实体所属 brand 的访问权限，不传递敏感凭据
  2. Worker 执行阶段：独立 Session 重读实体 + 校验归属 + 反查用户是否仍有权限
  3. fail-closed：缺少 brand_id / user_id / source 或校验失败 → 拒绝执行，不降级
  4. 兼容历史无 auth 参数的任务：Worker 收到旧格式（只有 entity_id 字符串）时拒绝执行
     （重试/重复执行也不绕过授权，旧任务若未入队将不会产生影响）
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime

from arq import create_pool
from arq.connections import RedisSettings

from app.auth.context import AuthContext
from app.core.config import settings
from app.db.session import SessionLocal
# 业务 pipeline 函数延迟 import（Worker 内部按需加载，避免顶层 pgvector 依赖链阻塞模块加载）

logger = logging.getLogger("worker.queue")


def get_redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(settings.redis_url)


# ============================================================
# 入队阶段（路由层调用 → Redis 队列）
# ============================================================

def _build_job_params(entity_id: str, brand_id: uuid.UUID,
                      ctx: AuthContext | None,
                      source: str = "user") -> dict:
    """构建 Worker 安全执行参数（不含任何敏感凭据）。"""
    params: dict = {
        "entity_id": entity_id,
        "brand_id": str(brand_id),
        "source": source,  # user | system
        "enqueued_at": datetime.utcnow().isoformat(),
    }
    if ctx is not None and ctx.is_authenticated:
        params.update({
            "user_id": str(ctx.user_id) if ctx.user_id else None,
            "org_id": str(ctx.org_id) if ctx.org_id else None,
            "role_code": ctx.role_code,
            "auth_type": ctx.auth_type,
            "is_super_admin": ctx.is_super_admin,
        })
    return params


def _verify_brand_access(brand_id: uuid.UUID, ctx: AuthContext | None,
                         entity_label: str) -> None:
    """入队前校验：用户是否有权访问目标品牌。fail-closed。"""
    if ctx is None:
        raise PermissionError(f"[{entity_label}] 缺少授权上下文，拒绝入队")
    if not ctx.is_authenticated:
        raise PermissionError(f"[{entity_label}] 需要认证，拒绝入队")
    if ctx.is_super_admin:
        return  # super_admin 自动放行（但 Worker 执行阶段仍会做实体归属校验）
    if not ctx.can_access_brand(brand_id):
        raise PermissionError(
            f"[{entity_label}] 用户无权访问品牌 {brand_id}，拒绝入队"
        )


async def enqueue_document_processing(
    document_id: str,
    brand_id: uuid.UUID | None = None,
    ctx: AuthContext | None = None,
    source: str = "user",
) -> None:
    """把文档处理任务投递到 Redis 队列。

    入队校验：
      - user 源：必须有 ctx 且有权访问 document.brand_id
      - system 源：必须显式传 brand_id；ctx 可选
    """
    # 从实体反查 brand_id（入队时 Session 可能已关闭，需用独立 Session）
    if brand_id is None:
        from app.models import KnowledgeDocument
        db = SessionLocal()
        try:
            doc = db.get(KnowledgeDocument, document_id)
            if doc is None:
                raise ValueError(f"文档 {document_id} 不存在")
            brand_id = doc.brand_id
        finally:
            db.close()

    if source == "user":
        _verify_brand_access(brand_id, ctx, "enqueue_document_processing")

    params = _build_job_params(document_id, brand_id, ctx, source)
    redis = await create_pool(get_redis_settings())
    try:
        await redis.enqueue_job("process_document", params)
    finally:
        await redis.aclose()


async def enqueue_website_audit(
    audit_id: str,
    brand_id: uuid.UUID | None = None,
    ctx: AuthContext | None = None,
    source: str = "user",
) -> None:
    """把官网审计任务投递到 Redis 队列。"""
    if brand_id is None:
        from app.models import WebsiteAudit
        db = SessionLocal()
        try:
            audit = db.get(WebsiteAudit, audit_id)
            if audit is None:
                raise ValueError(f"审计任务 {audit_id} 不存在")
            brand_id = audit.brand_id
        finally:
            db.close()

    if source == "user":
        _verify_brand_access(brand_id, ctx, "enqueue_website_audit")

    params = _build_job_params(audit_id, brand_id, ctx, source)
    redis = await create_pool(get_redis_settings())
    try:
        await redis.enqueue_job("run_website_audit", params)
    finally:
        await redis.aclose()


async def enqueue_ai_test(
    run_id: str,
    brand_id: uuid.UUID | None = None,
    ctx: AuthContext | None = None,
    source: str = "user",
) -> None:
    """把 AI 测试任务投递到 Redis 队列。"""
    if brand_id is None:
        from app.models import AITestRun
        db = SessionLocal()
        try:
            run = db.get(AITestRun, run_id)
            if run is None:
                raise ValueError(f"AI 测试运行 {run_id} 不存在")
            brand_id = run.brand_id
        finally:
            db.close()

    if source == "user":
        _verify_brand_access(brand_id, ctx, "enqueue_ai_test")

    params = _build_job_params(run_id, brand_id, ctx, source)
    redis = await create_pool(get_redis_settings())
    try:
        await redis.enqueue_job("run_ai_test_task", params)
    finally:
        await redis.aclose()


async def enqueue_content_generation(
    asset_id: str,
    brand_id: uuid.UUID | None = None,
    ctx: AuthContext | None = None,
    source: str = "user",
) -> None:
    """把内容生成任务投递到 Redis 队列。"""
    if brand_id is None:
        from app.models import ContentAsset
        db = SessionLocal()
        try:
            asset = db.get(ContentAsset, asset_id)
            if asset is None:
                raise ValueError(f"内容资产 {asset_id} 不存在")
            brand_id = asset.brand_id
        finally:
            db.close()

    if source == "user":
        _verify_brand_access(brand_id, ctx, "enqueue_content_generation")

    params = _build_job_params(asset_id, brand_id, ctx, source)
    redis = await create_pool(get_redis_settings())
    try:
        await redis.enqueue_job("generate_content_asset", params)
    finally:
        await redis.aclose()


async def enqueue_agent_run(
    run_id: str,
    brand_id: uuid.UUID | None = None,
    ctx: AuthContext | None = None,
    source: str = "user",
) -> None:
    """把增长 Agent 运行任务投递到 Redis 队列。"""
    if brand_id is None:
        from app.models import AgentRun
        db = SessionLocal()
        try:
            run = db.get(AgentRun, run_id)
            if run is None:
                raise ValueError(f"增长 Agent 运行 {run_id} 不存在")
            brand_id = run.brand_id
        finally:
            db.close()

    if source == "user":
        _verify_brand_access(brand_id, ctx, "enqueue_agent_run")

    params = _build_job_params(run_id, brand_id, ctx, source)
    redis = await create_pool(get_redis_settings())
    try:
        await redis.enqueue_job("run_growth_agent", params)
    finally:
        await redis.aclose()


# ============================================================
# Worker 执行阶段（arq 独立进程，无 HTTP 上下文）
# ============================================================

def _validate_job_params(job_params: dict | str, job_name: str) -> dict:
    """解析并校验 Worker 任务参数。

    兼容两种格式：
      - Phase P0-A 新格式：dict，含 entity_id / brand_id / source
      - 历史旧格式：str（仅 entity_id）→ 拒绝执行（fail-closed）
    """
    # 历史任务：旧格式（仅字符串 entity_id）— 拒绝执行
    if isinstance(job_params, str):
        logger.error(
            "[%s] 收到旧格式任务（仅 entity_id 字符串），缺少授权上下文，拒绝执行",
            job_name,
        )
        raise PermissionError(
            f"[{job_name}] 旧格式任务缺少授权上下文，已拒绝"
        )

    if not isinstance(job_params, dict):
        logger.error("[%s] 任务参数类型异常：%s", job_name, type(job_params))
        raise PermissionError(f"[{job_name}] 任务参数类型异常")

    entity_id = job_params.get("entity_id") or job_params.get("document_id") or \
                job_params.get("audit_id") or job_params.get("run_id") or \
                job_params.get("asset_id")
    brand_id_str = job_params.get("brand_id")
    source = job_params.get("source")

    if not entity_id or not brand_id_str or not source:
        logger.error(
            "[%s] 任务缺少关键字段（entity_id=%s brand_id=%s source=%s），拒绝执行",
            job_name, entity_id, brand_id_str, source,
        )
        raise PermissionError(f"[{job_name}] 任务缺少关键字段，拒绝执行")

    return {
        "entity_id": str(entity_id),
        "brand_id": uuid.UUID(brand_id_str),
        "source": source,
        "user_id": job_params.get("user_id"),
        "is_super_admin": job_params.get("is_super_admin", False),
    }


def _verify_entity_and_authorize(entity_brand_id: uuid.UUID, expected_brand_id: uuid.UUID,
                                  source: str, user_id_str: str | None,
                                  entity_label: str) -> None:
    """Worker 执行前的二次校验：实体归属 + 用户授权（授权可能已撤销）。

    fail-closed：任何校验失败都拒绝执行。
    """
    # 1. 实体归属必须与入队时的 brand_id 一致（防篡改/跨租户）
    if entity_brand_id != expected_brand_id:
        raise PermissionError(
            f"[{entity_label}] 实体 brand_id {entity_brand_id} 与任务参数 {expected_brand_id} 不匹配"
        )

    # 2. 用户触发任务：反查用户是否仍有权访问该品牌
    if source == "user":
        if not user_id_str:
            raise PermissionError(f"[{entity_label}] 用户触发任务缺少 user_id")
        from app.auth.resolver import ResolvedUser
        try:
            user = ResolvedUser(uuid.UUID(user_id_str))
            user.load()
        except Exception as exc:
            raise PermissionError(f"[{entity_label}] 无法加载用户 {user_id_str}: {exc}") from exc
        if not user.can_access_brand(expected_brand_id):
            raise PermissionError(
                f"[{entity_label}] 用户 {user_id_str} 已无权访问品牌 {expected_brand_id}"
            )
    elif source == "system":
        # 系统任务：仅需 brand_id 明确（已在上面校验），不做用户授权检查
        pass
    else:
        raise PermissionError(f"[{entity_label}] 未知 source={source}，拒绝执行")


async def process_document(ctx: dict, job_params: dict | str) -> dict:
    try:
        parsed = _validate_job_params(job_params, "process_document")
    except PermissionError:
        logger.warning("process_document 授权校验失败，跳过")
        return {"status": "rejected", "reason": "auth_validation_failed"}

    entity_id = parsed["entity_id"]
    expected_brand_id = parsed["brand_id"]

    from app.models import KnowledgeDocument
    db = SessionLocal()
    try:
        doc = db.get(KnowledgeDocument, entity_id)
        if doc is None:
            logger.warning("文档 %s 不存在，跳过", entity_id)
            return {"status": "skipped", "reason": "entity_not_found"}

        try:
            _verify_entity_and_authorize(
                doc.brand_id, expected_brand_id,
                parsed["source"], parsed["user_id"],
                "process_document",
            )
        except PermissionError as exc:
            logger.warning("process_document 授权失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}

        logger.info("执行文档处理任务: %s (brand=%s, source=%s)",
                     entity_id, expected_brand_id, parsed["source"])
        from app.knowledge.pipeline import process_document as _run_pipeline
        return _run_pipeline(entity_id)
    finally:
        db.close()


async def run_website_audit(ctx: dict, job_params: dict | str) -> dict:
    try:
        parsed = _validate_job_params(job_params, "run_website_audit")
    except PermissionError:
        logger.warning("run_website_audit 授权校验失败，跳过")
        return {"status": "rejected", "reason": "auth_validation_failed"}

    entity_id = parsed["entity_id"]
    expected_brand_id = parsed["brand_id"]

    from app.models import WebsiteAudit
    db = SessionLocal()
    try:
        audit = db.get(WebsiteAudit, entity_id)
        if audit is None:
            logger.warning("官网审计 %s 不存在，跳过", entity_id)
            return {"status": "skipped", "reason": "entity_not_found"}

        try:
            _verify_entity_and_authorize(
                audit.brand_id, expected_brand_id,
                parsed["source"], parsed["user_id"],
                "run_website_audit",
            )
        except PermissionError as exc:
            logger.warning("run_website_audit 授权失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}

        logger.info("执行官网审计任务: %s (brand=%s, source=%s)",
                     entity_id, expected_brand_id, parsed["source"])
        from app.audits.pipeline import run_audit as _run_audit
        return await _run_audit(entity_id)
    finally:
        db.close()


async def run_ai_test_task(ctx: dict, job_params: dict | str) -> dict:
    try:
        parsed = _validate_job_params(job_params, "run_ai_test_task")
    except PermissionError:
        logger.warning("run_ai_test_task 授权校验失败，跳过")
        return {"status": "rejected", "reason": "auth_validation_failed"}

    entity_id = parsed["entity_id"]
    expected_brand_id = parsed["brand_id"]

    from app.models import AITestRun
    db = SessionLocal()
    try:
        run = db.get(AITestRun, entity_id)
        if run is None:
            logger.warning("AI 测试 %s 不存在，跳过", entity_id)
            return {"status": "skipped", "reason": "entity_not_found"}

        try:
            _verify_entity_and_authorize(
                run.brand_id, expected_brand_id,
                parsed["source"], parsed["user_id"],
                "run_ai_test_task",
            )
        except PermissionError as exc:
            logger.warning("run_ai_test_task 授权失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}

        logger.info("执行 AI 测试任务: %s (brand=%s, source=%s)",
                     entity_id, expected_brand_id, parsed["source"])
        from app.ai_visibility.pipeline import run_ai_test as _run_ai_test
        return await _run_ai_test(entity_id)
    finally:
        db.close()


async def generate_content_asset(ctx: dict, job_params: dict | str) -> dict:
    try:
        parsed = _validate_job_params(job_params, "generate_content_asset")
    except PermissionError:
        logger.warning("generate_content_asset 授权校验失败，跳过")
        return {"status": "rejected", "reason": "auth_validation_failed"}

    entity_id = parsed["entity_id"]
    expected_brand_id = parsed["brand_id"]

    from app.models import ContentAsset
    db = SessionLocal()
    try:
        asset = db.get(ContentAsset, entity_id)
        if asset is None:
            logger.warning("内容资产 %s 不存在，跳过", entity_id)
            return {"status": "skipped", "reason": "entity_not_found"}

        try:
            _verify_entity_and_authorize(
                asset.brand_id, expected_brand_id,
                parsed["source"], parsed["user_id"],
                "generate_content_asset",
            )
        except PermissionError as exc:
            logger.warning("generate_content_asset 授权失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}

        logger.info("执行内容生成任务: %s (brand=%s, source=%s)",
                     entity_id, expected_brand_id, parsed["source"])
        from app.content_factory.pipeline import generate_asset_for_topic as _gen
        return await _gen(entity_id)
    finally:
        db.close()


async def run_growth_agent(ctx: dict, job_params: dict | str) -> dict:
    try:
        parsed = _validate_job_params(job_params, "run_growth_agent")
    except PermissionError:
        logger.warning("run_growth_agent 授权校验失败，跳过")
        return {"status": "rejected", "reason": "auth_validation_failed"}

    entity_id = parsed["entity_id"]
    expected_brand_id = parsed["brand_id"]

    from app.models import AgentRun
    db = SessionLocal()
    try:
        run = db.get(AgentRun, entity_id)
        if run is None:
            logger.warning("增长 Agent 运行 %s 不存在，跳过", entity_id)
            return {"status": "skipped", "reason": "entity_not_found"}

        try:
            _verify_entity_and_authorize(
                run.brand_id, expected_brand_id,
                parsed["source"], parsed["user_id"],
                "run_growth_agent",
            )
        except PermissionError as exc:
            logger.warning("run_growth_agent 授权失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}

        logger.info("执行增长 Agent 任务: %s (brand=%s, source=%s)",
                     entity_id, expected_brand_id, parsed["source"])
        import asyncio
        from app.growth.orchestrator import run_agent as _run_agent
        return await asyncio.to_thread(_run_agent, entity_id)
    finally:
        db.close()


class WorkerSettings:
    redis_settings = get_redis_settings()
    functions = [
        process_document,
        run_website_audit,
        run_ai_test_task,
        generate_content_asset,
        run_growth_agent,
    ]
    max_tries = 3
    job_timeout = 600
    retry_jobs = True
