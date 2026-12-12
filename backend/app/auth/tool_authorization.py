"""P1-10E-R1：统一工具授权服务。

所有工具在 IMPL 执行前必须经过本模块；任何无法完成的检查均 fail-closed。
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select

from app.auth.tool_context import (
    ToolExecutionContext,
    reload_api_key_principal,
    reload_jwt_principal,
    trust_level,
)
from app.auth.worker_claim import validate_worker_claim
from app.core.config import settings
from app.db.session import SessionLocal
from app.models import (
    AgentRun,
    ApprovalRequest,
    AuthoritySource,
    Brand,
    ContentAsset,
    ContentTopic,
    GrowthRetest,
    GrowthTask,
    KnowledgeChunk,
    KnowledgeDocument,
)

logger = logging.getLogger("auth.tool.authorization")

_PRODUCTION_SOURCES = frozenset({
    "http", "orchestrator", "executor", "worker_user", "worker_api_key",
})
_TEST_SOURCES = frozenset({"test"})

# 与 executor 保持一致的"外部副作用动作"集合；这些动作即使任务未标记
# requires_approval，也必须具备与主体绑定的有效审批。
APPROVAL_REQUIRED_ACTIONS = frozenset({
    "manual_website_fix", "external_publish", "batch_run", "authority_scan",
})

# 仅来自 migration 0011/0012 中真实存在的权限码，禁止新增猜测码。
TOOL_PERMISSIONS: dict[str, str] = {
    "brand_init": "brand.edit",
    "brand_scan": "brand.view",
    "website_audit": "website_audit.run",
    "knowledge_search": "knowledge.view",
    "content_generate": "content.edit",
    "content_validate": "content.edit",
    "authority_scan": "authority.edit",
    "ai_test_run": "ai_test.run",
    "competitor_scan": "competitor.view",
    "growth_plan": "growth.run",
    "task_execute": "growth.run",
    "growth_report": "report.view",
    "growth_diagnose": "growth.run",
    "growth_strategies": "growth.run",
    "growth_plan_create": "growth.edit",
    "growth_retest": "growth.run",
    "growth_cockpit": "dashboard.view",
}

_UNTRUSTED_PAYLOAD_KEYS = frozenset({
    "execution_context", "auth_context", "tool_context", "actor_id", "actor_type",
    "auth_type", "api_key_id", "org_id", "allowed_brand_ids", "brand_ids",
    "permission_codes", "is_super_admin", "delegated_by", "fencing_token",
    "authorization_timestamp", "expires_at", "originating_run_id", "request_id",
    "job_id", "worker_claim", "invocation_id", "_trust", "_issuer",
})


@dataclass(frozen=True, slots=True)
class AuthorizationResult:
    allowed: bool
    reason: str
    brand_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    name: str
    required_permission: str
    brand_source: str
    resource_loader: str | None
    side_effect: str
    requires_approval: bool
    allowed_execution_sources: frozenset[str]
    approval_action: str | None = None


def _policy(name: str, *, brand_source: str = "payload", resource_loader: str | None = None,
            side_effect: str = "read", requires_approval: bool = False,
            approval_action: str | None = None) -> ToolPolicy:
    return ToolPolicy(
        name=name,
        required_permission=TOOL_PERMISSIONS.get(name, ""),
        brand_source=brand_source,
        resource_loader=resource_loader,
        side_effect=side_effect,
        requires_approval=requires_approval,
        allowed_execution_sources=frozenset(_PRODUCTION_SOURCES | _TEST_SOURCES),
        approval_action=approval_action,
    )


TOOL_POLICIES: dict[str, ToolPolicy] = {
    "brand_init": _policy("brand_init", side_effect="write"),
    "brand_scan": _policy("brand_scan"),
    "website_audit": _policy("website_audit", side_effect="write"),
    "knowledge_search": _policy("knowledge_search", resource_loader="knowledge_search"),
    "content_generate": _policy("content_generate", resource_loader="content_topic", side_effect="write"),
    "content_validate": _policy("content_validate", resource_loader="content_asset"),
    "authority_scan": _policy(
        "authority_scan", resource_loader="authority_source", side_effect="external",
        requires_approval=True, approval_action="authority_scan",
    ),
    "ai_test_run": _policy("ai_test_run", side_effect="external"),
    "competitor_scan": _policy("competitor_scan"),
    "growth_plan": _policy("growth_plan", side_effect="write"),
    "task_execute": _policy(
        "task_execute", resource_loader="growth_task", side_effect="external",
        requires_approval=True, approval_action=None,
    ),
    "growth_report": _policy("growth_report"),
    "growth_diagnose": _policy("growth_diagnose"),
    "growth_strategies": _policy("growth_strategies", side_effect="write"),
    "growth_plan_create": _policy("growth_plan_create", side_effect="write"),
    "growth_retest": _policy("growth_retest", brand_source="resource", resource_loader="growth_retest"),
    "growth_cockpit": _policy("growth_cockpit"),
}


def audit_authorization(*, tool: str, context: ToolExecutionContext | None,
                        brand_id: uuid.UUID | None, permission: str | None,
                        allowed: bool, reason: str) -> None:
    """结构化授权审计日志；拒绝以 WARNING 记录，允许以 INFO 记录。"""
    log = logger.info if allowed else logger.warning
    log(
        "tool_authorization tool=%s allowed=%s reason=%s",
        tool, allowed, reason,
        extra={
            "tool": tool,
            "allowed": allowed,
            "reason": reason,
            "actor_type": getattr(context, "actor_type", None),
            "actor_id": getattr(context, "actor_id", None),
            "auth_type": getattr(context, "auth_type", None),
            "api_key_id": str(getattr(context, "api_key_id", None) or ""),
            "brand_id": str(brand_id or ""),
            "permission": permission or "",
            "execution_source": getattr(context, "execution_source", None),
            "originating_run_id": str(getattr(context, "originating_run_id", None) or ""),
            "delegated_by": getattr(context, "delegated_by", None),
            "fencing_token": getattr(context, "fencing_token", None),
            "request_id": getattr(context, "request_id", None),
            "job_id": getattr(context, "job_id", None),
        },
    )


def _deny(tool: str, context: ToolExecutionContext | None, reason: str,
          permission: str | None = None, brand_id: uuid.UUID | None = None) -> AuthorizationResult:
    audit_authorization(
        tool=tool, context=context, brand_id=brand_id,
        permission=permission, allowed=False, reason=reason,
    )
    return AuthorizationResult(allowed=False, reason=reason, brand_id=brand_id)


def _parse_uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _revalidate(context: ToolExecutionContext, trusted: str):
    """每次工具调用都重新查库；测试上下文跳过数据库主体快照校验。"""
    if trusted == "test":
        return None
    if context.auth_type == "jwt":
        return reload_jwt_principal(context.actor_id or "")
    if context.auth_type == "api_key":
        return reload_api_key_principal(context.api_key_id or context.actor_id or "")
    raise PermissionError(f"未知 auth_type={context.auth_type}")


def _reviewer_matches(reviewer: str | None, context: ToolExecutionContext) -> bool:
    if not reviewer:
        return False
    actor = context.actor_id or ""
    candidates = {actor, f"user:{actor}", f"api_key:{actor}"}
    if context.api_key_id:
        candidates.add(str(context.api_key_id))
        candidates.add(f"api_key:{context.api_key_id}")
    return reviewer in candidates


def approval_reviewer_matches(reviewer: str | None, context: ToolExecutionContext) -> bool:
    """供 executor 复用：审批 reviewer 必须绑定当前执行主体。"""
    return _reviewer_matches(reviewer, context)


def _find_approval(db, *, brand_id: uuid.UUID, action_type: str,
                   context: ToolExecutionContext,
                   task_id: uuid.UUID | None = None) -> bool:
    stmt = select(ApprovalRequest).where(
        ApprovalRequest.brand_id == brand_id,
        ApprovalRequest.action_type == action_type,
        ApprovalRequest.status == "approved",
    )
    if task_id is not None:
        stmt = stmt.where(ApprovalRequest.task_id == task_id)
    rows = db.execute(stmt.order_by(ApprovalRequest.reviewed_at.desc())).scalars().all()
    return any(_reviewer_matches(row.reviewer, context) for row in rows)


def _check_run_binding(db, context: ToolExecutionContext, trusted: str,
                       target_brand: uuid.UUID) -> str | None:
    if trusted == "test":
        return None
    delegated = bool(context.delegated_by) or context.execution_source.startswith("worker_")
    # fencing token 只能来自 Worker 原子领取后签发的证明；HTTP/普通派生上下文
    # 即使伪造 run_id/job_id/token 字符串也一律拒绝。
    if context.fencing_token and context.originating_run_id is None:
        return "fencing token 缺少 run 绑定，拒绝执行"
    if delegated and not (context.fencing_token and (context.job_id or context.originating_run_id)):
        return "委托执行缺少 job/run 绑定与 fencing token"
    if context.fencing_token and context.worker_claim is None:
        return "fencing token 缺少有效 Worker Claim 证明，拒绝执行"
    if delegated and context.worker_claim is None:
        return "委托执行缺少 Worker Claim 证明，拒绝执行"
    if context.originating_run_id is None:
        return None

    proof = context.worker_claim
    if proof is not None:
        if context.execution_source == "http":
            return "HTTP 上下文不得携带 Worker Claim 证明"
        validate_worker_claim(proof, db=db)
        if proof.run_id != context.originating_run_id:
            return "Worker Claim 与上下文 run 绑定不一致"
        if proof.job_id != context.job_id:
            return "Worker Claim 与上下文 job 绑定不一致"
        if proof.claim_token != context.fencing_token:
            return "fencing token 与 AgentRun 绑定不一致"
        if proof.subject_type != context.auth_type or proof.subject_id != context.actor_id:
            return "Worker Claim 与上下文主体绑定不一致"

    run = db.get(AgentRun, context.originating_run_id)
    if run is None:
        return "绑定的 AgentRun 不存在"
    if run.brand_id != target_brand:
        return "AgentRun 品牌与目标品牌不一致"
    if run.status not in {"queued", "running"}:
        return "绑定的 AgentRun 已结束或状态无效"
    results = dict(run.results or {})
    fenced = results.get("fencing_token")
    if delegated and not fenced:
        return "AgentRun 未绑定有效 fencing token"
    if fenced and fenced != context.fencing_token:
        return "fencing token 与 AgentRun 绑定不一致"
    if proof is not None:
        if str(results.get("claimed_job_id") or "") != proof.job_id:
            return "Worker Claim 的 claimed_job_id 与当前任务不一致"
        subject = results.get("claimed_subject")
        if (
            not isinstance(subject, dict)
            or subject.get("auth_type") != proof.subject_type
            or str(subject.get("subject_id") or "") != proof.subject_id
        ):
            return "Worker Claim 的 claimed_subject 与上下文主体不一致"
    return None


def _resource_key(payload: dict, key: str) -> tuple[uuid.UUID | None, str | None]:
    """资源主键必须先解析为合法 UUID，避免非法值触发数据库异常而非明确拒绝。"""
    value = _parse_uuid((payload or {}).get(key))
    if value is None:
        return None, f"{key} 缺失或非法 UUID"
    return value, None


def _load_resource_brand(db, loader: str, payload: dict,
                         target_brand: uuid.UUID | None) -> tuple[uuid.UUID | None, str | None]:
    if loader == "authority_source":
        source_id, error = _resource_key(payload, "source_id")
        if error:
            return None, error
        source = db.get(AuthoritySource, source_id)
        if source is None:
            return None, "AuthoritySource 不存在"
        return source.brand_id, None
    if loader == "growth_retest":
        retest_id, error = _resource_key(payload, "retest_id")
        if error:
            return None, error
        retest = db.get(GrowthRetest, retest_id)
        if retest is None:
            return None, "GrowthRetest 不存在"
        return retest.brand_id, None
    if loader == "content_topic":
        topic_id, error = _resource_key(payload, "topic_id")
        if error:
            return None, error
        topic = db.get(ContentTopic, topic_id)
        if topic is None:
            return None, "选题不存在（ContentTopic 记录缺失）"
        return topic.brand_id, None
    if loader == "content_asset":
        asset_id, error = _resource_key(payload, "asset_id")
        if error:
            return None, error
        asset = db.get(ContentAsset, asset_id)
        if asset is None:
            return None, "ContentAsset 不存在"
        return asset.brand_id, None
    if loader == "growth_task":
        task_id, error = _resource_key(payload, "task_id")
        if error:
            return None, error
        task = db.get(GrowthTask, task_id)
        if task is None:
            return None, "GrowthTask 不存在"
        return task.brand_id, None
    if loader == "knowledge_search":
        # 在 embedding 之前检测跨品牌知识块，拒绝后不产生 Embedding 调用。
        chunk_brand = KnowledgeChunk.brand_id
        doc_brand = KnowledgeDocument.brand_id
        mismatched = db.execute(
            select(KnowledgeChunk.id).join(
                KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id
            ).where(
                chunk_brand == target_brand,
                doc_brand != target_brand,
            ).limit(1)
        ).scalar_one_or_none()
        if mismatched is not None:
            return target_brand, "KnowledgeChunk 与 KnowledgeDocument 品牌不一致"
        return target_brand, None
    return target_brand, None


def authorize_tool(tool: str, payload: dict,
                   context: ToolExecutionContext | None) -> AuthorizationResult:
    """统一授权入口；任何异常均转换为拒绝，绝不自动放行。"""
    policy = TOOL_POLICIES.get(tool)
    permission = policy.required_permission if policy else None
    if context is None:
        return _deny(tool, None, "缺少 ToolExecutionContext", permission)
    if not isinstance(context, ToolExecutionContext):
        return _deny(tool, context, "ToolExecutionContext 类型非法", permission)
    if policy is None or not permission:
        return _deny(tool, context, f"工具 {tool} 没有已登记的权限策略", permission)

    trusted = trust_level(context)
    if trusted is None:
        return _deny(tool, context, "执行上下文未经可信工厂签发或信任标记非法", permission)
    if trusted == "test":
        if settings.app_env == "production":
            return _deny(tool, context, "生产环境不接受测试信任标记", permission)
        if context.execution_source not in _TEST_SOURCES:
            return _deny(tool, context, "测试信任标记不能用于生产来源", permission)
    elif context.execution_source in _TEST_SOURCES:
        return _deny(tool, context, "生产信任标记不能用于测试来源", permission)
    if not context.is_valid_at():
        return _deny(tool, context, "执行上下文已过期或时间异常", permission)
    if context.execution_source not in policy.allowed_execution_sources:
        return _deny(tool, context, f"execution_source={context.execution_source} 不被允许", permission)
    if context.actor_type == "system":
        return _deny(tool, context, "system 主体没有显式品牌范围与工具白名单，拒绝执行", permission)

    untrusted = _UNTRUSTED_PAYLOAD_KEYS.intersection(payload or {})
    if untrusted:
        return _deny(tool, context, f"payload 不得注入可信身份字段: {', '.join(sorted(untrusted))}", permission)

    try:
        snapshot = _revalidate(context, trusted)
        if snapshot is not None:
            if context.auth_type != snapshot.auth_type:
                return _deny(tool, context, "身份类型与服务端记录不一致", permission)
            if not snapshot.is_super_admin and context.org_id != snapshot.org_id:
                return _deny(tool, context, "主体组织与上下文组织不一致或已被撤权", permission)
            if not context.is_super_admin and snapshot.is_super_admin:
                return _deny(tool, context, "上下文未声明 super_admin，禁止提权", permission)
            if snapshot.is_super_admin:
                if not context.is_super_admin:
                    return _deny(tool, context, "super_admin 身份必须来自服务端工厂", permission)
            else:
                if not context.allowed_brand_ids.issubset(snapshot.allowed_brand_ids):
                    return _deny(tool, context, "上下文品牌范围超出当前数据库授权", permission)
                if not context.permission_codes.issubset(snapshot.permission_codes):
                    return _deny(tool, context, "上下文权限码超出当前数据库授权", permission)

        with SessionLocal() as db:
            resource_brand: uuid.UUID | None = None
            if policy.brand_source == "resource":
                resource_brand, error = _load_resource_brand(
                    db, policy.resource_loader or "", payload, None
                )
                if error:
                    return _deny(tool, context, error, permission)
                target_brand = resource_brand
            else:
                target_brand = _parse_uuid((payload or {}).get("brand_id"))
                if target_brand is None:
                    return _deny(tool, context, "brand_id 缺失或非法 UUID", permission)

            brand = db.get(Brand, target_brand)
            if brand is None:
                return _deny(tool, context, "目标品牌不存在", permission, target_brand)
            if snapshot is not None and not snapshot.is_super_admin:
                if brand.org_id != snapshot.org_id:
                    return _deny(tool, context, "目标品牌不属于主体组织", permission, target_brand)
            if not context.can_access_brand(target_brand):
                return _deny(tool, context, "目标品牌不在授权范围内", permission, target_brand)
            if not context.has_permission(permission):
                return _deny(tool, context, f"缺少工具权限码 {permission}", permission, target_brand)
            if snapshot is not None and not snapshot.is_super_admin and permission not in snapshot.permission_codes:
                return _deny(tool, context, f"权限码 {permission} 已被撤销", permission, target_brand)

            if policy.resource_loader and policy.brand_source != "resource":
                resource_brand, error = _load_resource_brand(
                    db, policy.resource_loader, payload, target_brand
                )
                if error:
                    return _deny(tool, context, error, permission, target_brand)
                if resource_brand != target_brand:
                    return _deny(tool, context, "资源真实品牌与目标品牌不一致", permission, target_brand)

            binding_error = _check_run_binding(db, context, trusted, target_brand)
            if binding_error:
                return _deny(tool, context, binding_error, permission, target_brand)

            if policy.requires_approval:
                action_type = policy.approval_action or tool
                task_id = None
                if tool == "task_execute":
                    # 任务自身是否需要审批以数据库真实记录为准，payload 不能决定。
                    task_key, error = _resource_key(payload, "task_id")
                    if error:
                        return _deny(tool, context, error, permission, target_brand)
                    task = db.get(GrowthTask, task_key)
                    if task is None:
                        return _deny(tool, context, "GrowthTask 不存在", permission, target_brand)
                    action_type = task.suggested_action
                    task_id = task.id
                    needs_approval = bool(task.requires_approval) or (
                        action_type in APPROVAL_REQUIRED_ACTIONS
                    )
                else:
                    needs_approval = True
                if needs_approval and not _find_approval(
                    db, brand_id=target_brand, action_type=action_type,
                    context=context, task_id=task_id,
                ):
                    return _deny(tool, context, "缺少与主体/品牌/动作绑定的有效审批", permission, target_brand)

        audit_authorization(
            tool=tool, context=context, brand_id=target_brand,
            permission=permission, allowed=True, reason="authorized",
        )
        return AuthorizationResult(allowed=True, reason="authorized", brand_id=target_brand)
    except PermissionError as exc:
        return _deny(tool, context, str(exc), permission)
    except Exception as exc:
        logger.exception("tool_authorization_internal_error tool=%s", tool)
        return _deny(tool, context, f"授权检查无法完成: {type(exc).__name__}", permission)
