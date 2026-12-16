"""P4-M17 动作执行器（白名单注册制）。

核心设计：
- 白名单动作注册，禁止任意代码执行；
- 每个动作有幂等键、重复执行保护、事务边界；
- 外部副作用动作必须权限检查 + 审批边界；
- 动作结果写入回执（`growth_automation_action_receipts`）。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models import (
    GrowthAutomationActionReceipt,
    GrowthAutomationRun,
    GrowthAutomationRunHistory,
)

logger = logging.getLogger("growth_automation.actions")


class ActionError(Exception):
    """动作执行失败。"""

    def __init__(self, code: str, message: str, retryable: bool = False):
        self.code = code
        self.message = message
        self.retryable = retryable
        super().__init__(f"[{code}] {message}")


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


# ============================================================
# 动作执行入口
# ============================================================

def execute_action(
    db: Session,
    run: GrowthAutomationRun,
    action_type: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    """执行白名单动作，返回结果并写入回执。"""
    handler = _ACTION_REGISTRY.get(action_type)
    if handler is None:
        raise ActionError("UNKNOWN_ACTION", f"未知动作类型：{action_type}", retryable=False)

    # 幂等检查：如果该 run 已有成功回执，直接返回
    existing_receipt = db.scalar(
        select(GrowthAutomationActionReceipt).where(
            GrowthAutomationActionReceipt.run_id == run.id,
            GrowthAutomationActionReceipt.idempotent_key == _receipt_idempotent_key(run, action_type),
            GrowthAutomationActionReceipt.success == True,  # noqa: E712
        )
    )
    if existing_receipt is not None:
        logger.info("动作幂等命中，跳过执行: run=%s action=%s", run.id, action_type)
        return existing_receipt.result

    try:
        result = handler(db, run, params)
    except ActionError as exc:
        # 写入失败回执
        receipt = GrowthAutomationActionReceipt(
            run_id=run.id,
            brand_id=run.brand_id,
            action_type=action_type,
            action_params=_json_safe(params),
            result={},
            success=False,
            error_message=exc.message,
            idempotent_key=_receipt_idempotent_key(run, action_type),
        )
        db.add(receipt)
        db.flush()
        raise

    # 写入成功回执（result 可能含 UUID / datetime，统一转为 JSON 安全结构）
    receipt = GrowthAutomationActionReceipt(
        run_id=run.id,
        brand_id=run.brand_id,
        action_type=action_type,
        action_params=_json_safe(params),
        result=_json_safe(result),
        success=True,
        idempotent_key=_receipt_idempotent_key(run, action_type),
    )
    db.add(receipt)
    db.commit()
    db.refresh(receipt)
    return result


def _receipt_idempotent_key(run: GrowthAutomationRun, action_type: str) -> str:
    return f"{run.id}:{action_type}:{run.retry_count}"


def _json_safe(value: Any) -> Any:
    """把 UUID / datetime 等非 JSON 原生类型转为可序列化结构。"""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (uuid.UUID, datetime)):
        return str(value)
    return value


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

    params 必须包含：
    - execution_plan_id：目标计划 ID
    - task_type：任务类型
    - title：任务标题
    可选：description, priority, owner_user_id, due_at
    """
    from app.auth.context import AuthContext
    from app.growth_execution import service as m16_service

    # 构造 system AuthContext（动作执行器无用户上下文）
    auth = AuthContext(
        auth_type="system",
        user_id=None,
        api_key_id=None,
        role_code="system",
        org_id=None,
        is_super_admin=True,
    )

    payload = {
        "brand_id": uuid.UUID(str(run.brand_id)),
        "execution_plan_id": uuid.UUID(str(params["execution_plan_id"])),
        "task_type": params.get("task_type", "other"),
        "title": params.get("title", "自动化任务"),
        "description": params.get("description", ""),
        "priority": params.get("priority", "medium"),
    }
    if params.get("owner_user_id"):
        payload["owner_user_id"] = str(params["owner_user_id"])
    if params.get("due_at"):
        payload["due_at"] = params["due_at"]

    try:
        result = m16_service.create_task(db, auth, payload)
    except Exception as exc:
        raise ActionError("TASK_CREATE_FAILED", f"创建任务失败：{exc}", retryable=True) from exc

    # 更新 run 关联
    task_id = result.get("id")
    if task_id:
        run.execution_task_id = uuid.UUID(str(task_id))
    if params.get("execution_plan_id"):
        run.execution_plan_id = uuid.UUID(str(params["execution_plan_id"]))
    run.actual_action = {"created_task_id": str(task_id) if task_id else None}
    db.commit()
    return result


