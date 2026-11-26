"""阶段 7 端到端：初始化→诊断→AI测试→增长任务→人工审批→执行→复测→报告。

全程通过真实 REST API 与队列，断言有真实任务记录和执行日志。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[2]
BRAND_ID = "9c17ffa4-2c4d-42b6-856b-0e4ccefefd48"


def wait_run(client: httpx.Client, run_id: str, timeout: int = 420) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = client.get(f"{BASE}/api/v1/growth/runs/{run_id}").json()
        if run["status"] in {"succeeded", "partial", "failed"}:
            return run
        time.sleep(3)
    raise TimeoutError(f"Agent 运行超时: {run_id}")


def main() -> None:
    report: dict = {"steps": []}
    with httpx.Client(base_url=BASE, timeout=180) as client:
        # 工具清单：12 个统一工具
        tools = client.get("/api/v1/growth/tools").json()
        assert len(tools) == 12
        report["steps"].append({"step": "统一工具接口", "count": len(tools)})

        # 1) INIT 模式
        init = client.post("/api/v1/growth/runs", json={
            "brand_id": BRAND_ID, "mode": "INIT", "goal": "品牌初始化与资产盘点",
        }).json()
        init_result = wait_run(client, init["id"], 60)
        assert init_result["status"] == "succeeded", init_result
        init_logs = client.get(f"{BASE}/api/v1/growth/runs/{init['id']}/logs").json()
        assert len(init_logs) >= 2
        report["steps"].append({"step": "INIT 主控运行", "status": init_result["status"],
                                "logs": len(init_logs), "steps": init_result["steps"]})

        # 2) GROWTH 模式：生成增长任务
        growth = client.post("/api/v1/growth/runs", json={
            "brand_id": BRAND_ID, "mode": "GROWTH", "goal": "生成增长优化任务",
        }).json()
        growth_result = wait_run(client, growth["id"], 120)
        assert growth_result["status"] in {"succeeded", "partial"}
        tasks = client.get(f"{BASE}/api/v1/growth/tasks?brand_id={BRAND_ID}&page_size=50").json()
        assert tasks["total"] >= 1, "应生成至少一个增长任务"
        # 验证优先级公式依据
        first = tasks["items"][0]
        assert {"impact", "confidence", "urgency", "effort", "formula"} <= set(first["score_reasons"])
        report["steps"].append({"step": "GROWTH 增长任务", "tasks": tasks["total"],
                                "top_priority": first["priority_score"],
                                "top_action": first["suggested_action"]})

        # 3) 审批闸门：需要审批的任务未批准时执行 → blocked
        external = next((t for t in tasks["items"] if t["requires_approval"]), None)
        if external is None:
            # 没有外部任务则人工构造一个审批对象挂到任意任务
            target = tasks["items"][0]
            approval = client.post("/api/v1/growth/approvals", json={
                "brand_id": BRAND_ID, "task_id": target["id"],
                "action_type": "batch_run", "reason": "验收批量执行审批",
            }).json()
            target_id = target["id"]
        else:
            target_id = external["id"]
            # 未审批直接执行应被阻塞
            blocked = client.post(f"{BASE}/api/v1/growth/tasks/{target_id}/execute?approved=false")
            assert blocked.status_code == 200
            assert blocked.json()["status"] == "blocked"
            approval = client.post("/api/v1/growth/approvals", json={
                "brand_id": BRAND_ID, "task_id": target_id,
                "action_type": "manual_website_fix", "reason": "验收人工审批通过",
            }).json()
            report["steps"].append({"step": "未审批被拦截", "status": "blocked"})

        # 4) 人工审批通过
        approved = client.post(f"{BASE}/api/v1/growth/approvals/{approval['id']}/review", json={
            "status": "approved", "reviewer": "acceptance-test", "review_note": "同意执行",
        }).json()
        assert approved["status"] == "approved"

        # 5) 审批后执行任务（重试先恢复 blocked 状态）
        if external is not None:
            client.post(f"{BASE}/api/v1/growth/tasks/{target_id}/retry")
        executed = client.post(
            f"{BASE}/api/v1/growth/tasks/{target_id}/execute?approved=true"
        ).json()
        assert executed["status"] in {"done", "waiting_human", "failed"}
        task_logs = client.get(f"{BASE}/api/v1/growth/tasks/{target_id}/logs").json()
        assert len(task_logs) >= 1, "必须有执行日志"
        report["steps"].append({"step": "审批后执行任务", "status": executed["status"],
                                "logs": len(task_logs)})

        # 6) MONITOR 模式：真实 AI 复测（限 3 题控制耗时）
        monitor = client.post("/api/v1/growth/runs", json={
            "brand_id": BRAND_ID, "mode": "MONITOR", "goal": "AI 可见性复测",
            "platform_code": "ark-doubao", "question_limit": 3,
        }).json()
        monitor_result = wait_run(client, monitor["id"], 420)
        assert monitor_result["status"] in {"succeeded", "partial"}, monitor_result
        report["steps"].append({"step": "MONITOR 真实复测", "status": monitor_result["status"],
                                "steps": monitor_result["steps"]})

        # 7) 跨模块增长报告
        final_report = client.get(f"{BASE}/api/v1/growth/report?brand_id={BRAND_ID}").json()
        assert {"knowledge", "website", "ai_visibility", "authority", "competitors", "tasks"} <= set(final_report)
        assert final_report["tasks"]["by_status"], "报告应含任务状态统计"
        report["steps"].append({"step": "增长报告",
                                "ai_metrics": final_report["ai_visibility"]["metrics"],
                                "task_status": final_report["tasks"]["by_status"]})

    out = ROOT / "storage" / "e2e_phase7_result.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n报告已写入: {out}")


if __name__ == "__main__":
    main()
