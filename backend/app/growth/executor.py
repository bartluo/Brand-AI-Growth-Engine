"""增长任务执行器：根据建议动作调用对应模块工具，记录日志。

外部影响动作（官网修改/发布/批量）必须带审批通过标记，否则拒绝。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.auth.tool_authorization import (
    APPROVAL_REQUIRED_ACTIONS,
    approval_reviewer_matches,
    authorize_tool,
)
from app.auth.tool_context import ToolExecutionContext, bind_execution_source
from app.db.session import SessionLocal
from app.growth.retest import create_retest_for_task
from app.growth.tools import call_tool
from app.models import ApprovalRequest, GrowthTask, TaskLog

EXTERNAL_ACTIONS = set(APPROVAL_REQUIRED_ACTIONS)


def _log(db, *, task_id, run_id, event, message, level="info", detail=None) -> None:
    db.add(TaskLog(
        task_id=task_id, run_id=run_id, level=level, event=event,
        message=message, detail=detail or {},
    ))


def execute_task(task_id: str, *, approved: bool = False,
                 expected_brand_id: uuid.UUID | None = None,
                 execution_context: ToolExecutionContext | None = None) -> dict:
    if execution_context is None:
        raise PermissionError("execute_task 缺少可信 ToolExecutionContext，拒绝执行")
    task_uuid = uuid.UUID(task_id)
    with SessionLocal() as db:
        task = db.get(GrowthTask, task_uuid)
        if not task:
            raise FileNotFoundError(f"任务不存在: {task_id}")

        if execution_context.originating_run_id is None and task.run_id is not None:
            execution_context = bind_execution_source(
                execution_context, execution_source="executor",
                originating_run_id=task.run_id,
            )

        auth_payload = {"brand_id": str(task.brand_id), "task_id": str(task.id)}
        decision = authorize_tool("task_execute", auth_payload, execution_context)
        if not decision.allowed:
            # 授权拒绝：不进入 running、不调用工具、不产生外部副作用，只记录拒绝结果。
            task.status = "blocked"
            _log(db, task_id=task.id, run_id=task.run_id, event="authorization_denied",
                 message=f"工具授权拒绝: {decision.reason}", level="warning")
            db.commit()
            return {"task_id": task_id, "status": "blocked",
                    "reason": f"授权拒绝: {decision.reason}"}

        # —— P1-10B：二次防御 ——
        # tools.t_task_execute 已经做了资源级品牌断言；这里在 executor 内部再比对一次，
        # 确保任何外部直接调用 execute_task 的路径（如 routers/growth.py）也受保护。
        # 不改变审批与状态流转逻辑：品牌一致才进入既有流程。
        if expected_brand_id is not None and task.brand_id != expected_brand_id:
            raise PermissionError(
                f"GrowthTask {task.id} 所属品牌 {task.brand_id} != "
                f"预期品牌 {expected_brand_id}，拒绝执行"
            )

        if task.status in {"running", "done"}:
            return {"task_id": task_id, "status": task.status, "skipped": True}

        if task.requires_approval or task.suggested_action in EXTERNAL_ACTIONS:
            # 最终审批门：task_id / brand_id / action_type / status 必须同时匹配真实任务，
            # 不采信历史跨品牌或跨动作的错误绑定审批。
            approvals = db.execute(
                select(ApprovalRequest).where(
                    ApprovalRequest.task_id == task.id,
                    ApprovalRequest.brand_id == task.brand_id,
                    ApprovalRequest.action_type == task.suggested_action,
                    ApprovalRequest.status == "approved",
                ).order_by(ApprovalRequest.reviewed_at.desc())
            ).scalars().all()
            approval = next(
                (row for row in approvals
                 if approval_reviewer_matches(row.reviewer, execution_context)),
                None,
            )
            if not approved or not approval:
                task.status = "blocked"
                _log(db, task_id=task.id, run_id=task.run_id, event="approval_required",
                     message="任务需要与真实任务品牌/动作一致的人工审批后才能执行", level="warning")
                db.commit()
                return {"task_id": task_id, "status": "blocked", "reason": "需要人工审批"}

        task.status = "running"
        _log(db, task_id=task.id, run_id=task.run_id, event="start",
             message=f"执行动作 {task.suggested_action}", detail=task.action_payload)
        db.commit()

        tool_name = ACTION_TO_TOOL.get(task.suggested_action)
        if not tool_name:
            # 人工动作：标记为等待人工，不伪造成功
            task.status = "waiting_human"
            _log(db, task_id=task.id, run_id=task.run_id, event="manual_required",
                 message=f"动作 {task.suggested_action} 需人工完成，系统已挂起", level="warning")
            db.commit()
            return {"task_id": task_id, "status": "waiting_human"}

        payload = {"brand_id": str(task.brand_id), **task.action_payload}
        result = call_tool(tool_name, payload, execution_context=execution_context)
        if result["ok"]:
            task.status = "done"
            task.result_summary = str(result["data"])[:500]
            _log(db, task_id=task.id, run_id=task.run_id, event="success",
                 message="工具执行成功", detail={"tool": tool_name})
            # —— M13：任务完成后自动创建复测 ——
            try:
                retest = create_retest_for_task(str(task.id))
                _log(db, task_id=task.id, run_id=task.run_id, event="retest_scheduled",
                     message=f"已创建复测 retest_id={retest['retest_id']}",
                     detail={"retest_type": retest.get("retest_type")})
            except Exception as exc:
                _log(db, task_id=task.id, run_id=task.run_id, event="retest_failed",
                     message=f"复测创建失败: {exc}", level="warning")
        else:
            task.status = "failed"
            task.result_summary = result["error"]
            _log(db, task_id=task.id, run_id=task.run_id, event="failed",
                 message=result["error"], level="error", detail={"tool": tool_name})
        task.updated_at = datetime.now(timezone.utc)
        db.commit()
        return {"task_id": task_id, "status": task.status, "result": result}

ACTION_TO_TOOL = {
    "generate_geo_content": "growth_plan",
    "review_content": "content_validate",
    "authority_scan": "authority_scan",
    "run_ai_test": "ai_test_run",
    "website_audit": "website_audit",
}
