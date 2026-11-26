"""生成 8 个可导入 n8n 的工作流 JSON，节点全部调用真实后端 REST API。"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "workflows" / "n8n"


def _node(node_id: str, name: str, node_type: str, position: list[int], **params) -> dict:
    return {
        "id": node_id,
        "name": name,
        "type": node_type,
        "typeVersion": 1,
        "position": position,
        "parameters": params,
    }


def manual_trigger(node_id="1", name="手动触发") -> dict:
    return _node(node_id, name, "n8n-nodes-base.manualTrigger", [240, 300])


def schedule_trigger(cron: str, name="定时触发") -> dict:
    return _node("1", name, "n8n-nodes-base.scheduleTrigger", [240, 300],
                 rule={"interval": [{"field": "cronExpression", "expression": cron}]})


def http_node(name: str, method: str, path: str, body: dict | None = None,
              y: int = 480) -> dict:
    params = {
        "method": method,
        "url": f"={{$env.BAGE_BASE_URL || 'http://host.docker.internal:8000'}}{path}",
        "sendBody": bool(body),
        "responseFormat": "json",
        "options": {"timeout": 120000},
    }
    if body:
        params["jsonBody"] = json.dumps(body, ensure_ascii=False).replace(
            '"brand_id": "REPLACE"', '"brand_id": "={{$env.BRAND_ID}}"')
    return _node(name, name, "n8n-nodes-base.httpRequest", [460, y], **params)


def workflow(wf_id: str, name: str, nodes: list[dict]) -> dict:
    connections = {}
    for a, b in zip(nodes, nodes[1:]):
        connections[a["name"]] = {"main": [[{"node": b["name"], "type": "main", "index": 0}]]}
    return {
        "name": name,
        "id": wf_id,
        "active": False,
        "settings": {"executionOrder": "v1"},
        "nodes": nodes,
        "connections": connections,
        "meta": {"templateId": wf_id, "description": "调用 Brand AI Growth Engine 真实 API"},
    }


BRAND = '"brand_id": "REPLACE"'


def build() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    specs = [
        ("01_brand_init", "BAGE-01 品牌初始化", manual_trigger(),
         http_node("调用 INIT 模式", "POST", "/api/v1/growth/runs",
                   {"brand_id": "REPLACE", "mode": "INIT", "goal": "品牌初始化与资产盘点"})),
        ("02_website_audit_schedule", "BAGE-02 官网定期检测",
         schedule_trigger("0 2 * * 1"),
         http_node("调用 AUDIT 模式", "POST", "/api/v1/growth/runs",
                   {"brand_id": "REPLACE", "mode": "AUDIT",
                    "goal": "官网技术诊断", "target_url": "https://example.com/"})),
        ("03_ai_recommendation_test", "BAGE-03 AI 推荐测试",
         schedule_trigger("0 3 * * 3"),
         http_node("调用 MONITOR 模式", "POST", "/api/v1/growth/runs",
                   {"brand_id": "REPLACE", "mode": "MONITOR",
                    "goal": "AI 可见性复测", "platform_code": "ark-doubao", "question_limit": 5})),
        ("04_geo_content_production", "BAGE-04 GEO 内容生产", manual_trigger(),
         http_node("生成增长任务", "POST", "/api/v1/growth/plan?brand_id={{$env.BRAND_ID}}", None, 460)),
        ("05_content_publish_approval", "BAGE-05 内容发布审批", manual_trigger(),
         http_node("提交审核", "POST", "/api/v1/content/assets/REPLACE_ASSET/submit", None, 460)),
        ("06_competitor_monitor", "BAGE-06 竞品监控",
         schedule_trigger("0 4 * * 5"),
         http_node("获取竞品对比", "GET", "/api/v1/competitors/compare?brand_id={{$env.BRAND_ID}}", None, 460)),
        ("07_authority_patrol", "BAGE-07 信源巡检",
         schedule_trigger("30 2 * * *"),
         http_node("检查信源", "POST",
                   "/api/v1/authority-sources/REPLACE_SOURCE/check", None, 460)),
        ("08_growth_review", "BAGE-08 增长复盘",
         schedule_trigger("0 6 * * 1"),
         http_node("获取增长报告", "GET",
                   "/api/v1/growth/report?brand_id={{$env.BRAND_ID}}", None, 460)),
    ]
    for slug, name, trigger, http in specs:
        wf = workflow(slug, name, [trigger, http])
        (OUT / f"{slug}.json").write_text(
            json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
        print("written", slug)


if __name__ == "__main__":
    build()
