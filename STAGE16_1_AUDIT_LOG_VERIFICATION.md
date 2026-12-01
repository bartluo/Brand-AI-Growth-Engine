# 阶段 16.1：审计日志身份关联验证（L4）

> 验收日期：2026-11-29

## 1. 问题

阶段 16 遗留问题 L4：AuditMiddleware 读取 `state.user_id`，但 AuthMiddleware 只注入 `current_user`，
导致 JWT 请求审计日志 `user_id` 缺失、API Key 请求完全无法归因。

## 2. 修复方案

### 2.1 统一身份来源

AuditMiddleware 改为读取 `request.state.auth`（AuthContext），一次写入完整身份上下文：

| 审计字段 | 来源 | JWT | API Key | 匿名 |
|---|---|---|---|---|
| `user_id` | `ctx.user_id` | ✅ | ❌（不伪造） | ❌ |
| `auth_type` | `ctx.auth_type` | jwt | api_key | anonymous |
| `org_id` | `ctx.org_id` | ✅ | ✅ | ❌ |
| `api_key_id` | `ctx.api_key_id` | ❌ | ✅ | ❌ |
| `role_code` | `ctx.role_code` | ✅ | ✅ | ❌ |
| `request_id` | `state.request_id` | ✅ | ✅ | ✅ |

### 2.2 敏感参数脱敏

`_sanitize_query()` 剔除 query string 中 `password/token/access_token/refresh_token/api_key/secret/jwt/authorization` 的值，替换为 `***`。

### 2.3 迁移

`audit_logs` 新增 5 列（均可空、不回填历史）：`auth_type`、`org_id`、`api_key_id`、`role_code`、`request_id` + 4 个索引。

## 3. 专项测试结果（4 项全过）

| 测试 | 断言 | 结果 |
|---|---|---|
| JWT 请求记录身份 | `user_id` 非空、`auth_type=jwt`、`request_id` 非空、`role_code` 非空 | PASS |
| API Key 请求记录 | `auth_type=api_key`、`api_key_id` 非空、**`user_id` 为 None（不伪造）** | PASS |
| 匿名请求 | `auth_type=anonymous`、无 user_id/api_key_id | PASS |
| 敏感参数脱敏 | `api_key=***`、`token=***`，明文不出现在 query 列 | PASS |

## 4. 验证命令

```bash
# 4 项审计专项
pytest tests/test_stage16_1_audit_identity.py -v   # 4 passed
```
