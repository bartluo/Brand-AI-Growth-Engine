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
              y: int = 480, auth_ref: bool = False) -> dict:
    params = {
        "method": method,
        "url": f"={{$env.BAGE_BASE_URL || 'http://host.docker.internal:8000'}}{path}",
        "sendBody": bool(body),
        "responseFormat": "json",
        "options": {"timeout": 120000},
    }
    if auth_ref:
        # 仅引用 n8n 中预置的凭证名称，不包含任何密钥/令牌
        params["authentication"] = "genericCredentialType"
        params["genericAuthType"] = "httpHeaderAuth"
        params["httpHeaderAuth"] = {"id": None, "name": "BAGE_N8N_HEADER_AUTH"}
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


def _m34_http(name: str, method: str, url_expr: str, y: int, body_expr: str | None = None,
              raw_url: bool = False) -> dict:
    url = url_expr if raw_url else f"={{($env.BAGE_BASE_URL || 'http://host.docker.internal:8000') + '{url_expr}'}}"
    params = {
        "method": method,
        "url": url,
        "options": {"timeout": 120000},
    }
    if method != "GET":
        params.update({"sendBody": True, "bodyContentType": "json", "specifyBody": "json",
                       "jsonBody": body_expr or "{}"})
    node = _node(name, name, "n8n-nodes-base.httpRequest", [460, y], **params)
    node["typeVersion"] = 4.2
    if not raw_url:
        # 仅引用 n8n 预置 Header Auth 凭证名称，文件内不含任何密钥
        node["parameters"].update({
            "authentication": "genericCredentialType",
            "genericAuthType": "httpHeaderAuth",
            "httpHeaderAuth": {"id": None, "name": "BAGE_N8N_HEADER_AUTH"},
        })
    return node


def _m34_summary(name: str, code: str) -> dict:
    node = _node(name, name, "n8n-nodes-base.code", [680, 300], jsCode=code)
    node["typeVersion"] = 2
    return node


def _m34_if_notify(slug: str) -> list[dict]:
    cond = _node("是否需要通知", "是否需要通知", "n8n-nodes-base.if", [900, 300],
                 conditions={
                     "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                     "conditions": [{
                         "id": "notify-condition",
                         "leftValue": "={{ $json.notify }}",
                         "rightValue": True,
                         "operator": {"type": "boolean", "operation": "true"},
                     }],
                     "combinator": "and",
                 },
                 options={})
    cond["typeVersion"] = 2
    notify = _m34_http(
        "通知投递", "POST", "={{ $env.NOTIFICATION_WEBHOOK_URL }}", 220,
        body_expr='={{ ({ "workflow": "' + slug + '", "brand_id": $json.brand_id, "message": $json.text, "summary": $json.summary }) }}',
        raw_url=True,
    )
    return [cond, notify]


