# P4-M35 安全事件响应手册

本手册描述安全事件的检测与响应（M35-02 安全门禁 / M35-04 告警）。核心：
**fail-closed** —— 未通过安全门禁的写操作/系统任务不执行；身份吊销后旧凭证立即失效。

## 1. 检测信号（/api/v1/ops/status → security / /api/v1/ops/alerts）

| 信号 | 指标/规则 | 疑似事件 |
|------|-----------|----------|
| 认证失败/越权 | `auth_failures_1h` > 30 | 暴力破解/越权访问 |
| 限流 | `rate_limited_1h` | 滥用/爬虫 |
| 系统身份验证失败 | `system_task_executions` 异常终态 | 凭证伪造/重放 |
| 回调重放 | `webhook_nonces` 重复 | n8n 回调重放 |
| JWT 吊销 | `revoked_tokens` 增长 | 旧 token 重放 |

## 2. 分级响应

### 2.1 凭证疑似泄露（critical）
1. 立即轮换 `JWT_SECRET` + `SYSTEM_IDENTITY_PRIVATE_KEY` + `N8N_WEBHOOK_SECRET`
2. 对受影响用户 `POST /auth/revoke-all`（token_version +1，全设备登出）
3. 吊销可疑系统身份（`/api/v1/ops/system-identities/{subject}/revoke`）
4. 排查 `audit_logs` 401/403 与 `system_task_executions` 异常
5. 报告：泄露时间、影响面、轮换结果

### 2.2 越权 / 跨品牌访问（critical）
1. 立即禁用涉事用户/API Key（`api_keys` 吊销 + `User.token_version` +1）
2. 确认 BrandAccessMiddleware 与 Service 层双重隔离生效
3. 审计：定位越权请求（user_id/brand_id/role），补 RLS（若已授权）

### 2.3 系统身份伪造 / 重放（critical）
- 凭证缺签名 / 篡改：`verify_credential` Ed25519 验签失败 → 拒绝执行
- 重放：`consume_nonce` / `claim_task` 拒绝（nonce 单次 + fencing 单调）
- 事件记录 `system_task_executions`（jti/state/fencing），可追溯
- 处置：吊销涉事 `SystemIdentityKey`（`kid`），轮换私钥

## 3. 安全门禁（fail-closed）清单

| 门禁 | 行为 |
|------|------|
| 缺少可信身份配置 | 生产写操作拒绝（`validate_production`） |
| 未验证授权系统任务 | 不执行（`_verify_system_credential` 抛 PermissionError） |
| 未过品牌隔离 | 请求不进入业务（BrandAccessMiddleware + Service 层） |
| 身份吊销后旧凭证 | 立即失效（token_version / revoked_tokens / kid 吊销） |
| Worker 旧租约/fencing | 不覆盖新执行者（`complete_task` 条件 UPDATE） |
| 重要操作 | 生成可追踪审计（`audit_logs` / `system_task_executions`） |

## 4. 证据保留

- `audit_logs`（保留策略见部署）
- `system_task_executions`、`webhook_nonces`、`revoked_tokens`、`ops_alert_events`
- 备份（`backup-restore.md`）—— 安全事件期间备份作为取证快照

## 5. 报告

安全事件响应后写报告：事件类型、时间线、影响范围、处置措施、门禁生效验证、
残留风险。独立审计证据需真实人员/外部环境（OAR Gate），不得自审冒充。
