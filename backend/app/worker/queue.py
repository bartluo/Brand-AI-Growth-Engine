"""ARQ 队列配置与任务函数 — Phase P0-A 增强版。

安全加固（Phase P0-A-02）：
  1. 入队阶段：校验用户对目标实体所属 brand 的访问权限，不传递敏感凭据
  2. Worker 执行阶段：独立 Session 重读实体 + 校验归属 + 反查用户是否仍有权限
  3. fail-closed：缺少 brand_id / user_id / source 或校验失败 → 拒绝执行，不降级
  4. 兼容历史无 auth 参数的任务：Worker 收到旧格式（只有 entity_id 字符串）时拒绝执行
     （重试/重复执行也不绕过授权，旧任务若未入队将不会产生影响）

阶段 P1-10F（风险 U11）：新增第三种可信 source = "api_key"
  - 入队：source 由已认证 AuthContext 推导，api_key_id 只取自 ctx.api_key_id；
    source="system" 只允许未认证的内部调用，持证主体不得冒充。
  - 执行：Worker 用独立 Session 重新加载 ApiKey 记录，以数据库当前状态
    （status / revoked_at / expires_at / org_id / brand_scope_mode）重新授权，
    队列参数中的身份快照不作为授权依据；撤销或过期后已入队任务同样被拒绝。
  - JWT（source="user"）与可信 system 任务行为保持不变。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

from arq import cron, create_pool
from arq.connections import RedisSettings
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from app.auth.context import AuthContext
from app.auth import system_identity
from app.auth.system_identity import SystemCredential, SystemIdentityError
from app.growth_loop.worker import (
    dispatch_growth_loop_steps,
    recover_stale_growth_loop_steps,
)
from app.auth.invocation_lease import (
    mark_invocation_invalidated,
    rotate_claim_transaction,
)
from app.auth.worker_claim import (
    _ISSUER_TOKEN,
    new_worker_claim_receipt,
    seal_worker_claim,
)
from app.automation_operations.trace_context import TraceContext
from app.core.config import settings
from app.db.session import SessionLocal
from app.growth_automation.dispatcher import dispatch_due_automation_runs
from app.growth_automation.outbox import dispatch_due_automation_events
# 业务 pipeline 函数延迟 import（Worker 内部按需加载，避免顶层 pgvector 依赖链阻塞模块加载）

logger = logging.getLogger("worker.queue")

# P1-10F：唯一允许的可信任务来源
_ALLOWED_SOURCES = frozenset({"user", "api_key", "system"})

# P1-10E-R1：ARQ 任务完整性签名（独立密钥，覆盖身份/run/brand/有效期）。
_JOB_SIGNED_FIELDS = (
    "entity_id", "brand_id", "source", "enqueued_at", "user_id",
    "api_key_id", "job_id", "originating_run_id", "expires_at",
    # P4-M26 追踪字段：必须签名覆盖，防止任务参数被篡改后串改链路
    "trace_id", "correlation_id", "causation_id", "outbox_event_id",
    "business_entity_type", "business_entity_id", "idempotency_key",
    "enqueue_token",
)
_JOB_SIGNING_SECRET = settings.queue_job_signing_secret


def _job_canonical(params: dict) -> str:
    return json.dumps(
        {key: params.get(key) for key in _JOB_SIGNED_FIELDS},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str,
    )


def _sign_job_params(params: dict) -> dict:
    secret = _JOB_SIGNING_SECRET
    if not secret:
        raise PermissionError("队列签名密钥未配置，拒绝入队")
    params["job_id"] = str(uuid.uuid4())
    params["expires_at"] = (
        datetime.now(timezone.utc) + timedelta(seconds=settings.queue_job_ttl_seconds)
    ).isoformat()
    params["signature"] = hmac.new(
        secret.encode("utf-8"), _job_canonical(params).encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return params


def _verify_job_signature(job_params: dict, job_name: str) -> None:
    signature = job_params.get("signature")
    if not isinstance(signature, str) or not signature:
        raise PermissionError(f"[{job_name}] 任务缺少签名，拒绝执行")

    raw_expiry = job_params.get("expires_at")
    try:
        expires_at = datetime.fromisoformat(str(raw_expiry))
    except (ValueError, TypeError, AttributeError) as exc:
        raise PermissionError(f"[{job_name}] 任务有效期字段非法，拒绝执行") from exc
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        raise PermissionError(f"[{job_name}] 任务已过期，拒绝执行")

    expected = hmac.new(
        _JOB_SIGNING_SECRET.encode("utf-8"),
        _job_canonical(job_params).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise PermissionError(f"[{job_name}] 任务签名校验失败，拒绝执行")


def _claim_agent_run_fencing_token(entity_id: object, job_id: object, *,
                                   source: str, subject_type: str,
                                   subject_id: object):
    """原子消费签名任务的 job_id，并生成可签发 Worker Claim 的领取回执。

    只有签名任务校验通过后的 Worker 领取路径可以调用；函数会追加签发证明所需的
    claim 元数据，后续 seal_worker_claim 还会重新查库校验，未领取/重复领取都无法签发。
    """
    if not job_id:
        raise PermissionError("任务缺少 job_id，拒绝执行")
    if source not in _ALLOWED_SOURCES or source == "system":
        raise PermissionError("system/未知来源不能在 Worker 中领取 AgentRun")
    if subject_type not in {"jwt", "api_key"} or not subject_id:
        raise PermissionError("Worker Claim 主体标识缺失或非法，拒绝领取")
    try:
        run_id = uuid.UUID(str(entity_id))
    except (ValueError, TypeError, AttributeError):
        raise PermissionError("任务 entity_id 非法，拒绝执行")
    job_token = str(job_id)
    claim_token = f"{job_token}:{uuid.uuid4()}"
    claimed_at = datetime.now(timezone.utc)

    def _mutate(results: dict) -> None:
        current_token = results.get("fencing_token")
        if not current_token or str(current_token) != job_token:
            raise PermissionError("任务 fencing token 已失效或疑似重放，拒绝执行")
        results["fencing_token"] = claim_token
        results["claimed_job_id"] = job_token
        results["claim_issued_at"] = claimed_at.isoformat()
        results["claimed_subject"] = {
            "auth_type": subject_type,
            "subject_id": str(subject_id),
            "source": source,
        }
        # P1-10E-R1-H4/H5：新 claim 轮换时作废旧 invocation，允许新 claim
        # 启动新的工具调用；旧 invocation 的提交保护同时因 claim 不匹配而拒绝。
        mark_invocation_invalidated(results, reason="claim_rotated", at=claimed_at)

    # H5：轮换与受保护提交共用 AgentRun 行锁；暂停提交保护的范围被收口到
    # 该可信事务入口内部，回调只接收 results dict，无法写入其它业务表。
    rotate_claim_transaction(run_id, _mutate, _issuer=_ISSUER_TOKEN)
    return new_worker_claim_receipt(
        run_id=run_id,
        job_id=job_token,
        claim_token=claim_token,
        subject_type=subject_type,
        subject_id=str(subject_id),
        source=source,
        claimed_at=claimed_at,
        _issuer=_ISSUER_TOKEN,
    )


def get_redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(settings.redis_url)


# ============================================================
# 入队阶段（路由层调用 → Redis 队列）
# ============================================================

def _resolve_source(ctx: AuthContext | None, source: str, entity_label: str) -> str:
    """根据已认证身份推导可信 source（不信任调用方传入的字符串）。

    - system：仅允许无可信身份的内部调用，持证主体不得冒充；
    - api_key：来自数据库 API Key 的 AuthContext，必须带 api_key_id；
    - user：JWT 用户，必须带 user_id。
    """
    if source not in _ALLOWED_SOURCES:
        raise PermissionError(f"[{entity_label}] 未知 source={source}，拒绝入队")
    if source == "system":
        if ctx is not None and ctx.is_authenticated:
            raise PermissionError(
                f"[{entity_label}] 已认证主体不得使用 system source，拒绝入队"
            )
        return "system"
    if ctx is None or not ctx.is_authenticated:
        raise PermissionError(f"[{entity_label}] 缺少可信授权上下文，拒绝入队")
    if ctx.auth_type == "api_key":
        # 静态 .env Key 无数据库记录，Worker 无法在执行期复核 → fail-closed
        if ctx.is_static_env_key or ctx.api_key_id is None:
            raise PermissionError(
                f"[{entity_label}] 该 API Key 无数据库身份，拒绝入队"
            )
        return "api_key"
    if ctx.auth_type == "jwt":
        if source == "api_key":
            raise PermissionError(f"[{entity_label}] JWT 身份不得伪造 api_key source，拒绝入队")
        if ctx.user_id is None:
            raise PermissionError(f"[{entity_label}] JWT 上下文缺少 user_id，拒绝入队")
        return "user"
    raise PermissionError(f"[{entity_label}] 未知 auth_type={ctx.auth_type}，拒绝入队")


def _attach_system_credential(
    params: dict,
    *,
    entity_id: str,
    brand_id: uuid.UUID,
    task_type: str,
    system_subject: str,
    system_operations: list[str],
    arq_job_id: str | None = None,
    correlation_id: str = "",
    request_id: str = "",
) -> None:
    """为 system 源任务签发系统身份凭证并附加到队列参数（fail-closed）。

    P4-M35-R1：生产环境（APP_ENV=production）下，系统任务必须具有有效独立
    SystemCredential——
      - 缺少 subject/operations、身份记录不存在、签发失败、私钥缺失、品牌越权，
        一律抛异常拒绝入队（不得回退 ARQ HMAC 信任链）；
      - 非生产环境（开发/测试）若显式需要兼容旧任务，仅当配置齐全时签发；
        配置不齐时保持现有 ARQ HMAC 信任链（不影响生产路径）。
    签发的完整凭证仅附加到队列参数，不记录任何私钥材料。
    """
    subject = system_subject or settings.system_identity_subject
    operations = system_operations or settings.system_identity_operation_list
    if not subject or not operations:
        if settings.is_production:
            raise PermissionError(
                f"[{task_type or 'system'}] 生产环境系统任务缺少 "
                "SYSTEM_IDENTITY_SUBJECT/OPERATIONS，拒绝入队（禁止回退旧信任链）"
            )
        logger.warning(
            "[system-credential] 系统任务缺少 subject/operations（SYSTEM_IDENTITY_SUBJECT/"
            "SYSTEM_IDENTITY_OPERATIONS），跳过系统身份签发，回退现有信任链（仅开发/测试）"
        )
        return
    try:
        _jti, cred = system_identity.issue_credential(
            subject=subject,
            task_type=task_type or "worker_task",
            entity_type="brand",
            entity_id=str(brand_id),
            expected_entity_brand_id=brand_id,
            operation_scope=operations,
            arq_job_id=arq_job_id,
            correlation_id=correlation_id,
            request_id=request_id,
        )
    except SystemIdentityError as exc:
        if settings.is_production:
            raise PermissionError(
                f"[{task_type or 'system'}] 生产环境系统任务凭证签发失败"
                f"（{exc}），拒绝入队（禁止回退旧信任链）"
            ) from exc
        logger.warning(
            "[system-credential] 系统任务凭证签发失败（%s），回退现有信任链（仅开发/测试）: %s",
            subject, exc,
        )
        return
    except Exception as exc:  # noqa: BLE001
        if settings.is_production:
            raise PermissionError(
                f"[{task_type or 'system'}] 生产环境系统任务凭证签发异常"
                f"（{exc}），拒绝入队（禁止回退旧信任链）"
            ) from exc
        logger.warning(
            "[system-credential] 系统任务凭证签发异常（%s），回退现有信任链（仅开发/测试）: %s",
            subject, exc,
        )
        return
    params["system_credential"] = system_identity.credential_to_dict(cred)
    params["system_jti"] = _jti


def _build_job_params(entity_id: str, brand_id: uuid.UUID,
                      ctx: AuthContext | None,
                      source: str = "user",
                      entity_label: str = "enqueue",
                      originating_run_id: uuid.UUID | str | None = None,
                      trace_context: object | None = None,
                      enqueue_token: str | None = None,
                      task_type: str = "",
                      system_subject: str = "",
                      system_operations: list[str] | None = None) -> dict:
    """构建 Worker 安全执行参数（不含任何明文/Hash 等敏感凭据）。

    P4-M26：追踪上下文（仅标识字段）写入签名参数；`enqueue_token` 用于入队记录核对。

    P4-M35 系统身份：source="system" 时签发可验证的系统任务凭证（追加身份层），
    由 Worker 独立验签 + nonce 单次消费 + fencing 领取。若系统身份基础设施未配置
    （无 SystemIdentity 记录或私钥缺失），则跳过附加凭证，回退现有 ARQ HMAC 信任链
    （兼容 M17/M25/M26/M34 已关闭语义），由安全门禁在 Worker 侧对存在凭证的
    任务强制验证。
    """
    resolved = _resolve_source(ctx, source, entity_label)
    params: dict = {
        "entity_id": entity_id,
        "brand_id": str(brand_id),
        "source": resolved,  # user | api_key | system
        "enqueued_at": datetime.now(timezone.utc).isoformat(),
    }
    if originating_run_id is not None:
        params["originating_run_id"] = str(originating_run_id)
    if trace_context is not None:
        params.update(trace_context.job_params())  # type: ignore[attr-defined]
    if enqueue_token:
        params["enqueue_token"] = str(enqueue_token)
    if resolved == "api_key":
        # 只传身份标识；角色/作用域等授权依据由 Worker 从数据库实时加载
        params.update({
            "api_key_id": str(ctx.api_key_id),  # type: ignore[union-attr]
            "org_id": str(ctx.org_id) if ctx and ctx.org_id else None,  # type: ignore[union-attr]
            "auth_type": "api_key",
        })
    elif resolved == "user":
        params.update({
            "user_id": str(ctx.user_id) if ctx and ctx.user_id else None,  # type: ignore[union-attr]
            "org_id": str(ctx.org_id) if ctx and ctx.org_id else None,  # type: ignore[union-attr]
            "role_code": ctx.role_code if ctx else None,
            "auth_type": "jwt",
            "is_super_admin": bool(ctx.is_super_admin) if ctx else False,
        })
    params = _sign_job_params(params)
    if resolved == "system":
        _attach_system_credential(
            params,
            entity_id=str(entity_id),
            brand_id=brand_id,
            task_type=task_type,
            system_subject=system_subject,
            system_operations=system_operations or [],
            arq_job_id=params.get("job_id"),
            correlation_id=getattr(trace_context, "correlation_id", "") if trace_context else "",
            request_id=getattr(trace_context, "request_id", "") if trace_context else "",
        )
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

    if source != "system":
        _verify_brand_access(brand_id, ctx, "enqueue_document_processing")

    await _tracked_enqueue(
        "process_document",
        entity_id=document_id,
        brand_id=brand_id,
        ctx=ctx,
        source=source,
        entity_label="enqueue_document_processing",
        business_entity_type="knowledge_document",
        idempotency_prefix="document_processing",
    )


def _trace_for_enqueue(
    *,
    business_entity_type: str,
    business_entity_id: str,
    brand_id: uuid.UUID,
    idempotency_key: str | None = None,
) -> tuple["TraceContext", uuid.UUID]:
    """为入队建立/复用追踪上下文并登记入队记录，返回 (上下文, 记录 ID)。

    已存在的上下文（例如来自 Outbox 事件）按业务实体复用同一 trace_id，
    保证“一个业务触发 = 一条可追踪链路”；不存在时新建根上下文并登记。
    """
    from app.automation_operations import job_records as jr
    from app.automation_operations import trace_context as tc

    db = SessionLocal()
    try:
        entity_uuid = uuid.UUID(str(business_entity_id))
        context = tc.load_context_by_entity(
            db,
            brand_id=brand_id,
            business_entity_type=business_entity_type,
            business_entity_id=entity_uuid,
        )
        if context is None:
            context = tc.new_root_context(
                business_entity_type=business_entity_type,
                business_entity_id=entity_uuid,
                idempotency_key=idempotency_key,
            )
            tc.persist_context(
                db, context, brand_id=brand_id, root_kind=tc.ROOT_KIND_MANUAL
            )
        db.commit()
        return context, entity_uuid
    finally:
        db.close()


async def _enqueue_with_tracking(
    job_name: str,
    params: dict,
    *,
    brand_id: uuid.UUID,
    business_entity_type: str,
    business_entity_id: str,
    trace_context: "TraceContext",
) -> str | None:
    """登记 → 入队 → 持久化真实 ARQ Job ID（覆盖 Redis/PG 无分布式事务）。

    - 入队前登记 `pending`（携带签名内 `enqueue_token` 作为可核对凭据）；
    - 入队成功 → 写回 ARQ Job ID；入队抛错且无法判定是否成功 → `enqueue_uncertain`
      （保留证据，禁止盲目重投，需核对或人工确认）。
    返回 ARQ Job ID；Job 被 ARQ 判定为重复而丢弃时返回 None。
    """
    from app.automation_operations import job_records as jr

    enqueue_token = params.get("job_id")
    record_id = None
    db = SessionLocal()
    try:
        record = jr.register_enqueue(
            db,
            brand_id=brand_id,
            trace_id=trace_context.trace_id,
            job_name=job_name,
            enqueue_token=str(enqueue_token),
            business_entity_type=business_entity_type,
            business_entity_id=business_entity_id,
            correlation_id=trace_context.correlation_id,
            causation_id=trace_context.causation_id,
            idempotency_key=trace_context.idempotency_key,
        )
        db.commit()
        record_id = record.id
    finally:
        db.close()

    redis = await create_pool(get_redis_settings())
    try:
        job = await redis.enqueue_job(job_name, params)
    except Exception as exc:  # noqa: BLE001 - 入队异常需保留证据
        # 连接阶段失败 = 明确未入队；其余异常无法判定 → 标记不确定，禁止盲目重投
        if _enqueue_definitely_failed(exc):
            jr.mark_enqueue_failed(record_id, str(exc))
        else:
            jr.mark_enqueue_uncertain(record_id, str(exc))
        raise
    finally:
        await redis.aclose()

    if job is None:
        # ARQ 判定重复任务（同 job_id 已存在）：不制造重复业务动作
        jr.mark_enqueue_uncertain(record_id, "ARQ 返回空 Job：疑似重复入队")
        return None
    # ARQ 不同版本返回值不一致：Job 对象（取 .job_id）或直接返回 job_id 字符串。
    arq_job_id = job.job_id if hasattr(job, "job_id") else str(job)
    jr.mark_enqueued(record_id, arq_job_id)
    return str(arq_job_id)


def _enqueue_definitely_failed(exc: BaseException) -> bool:
    """区分“明确未入队”与“结果不确定”。只有连接建立失败可判定为明确未入队。"""
    name = type(exc).__name__
    return name in {
        "ConnectionError",
        "ConnectionRefusedError",
        "ConnectionTimeoutError",
        "TimeoutError",
        "OSError",
    }


async def _tracked_enqueue(
    job_name: str,
    *,
    entity_id: str,
    brand_id: uuid.UUID,
    ctx: AuthContext | None,
    source: str,
    entity_label: str,
    business_entity_type: str,
    idempotency_prefix: str,
    originating_run_id: str | None = None,
) -> str | None:
    """构建签名参数 → 建立/复用追踪上下文 → 登记 → 入队 → 持久化 ARQ Job ID。"""
    context, entity_uuid = _trace_for_enqueue(
        business_entity_type=business_entity_type,
        business_entity_id=entity_id,
        brand_id=brand_id,
        idempotency_key=f"{idempotency_prefix}:{entity_id}",
    )
    params = _build_job_params(
        entity_id, brand_id, ctx, source, entity_label,
        originating_run_id=originating_run_id,
        trace_context=context,
        task_type=job_name,
    )
    return await _enqueue_with_tracking(
        job_name,
        params,
        brand_id=brand_id,
        business_entity_type=business_entity_type,
        business_entity_id=str(entity_uuid),
        trace_context=context,
    )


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

    if source != "system":
        _verify_brand_access(brand_id, ctx, "enqueue_website_audit")

    await _tracked_enqueue(
        "run_website_audit",
        entity_id=audit_id,
        brand_id=brand_id,
        ctx=ctx,
        source=source,
        entity_label="enqueue_website_audit",
        business_entity_type="website_audit",
        idempotency_prefix="website_audit",
    )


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

    if source != "system":
        _verify_brand_access(brand_id, ctx, "enqueue_ai_test")

    await _tracked_enqueue(
        "run_ai_test_task",
        entity_id=run_id,
        brand_id=brand_id,
        ctx=ctx,
        source=source,
        entity_label="enqueue_ai_test",
        business_entity_type="ai_test_run",
        idempotency_prefix="ai_test",
    )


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

    if source != "system":
        _verify_brand_access(brand_id, ctx, "enqueue_content_generation")

    await _tracked_enqueue(
        "generate_content_asset",
        entity_id=asset_id,
        brand_id=brand_id,
        ctx=ctx,
        source=source,
        entity_label="enqueue_content_generation",
        business_entity_type="content_asset",
        idempotency_prefix="content_generation",
    )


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

    if source != "system":
        _verify_brand_access(brand_id, ctx, "enqueue_agent_run")

    context, entity_uuid = _trace_for_enqueue(
        business_entity_type="agent_run",
        business_entity_id=run_id,
        brand_id=brand_id,
        idempotency_key=f"agent_run:{run_id}",
    )
    params = _build_job_params(
        run_id, brand_id, ctx, source, "enqueue_agent_run",
        originating_run_id=run_id,
        trace_context=context,
        task_type="run_growth_agent",
    )
    # 将 fencing token 写入 AgentRun，Worker 每次工具调用都会校验绑定一致。
    # H5-01：该写入与受保护提交/claim 轮换使用同一 AgentRun 行锁，
    # 保证 results 的读-改-写不会与运行中的 invocation 交错覆盖。
    with SessionLocal() as db:
        from app.models import AgentRun
        run = db.execute(
            select(AgentRun).where(AgentRun.id == run_id).with_for_update()
        ).scalar_one_or_none()
        if run is not None:
            results = dict(run.results or {})
            results["fencing_token"] = params["job_id"]
            results["originating_run_id"] = run_id
            run.results = results
            flag_modified(run, "results")
            db.commit()
    await _enqueue_with_tracking(
        "run_growth_agent",
        params,
        brand_id=brand_id,
        business_entity_type="agent_run",
        business_entity_id=str(entity_uuid),
        trace_context=context,
    )


async def enqueue_publishing(
    record_id: str,
    brand_id: uuid.UUID | None = None,
    ctx: AuthContext | None = None,
    source: str = "user",
) -> None:
    """把 WordPress 发布任务投递到 Redis 队列（发布记录必须已持久化）。"""
    if brand_id is None:
        from app.models import PublishingRecord
        db = SessionLocal()
        try:
            record = db.get(PublishingRecord, record_id)
            if record is None:
                raise ValueError(f"发布记录 {record_id} 不存在")
            brand_id = record.brand_id
        finally:
            db.close()

    if source != "system":
        _verify_brand_access(brand_id, ctx, "enqueue_publishing")

    await _tracked_enqueue(
        "publish_content_to_wordpress",
        entity_id=record_id,
        brand_id=brand_id,
        ctx=ctx,
        source=source,
        entity_label="enqueue_publishing",
        business_entity_type="publishing_record",
        idempotency_prefix="publishing",
    )


async def enqueue_analytics_sync(
    job_id: str,
    brand_id: uuid.UUID | None = None,
    ctx: AuthContext | None = None,
    source: str = "user",
) -> None:
    """把 SEO/GA4 同步任务投递到 Redis 队列。

    安全：品牌来自数据库中的同步任务记录；队列参数只用于 Worker 执行期复核，
    不能成为品牌授权依据（Worker 会重新校验任务 brand_id 与记录 brand_id 一致）。
    """
    if brand_id is None:
        from app.models import AnalyticsSyncJob
        db = SessionLocal()
        try:
            job = db.get(AnalyticsSyncJob, job_id)
            if job is None:
                raise ValueError(f"同步任务 {job_id} 不存在")
            brand_id = job.brand_id
        finally:
            db.close()

    if source != "system":
        _verify_brand_access(brand_id, ctx, "enqueue_analytics_sync")

    await _tracked_enqueue(
        "sync_analytics_connection",
        entity_id=job_id,
        brand_id=brand_id,
        ctx=ctx,
        source=source,
        entity_label="enqueue_analytics_sync",
        business_entity_type="analytics_sync_job",
        idempotency_prefix="analytics_sync",
    )


# ============================================================
# Worker 执行阶段（arq 独立进程，无 HTTP 上下文）
# ============================================================

def _track_job_outcome(func):
    """P4-M26：任务函数结束时按真实结果回写 ARQ Job 记录的最终状态。

    业务成功以任务函数返回值为准；异常向上抛出（ARQ 负责重试），
    记录标记 failed 并保留错误摘要 —— 不假设 Job 存在即业务成功。
    """
    import functools

    @functools.wraps(func)
    async def wrapper(ctx: dict, job_params: dict | str) -> dict:
        from app.automation_operations import job_records

        _clear_current_system_credential()
        job_id = ctx.get("job_id")
        try:
            result = await func(ctx, job_params)
        except Exception as exc:
            _finalize_system_task(success=False, error=f"{type(exc).__name__}: {exc}")
            if job_id:
                try:
                    job_records.mark_finished(
                        str(job_id),
                        succeeded=False,
                        message=f"{type(exc).__name__}: {exc}",
                    )
                except Exception:  # noqa: BLE001
                    logger.exception("ARQ Job %s 失败状态写入异常", job_id)
            raise
        _finalize_system_task(
            success=not (isinstance(result, dict) and result.get("status") in {"rejected", "skipped"}),
            error="" if not isinstance(result, dict) else str(result.get("reason") or ""),
        )
        if job_id:
            try:
                succeeded = not (
                    isinstance(result, dict) and result.get("status") in {"rejected", "skipped"}
                )
                job_records.mark_finished(
                    str(job_id),
                    succeeded=succeeded,
                    message=None if succeeded else str(result.get("reason")),
                )
            except Exception:  # noqa: BLE001
                logger.exception("ARQ Job %s 最终状态写入异常", job_id)
        return result

    return wrapper


def _finalize_system_task(*, success: bool, error: str) -> None:
    """任务结束后写入系统身份终态（幂等；无凭证则跳过）。"""
    cred, fencing_version = _get_current_system_credential()
    if cred is None:
        return
    try:
        system_identity.complete_task(
            cred, success=success, error=error, fencing_version=fencing_version
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("系统任务 %s 终态写入失败: %s", cred.jti, exc)
    finally:
        _clear_current_system_credential()


# P4-M35：当前任务凭证上下文（Worker 单任务执行内有效）。
# 保存已验签的 SystemCredential + fencing_version，供 _verify_entity_and_authorize
# 领取、_track_job_outcome 完成时写入终态。
_CURRENT_SYSTEM_CREDENTIAL: dict = {}


def _set_current_system_credential(cred: SystemCredential | None, fencing_version: int = 0) -> None:
    _CURRENT_SYSTEM_CREDENTIAL["cred"] = cred
    _CURRENT_SYSTEM_CREDENTIAL["fencing"] = fencing_version


def _get_current_system_credential() -> tuple[SystemCredential | None, int]:
    return _CURRENT_SYSTEM_CREDENTIAL.get("cred"), _CURRENT_SYSTEM_CREDENTIAL.get("fencing", 0)


def _clear_current_system_credential() -> None:
    _CURRENT_SYSTEM_CREDENTIAL.clear()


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

    # P1-10E-R1：先验签与有效期，任何篡改/过期任务直接拒绝。
    _verify_job_signature(job_params, job_name)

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

    if source not in _ALLOWED_SOURCES:
        logger.error("[%s] 未知 source=%s，拒绝执行", job_name, source)
        raise PermissionError(f"[{job_name}] 未知 source={source}，拒绝执行")

    try:
        brand_uuid = uuid.UUID(str(brand_id_str))
    except (ValueError, TypeError, AttributeError) as exc:
        logger.error("[%s] brand_id 非法：%s", job_name, brand_id_str)
        raise PermissionError(f"[{job_name}] brand_id 非法，拒绝执行") from exc

    api_key_id = job_params.get("api_key_id")
    # P4-M26：Worker 执行期恢复追踪上下文（仅来自已验签参数，缺失即未关联）
    context = TraceContext.from_job_params(job_params)
    # P4-M35：解析系统身份凭证（不存在则 None，回退现有信任链）
    system_cred = system_identity.credential_from_dict(job_params.get("system_credential"))
    return {
        "entity_id": str(entity_id),
        "brand_id": brand_uuid,
        "source": source,
        "user_id": job_params.get("user_id"),
        # 仅作为身份标识；授权状态必须由 Worker 重新查库（P1-10F）
        "api_key_id": str(api_key_id) if api_key_id else None,
        "job_id": str(job_params.get("job_id") or ""),
        "fencing_token": str(job_params.get("job_id") or ""),
        "originating_run_id": (
            str(job_params.get("originating_run_id"))
            if job_params.get("originating_run_id") else None
        ),
        "trace_id": context.trace_id if context else None,
        "business_entity_type": job_params.get("business_entity_type"),
        "business_entity_id": job_params.get("business_entity_id"),
        "enqueue_token": job_params.get("enqueue_token"),
        "system_credential": system_cred,
    }


def _parse_job_uuid(value, entity_label: str, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise PermissionError(
            f"[{entity_label}] {field_name} 非法：{value!r}"
        ) from exc


def _verify_api_key_authorization(expected_brand_id: uuid.UUID,
                                   api_key_id_str: str | None,
                                   entity_label: str) -> None:
    """Worker 执行期 API Key 授权复核（P1-10F / U11）。

    权威来源是数据库当前记录，Redis 参数里的 org_id / role_code / 作用域快照一律不采信。
    fail-closed：缺失、格式错误、撤销、过期、跨组织、越作用域、未知 scope 模式 → 拒绝。
    """
    if not api_key_id_str:
        raise PermissionError(f"[{entity_label}] api_key 任务缺少 api_key_id，拒绝执行")
    key_id = _parse_job_uuid(api_key_id_str, entity_label, "api_key_id")

    from app.models import ApiKey, Brand

    with SessionLocal() as db:
        record = db.get(ApiKey, key_id)
        if record is None:
            raise PermissionError(f"[{entity_label}] API Key {key_id} 不存在，拒绝执行")
        if record.status != "active":
            raise PermissionError(
                f"[{entity_label}] API Key {key_id} 状态为 {record.status}，拒绝执行"
            )
        if record.revoked_at is not None:
            raise PermissionError(f"[{entity_label}] API Key {key_id} 已撤销，拒绝执行")
        if record.expires_at is not None:
            expires_at = record.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at < datetime.now(timezone.utc):
                raise PermissionError(f"[{entity_label}] API Key {key_id} 已过期，拒绝执行")
        if record.org_id is None:
            raise PermissionError(f"[{entity_label}] API Key {key_id} 缺少组织归属，拒绝执行")

        brand = db.get(Brand, expected_brand_id)
        if brand is None:
            raise PermissionError(
                f"[{entity_label}] 品牌 {expected_brand_id} 不存在，拒绝执行"
            )
        # 组织边界：目标 Brand 必须真实属于 Key 的组织
        if brand.org_id != record.org_id:
            raise PermissionError(
                f"[{entity_label}] 品牌 {expected_brand_id} 不属于 API Key 的组织，拒绝执行"
            )

        mode = record.brand_scope_mode
        if mode == "organization_all":
            # 组织已在上方校验一致，组织内全部品牌放行
            return
        if mode == "restricted":
            raw_scoped = record.scoped_brand_ids or []
            if not isinstance(raw_scoped, list):
                raise PermissionError(
                    f"[{entity_label}] API Key {key_id} 品牌作用域字段异常，拒绝执行"
                )
            scoped = {
                _parse_job_uuid(item, entity_label, "scoped_brand_ids")
                for item in raw_scoped
            }
            if expected_brand_id not in scoped:
                raise PermissionError(
                    f"[{entity_label}] 品牌 {expected_brand_id} 不在 API Key 作用域内，拒绝执行"
                )
            return
        raise PermissionError(
            f"[{entity_label}] 未知 brand_scope_mode={mode}，拒绝执行"
        )


def _verify_entity_and_authorize(entity_brand_id: uuid.UUID, expected_brand_id: uuid.UUID,
                                  source: str, user_id_str: str | None,
                                  entity_label: str,
                                  api_key_id_str: str | None = None,
                                  system_credential: SystemCredential | None = None) -> int:
    """Worker 执行前的二次校验：实体归属 + 主体授权（授权可能已撤销）。

    fail-closed：任何校验失败都拒绝执行。
    返回 system 任务领取后的 fencing_version（非 system 返回 0）。
    """
    # 1. 实体归属必须与入队时的 brand_id 一致（防篡改/跨租户）
    if entity_brand_id != expected_brand_id:
        raise PermissionError(
            f"[{entity_label}] 实体 brand_id {entity_brand_id} 与任务参数 {expected_brand_id} 不匹配"
        )

    # 2. 按主体类型复核授权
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
        return 0
    elif source == "api_key":
        # 数据库当前 Key 记录是执行期身份与授权状态的唯一权威来源
        _verify_api_key_authorization(expected_brand_id, api_key_id_str, entity_label)
        return 0
    elif source == "system":
        return _verify_system_credential(expected_brand_id, entity_label, system_credential)
    else:
        raise PermissionError(f"[{entity_label}] 未知 source={source}，拒绝执行")


def _verify_system_credential(expected_brand_id: uuid.UUID, entity_label: str,
                              cred: SystemCredential | None) -> int:
    """系统任务身份验证链（P4-M35-R1，fail-closed）。

    - 凭证存在：完整验证（验签 → 主体状态 → scope → nonce → 原子领取 fencing），
      任一环节失败抛 SystemIdentityError；
    - 凭证缺失：
        * 生产环境（APP_ENV=production）：**拒绝执行**，不得回退 ARQ HMAC 信任链；
        * 非生产环境（开发/测试）：仅当显式兼容旧任务时按现有 ARQ HMAC 信任链
          （M17/M25/M26/M34）执行，仅校验 brand_id。
    返回领取后的 fencing_version（无凭证且非生产返回 0）。
    """
    if cred is None:
        if settings.is_production:
            raise PermissionError(
                f"[{entity_label}] 生产环境系统任务缺少系统身份凭证，"
                "拒绝执行（禁止回退 ARQ HMAC 信任链）"
            )
        # 兼容路径：旧系统任务（无独立凭证）依赖 ARQ HMAC 签名 + brand_id 归属校验
        return 0
    try:
        verified = system_identity.verify_credential(cred)
        if verified.expected_entity_brand_id != expected_brand_id:
            raise SystemIdentityError(
                f"系统任务凭证品牌 {verified.expected_entity_brand_id} 与任务参数 "
                f"{expected_brand_id} 不匹配"
            )
        system_identity.consume_nonce(verified)
        fencing_version = system_identity.claim_task(
            verified, worker_instance_id=entity_label
        )
    except SystemIdentityError as exc:
        raise PermissionError(f"[{entity_label}] 系统身份验证失败: {exc}") from exc
    _set_current_system_credential(verified, fencing_version)
    return fencing_version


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
                "process_document", parsed["api_key_id"],
                system_credential=parsed.get("system_credential"),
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
                "run_website_audit", parsed["api_key_id"],
                system_credential=parsed.get("system_credential"),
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
                "run_ai_test_task", parsed["api_key_id"],
                system_credential=parsed.get("system_credential"),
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
                "generate_content_asset", parsed["api_key_id"],
                system_credential=parsed.get("system_credential"),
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

    # system 主体在任何实体读取之前即拒绝：未建立显式品牌范围与工具白名单。
    if parsed["source"] == "system":
        logger.warning("run_growth_agent 拒绝 system 主体：未建立显式品牌范围与工具白名单")
        return {"status": "rejected", "reason": "system_agent_tool_execution_denied"}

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
                "run_growth_agent", parsed["api_key_id"],
                system_credential=parsed.get("system_credential"),
            )
        except PermissionError as exc:
            logger.warning("run_growth_agent 授权失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}

        source = parsed["source"]
        if source == "user":
            if not parsed["user_id"]:
                return {"status": "rejected", "reason": "missing user_id"}
            subject_type = "jwt"
            subject_id = parsed["user_id"]
        elif source == "api_key":
            if not parsed["api_key_id"]:
                return {"status": "rejected", "reason": "missing api_key_id"}
            subject_type = "api_key"
            subject_id = parsed["api_key_id"]
        else:
            return {"status": "rejected", "reason": f"unsupported source={source}"}

        try:
            claim_receipt = _claim_agent_run_fencing_token(
                entity_id, parsed["job_id"],
                source=source, subject_type=subject_type, subject_id=subject_id,
            )
            worker_claim = seal_worker_claim(claim_receipt)
        except PermissionError as exc:
            logger.warning("run_growth_agent fencing 校验失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}

        from app.auth.tool_context import context_for_worker
        try:
            tool_context = context_for_worker(worker_claim)
        except PermissionError as exc:
            logger.warning("run_growth_agent Worker Claim 证明校验失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}

        logger.info("执行增长 Agent 任务: %s (brand=%s, source=%s)",
                     entity_id, expected_brand_id, parsed["source"])
        import asyncio
        from app.growth.orchestrator import run_agent as _run_agent
        return await asyncio.to_thread(_run_agent, entity_id, tool_context)
    finally:
        db.close()


async def publish_content_to_wordpress(ctx: dict, job_params: dict | str) -> dict:
    """执行 WordPress 发布任务。

    P4-M07-WP1：
    - 执行前复核任务签名、品牌归属与记录归属（复用现有 Worker 信任链）；
    - 业务闸门（审批状态、站点启用、凭证）由 `execute_publish` 在行锁内复核；
    - 所有异常收敛为返回值，避免 ARQ 自动重试造成重复建文（幂等状态机自收敛）。
    """
    try:
        parsed = _validate_job_params(job_params, "publish_content_to_wordpress")
    except PermissionError:
        logger.warning("publish_content_to_wordpress 授权校验失败，跳过")
        return {"status": "rejected", "reason": "auth_validation_failed"}

    entity_id = parsed["entity_id"]
    expected_brand_id = parsed["brand_id"]

    from app.models import PublishingRecord
    db = SessionLocal()
    try:
        record = db.get(PublishingRecord, entity_id)
        if record is None:
            logger.warning("发布记录 %s 不存在，跳过", entity_id)
            return {"status": "skipped", "reason": "entity_not_found"}

        try:
            _verify_entity_and_authorize(
                record.brand_id, expected_brand_id,
                parsed["source"], parsed["user_id"],
                "publish_content_to_wordpress", parsed["api_key_id"],
                system_credential=parsed.get("system_credential"),
            )
        except PermissionError as exc:
            logger.warning("publish_content_to_wordpress 授权失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}

        record_id = record.id
    finally:
        db.close()

    logger.info("执行 WordPress 发布任务: %s (brand=%s, source=%s)",
                record_id, expected_brand_id, parsed["source"])
    from app.publishing.service import execute_publish
    try:
        return await execute_publish(record_id)
    except Exception:  # pragma: no cover - execute_publish 内部已收敛
        logger.exception("WordPress 发布任务异常: %s", record_id)
        return {"status": "failed", "reason": "worker_error"}


async def enqueue_content_schedule(schedule_id: uuid.UUID, brand_id: uuid.UUID, params: dict) -> str | None:
    """经现有签名/有效期信任链投递内容排期执行任务。"""
    redis = await create_pool(get_redis_settings())
    try:
        job = await redis.enqueue_job("execute_content_schedule", params)
    finally:
        await redis.aclose()
    return (job.job_id if hasattr(job, "job_id") else str(job)) if job else None


async def dispatch_due_content_schedules(ctx: dict) -> dict:
    """周期扫描到期排期：数据库行锁原子领取，避免多 Worker 重复分发。"""
    from app.models import ContentSchedule

    current = datetime.now(timezone.utc)
    claims: list[tuple[uuid.UUID, dict]] = []
    db = SessionLocal()
    try:
        rows = db.execute(
            select(ContentSchedule)
            .where(
                ContentSchedule.schedule_status == "scheduled",
                ContentSchedule.scheduled_at <= current,
            )
            .order_by(ContentSchedule.scheduled_at)
            .limit(50)
            .with_for_update(skip_locked=True)
        ).scalars().all()
        for row in rows:
            params = _build_job_params(
                row.id, row.brand_id, None, "system", "dispatch_content_schedule",
                task_type="execute_content_schedule",
            )
            row.schedule_status = "dispatching"
            row.dispatched_at = current
            row.claim_token = params["job_id"]
            row.updated_by = "system"
            row.last_error_code = None
            row.last_error_message = None
            claims.append((row.id, params))
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    dispatched = 0
    for schedule_id, params in claims:
        try:
            arq_job_id = await enqueue_content_schedule(schedule_id, params["brand_id"], params)
        except Exception as exc:
            logger.warning("内容排期 %s 入队失败: %s", schedule_id, exc)
            with SessionLocal() as fail_db:
                row = fail_db.get(ContentSchedule, schedule_id)
                if (row is not None and row.schedule_status == "dispatching"
                        and row.claim_token == params["job_id"]):
                    row.schedule_status = "scheduled"
                    row.claim_token = None
                    row.worker_job_id = None
                    row.dispatched_at = None
                    row.last_error_code = "enqueue_failed"
                    row.last_error_message = str(exc)[:500]
                    fail_db.commit()
            continue
        with SessionLocal() as update_db:
            row = update_db.get(ContentSchedule, schedule_id)
            if row is not None and row.claim_token == params["job_id"]:
                row.worker_job_id = arq_job_id
                update_db.commit()
        dispatched += 1
    return {"claimed": len(claims), "dispatched": dispatched}


async def execute_content_schedule(ctx: dict, job_params: dict | str) -> dict:
    """执行定时排期：复用 Worker 签名/品牌校验，并由 DB claim token 做 fencing。"""
    from app.content_factory import content_calendar_service as calendar_service
    from app.models import ContentSchedule

    try:
        parsed = _validate_job_params(job_params, "execute_content_schedule")
    except PermissionError:
        logger.warning("execute_content_schedule 授权校验失败，跳过")
        return {"status": "rejected", "reason": "auth_validation_failed"}

    entity_id = parsed["entity_id"]
    expected_brand_id = parsed["brand_id"]
    claim_token = parsed["fencing_token"]
    db = SessionLocal()
    try:
        schedule = db.get(ContentSchedule, entity_id)
        if schedule is None:
            return {"status": "skipped", "reason": "entity_not_found"}
        try:
            _verify_entity_and_authorize(
                schedule.brand_id, expected_brand_id, parsed["source"],
                parsed["user_id"], "execute_content_schedule", parsed["api_key_id"],
                system_credential=parsed.get("system_credential"),
            )
        except PermissionError as exc:
            logger.warning("execute_content_schedule 品牌校验失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}
        schedule_id = schedule.id
    finally:
        db.close()

    try:
        return await calendar_service.run_due_schedule(
            schedule_id, expected_brand_id=expected_brand_id, claim_token=claim_token
        )
    except Exception as exc:
        logger.exception("内容排期 %s 执行异常", schedule_id)
        return {"status": "failed", "reason": f"worker_error:{type(exc).__name__}"}


async def recover_stale_content_schedules(ctx: dict) -> dict:
    """Worker 重启/超时恢复，只重置未确认任务，不触发新的外部发布。"""
    from app.content_factory import content_calendar_service as calendar_service
    try:
        return calendar_service.recover_stale_schedules()
    except Exception as exc:
        logger.exception("内容排期恢复扫描失败")
        return {"status": "failed", "reason": str(exc)}


async def sync_analytics_connection(ctx: dict, job_params: dict | str) -> dict:
    """执行 SEO/GA4 同步任务。

    复用现有 Worker 信任链：签名、有效期、实体归属与主体授权全部复核；
    真正的同步动作在 `app.analytics.service.run_sync_job` 中完成，
    数据库是任务状态的事实来源，失败不会被标记为成功。
    """
    try:
        parsed = _validate_job_params(job_params, "sync_analytics_connection")
    except PermissionError:
        logger.warning("sync_analytics_connection 授权校验失败，跳过")
        return {"status": "rejected", "reason": "auth_validation_failed"}

    entity_id = parsed["entity_id"]
    expected_brand_id = parsed["brand_id"]

    from app.models import AnalyticsSyncJob
    db = SessionLocal()
    try:
        job = db.get(AnalyticsSyncJob, entity_id)
        if job is None:
            logger.warning("同步任务 %s 不存在，跳过", entity_id)
            return {"status": "skipped", "reason": "entity_not_found"}
        try:
            _verify_entity_and_authorize(
                job.brand_id, expected_brand_id,
                parsed["source"], parsed["user_id"],
                "sync_analytics_connection", parsed["api_key_id"],
                system_credential=parsed.get("system_credential"),
            )
        except PermissionError as exc:
            logger.warning("sync_analytics_connection 授权失败: %s", exc)
            return {"status": "rejected", "reason": str(exc)}
        job_uuid = job.id
    finally:
        db.close()

    import asyncio
    from app.analytics.service import run_sync_job
    try:
        return await asyncio.to_thread(run_sync_job, job_uuid)
    except Exception as exc:  # pragma: no cover - run_sync_job 内部已收敛
        logger.exception("同步任务 %s 异常", job_uuid)
        return {"status": "failed", "reason": f"worker_error:{type(exc).__name__}"}


async def sync_due_analytics_connections(ctx: dict) -> dict:
    """周期扫描：为到期的已连接数据源创建并投递同步任务。

    数据库是事实来源：已有排队/运行中任务的连接不会重复入队；
    最近同步成功过的连接不动，避免把配额浪费在重复拉取上。
    """
    from app.models import AnalyticsConnection, AnalyticsSyncJob

    current = datetime.now(timezone.utc)
    cutoff = current - timedelta(hours=20)
    today = current.date()
    window_days = max(1, int(settings.analytics_sync_default_days))
    date_from = today - timedelta(days=window_days - 1)

    created: list[tuple[uuid.UUID, uuid.UUID, dict]] = []
    db = SessionLocal()
    try:
        candidates = db.execute(
            select(AnalyticsConnection)
            .where(
                AnalyticsConnection.connection_status == "connected",
                AnalyticsConnection.encrypted_credentials.is_not(None),
            )
            .order_by(AnalyticsConnection.last_sync_at.asc().nulls_first())
            .limit(25)
        ).scalars().all()
        for connection in candidates:
            last_sync = connection.last_sync_at
            if last_sync is not None and last_sync > cutoff:
                continue
            pending = db.scalar(
                select(AnalyticsSyncJob.id).where(
                    AnalyticsSyncJob.connection_id == connection.id,
                    AnalyticsSyncJob.sync_status.in_(("queued", "running")),
                )
            )
            if pending is not None:
                continue
            job = AnalyticsSyncJob(
                connection_id=connection.id,
                brand_id=connection.brand_id,
                provider=connection.provider,
                date_from=date_from,
                date_to=today,
                sync_status="queued",
                triggered_by="scheduler",
            )
            db.add(job)
            db.flush()
            params = _build_job_params(
                job.id, connection.brand_id, None, "system", "sync_due_analytics_connections",
                task_type="sync_analytics_connection",
            )
            created.append((job.id, connection.brand_id, params))
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    dispatched = 0
    for job_id, _brand_id, params in created:
        try:
            redis = await create_pool(get_redis_settings())
            try:
                await redis.enqueue_job("sync_analytics_connection", params)
            finally:
                await redis.aclose()
            dispatched += 1
        except Exception as exc:
            logger.warning("同步任务 %s 入队失败: %s", job_id, exc)
            with SessionLocal() as fail_db:
                row = fail_db.get(AnalyticsSyncJob, job_id)
                if row is not None and row.sync_status == "queued":
                    row.sync_status = "failed"
                    row.error_code = "ENQUEUE_FAILED"
                    row.error_message = str(exc)[:500]
                    row.completed_at = datetime.now(timezone.utc)
                    fail_db.commit()
    return {"created": len(created), "dispatched": dispatched}


async def scan_seo_opportunities(ctx: dict) -> dict:
    """周期扫描各品牌的真实搜索数据，生成/推进 SEO 优化任务。

    只读取 M12 已持久化的数据；没有已连接数据源的品牌会被跳过（不生成虚构机会）。
    任务插入受"同内容+同类型未完成任务"部分唯一索引保护，重复扫描不会产生重复待办。
    """
    from app.models import Brand
    from app.seo_optimization import service as seo_service

    scanned = 0
    created = 0
    skipped = 0
    failures = 0
    db = SessionLocal()
    try:
        brands = db.execute(select(Brand).limit(100)).scalars().all()
    finally:
        db.close()

    for brand in brands:
        with SessionLocal() as brand_db:
            system_ctx = AuthContext(
                auth_type="system",
                brand_ids={brand.id},
                permission_codes={"content.view", "content.edit"},
                is_super_admin=False,
            )
            try:
                result = seo_service.scan_opportunities(brand_db, system_ctx, brand_id=brand.id)
                brand_db.commit()
                scanned += 1
                created += int(result.get("created") or 0)
                skipped += int(result.get("skipped_duplicate") or 0)
            except Exception as exc:  # 单品牌失败不影响其它品牌
                brand_db.rollback()
                failures += 1
                logger.warning("seo opportunity scan failed for brand %s: %s", brand.id, exc)
    return {"scanned": scanned, "created": created, "skipped": skipped, "failed": failures}


async def purge_tracking_retention(ctx: dict) -> dict:
    """P4-M14：按各追踪属性的保留期清理过期第一方事件/会话/访客。

    数据保留期是隐私约束的一部分，因此由周期任务兜底执行，不依赖人工操作。
    """
    from app.tracking import service as tracking_service

    result = tracking_service.purge_all_brands()
    logger.info("tracking retention purge: %s", result)
    return result


async def run_governance_schedules(ctx: dict) -> dict:
    """P4-M24：治理预警自动巡检——生成到期执行并原子领取后执行。

    巡检只调用 M23 正式治理扫描服务（不复制冲突检测算法），
    扫描失败不会被当成"没有风险"，重试上限后进入人工处理。
    """
    from app.automation_governance.alerting import worker as governance_worker

    db = SessionLocal()
    try:
        result = governance_worker.run_due_schedules(db, worker_id="governance-worker")
        db.commit()
    except Exception as exc:  # noqa: BLE001 - 周期任务失败必须留日志，交由 ARQ 重试
        db.rollback()
        logger.exception("governance schedule dispatch failed")
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
    finally:
        db.close()
    logger.info("governance schedule dispatch: %s", result.get("enqueue"))
    return result


async def recover_stale_governance_runs(ctx: dict) -> dict:
    """P4-M24：Worker 重启后恢复未完成的治理巡检（租约过期的执行重新排队）。"""
    from app.automation_governance.alerting import worker as governance_worker

    db = SessionLocal()
    try:
        result = governance_worker.recover_stale_runs(db)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("governance stale run recovery failed")
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
    finally:
        db.close()
    return result


# P4-M30：实验运行监控自动巡检与租约恢复
async def run_experiment_monitoring(ctx: dict) -> dict:
    """P4-M30：按品牌隔离生成到期巡检槽位并原子领取执行。"""
    from app.growth_experiment_monitoring.inspection import run_due_inspections

    db = SessionLocal()
    try:
        result = run_due_inspections(db, worker_id="experiment-monitor")
    except Exception as exc:  # noqa: BLE001 - 周期任务失败必须留日志，交由 ARQ 重试
        db.rollback()
        logger.exception("experiment monitoring dispatch failed")
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
    finally:
        db.close()
    logger.info("experiment monitoring dispatch: %s", result)
    return result


async def recover_stale_experiment_monitoring(ctx: dict) -> dict:
    """P4-M30：回收租约过期的实验巡检任务，支持 Worker 失败后恢复。"""
    from app.growth_experiment_monitoring.inspection import (
        recover_stale_inspection_runs,
    )

    db = SessionLocal()
    try:
        result = recover_stale_inspection_runs(db)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("experiment monitoring stale recovery failed")
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
    finally:
        db.close()
    return result


# P4-M25：Worker 生命周期钩子（延迟导入，避免循环依赖；观测失败不阻断 Worker）
async def _m25_on_startup(ctx: dict) -> None:
    from app.automation_operations import worker as operations_worker

    await operations_worker.on_worker_startup(ctx)


async def _m25_on_shutdown(ctx: dict) -> None:
    from app.automation_operations import worker as operations_worker

    await operations_worker.on_worker_shutdown(ctx)


async def _m25_after_job_end(ctx: dict) -> None:
    from app.automation_operations import worker as operations_worker

    await operations_worker.record_job_outcome(ctx)


async def _m25_heartbeat_tick(ctx: dict) -> dict:
    from app.automation_operations import worker as operations_worker

    return await operations_worker.heartbeat_tick(ctx)


async def _m26_on_job_start(ctx: dict) -> None:
    """P4-M26：标记执行权归属；P4-M27：登记真实并发占用与开始时间。"""
    from time import monotonic

    from app.automation_operations import job_records, worker as operations_worker

    ctx["_m27_started_at"] = monotonic()
    tracker = operations_worker.get_tracker()
    db = SessionLocal()
    try:
        tracker.set_concurrency(db, delta=1)
    except Exception:  # noqa: BLE001 - 容量统计失败不得中断业务执行
        logger.exception("capacity concurrency record failed")
        db.rollback()
    finally:
        db.close()

    job_id = ctx.get("job_id")
    if not job_id:
        return
    try:
        job_records.mark_started(
            str(job_id),
            worker_instance_id=operations_worker.current_instance_id(),
            job_try=int(ctx.get("job_try") or 1),
        )
    except Exception:  # noqa: BLE001 - 追踪写入失败不得中断业务执行
        logger.exception("ARQ Job %s 开始记录写入失败", job_id)


async def _m26_after_job_end(ctx: dict) -> None:
    """P4-M26：保留 M25 的任务结果计数（最终状态由任务函数按真实结果回写）。"""
    from app.automation_operations import worker as operations_worker

    await operations_worker.record_job_outcome(ctx)


async def _m27_capacity_tick(ctx: dict) -> dict:
    """P4-M27：周期采集容量快照并执行自动保护（只写控制面数据）。"""
    from app.automation_capacity.protection import capacity_tick
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        result = capacity_tick(db)
        return result
    except Exception:  # noqa: BLE001 - 容量治理失败不得中断其他调度
        logger.exception("capacity tick failed")
        db.rollback()
        return {"status": "failed"}
    finally:
        db.close()


# P4-M35：运行告警规则巡检（评估 collect_metrics → 持久化 OpsAlertEvent）。
# fail-open：告警引擎异常不阻断 Worker。
async def _m35_alert_scan(ctx: dict) -> dict:
    from app.monitoring import alerts as alert_engine

    return alert_engine.run_alert_evaluation()


class WorkerSettings:
    redis_settings = get_redis_settings()
    functions = [
        _track_job_outcome(process_document),
        _track_job_outcome(run_website_audit),
        _track_job_outcome(run_ai_test_task),
        _track_job_outcome(generate_content_asset),
        _track_job_outcome(run_growth_agent),
        _track_job_outcome(publish_content_to_wordpress),
        execute_content_schedule,
        _track_job_outcome(sync_analytics_connection),
        scan_seo_opportunities,
        purge_tracking_retention,
        dispatch_due_automation_events,
        dispatch_due_automation_runs,
        run_governance_schedules,
        recover_stale_governance_runs,
        _m25_heartbeat_tick,
        # P4-M30：增长实验运行监控自动巡检与租约恢复
        run_experiment_monitoring,
        recover_stale_experiment_monitoring,
        # P4-M34：增长闭环步骤执行与崩溃恢复
        dispatch_growth_loop_steps,
        recover_stale_growth_loop_steps,
    ]
    # P4-M10：数据库是排期事实来源，Worker 重启后仍可由周期扫描恢复。
    # P4-M12：数据源同步同样以数据库任务记录为准，按到期时间增量补采。
    cron_jobs = [
        cron(dispatch_due_content_schedules, second={0, 30}),
        cron(recover_stale_content_schedules, second=0),
        cron(dispatch_due_automation_events, second={15, 45}),
        # P4-M17-R1：阶段二——运行实例真实执行（与事件扫描分离，不把"创建实例"当"执行完成"）
        cron(dispatch_due_automation_runs, second={5, 35}),
        cron(sync_due_analytics_connections, hour={3}, minute={20}),
        cron(scan_seo_opportunities, hour={4}, minute={10}),
        cron(purge_tracking_retention, hour={4}, minute={30}),
        # P4-M24：治理预警自动巡检（每分钟检查到期计划 + 恢复租约过期的执行）
        cron(run_governance_schedules, second={0, 30}),
        cron(recover_stale_governance_runs, second=15),
        # P4-M25：Worker 心跳（每 15 秒刷新本实例，服务端时间判定在线/失联）
        cron(_m25_heartbeat_tick, second={0, 15, 30, 45}),
    ]
    max_tries = 3
    job_timeout = 600
    retry_jobs = True
    # P4-M27: 真实并发能力；Worker 注册时申报，容量使用率据此计算
    max_jobs = int(os.getenv("ARQ_MAX_JOBS", "16"))
    # P4-M27: 容量快照与自动保护周期任务
    cron_jobs.append(cron(_m27_capacity_tick, second={0, 30}))
    # P4-M30：实验运行监控自动巡检 + 租约过期恢复
    cron_jobs.append(cron(run_experiment_monitoring, second={0, 30}))
    cron_jobs.append(cron(recover_stale_experiment_monitoring, second=45))
    # P4-M34：增长闭环步骤周期领取执行 + 崩溃租约恢复（避免依赖 n8n 在线驱动状态机）
    cron_jobs.append(cron(dispatch_growth_loop_steps, second={2, 12, 22, 32, 42, 52}))
    cron_jobs.append(cron(recover_stale_growth_loop_steps, second={7, 37}))
    # P4-M35：运行告警规则巡检（每 2 分钟评估一次，持久化可读取告警事件）
    cron_jobs.append(cron(_m35_alert_scan, minute={0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 34, 36, 38, 40, 42, 44, 46, 48, 50, 52, 54, 56, 58}))
    # P4-M25：Worker 运行状态观测（启动登记新实例 / 关闭标记停止 / 任务结果计数）
    on_startup = _m25_on_startup
    on_shutdown = _m25_on_shutdown
    on_job_start = _m26_on_job_start
    after_job_end = _m26_after_job_end
