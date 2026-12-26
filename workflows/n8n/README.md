# n8n 工作流（8 个）

本目录的 JSON 可直接导入 n8n。所有工作流只通过 **HTTP Request 节点调用本系统真实 REST API**
（默认 base URL `http://host.docker.internal:8000`），不包含任何虚构节点或假数据。

导入后必须配置 n8n 凭据/环境变量：

| 变量 | 说明 |
|---|---|
| `BAGE_BASE_URL` | 后端地址，默认 `http://host.docker.internal:8000` |
| `BRAND_ID` | 目标品牌 UUID |
| `NOTIFICATION_WEBHOOK_URL` | M34 通知投递目标（未配置时通知节点不会外发） |
| n8n 凭据 `BAGE_N8N_HEADER_AUTH` | M34 后端 Header Auth（由部署方在 n8n UI 配置，不写入 JSON） |

| # | 文件 | 触发 | 真实接口 |
|---|---|---|---|
| 1 | 01_brand_init | 手动 | `POST /api/v1/growth/runs`（INIT） |
| 2 | 02_website_audit_schedule | 定时 | `POST /api/v1/growth/runs`（AUDIT） |
| 3 | 03_ai_recommendation_test | 定时 | `POST /api/v1/growth/runs`（MONITOR） |
| 4 | 04_geo_content_production | 手动 | `POST /growth/plan` + `/content/assets/generate` |
| 5 | 05_content_publish_approval | 手动+人工 Wait | `/content/assets/{id}/approve|publish` |
| 6 | 06_competitor_monitor | 定时 | `GET /api/v1/competitors/compare` |
| 7 | 07_authority_patrol | 定时 | `POST /authority-sources/{id}/check` |
| 8 | 08_growth_review | 定时 | `GET /api/v1/growth/report` |

注意：工作流只是真实接口的编排层；任何外部影响动作仍受后端人工审批约束，
n8n 无法绕过 `approval_requests`。

## P4-M34 增长闭环工作流（`m34/`）

由 `scripts/dev/build_n8n_workflows.py` 生成并纳入 Git 版本管理；所有工作流 `active: false`，
外部凭证不写入 JSON，业务规则/权限校验/状态机/幂等全部保留在后端。

| 文件 | 触发 | 后端调用 |
|---|---|---|
| m34/09_growth_loop_signal_digest | 定时（每 2 小时） | `GET /api/v1/growth-loop/signals` + 回写 `/n8n/callback` |
| m34/10_growth_loop_approval_notice | 定时（每小时） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 |
| m34/11_growth_loop_overdue_tasks | 定时（每小时 :30） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 |
| m34/12_growth_loop_publish_failure | 定时（每小时） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 |
| m34/13_growth_loop_retest_trigger | 定时（每日 06:15） | `POST /api/v1/growth-loop/retests/trigger` + 回写 |
| m34/14_growth_loop_failure_alert | 定时（每 5 分钟） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 |

当前部署环境（`docker-compose.prod.yml`）未提供 n8n 服务，真实 n8n 实例部署与端到端触发验证尚未完成，不得视为已运行。
