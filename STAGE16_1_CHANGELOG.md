# 阶段 16.1：变更日志（Changelog）

> 变更日期：2026-11-29

## 概述

阶段 16.1 修复阶段 16 独立验收报告（`STAGE16_ACCEPTANCE_REPORT.md`）遗留问题 L1–L6，
建立完整的认证、组织隔离、品牌隔离、角色权限、资源授权与审计闭环。

## 变更清单

### L1 生产强制 RBAC_STRICT=true（fail-closed 启动保护）

- `backend/app/core/config.py`：`validate_production()` 强化 —— `rbac_strict is not True` 拒绝启动（覆盖缺失与显式 false）、`env_api_key_full_access=true` 拒绝启动。
- `.env.example`：新增 `RBAC_STRICT`、`JWT_SECRET`、`ENV_API_KEY_FULL_ACCESS` 示例。
- `docker-compose.prod.yml`：backend/worker 显式声明 `APP_ENV=production`、`RBAC_STRICT=true`、`REQUIRE_API_KEY=true`、`ENV_API_KEY_FULL_ACCESS=false`。
- `backend/app/main.py`：启动日志输出安全模式标志（不输出密钥值）。

### L2 API 端点细粒度权限覆盖（最高优先级）

全部 14 个业务 router 加显式权限守卫，134/134 端点 100% 覆盖：
- `brands`：brand.view / brand.create / brand.edit
- `products`：product.view / product.edit
- `facts`：fact.view / fact.edit
- `questions`：question.view / question.edit
- `competitors`：competitor.view / competitor.edit + 移除 `_validate_brand_access(current_user["user_id"])` KeyError 风险，改 `AuthContext` 品牌校验
- `authority`：authority.view / authority.edit
- `website_audits`：website_audit.view / website_audit.run
- `knowledge`：knowledge.view/upload/edit/delete + search 改 AuthContext 品牌校验
- `ai_tests`：ai_test.view / ai_test.run
- `content`：content.view / content.edit / content.publish
- `content_strategy`：content.view / content.edit / content.strategy
- `dashboard`：dashboard.view / authority.view / report.view / report.export
- `growth`：growth.view / growth.run / growth.edit / growth.approve
- `growth_m13`：growth.view / growth.run
- `commercial`：require_authenticated / report.view / cost.view
- `health`：/api/v1/ai/health 与 /snapshot 需认证（/health、/ready 保持公开供探针）
- `audit_logs`：require_role("super_admin") 统一拦截
- `rbac`：org.view / team.view / team.edit / org.manage_users / require_authenticated 等
- `auth/me`：require_authenticated

### L3 API Key 组织/品牌/权限范围限制

- 新表 `api_keys`（迁移 `0012`）：org 边界、scoped_brand_ids、permission_codes、role_code、状态、过期、吊销、last_used。
- `backend/app/auth/api_key_service.py`：生成（`bage_` 前缀）/SHA-256 哈希/创建（禁止 super_admin、品牌归属校验）/认证/吊销。
- `backend/app/routers/api_keys.py`：创建（明文一次）/列表/吊销管理端点，`api_key.manage` 权限。
- 静态 env Key 降级：默认收敛（无品牌作用域），`env_api_key_full_access` 仅非生产可用。

### L4 审计日志身份关联

- `backend/app/core/audit.py`：从 `request.state.auth` 读 AuthContext，写入 user_id/org_id/api_key_id/auth_type/role_code/request_id；敏感 query 参数脱敏。
- `audit_logs` 加 5 列（迁移 `0012`）。

### L5 统一 API Key 认证实现

- 删除 `backend/app/core/security.py`（未注册的旧 `APIKeyMiddleware`）。
- 全库仅一处 Key 校验入口：`api_key_service` + `AuthMiddleware` 分流 JWT/Key。
- 修复：无效 Key 时回退匿名 AuthContext（原实现 500）。

### L6 BrandOut 暴露 org_id/team_id

- `backend/app/schemas/brand.py`：BrandOut 增加只读 `org_id`、`team_id` 字段（服务端可信归属）。

### 其他

- 迁移 `0012`：api_keys 表 + audit_logs 5 列 + 14 新权限码 + 角色映射（幂等 seed）。
- 新脚本：`scan_endpoint_permissions_0012.py`、`export_endpoint_guard_matrix.py`、`gen_matrix_doc.py`、`verify_migration_0012.py`。
- 新测试：6 个 `test_stage16_1_*.py`（33 项）。

## 破坏性/行为变化说明

| 变化 | 说明 |
|---|---|
| S15 隔离场景语义 | API Key 不再匿名全量放行 → 仅授权品牌 200、越权 403 |
| 静态 env Key | 默认收敛为最小权限（无品牌作用域），生产强制关闭全量 |
| audit-logs 端点 | 仅 super_admin（原为任意登录用户检查 is_super_admin，逻辑等价，实现统一） |
| /api/v1/ai/health | 新增需认证（原公开） |

## 文件变更索引

- 新增：`app/auth/context.py`、`app/auth/api_key_service.py`、`app/models/api_key.py`、`app/routers/api_keys.py`、`alembic/versions/0012_*.py`、6 个测试、4 个脚本
- 重写：`app/auth/middleware.py`、`app/auth/dependencies.py`、`app/core/audit.py`
- 修改：`config.py`、`main.py`、12+ 个 router、`models/billing.py`、`models/__init__.py`、`schemas/brand.py`、`.env.example`、`docker-compose.prod.yml`
- 删除：`app/core/security.py`