@register_action("create_task_group")
def action_create_task_group(
    db: Session,
    run: GrowthAutomationRun,
    params: dict[str, Any],
) -> dict[str, Any]:
    """按模板拆解创建任务组（复用 M16 规则 `template_for`）。

    params 必须包含：
    - execution_plan_id：目标计划 ID
    - decision_type：决策类型（用于模板选择）
    可选：owner_user_id
    """
    from app.auth.context import AuthContext
    from app.growth_execution import rules as m16_rules
    from app.growth_execution import service as m16_service

    auth = AuthContext(
        auth_type="system",
        user_id=None,
        api_key_id=None,
        role_code="system",
        org_id=None,
        is_super_admin=True,
    )

    decision_type = params.get("decision_type", "increase_investment")
    templates = m16_rules.template_for(decision_type)
    if not templates:
        raise ActionError("NO_TEMPLATE", f"决策类型 {decision_type} 无模板", retryable=False)

    created_ids: list[str] = []
    for seq, template in enumerate(templates):
        payload = {
            "brand_id": uuid.UUID(str(run.brand_id)),
            "execution_plan_id": uuid.UUID(str(params["execution_plan_id"])),
            "task_type": template.get("task_type", "other"),
            "title": template.get("title", f"模板任务 {seq + 1}"),
            "description": template.get("description", ""),
            "priority": template.get("priority", "medium"),
            "sequence": seq,
        }
        if params.get("owner_user_id"):
            payload["owner_user_id"] = str(params["owner_user_id"])
        try:
            result = m16_service.create_task(db, auth, payload)
            created_ids.append(result.get("id", ""))
        except Exception as exc:
            raise ActionError(
                "TASK_GROUP_PARTIAL_FAILURE",
                f"任务组创建部分失败（{seq + 1}/{len(templates)}）：{exc}",
                retryable=True,
            ) from exc

    run.actual_action = {"created_task_ids": created_ids}
    if params.get("execution_plan_id"):
        run.execution_plan_id = uuid.UUID(str(params["execution_plan_id"]))
    db.commit()
    return {"created_task_ids": created_ids, "count": len(created_ids)}


@register_action("check_dependencies")
def action_check_dependencies(
    db: Session,
    run: GrowthAutomationRun,
    params: dict[str, Any],
) -> dict[str, Any]:
    """检查依赖是否满足，不满足则将 run 标记为 waiting。"""
    from app.models import GrowthAutomationDependency

    depends_on_ids = params.get("depends_on_run_ids", [])
    if not depends_on_ids:
        return {"satisfied": True, "reason": "无依赖"}

    unsatisfied: list[str] = []
    for dep_id in depends_on_ids:
        dep_run = db.get(GrowthAutomationRun, uuid.UUID(str(dep_id)))
        if dep_run is None:
            unsatisfied.append(str(dep_id))
            continue
        if dep_run.status != "succeeded":
            unsatisfied.append(str(dep_id))

    if unsatisfied:
        run.status = "waiting"
        run.precondition_result = {"satisfied": False, "unsatisfied": unsatisfied}
        db.commit()
        return {"satisfied": False, "unsatisfied": unsatisfied}

    return {"satisfied": True}


@register_action("remind_owner")
def action_remind_owner(
    db: Session,
    run: GrowthAutomationRun,
    params: dict[str, Any],
) -> dict[str, Any]:
    """提醒负责人（仅写入 run 历史，不发送外部通知）。"""
    owner = params.get("owner_user_id")
    message = params.get("message", "任务提醒")
    run.actual_action = {"remind_owner": owner, "message": message}
    db.commit()
    return {"reminded": owner}


@register_action("route_to_manual")
def action_route_to_manual(
    db: Session,
    run: GrowthAutomationRun,
    params: dict[str, Any],
) -> dict[str, Any]:
    """将任务转人工处理。"""
    run.status = "manual_review"
    run.manual_review_reason = params.get("reason", "自动化执行失败，转人工处理")
    run.manual_review_by = params.get("assigned_to")
    run.manual_review_at = datetime.now(timezone.utc)
    db.commit()
    return {"routed_to_manual": True, "reason": run.manual_review_reason}


# ============================================================
# 依赖关系管理
# ============================================================

def add_dependency(
    db: Session,
    run_id: uuid.UUID,
    depends_on_run_id: uuid.UUID,
    brand_id: uuid.UUID,
    dependency_type: str = "all_completed",
) -> None:
    """添加依赖关系（跨品牌拒绝由调用方保证）。"""
    from app.models import GrowthAutomationDependency

    run = db.get(GrowthAutomationRun, run_id)
    dep_run = db.get(GrowthAutomationRun, depends_on_run_id)
    if run is None or dep_run is None:
        raise ActionError("DEPENDENCY_NOT_FOUND", "依赖的运行实例不存在", retryable=False)
    if run.brand_id != dep_run.brand_id:
        raise ActionError("CROSS_BRAND_DEPENDENCY", "不允许跨品牌依赖", retryable=False)

    # 循环检测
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
        )
    )
    db.commit()


def _detect_cycle(db: Session, start_run_id: uuid.UUID, target_run_id: uuid.UUID) -> bool:
    """检测依赖循环（简单 BFS）。"""
    from app.models import GrowthAutomationDependency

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
    from app.models import GrowthAutomationDependency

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
