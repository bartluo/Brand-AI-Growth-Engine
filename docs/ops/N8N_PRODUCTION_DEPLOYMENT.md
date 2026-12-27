# P4-M35-PRODUCTION-CLOSURE-R1：n8n 生产部署与工作流验收准备

| 项 | 值 |
|---|---|
| 文档编号 | OPS-N8N-DEPLOY |
| 阶段 | P4 / M35 生产准入收尾 |
| 范围 | n8n 实例部署、工作流导入/启停/版本管理、凭证配置、Webhook 签名验证、运行验收 |
| 状态 | **部署准备已工程化；真实 n8n 实例部署与运行验收 NOT_VERIFIED**（本轮无真实 n8n 实例，仅 dry-run 验证导入脚本） |

> 铁律：**部署准备完成 ≠ 工作流已部署 ≠ 已运行验证**。本轮只完成可重复执行的部署流程与
> 导入辅助脚本（dry-run 实测）；真实 n8n 实例启动、凭证配置、工作流导入、签名验证、
> 手动/定时执行、失败恢复验证均需在生产环境按授权执行，当前为 **NOT_VERIFIED**。

---

## 一、Compose 配置核查（以实际 `docker-compose.prod.yml` 为准）

| 检查项 | 要求 | 实际配置 | 结果 |
|---|---|---|---|
| 镜像 | 固定版本 | `n8nio/n8n:1.72.1` | PASS |
| 持久化数据卷 | n8n 使用持久化卷 | `n8n_data:/home/node/.n8n` | PASS |
| 加密密钥外部 Secret | 缺失拒绝启动（fail-closed） | `N8N_ENCRYPTION_KEY: ${N8N_ENCRYPTION_KEY:?必须设置...}` | PASS |
| webhook 签名密钥 | 与 backend 一致（fail-closed） | `N8N_WEBHOOK_SECRET: ${N8N_WEBHOOK_SECRET:?必须设置...}` | PASS |
| 公网端口 | 不暴露公网 | 无 `ports` 映射（仅容器内网） | PASS |
| 非 root 运行 | 不以 root 运行 | n8n 官方镜像以 node（uid=1000）运行 | PASS |
| 默认管理凭证 | 不使用默认 | 未配置默认管理员；管理 API 由 `N8N_API_KEY` 控制 | PASS |
| 工作流 JSON 真实 Secret | 不存真实 Secret | 14 个工作流均无 credentials 字段（外部凭证在 UI 配置） | PASS |
| 健康检查 | 有 `/healthz` | `wget -qO- http://localhost:5678/healthz` | PASS |
| 后端回调地址 | 受控内网 | `BAGE_BASE_URL: http://backend:8000` | PASS |

> Compose 配置解析已实测通过（`docker compose -f docker-compose.prod.yml config` 成功）；
> 移除 `N8N_ENCRYPTION_KEY` 时 config 报错退出（fail-closed 验证通过）。

---

## 二、工作流部署清单（14 个）

> 所有工作流 `active: false`，需人工/定时触发；业务规则、权限、状态机、幂等保留在后端。
> 所需凭证：`BAGE_N8N_HEADER_AUTH`（后端 Header Auth，在 n8n UI 配置，不写入 JSON）。
> 所需环境变量：`BAGE_BASE_URL`、`BRAND_ID`、`NOTIFICATION_WEBHOOK_URL`。

| # | 文件名 | templateId | 用途 | 触发 | 调用后端 API | 需人工审批 | 幂等要求 | 验收方式 |
|---|---|---|---|---|---|---|---|---|
| 1 | 01_brand_init.json | 01_brand_init | 品牌初始化 | 手动 | `POST /api/v1/growth/runs`（INIT） | 否 | 是 | 手动执行 + 检查 run 记录 |
| 2 | 02_website_audit_schedule.json | 02_website_audit_schedule | 网站审计调度 | 定时 | `POST /api/v1/growth/runs`（AUDIT） | 否 | 是 | 定时触发 + 检查 run 记录 |
| 3 | 03_ai_recommendation_test.json | 03_ai_recommendation_test | AI 推荐测试 | 定时 | `POST /api/v1/growth/runs`（MONITOR） | 否 | 是 | 定时触发 + 检查 run 记录 |
| 4 | 04_geo_content_production.json | 04_geo_content_production | 地理内容生产 | 手动 | `POST /growth/plan` + `/content/assets/generate` | 是（发布） | 是 | 手动执行 + 资产生成验证 |
| 5 | 05_content_publish_approval.json | 05_content_publish_approval | 内容发布审批 | 手动+人工 Wait | `/content/assets/{id}/approve\|publish` | **是** | 是 | 审批流 + 发布状态验证 |
| 6 | 06_competitor_monitor.json | 06_competitor_monitor | 竞品监控 | 定时 | `GET /api/v1/competitors/compare` | 否 | 是 | 定时触发 + 对比结果 |
| 7 | 07_authority_patrol.json | 07_authority_patrol | 权威巡检 | 定时 | `POST /authority-sources/{id}/check` | 否 | 是 | 定时触发 + 巡检结果 |
| 8 | 08_growth_review.json | 08_growth_review | 增长复盘 | 定时 | `GET /api/v1/growth/report` | 否 | 是 | 定时触发 + 报告生成 |
| 9 | m34/09_growth_loop_signal_digest.json | 09_growth_loop_signal_digest | 增长闭环信号汇总 | 定时（每 2h） | `GET /api/v1/growth-loop/signals` + `/n8n/callback` | 否 | 是（回调 nonce） | 定时触发 + 信号回写 |
| 10 | m34/10_growth_loop_approval_notice.json | 10_growth_loop_approval_notice | 审批通知 | 定时（每小时） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 | 否 | 是 | 定时触发 + 通知投递 |
| 11 | m34/11_growth_loop_overdue_tasks.json | 11_growth_loop_overdue_tasks | 逾期任务通知 | 定时（每小时 :30） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 | 否 | 是 | 定时触发 + 通知投递 |
| 12 | m34/12_growth_loop_publish_failure.json | 12_growth_loop_publish_failure | 发布失败告警 | 定时（每小时） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 | 否 | 是 | 定时触发 + 告警投递 |
| 13 | m34/13_growth_loop_retest_trigger.json | 13_growth_loop_retest_trigger | 复测触发 | 定时（每日 06:15） | `POST /api/v1/growth-loop/retests/trigger` + 回写 | 否 | 是 | 定时触发 + 复测任务 |
| 14 | m34/14_growth_loop_failure_alert.json | 14_growth_loop_failure_alert | 失败告警 | 定时（每 5 分钟） | `GET /api/v1/growth-loop/flows` + 通知 + 回写 | 否 | 是 | 定时触发 + 告警投递 |

