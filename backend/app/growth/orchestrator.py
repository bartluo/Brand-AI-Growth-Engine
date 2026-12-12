"""Brand AI Growth Agent 主控编排。

四种模式：INIT / AUDIT / GROWTH / MONITOR。
Agent 只通过统一工具接口编排模块，不直接操作业务表。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm.attributes import flag_modified

from app.auth.tool_context import ToolExecutionContext, bind_execution_source
from app.db.session import SessionLocal
from app.growth.tools import TOOL_SPECS, call_tool
from app.models import AgentRun, TaskLog

MODE_PLAN: dict[str, list[tuple[str, dict]]] = {}


def _step(run: AgentRun, db, name: str, tool: str, payload: dict,
          execution_context: ToolExecutionContext) -> dict:
    db.add(TaskLog(
        run_id=run.id, event=f"step_start:{name}",
        message=f"调用工具 {tool}", detail={"tool": tool, "payload_keys": list(payload)},
    ))
    result = call_tool(tool, payload, execution_context=execution_context)
    run.steps.append({"name": name, "tool": tool, "ok": result["ok"],
                      "error": result["error"]})
    flag_modified(run, "steps")
    db.add(TaskLog(
        run_id=run.id,
        level="info" if result["ok"] else "error",
        event=f"step_end:{name}",
        message="成功" if result["ok"] else f"失败: {result['error']}",
    ))
    db.commit()
    return result


def run_agent(run_id: str, execution_context: ToolExecutionContext | None = None) -> dict:
    if execution_context is None:
        raise PermissionError("run_agent 缺少可信 ToolExecutionContext，拒绝执行 Agent")
    run_uuid = uuid.UUID(run_id)
    with SessionLocal() as db:
        run = db.get(AgentRun, run_uuid)
        if not run:
            raise FileNotFoundError(run_id)
        if not execution_context.can_access_brand(run.brand_id):
            raise PermissionError("AgentRun 品牌不在可信执行上下文授权范围内")
        if (execution_context.originating_run_id is not None
                and execution_context.originating_run_id != run.id):
            raise PermissionError("ToolExecutionContext 绑定的 run 与当前 AgentRun 不一致")
        if execution_context.originating_run_id is None:
            execution_context = bind_execution_source(
                execution_context, execution_source="orchestrator",
                originating_run_id=run.id,
            )
        run.status = "running"
        run.started_at = datetime.now(timezone.utc)
        db.commit()
        brand = str(run.brand_id)
        try:
            if run.mode == "INIT":
                plan = [
                    ("品牌初始化检查", "brand_init", {"brand_id": brand}),
                    ("资产缺口盘点", "brand_scan", {"brand_id": brand}),
                ]
            elif run.mode == "AUDIT":
                plan = [
                    ("资产盘点", "brand_scan", {"brand_id": brand}),
                    ("官网诊断", "website_audit",
                     {"brand_id": brand, "target_url": run.results.get("target_url"),
                      "max_depth": 1, "max_pages": 5}),
                    ("竞品对比", "competitor_scan", {"brand_id": brand}),
                ]
            elif run.mode == "GROWTH":
                plan = [
                    ("生成增长任务", "growth_plan", {"brand_id": brand}),
                    ("跨模块增长报告", "growth_report", {"brand_id": brand}),
                ]
            elif run.mode == "MONITOR":
                plan = [
                    ("AI 可见性测试", "ai_test_run",
                     {"brand_id": brand,
                      "platform_code": run.results.get("platform_code", "ark-doubao"),
                      "question_limit": run.results.get("question_limit", 5)}),
                    ("增长报告", "growth_report", {"brand_id": brand}),
                ]
            else:
                raise ValueError(f"未知运行模式: {run.mode}")

            collected: dict[str, dict] = {}
            for name, tool, payload in plan:
                if payload.get("target_url") is None and tool == "website_audit":
                    if "资产盘点" not in collected:
                        collected["资产盘点"] = _step(
                            run, db, "资产盘点", "brand_scan",
                            {"brand_id": brand}, execution_context,
                        )
                    continue  # 没有官网 URL 时跳过，由缺口任务提示
                result = _step(run, db, name, tool, payload, execution_context)
                collected[name] = result

            run.results = {**run.results,
                           "steps_detail": {k: v for k, v in collected.items()}, "goal": run.goal}
            flag_modified(run, "results")
            failed = [s for s in run.steps if not s["ok"]]
            run.status = "succeeded" if not failed else "partial"
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
            return {"run_id": run_id, "status": run.status, "steps": run.steps}
        except Exception as exc:
            db.rollback()
            run = db.get(AgentRun, run_uuid)
            run.status = "failed"
            run.error_detail = str(exc)[:500]
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
            raise


def list_tools() -> list[dict]:
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "required": list(spec.required),
            "side_effect": spec.side_effect,
            "requires_approval": spec.requires_approval,
        }
        for spec in TOOL_SPECS.values()
    ]
