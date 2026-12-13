"""Brand AI Growth Agent 主控编排。

四种模式：INIT / AUDIT / GROWTH / MONITOR。
Agent 只通过统一工具接口编排模块，不直接操作业务表。

P1-10E-R1-H6：AgentRun 生命周期写入（status / started_at / finished_at /
results / error_detail / steps）全部经由 `app.auth.run_lifecycle` 的可信入口，
每次写入都要求当前有效 Worker Claim 并在同一事务内持有 AgentRun 行锁；
旧 Worker 的 claim 被轮换后，无法再覆盖新 Worker 的状态或执行结果。
"""
from __future__ import annotations

import uuid

from app.auth import run_lifecycle
from app.auth.tool_context import ToolExecutionContext
from app.db.session import SessionLocal
from app.growth.tools import TOOL_SPECS, call_tool
from app.models import AgentRun, TaskLog

MODE_PLAN: dict[str, list[tuple[str, dict]]] = {}


def _step(run_id: uuid.UUID, name: str, tool: str, payload: dict,
          execution_context: ToolExecutionContext) -> tuple[dict, list]:
    with SessionLocal() as db:
        db.add(TaskLog(
            run_id=run_id, event=f"step_start:{name}",
            message=f"调用工具 {tool}", detail={"tool": tool, "payload_keys": list(payload)},
        ))
        db.commit()
    result = call_tool(tool, payload, execution_context=execution_context)
    # H6：步骤写入同样是生命周期数据，必须走带 fencing 的统一入口。
    steps = run_lifecycle.append_step(execution_context, {
        "name": name, "tool": tool, "ok": result["ok"], "error": result["error"],
    })
    with SessionLocal() as db:
        db.add(TaskLog(
            run_id=run_id,
            level="info" if result["ok"] else "error",
            event=f"step_end:{name}",
            message="成功" if result["ok"] else f"失败: {result['error']}",
        ))
        db.commit()
    return result, steps


def run_agent(run_id: str, execution_context: ToolExecutionContext | None = None) -> dict:
    if execution_context is None:
        raise PermissionError("run_agent 缺少可信 ToolExecutionContext，拒绝执行 Agent")
    run_uuid = uuid.UUID(run_id)
    # 只读预检查：品牌授权、run 绑定与运行参数（不写 AgentRun）。
    with SessionLocal() as db:
        run = db.get(AgentRun, run_uuid)
        if not run:
            raise FileNotFoundError(run_id)
        if not execution_context.can_access_brand(run.brand_id):
            raise PermissionError("AgentRun 品牌不在可信执行上下文授权范围内")
        if (execution_context.originating_run_id is not None
                and execution_context.originating_run_id != run.id):
            raise PermissionError("ToolExecutionContext 绑定的 run 与当前 AgentRun 不一致")
        mode = run.mode
        goal = run.goal
        brand = str(run.brand_id)
        base_results = dict(run.results or {})

    # H6-01：只有当前有效 Worker Claim 才能把运行推进到 running。
    run_lifecycle.begin_run(execution_context)
    try:
        if mode == "INIT":
            plan = [
                ("品牌初始化检查", "brand_init", {"brand_id": brand}),
                ("资产缺口盘点", "brand_scan", {"brand_id": brand}),
            ]
        elif mode == "AUDIT":
            plan = [
                ("资产盘点", "brand_scan", {"brand_id": brand}),
                ("官网诊断", "website_audit",
                 {"brand_id": brand, "target_url": base_results.get("target_url"),
                  "max_depth": 1, "max_pages": 5}),
                ("竞品对比", "competitor_scan", {"brand_id": brand}),
            ]
        elif mode == "GROWTH":
            plan = [
                ("生成增长任务", "growth_plan", {"brand_id": brand}),
                ("跨模块增长报告", "growth_report", {"brand_id": brand}),
            ]
        elif mode == "MONITOR":
            plan = [
                ("AI 可见性测试", "ai_test_run",
                 {"brand_id": brand,
                  "platform_code": base_results.get("platform_code", "ark-doubao"),
                  "question_limit": base_results.get("question_limit", 5)}),
                ("增长报告", "growth_report", {"brand_id": brand}),
            ]
        else:
            raise ValueError(f"未知运行模式: {mode}")

        collected: dict[str, dict] = {}
        steps: list = []
        for name, tool, payload in plan:
            if payload.get("target_url") is None and tool == "website_audit":
                if "资产盘点" not in collected:
                    collected["资产盘点"], steps = _step(
                        run_uuid, "资产盘点", "brand_scan",
                        {"brand_id": brand}, execution_context,
                    )
                continue  # 没有官网 URL 时跳过，由缺口任务提示
            result, steps = _step(run_uuid, name, tool, payload, execution_context)
            collected[name] = result

        failed = [s for s in steps if not s["ok"]]
        status = "succeeded" if not failed else "partial"
        # H6-02：正常结束必须重新验证当前 claim，并持有 AgentRun 行锁提交。
        run_lifecycle.complete_run(
            execution_context,
            results_patch={
                "steps_detail": {k: v for k, v in collected.items()},
                "goal": goal,
            },
            status=status,
        )
        return {"run_id": run_id, "status": status, "steps": steps}
    except Exception as exc:
        # H6-03：异常收尾同样走 fencing；旧/失效 claim 只记录日志，不覆盖状态。
        run_lifecycle.fail_run(execution_context, error_detail=str(exc)[:500])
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