> 幂等要求：所有写操作/回调均由后端幂等（`automation_job_records`、outbox、nonce 单次消费），
> n8n 重复执行不会产生重复业务动作。

---

## 三、工作流部署流程（可重复执行）

1. **n8n 实例启动**：`docker compose -f docker-compose.prod.yml up -d n8n`，等待 `/healthz` 200。
2. **管理员初始化**：n8n 首次启动设置管理员账号（非默认凭证，使用强密码）。
3. **凭证配置**：在 n8n UI 创建 `BAGE_N8N_HEADER_AUTH` 凭证（Header Auth），填入后端 API Key
   （`N8N_API_KEY` 对应的受控密钥）；**凭证不写入工作流 JSON**。
4. **工作流导入**：`scripts/m35_n8n_import.sh --dir workflows/n8n`（幂等，已存在跳过；`--update` 覆盖）。
5. **工作流参数绑定**：配置 `BAGE_BASE_URL` / `BRAND_ID` / `NOTIFICATION_WEBHOOK_URL`。
6. **Webhook 地址验证**：确认回调地址 `http://backend:8000/api/v1/growth-loop/n8n/callback`
   与后端路由一致，且只经受控内网访问。
7. **签名验证**：确认回调请求携带 `x-bage-signature`（`sha256=<hmac>`）、`x-bage-timestamp`、
   `x-bage-nonce`，HMAC = `HMAC-SHA256(N8N_WEBHOOK_SECRET, "{ts}.{nonce}." + body)`；后端 fail-closed。
8. **手动测试执行**：对每个工作流手动触发一次，检查执行日志与后端 run 记录。
9. **定时任务验证**：确认 scheduleTrigger 的 cron 表达式正确，触发时间符合预期。
10. **执行日志检查**：n8n 执行日志无错误，失败节点定位准确。
11. **失败恢复验证**：模拟节点失败，确认重试策略与失败告警工作流（14）触发。

---

## 四、导入辅助脚本 `scripts/m35_n8n_import.sh`

- **幂等**：按工作流 `name` 匹配已有工作流，已存在则跳过（`--update` 才覆盖）。
- **dry-run**：`--dry-run` 仅输出将执行的 create/skip 结果，不调用写接口。
- **fail-closed**：缺 `N8N_API_KEY` 或写操作缺 `N8N_ENCRYPTION_KEY` → 非零退出。
- **输出 JSON**：`{n8n_url, dry_run, workflows:[{file, templateId, action, id, status}]}`。
- **安全**：工作流 JSON 不含真实 Secret；不输出任何 Secret 值。

**实测（隔离环境 dry-run）**：14 个工作流全部枚举正确（templateId 一致），输出为有效 JSON；
缺 `N8N_API_KEY` → exit 1；缺 `N8N_ENCRYPTION_KEY`（写操作）→ exit 1。**真实导入 NOT_VERIFIED**。

---

## 五、运行验收（生产环境执行，当前 NOT_VERIFIED）

| 验收项 | 当前状态 | 备注 |
|---|---|---|
| n8n 实例启动 + `/healthz` 200 | NOT_VERIFIED | 待生产部署 |
| 管理员初始化（非默认凭证） | NOT_VERIFIED | 待生产部署 |
| 凭证配置（Header Auth） | NOT_VERIFIED | 待生产部署 |
| 工作流导入（14 个） | NOT_VERIFIED | 待生产部署（脚本 dry-run 已验） |
| 参数绑定 | NOT_VERIFIED | 待生产部署 |
| Webhook 地址 + 签名验证 | NOT_VERIFIED | 后端 HMAC+nonce 已实现（代码级 PASS） |
| 手动测试执行 | NOT_VERIFIED | 待生产部署 |
| 定时任务验证 | NOT_VERIFIED | 待生产部署 |
| 执行日志检查 | NOT_VERIFIED | 待生产部署 |
| 失败恢复验证 | NOT_VERIFIED | 待生产部署 |

---

## 六、安全与外部依赖

- **N8N_ENCRYPTION_KEY 丢失 ⇒ 已存凭证无法解密恢复（不可逆）**：必须外部 Secret 保管 +
  定期验证可恢复；绝不写入 Git/镜像/备份日志。Compose fail-closed 缺失拒绝启动。
- **N8N_WEBHOOK_SECRET 与 backend 不一致 ⇒ 回调 HMAC 校验失败**：两处必须使用同一值。
- **真实 Secret 不入 Git**：工作流 JSON 无 credentials 字段；`.env.production` 不在 Git。
- **外部依赖**：真实 n8n 实例、后端 API Key、`N8N_ENCRYPTION_KEY`/`N8N_WEBHOOK_SECRET`、
  通知 webhook URL 均由生产部署时按授权提供，本轮不伪造。
