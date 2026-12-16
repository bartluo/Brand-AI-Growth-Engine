"""P4-M17 动作执行器（白名单注册制）。

核心设计：
- 白名单动作注册，禁止任意代码执行；
- 外部副作用动作必须权限检查 + 审批边界（本模块绝不自动批准决策/内容）；
- 动作结果写入回执（`growth_automation_action_receipts`）。

R1 事务一致性约定（必须遵守，否则会产生重复业务结果）：
- 动作处理器 **不自行 commit**：业务写入、运行实例状态、成功回执由调用方
  在**同一个事务**内一起提交（原子提交）。M16 服务层内部 commit 时，
  它所在的 flush 已经把本事务其余写入一并落库，等价于同一原子单元。
- 动作幂等键 = `run.id : action_type : run.retry_count`（重试轮次）。
- 每个动作都必须提供**业务侧恢复键**：重试时先按业务唯一标识查找已有结果，
  命中则直接复用（不重复创建 M16 任务），实现“回执丢失可恢复”。
- 失败回执单独用 savepoint 记录，不影响后续合法重试。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    GrowthAutomationActionReceipt,
    GrowthAutomationDependency,
    GrowthAutomationRun,
)

logger = logging.getLogger("growth_automation.actions")


class ActionError(Exception):
    """动作执行失败。"""

    def __init__(self, code: str, message: str, retryable: bool = False,
                 failure_class: str | None = None):
        self.code = code
        self.message = message
        self.retryable = retryable
        self.failure_class = failure_class or ("transient" if retryable else "business")
        super().__init__(f"[{code}] {message}")


class PreconditionNotSatisfied(Exception):
    """前置条件未满足：运行实例应进入 waiting，而不是失败。"""

    def __init__(self, reason: str, detail: dict[str, Any] | None = None) -> None:
        self.reason = reason
        self.detail = detail or {}
        super().__init__(reason)


# 动作注册表
_ACTION_REGISTRY: dict[str, Callable] = {}


def register_action(action_type: str) -> Callable:
    """注册动作处理器。"""
    def decorator(func: Callable) -> Callable:
        _ACTION_REGISTRY[action_type] = func
        return func
    return decorator


def get_action_handler(action_type: str) -> Callable | None:
    return _ACTION_REGISTRY.get(action_type)


def action_idempotent_key(run: GrowthAutomationRun, action_type: str) -> str:
    """动作幂等键：运行实例 + 动作 + 重试轮次（人工重试会递增轮次，产生新键）。"""
    return f"{run.id}:{action_type}:{run.retry_count}"


def business_key(run: GrowthAutomationRun, action_type: str, params: dict[str, Any]) -> str:
    """业务恢复键：不随重试轮次变化，用于恢复“业务已提交但回执丢失”的结果。

    - create_task：run + 计划 + 任务标题（同一规则同一标题视为同一业务意图）
    - create_task_group：run + 计划 + 模板决策类型
    - 其余动作：run + 动作类型
    """
    plan_id = params.get("execution_plan_id") or ""
    if action_type == "create_task":
        return f"{run.id}:create_task:{plan_id}:{params.get('title', '')}"
    if action_type == "create_task_group":
        return f"{run.id}:create_task_group:{plan_id}:{params.get('decision_type', '')}"
    return f"{run.id}:{action_type}"


# ============================================================
# 动作执行入口
# ============================================================

def execute_action(
    db: Session,
    run: GrowthAutomationRun,
    action_type: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    """执行白名单动作，返回结果。

    成功回执由本函数写入但**不提交**，由调用方与运行实例状态一起提交。
    失败回执使用 savepoint 独立提交，保证失败可追踪且不阻塞合法重试。
    """
    handler = _ACTION_REGISTRY.get(action_type)
    if handler is None:
        raise ActionError(
            "UNKNOWN_ACTION", f"未知动作类型：{action_type}",
            retryable=False, failure_class="validation",
        )

    key = action_idempotent_key(run, action_type)

    # 幂等：本重试轮次已有成功回执，直接返回原结果
    existing_receipt = db.scalar(
        select(GrowthAutomationActionReceipt).where(
            GrowthAutomationActionReceipt.run_id == run.id,
            GrowthAutomationActionReceipt.idempotent_key == key,
            GrowthAutomationActionReceipt.success == True,  # noqa: E712
        )
    )
    if existing_receipt is not None:
        logger.info("动作幂等命中（回执），跳过执行: run=%s action=%s", run.id, action_type)
        return dict(existing_receipt.result or {})

    try:
        result = handler(db, run, params)
    except (ActionError, PreconditionNotSatisfied):
        raise
    except Exception as exc:
        raise ActionError(
            "ACTION_CRASHED", f"动作执行异常：{type(exc).__name__}: {exc}", retryable=True,
        ) from exc

    # 成功回执：M16 服务层内部自行 commit（不得改动其事务语义），因此这里采用
    # 「业务恢复键 + 幂等键」的等价协议：回执 flush 后可被同一事务内查询到；
    # 若回执持久化前崩溃，下一次执行按业务唯一标识找回已创建任务，不重复创建。
    receipt = GrowthAutomationActionReceipt(
        run_id=run.id,
        brand_id=run.brand_id,
        action_type=action_type,
        action_params=_json_safe(params),
        result=_json_safe(result),
        success=True,
        idempotent_key=key,
    )
    db.add(receipt)
    db.flush()
    return result


def record_failure_receipt(
    db: Session,
    run: GrowthAutomationRun,
    action_type: str,
    params: dict[str, Any],
    error: ActionError,
) -> None:
    """记录失败回执（独立 savepoint 提交，不影响后续合法重试）。"""
    key = f"{action_idempotent_key(run, action_type)}:failed"
    existing = db.scalar(
        select(GrowthAutomationActionReceipt).where(
            GrowthAutomationActionReceipt.run_id == run.id,
            GrowthAutomationActionReceipt.idempotent_key == key,
        )
    )
    try:
        with db.begin_nested():
            if existing is not None:
                existing.error_message = error.message[:2000]
                existing.result = _json_safe({"code": error.code, "retryable": error.retryable})
                existing.success = False
            else:
                db.add(
                    GrowthAutomationActionReceipt(
                        run_id=run.id,
                        brand_id=run.brand_id,
                        action_type=action_type,
                        action_params=_json_safe(params),
                        result=_json_safe({"code": error.code, "retryable": error.retryable}),
                        success=False,
                        error_message=error.message[:2000],
                        idempotent_key=key,
                    )
                )
    except Exception:  # pragma: no cover - 回执写入失败不得影响主流程
        logger.exception("失败回执写入异常: run=%s", run.id)


def _json_safe(value: Any) -> Any:
    """把 UUID / datetime 等非 JSON 原生类型转为可序列化结构。"""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (uuid.UUID, datetime)):
        return str(value)
    return value


def _system_auth():
    from app.auth.context import AuthContext

    return AuthContext(
        auth_type="system",
        user_id=None,
        api_key_id=None,
        role_code="system",
        org_id=None,
        is_super_admin=True,
    )


# ============================================================
# 白名单动作实现
# ============================================================

@register_action("create_task")
def action_create_task(
    db: Session,
    run: GrowthAutomationRun,
    params: dict[str, Any],
) -> dict[str, Any]:
    """创建 M16 执行任务（复用 M16 服务层，不直接改 M16 业务表）。

    params 必须包含：execution_plan_id, task_type, title
    可选：description, priority, owner_user_id, due_at
    """
    from app.growth_execution import service as m16_service

    plan_id = uuid.UUID(str(params["execution_plan_id"]))
    title = str(params.get("title") or "自动化任务")

    recovered = _recover_created_task(db, run, plan_id, title)
    if recovered is not None:
        logger.info("动作恢复：复用已创建任务 run=%s task=%s", run.id, recovered)
        _link_run(db, run, plan_id, [recovered])
        return {"id": recovered, "recovered": True, "created_task_ids": [recovered]}

    payload = {
        "brand_id": uuid.UUID(str(run.brand_id)),
        "execution_plan_id": plan_id,
        "task_type": params.get("task_type", "other"),
        "title": title,
        "description": params.get("description", ""),
        "priority": params.get("priority", "medium"),
    }
    if params.get("owner_user_id"):
        payload["owner_user_id"] = str(params["owner_user_id"])
    if params.get("due_at"):
        payload["due_at"] = params["due_at"]

    try:
        result = m16_service.create_task(db, _system_auth(), payload)
    except Exception as exc:
        raise ActionError(
            "TASK_CREATE_FAILED", f"创建任务失败：{exc}", retryable=True,
        ) from exc

    task_id = str(result.get("id") or "")
    _link_run(db, run, plan_id, [task_id] if task_id else [])
    return {**result, "created_task_ids": [task_id] if task_id else []}


@register_action("create_task_group")
def action_create_task_group(
    db: Session,
    run: GrowthAutomationRun,
    params: dict[str, Any],
) -> dict[str, Any]:
    """按模板拆解创建任务组（复用 M16 规则 `template_for`）。

    任务组幂等：每个模板任务用稳定 external_reference（`auto:<run>:<seq>`）标记，
    重试时先按该引用查回已创建的任务，只补建缺失项，绝不重复创建。
    """
    from app.growth_execution import rules as m16_rules
    from app.growth_execution import service as m16_service

    plan_id = uuid.UUID(str(params["execution_plan_id"]))
    decision_type = params.get("decision_type", "increase_investment")
    templates = m16_rules.template_for(decision_type)
    if not templates:
        raise ActionError(
            "NO_TEMPLATE", f"决策类型 {decision_type} 无模板",
            retryable=False, failure_class="validation",
        )

    existing_refs = _existing_task_refs(db, run, plan_id)
    created: list[str] = []
    recovered: list[str] = []
    for seq, template in enumerate(templates):
        ref = _group_ref(run, seq)
        if ref in existing_refs:
            recovered.append(existing_refs[ref])
            continue
        payload = {
            "brand_id": uuid.UUID(str(run.brand_id)),
            "execution_plan_id": plan_id,
            "task_type": template.get("task_type", "other"),
            "title": template.get("title", f"模板任务 {seq + 1}"),
            "description": template.get("description", ""),
            "priority": template.get("priority", "medium"),
            "external_reference": ref,
        }
        if params.get("owner_user_id"):
            payload["owner_user_id"] = str(params["owner_user_id"])
        try:
            result = m16_service.create_task(db, _system_auth(), payload)
            created.append(str(result.get("id") or ""))
        except Exception as exc:
            raise ActionError(
                "TASK_GROUP_PARTIAL_FAILURE",
                f"任务组创建部分失败（{seq + 1}/{len(templates)}）：{exc}",
                retryable=True,
            ) from exc

    all_ids = recovered + created
    _link_run(db, run, plan_id, all_ids)
    return {
        "created_task_ids": all_ids,
        "created_count": len(created),
        "recovered_count": len(recovered),
        "count": len(all_ids),
    }


def _group_ref(run: GrowthAutomationRun, seq: int) -> str:
    return f"auto:{run.id}:{seq}"


def _existing_task_refs(
    db: Session, run: GrowthAutomationRun, plan_id: uuid.UUID
) -> dict[str, str]:
    """任务组恢复：按 external_reference 查回已创建的任务。"""
    from app.models.growth_execution import GrowthExecutionTask

    rows = db.scalars(
        select(GrowthExecutionTask).where(
            GrowthExecutionTask.brand_id == run.brand_id,
            GrowthExecutionTask.execution_plan_id == plan_id,
            GrowthExecutionTask.external_reference.like(f"auto:{run.id}:%"),
        )
    ).all()
    return {row.external_reference: str(row.id) for row in rows if row.external_reference}


def _recover_created_task(
    db: Session, run: GrowthAutomationRun, plan_id: uuid.UUID, title: str
) -> str | None:
    """create_task 恢复：先看运行实例已关联任务，再按计划内同标题任务找回。"""
    from app.models.growth_execution import GrowthExecutionTask

    if run.execution_task_id is not None:
        return str(run.execution_task_id)

    row = db.scalars(
        select(GrowthExecutionTask)
        .where(
            GrowthExecutionTask.brand_id == run.brand_id,
            GrowthExecutionTask.execution_plan_id == plan_id,
            GrowthExecutionTask.title == title[:300],
            GrowthExecutionTask.created_by == "system",
        )
        .order_by(GrowthExecutionTask.created_at.desc())
    ).first()
    return str(row.id) if row is not None else None


def _link_run(
    db: Session, run: GrowthAutomationRun, plan_id: uuid.UUID, task_ids: list[str]
) -> None:
    run.execution_plan_id = plan_id
    valid = [t for t in task_ids if t]
    if valid:
        run.execution_task_id = uuid.UUID(valid[0])
    run.actual_action = {
        "created_task_ids": valid,
        "created_task_id": valid[0] if valid else None,
    }


@register_action("check_dependencies")
def action_check_dependencies(
    db: Session,
    run: GrowthAutomationRun,
    params: dict[str, Any],
) -> dict[str, Any]:
    """检查依赖是否满足；不满足抛 `PreconditionNotSatisfied` 让运行实例进入 waiting。"""
    depends_on_ids = params.get("depends_on_run_ids") or [
        str(r.depends_on_run_id)
        for r in db.scalars(
            select(GrowthAutomationDependency).where(
                GrowthAutomationDependency.run_id == run.id
            )
        ).all()
    ]
    if not depends_on_ids:
        return {"satisfied": True, "reason": "无依赖"}

    unsatisfied: list[str] = []
    failed: list[str] = []
    for dep_id in depends_on_ids:
        dep_run = db.get(GrowthAutomationRun, uuid.UUID(str(dep_id)))
        if dep_run is None:
            unsatisfied.append(str(dep_id))
            continue
        if dep_run.status == "succeeded":
            continue
        if dep_run.status in ("failed", "cancelled", "manual_review"):
            failed.append(str(dep_id))
        unsatisfied.append(str(dep_id))

    if failed:
        raise ActionError(
            "DEPENDENCY_FAILED",
            f"依赖运行实例未成功：{', '.join(failed)}",
            retryable=False,
        )
    if unsatisfied:
        raise PreconditionNotSatisfied(
            f"等待依赖完成：{len(unsatisfied)} 个依赖未完成",
            {"unsatisfied": unsatisfied},
        )
    return {"satisfied": True, "checked": depends_on_ids}


@register_action("remind_owner")
def action_remind_owner(
    db: Session,
    run: GrowthAutomationRun,
    params: dict[str, Any],
) -> dict[str, Any]:
    """提醒负责人（仅记录结构化意图，不发送外部通知、不触发资金/广告动作）。"""
    owner = params.get("owner_user_id")
    message = params.get("message", "任务提醒")
    run.actual_action = {**(run.actual_action or {}), "remind_owner": owner, "message": message}
    return {"reminded": owner, "message": message}


@register_action("route_to_manual")
def action_route_to_manual(
    db: Session,
    run: GrowthAutomationRun,
    params: dict[str, Any],
) -> dict[str, Any]:
    """将运行实例转人工处理（状态由 dispatcher 依据返回值切换为 manual_review）。"""
    reason = params.get("reason", "自动化执行失败，转人工处理")
    return {
        "routed_to_manual": True,
        "reason": reason,
        "assigned_to": params.get("assigned_to"),
        "request_manual_review": True,
    }


# ============================================================
# 依赖关系管理
# ============================================================

def add_dependency(
    db: Session,
    run_id: uuid.UUID,
    depends_on_run_id: uuid.UUID,
    brand_id: uuid.UUID,
    dependency_type: str = "all_completed",
    created_by: str = "system",
) -> None:
    """添加依赖关系（跨品牌拒绝 + 循环检测）。"""
    run = db.get(GrowthAutomationRun, run_id)
    dep_run = db.get(GrowthAutomationRun, depends_on_run_id)
    if run is None or dep_run is None:
        raise ActionError("DEPENDENCY_NOT_FOUND", "依赖的运行实例不存在", retryable=False)
    if run.brand_id != dep_run.brand_id or run.brand_id != brand_id:
        raise ActionError(
            "CROSS_BRAND_DEPENDENCY", "不允许跨品牌依赖",
            retryable=False, failure_class="validation",
        )

    if _detect_cycle(db, run_id, depends_on_run_id):
        raise ActionError("DEPENDENCY_CYCLE", "依赖循环被检测，拒绝添加", retryable=False)

    existing = db.scalar(
        select(GrowthAutomationDependency).where(
            GrowthAutomationDependency.run_id == run_id,
            GrowthAutomationDependency.depends_on_run_id == depends_on_run_id,
        )
    )
    if existing is not None:
        return  # 幂等

    db.add(
        GrowthAutomationDependency(
            run_id=run_id,
            depends_on_run_id=depends_on_run_id,
            brand_id=brand_id,
            dependency_type=dependency_type,
            created_by=created_by,
        )
    )
    db.commit()


def _detect_cycle(db: Session, start_run_id: uuid.UUID, target_run_id: uuid.UUID) -> bool:
    """检测依赖循环：从 target 出发沿 `run_id → depends_on_run_id` 正向搜索。"""
    visited: set[uuid.UUID] = set()
    queue = [target_run_id]
    while queue:
        current = queue.pop()
        if current == start_run_id:
            return True
        if current in visited:
            continue
        visited.add(current)
        deps = db.scalars(
            select(GrowthAutomationDependency).where(
                GrowthAutomationDependency.run_id == current
            )
        ).all()
        for dep in deps:
            queue.append(dep.depends_on_run_id)
    return False


def list_dependencies(
    db: Session,
    brand_id: uuid.UUID,
) -> list[dict[str, Any]]:
    """列出品牌下所有依赖关系。"""
    rows = db.scalars(
        select(GrowthAutomationDependency).where(
            GrowthAutomationDependency.brand_id == brand_id
        )
    ).all()
    return [
        {
            "run_id": str(r.run_id),
            "depends_on_run_id": str(r.depends_on_run_id),
            "dependency_type": r.dependency_type,
            "created_by": r.created_by,
        }
        for r in rows
    ]
