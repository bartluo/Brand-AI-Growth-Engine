---
name: brand-ai-growth
version: 0.7.0
owner: Brand AI Growth Engine
entry_tools:
  - brand_init
  - brand_scan
  - website_audit
  - knowledge_search
  - content_generate
  - content_validate
  - authority_scan
  - ai_test_run
  - competitor_scan
  - growth_plan
  - task_execute
  - growth_report
---

# Brand AI Growth Agent 主控 Skill

## 重要边界（先读）

本目录是**可读、可维护的工作流说明**，描述 Agent 应该如何编排各业务模块。
它本身**不直接执行任何数据库写操作，也不代表所有能力都已自动实现**。
实际执行由后端工具接口承担（`backend/app/growth/tools.py` 的统一工具注册表），
Agent 只能通过 `call_tool(name, payload)` 调用，禁止绕过模块接口直写业务表。

## 四种运行模式

| 模式 | 目标 | 编排的子 Skill | 对应后端 |
|---|---|---|---|
| INIT | 品牌初始化与资产盘点 | brand-research、brand-knowledge | `POST /api/v1/growth/runs` mode=INIT |
| AUDIT | 品牌诊断（官网+竞品） | website-audit、competitor-intelligence | mode=AUDIT |
| GROWTH | 增长优化（生成任务、内容） | geo-content、growth-optimizer | mode=GROWTH |
| MONITOR | 持续监测（AI 复测、巡检） | ai-visibility、ai-recommendation-test、authority-builder | mode=MONITOR |

## 统一工具返回格式

```json
{ "ok": true, "tool": "website_audit", "data": {}, "error": null }
```

失败时 `ok=false` 且 `error` 为结构化错误信息；工具异常不会向外抛出堆栈。

## 子 Skill 索引

1. brand-research — 品牌研究与初始化
2. brand-knowledge — 品牌知识引擎
3. website-audit — 官网技术诊断
4. ai-visibility — AI 可见性审计
5. ai-recommendation-test — AI 推荐测试
6. geo-content — GEO 内容生产
7. authority-builder — 权威信源建设
8. platform-publisher — 平台发布（审批前置，连接器待 M07）
9. competitor-intelligence — 竞品情报
10. growth-optimizer — 增长优化与任务调度

## 人工审批红线

以下操作必须经 `approval_requests` 审批通过后才能执行：
内容发布、官网内容修改、外部平台发布、批量任务、所有 `side_effect=external` 的工具。
未审批时执行器把任务置为 `blocked`，不会伪造成功。
