# n8n 工作流（8 个根工作流 + 6 个 M34 增长闭环工作流）

本目录的 JSON 可直接导入 n8n。所有工作流只通过 **HTTP Request 节点调用本系统真实 REST API**，
不包含任何虚构节点或假数据。所有工作流 `active: false`（不自动运行），外部凭证**不写入 JSON**
（由部署方在 n8n UI 单独配置，避免真实 Secret 进入 Git）。

导入后必须配置 n8n 凭据/环境变量：

| 变量 | 说明 |
|---|---|
| `BAGE_BASE_URL` | 后端地址，生产为 `http://backend:8000`（compose 内网，不经公网） |
| `BRAND_ID` | 目标品牌 UUID |
| `NOTIFICATION_WEBHOOK_URL` | M34 通知投递目标（未配置时通知节点不会外发） |
| n8n 凭据 `BAGE_N8N_HEADER_AUTH` | M34 后端 Header Auth（由部署方在 n8n UI 配置，不写入 JSON） |

## 根工作流（`*.json`）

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

## M34 增长闭环工作流（`m34/`）

由 `scripts/dev/build_n8n_workflows.py` 生成并纳入 Git 版本管理；业务规则/权限校验/状态机/幂等全部保留在后端。

| 文件 | 触发 | 后端调用 |
|---|---|---|
| m34/09_growth_loop_signal_digest | 定时（每 2 小时） | `GET /api/v1/growth-loop/signals` + 回写 `/n8n/callback` |
| m34/10_growth_loop_approval_notice | 定时（每小时） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 |
| m34/11_growth_loop_overdue_tasks | 定时（每小时 :30） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 |
| m34/12_growth_loop_publish_failure | 定时（每小时） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 |
| m34/13_growth_loop_retest_trigger | 定时（每日 06:15） | `POST /api/v1/growth-loop/retests/trigger` + 回写 |
| m34/14_growth_loop_failure_alert | 定时（每 5 分钟） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 |

## P4-M35-PRODUCTION-CLOSURE-R1：生产部署状态更新

`docker-compose.prod.yml` **已包含 n8n 服务**（镜像 `n8nio/n8n:1.72.1`，卷 `n8n_data:/home/node/.n8n`，
无公网端口，仅容器内网访问，健康检查 `/healthz`）。生产配置已 fail-closed：
`N8N_ENCRYPTION_KEY` / `N8N_WEBHOOK_SECRET` 缺失时拒绝启动。

**导入辅助脚本**：`scripts/m35_n8n_import.sh`（幂等、dry-run、fail-closed）。用法：

```bash
# dry-run（列出将导入的工作流，不调用写接口）
N8N_API_KEY=<n8n管理APIKey> scripts/m35_n8n_import.sh --dir workflows/n8n --dry-run

# 真实导入（需 N8N_ENCRYPTION_KEY；已存在的工作流默认跳过，--update 才覆盖）
N8N_API_KEY=<key> N8N_ENCRYPTION_KEY=<外部Secret> scripts/m35_n8n_import.sh --dir workflows/n8n
```

**安全要求**（见 `docs/ops/N8N_PRODUCTION_DEPLOYMENT.md`）：
- n8n 使用持久化数据卷 `n8n_data`；加密密钥 `N8N_ENCRYPTION_KEY` 由外部 Secret 提供。
- n8n 不暴露公网端口；生产 Webhook 只经受控网络与 TLS 入口访问（Nginx）。
- 不使用默认管理凭证；不在工作流 JSON 中保存真实 Secret。
- 真实 n8n 实例部署与端到端触发验证**尚未完成**——部署准备已工程化，真实部署与运行
  仍为 **NOT_VERIFIED**，不得视为已运行。
