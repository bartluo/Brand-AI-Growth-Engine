# n8n 工作流（8 个）

本目录的 JSON 可直接导入 n8n。所有工作流只通过 **HTTP Request 节点调用本系统真实 REST API**
（默认 base URL `http://host.docker.internal:8000`），不包含任何虚构节点或假数据。

导入后必须配置 n8n 凭据/环境变量：

| 变量 | 说明 |
|---|---|
| `BAGE_BASE_URL` | 后端地址，默认 `http://host.docker.internal:8000` |
| `BRAND_ID` | 目标品牌 UUID |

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