def build_m34() -> None:
    """P4-M34 增长闭环编排工作流（仅定时/筛选/通知/回写，业务规则与权限保留在后端）。"""
    m34_dir = OUT / "m34"
    m34_dir.mkdir(parents=True, exist_ok=True)
    bid = "$env.BRAND_ID"
    list_helper = "const raw = $input.all().map(i => i.json); const items = Array.isArray(raw[0]) ? raw[0] : (Array.isArray(raw) ? raw : (raw.items || []));"
    specs = [
        ("09_growth_loop_signal_digest", "BAGE-M34-01 定时增长信号汇总",
         schedule_trigger("0 */2 * * *"),
         _m34_http("调用后端", "GET", f"/api/v1/growth-loop/signals?brand_id=' + {bid} + '", 300),
         list_helper + "\nconst byState = {}; for (const s of items) { byState[s.data_state] = (byState[s.data_state] || 0) + 1; }\n"
         "return [{ json: { brand_id: $env.BRAND_ID, notify: items.length > 0, summary: { signal_count: items.length, by_data_state: byState }, text: '增长信号汇总：共 ' + items.length + ' 条，按数据状态分布 ' + JSON.stringify(byState) } }];"),
        ("10_growth_loop_approval_notice", "BAGE-M34-02 待人工审批通知",
         schedule_trigger("0 * * * *"),
         _m34_http("调用后端", "GET", f"/api/v1/growth-loop/flows?brand_id=' + {bid} + '", 300),
         list_helper + "\nconst pending = items.filter(f => f.status === 'awaiting_human');\n"
         "return [{ json: { brand_id: $env.BRAND_ID, notify: pending.length > 0, summary: { awaiting_human_count: pending.length, flow_ids: pending.map(f => f.id) }, text: '待人工审批流程 ' + pending.length + ' 条' } }];"),
        ("11_growth_loop_overdue_tasks", "BAGE-M34-03 执行任务超期提醒",
         schedule_trigger("30 * * * *"),
         _m34_http("调用后端", "GET", f"/api/v1/growth-execution/tasks?brand_id=' + {bid} + '&overdue=true&page_size=100", 300),
         "const body = $input.first().json; const items = Array.isArray(body) ? body : (body.items || []);\n"
         "return [{ json: { brand_id: $env.BRAND_ID, notify: items.length > 0, summary: { overdue_task_count: items.length, task_ids: items.map(t => t.id) }, text: '超期未完成任务 ' + items.length + ' 条' } }];"),
        ("12_growth_loop_publish_failure", "BAGE-M34-04 发布失败通知",
         schedule_trigger("0 * * * *"),
         _m34_http("调用后端", "GET", f"/api/v1/growth-loop/flows?brand_id=' + {bid} + '", 300),
         list_helper + "\nconst failed = items.filter(f => { const p = (f.steps || []).find(s => s.step_key === 'publish'); return p && (p.status === 'failed' || p.status === 'dead_letter'); });\n"
         "return [{ json: { brand_id: $env.BRAND_ID, notify: failed.length > 0, summary: { publish_failed_count: failed.length, flow_ids: failed.map(f => f.id) }, text: '发布失败或死信流程 ' + failed.length + ' 条，需人工处理' } }];"),
        ("13_growth_loop_retest_trigger", "BAGE-M34-05 复测任务触发",
         schedule_trigger("15 6 * * *"),
         _m34_http("调用后端", "POST", f"/api/v1/growth-loop/retests/trigger?brand_id=' + {bid} + '", 300, body_expr="{}"),
         "const res = $input.first().json || {}; const triggered = res.triggered || 0;\n"
         "return [{ json: { brand_id: $env.BRAND_ID, notify: triggered > 0, summary: { retest_triggered: triggered }, text: '本次触发到期待复测任务 ' + triggered + ' 个' } }];"),
        ("14_growth_loop_failure_alert", "BAGE-M34-06 流程失败告警",
         schedule_trigger("*/5 * * * *"),
         _m34_http("调用后端", "GET", f"/api/v1/growth-loop/flows?brand_id=' + {bid} + '", 300),
         list_helper + "\nconst failed = items.filter(f => f.status === 'failed' || (f.steps || []).some(s => s.status === 'dead_letter'));\n"
         "return [{ json: { brand_id: $env.BRAND_ID, notify: failed.length > 0, summary: { failed_flow_count: failed.length, flow_ids: failed.map(f => f.id) }, text: '失败/死信增长闭环流程告警：' + failed.length + ' 条' } }];"),
    ]
    for slug, name, trigger, backend, code in specs:
        summary = _m34_summary("汇总结果", code)
        cond, notify = _m34_if_notify(slug)
        callback = _m34_http(
            "回写工作流执行结果", "POST", "/api/v1/growth-loop/n8n/callback", 300,
            body_expr=(
                '={{ ({ "workflow_id": "' + slug + '", "execution_id": $execution.id, '
                '"brand_id": $env.BRAND_ID, "status": "success", '
                '"payload": $("汇总结果").first().json.summary }) }}'
            ),
        )
        cb_node_name = callback["name"]
        nodes = [trigger, backend, summary, cond, notify, callback]
        wf = workflow(slug, name, [])
        wf["nodes"] = nodes
        wf["connections"] = {
            trigger["name"]: {"main": [[{"node": backend["name"], "type": "main", "index": 0}]]},
            backend["name"]: {"main": [[{"node": summary["name"], "type": "main", "index": 0}]]},
            summary["name"]: {"main": [[{"node": cond["name"], "type": "main", "index": 0}]]},
            cond["name"]: {"main": [
                [{"node": notify["name"], "type": "main", "index": 0}],
                [{"node": cb_node_name, "type": "main", "index": 0}],
            ]},
            notify["name"]: {"main": [[{"node": cb_node_name, "type": "main", "index": 0}]]},
        }
        wf["meta"]["description"] = "P4-M34 增长闭环编排；业务规则、权限与状态机保留在后端，结果回写 /api/v1/growth-loop/n8n/callback"
        (m34_dir / f"{slug}.json").write_text(
            json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
        print("written", f"m34/{slug}")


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
    build_m34()


if __name__ == "__main__":
    build()
