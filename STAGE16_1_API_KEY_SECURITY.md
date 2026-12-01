# 阶段 16.1：API Key 安全加固说明（L3/L5）

> 验收日期：2026-11-29

## 1. 背景与风险

阶段 16 遗留问题 L3：API Key 仅 `.env` 静态字符串（`API_KEYS`），无表、无作用域、无吊销能力；
L5：`APIKeyMiddleware` 已定义但未注册，与 AuthMiddleware 内联校验形成两套实现。

## 2. 设计方案

### 2.1 数据库型 API Key（主路径）

- 新表 `api_keys`（迁移 `0012`）：`org_id` 隔离边界、`scoped_brand_ids`（JSONB，空=组织内全部）、`permission_codes` 白名单、`role_code`、`status`、`expires_at`、`revoked_at`、`last_used_at`。
- 明文 Key 仅创建时返回一次，库存 **SHA-256 哈希**（`key_hash`），列表只暴露 `key_prefix`。
- 认证：`X-API-Key` → 哈希查询 → 状态/过期校验 → 解析品牌集合 → **权限码 = 白名单 ∩ 绑定角色权限**（杜绝提权）。

### 2.2 静态 env Key（降级路径，默认收敛）

- `env_api_key_full_access=false`（默认）：静态 Key 认证成立但 **无任何品牌/权限作用域**，品牌资源访问被 BrandAccess 拒绝。
- `env_api_key_full_access=true` 仅限非生产；生产 `validate_production()` 直接拒绝启动。
- 恒定时间比较（`hmac.compare_digest`）防时序侧信道。

### 2.3 统一实现（L5）

- 删除 `app/core/security.py`（未注册的 `APIKeyMiddleware`）。
- 全库仅 `app/auth/api_key_service.py` + `AuthMiddleware` 一个校验入口。
- 修复：无效 Key 认证失败时回退匿名 AuthContext（原实现 `ctx=None` 导致 `request.state.user_id` 崩溃）。

## 3. 管理端点（/api/v1/api-keys）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | /api/v1/api-keys | `api_key.manage` | 创建（明文仅此一次），禁止 `super_admin` 角色，品牌必须归属组织 |
| GET | /api/v1/api-keys | `api_key.manage` | 列表（仅 prefix/元数据），非 super_admin 限定自己 org |
| POST | /api/v1/api-keys/{id}/revoke | `api_key.manage` | 吊销 + org 归属校验 |

## 4. 安全约束

| 约束 | 强制位置 |
|---|---|
| 不得绑定 super_admin | 路由 + 服务层双层校验 |
| 品牌必须属于该 org | `create_api_key()` 校验 |
| 权限码必须存在（防拼错） | 路由创建时校验 permissions 表 |
| 明文不落库 | 哈希存储 |
| 过期/吊销后立即失效 | `authenticate_db_key()` 实时校验 |

## 5. 攻击测试结论（13 项专项 + 隔离 S15/S16）

| 场景 | 结果 |
|---|---|
| 明文仅创建时返回一次 / 库存哈希 | PASS |
| super_admin 角色创建被拒 | PASS |
| 跨组织品牌授权被拒 | PASS |
| 作用域品牌 200 / 同组织越权品牌 403 | PASS |
| 跨组织品牌访问 403 | PASS |
| 吊销后失效 | PASS |
| 过期后失效 | PASS |
| 静态 env Key 默认收敛（品牌访问 403） | PASS |
| 权限码交集无提权（viewer 声明 content.edit 仍被拒） | PASS |
| 列表端点不回显明文 | PASS |
| 伪造 Key strict 下 401 | PASS |
| DB 记录删除后失效 | PASS |
| 全列扫描无明文泄漏 | PASS |
| 隔离 S15：有效 Key 授权品牌 200 | PASS |
| 隔离 S16：有效 Key 越权品牌 403（不再全量放行） | PASS |

## 6. 迁移与兼容

- `alembic upgrade head` 已执行：`api_keys` 16 列、`audit_logs` 5 新列、45 权限码、133 角色映射全部就位。
- 旧 `.env` 静态 Key 保留为可配置降级，默认收敛；生产强制 `ENV_API_KEY_FULL_ACCESS=false`。
