# Production Readiness P0 — Secret 存储与访问路径审计

| 项 | 值 |
|---|---|
| 调查边界 | **严格只读；不读取任何真实 Secret 值** |
| 仓库 | `D:\Brand AI Growth Engine` |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 证据等级 | FACT / INFERENCE / UNKNOWN / NOT_FOUND |

---

## 0. 核心结论（一页式）

1. **现有系统没有独立 Secret 管理模块**。所有"敏感信息"就是 **环境变量**（JWT_SECRET、LLM_API_KEY、DB 密码、Redis URL、API Keys 列表）和 **api_keys 数据库表**（存 SHA-256 哈希，明文仅创建时返回一次）。
2. **不存在 secrets.py 路由**、**不存在 Secret ORM 模型**、**不存在 SECRET.VALUE.READ 权限码**。
3. **所有 Secret 明文读取入口就是 `app/core/config.py` 的属性访问**（通过 pydantic-settings 从 .env 加载到内存）。
4. **没有强制分层**：没有 SECRET.METADATA.READ vs SECRET.VALUE.READ 的代码区分，任何能读 .env 或能通过 config 属性拿到的进程/函数都能拿到明文。
5. **super_admin 也不能读 Secret**（不是因为有保护，而是因为根本没有 Secret 管理 API）。但能登录到服务器的运维者能直接读 .env 文件。
6. **日志脱敏做得较好**（audit.py 有 _SENSITIVE_PARAMS 白名单），但 **config.py 在启动日志中会输出部分配置标志**（不输出密钥值，只输出配置状态）。

---

## 1. Secret 存储位置清单

### 1.1 环境变量（.env）注入类

来源：`backend/app/core/config.py` 定义的所有 Settings 字段

| secret_category | storage_location | storage_mechanism | encryption | access_entry | tracked_in_git | plaintext_exposure | 证据 | 状态 |
|---|---|---|---|---|---|---|---|---|
| **JWT_SECRET** | `.env` 文件 | pydantic-settings 加载到 settings.jwt_secret | ❌ 无加密（配置文件明文） | `settings.jwt_secret` 属性 | ❌ .gitignore 保护 | ⚠️ 进程内明文；config.py:110 校验默认值 | config.py:83 | FACT |
| DB_PASSWORD | `.env` 文件 | 同上，settings.database_url 拼接 | ❌ 无 | `settings.database_url` 属性（仅内存） | ❌ | ⚠️ database_url 含明文密码；连接池握手时明文传输 | config.py:52-57 | FACT |
| DB_USER / DB_HOST / DB_PORT | `.env` 文件 | 同上 | N/A（非密钥） | 同上 | ❌ | 低 | config.py:28-32 | FACT |
| REDIS_URL | `.env` 文件 | 同上 | ❌ 可能含密码 | `settings.redis_url` | ❌ | ⚠️ 可能含明文密码 | config.py:34 | FACT |
| LLM_API_KEY | `.env` 文件 | 同上 | ❌ 无 | `settings.llm_api_key` | ❌ | ⚠️ 明文；openai_compatible.py:60 拼到 Authorization header | config.py:50; openai_compatible.py:60 | FACT |
| LLM_BASE_URL / LLM_MODEL | `.env` 文件 | 同上 | N/A | `settings.llm_base_url` / `settings.llm_model` | ❌ | 低 | config.py:48-49 | FACT |
| EMBEDDING_API_KEY | `.env` 文件 | 同上 | ❌ 无 | `settings.embedding_api_key` | ❌ | ⚠️ 明文 | config.py:45 | FACT |
| API_KEYS（静态列表） | `.env` 文件 | 同上；settings.valid_api_keys 解析 | ❌ 无（但会被 authenticate 时用 hmac 恒定时间比较） | `settings.valid_api_keys` | ❌ | ⚠️ 进程内明文列表；生产 validate_production:112 强制 REQUIRE_API_KEY=true | config.py:67-79; api_key_service.py:176 | FACT |
| **REQUIRE_API_KEY** | `.env` 文件 | 同上 | N/A | `settings.require_api_key` | ❌ | 低（只是布尔标志） | config.py:67 | FACT |
| **RBAC_STRICT** | `.env` 文件 | 同上 | N/A | `settings.rbac_strict` | ❌ | 低 | config.py:88 | FACT |
| **CORS_ORIGINS** | `.env` 文件 | 同上 | N/A | `settings.cors_origins` | ❌ | 低 | config.py:92-96 | FACT |

### 1.2 数据库存储类

| secret_category | storage_location | storage_mechanism | encryption | access_entry | tracked_in_git | plaintext_exposure | 证据 | 状态 |
|---|---|---|---|---|---|---|---|---|
| API Key 明文 | 不存在 | API Key 创建时只返回一次明文；数据库存 SHA-256（key_hash） | ✅ SHA-256 哈希（不可逆） | `create_api_key()` 返回 tuple 仅含一次明文 | ❌ | ✅ 无 | api_key_service.py:86-104; api_key_service.py:29-30 | FACT |
| API Key 展示前缀 | api_keys.key_prefix | 截断明文前 12 字符 | ❌ 可逆但不完整 | `key_prefix` 字段查询 | ❌ | 低（仅前 12 字符） | api_key_service.py:33-35 | FACT |
| API Key 作用域 | api_keys.scoped_brand_ids | JSONB | ❌ N/A（非密钥） | 同上 | ❌ | 低 | api_key.py:40 | FACT |
| API Key 权限白名单 | api_keys.permission_codes | JSONB | ❌ N/A | 同上 | ❌ | 低 | api_key.py:44 | FACT |

### 1.3 配置默认值（生产必须覆盖）

来源：`backend/app/core/config.py`

| 字段 | 默认值 | 生产约束 | 证据 |
|---|---|---|---|
| jwt_secret | `dev-insecure-jwt-secret-change-me` | validate_production 拦截 | config.py:83,110 |
| postgres_password | `bage_dev_password` | 需生产覆盖 | config.py:29 |
| require_api_key | `false` | 生产必须 true | config.py:67,112 |
| rbac_strict | `false` | 生产必须 true | config.py:88,115 |
| env_api_key_full_access | `false` | 生产强制 false（禁止全量放行） | config.py:75,117 |

---

## 2. Secret 明文读取入口追踪

### 2.1 统一读取入口

所有明文 Secret 最终都是通过 `settings.xxx` 属性从 pydantic-settings 的 Settings 对象中读取。这是**唯一的根入口**：

```python
# backend/app/core/config.py（全局单例）
settings = get_settings()  # lru_cache，进程内仅加载一次
```

| 使用者 | 文件路径 | 访问字段 | 证据等级 |
|---|---|---|---|
| JWT 签发/验签 | `auth/jwt.py:39,51,60` | `settings.jwt_secret` | FACT |
| 数据库连接 | `db/session.py:17` | `settings.database_url` | FACT |
| Redis 连接 | `worker/queue.py:20` | `settings.redis_url` | FACT |
| LLM 调用 | `adapters/llm/openai_compatible.py:60` | `settings.llm_api_key` | FACT |
| Embedding 调用 | `adapters/embedding/openai_compatible.py` | `settings.embedding_api_key` | FACT |
| 静态 API Key 认证 | `auth/api_key_service.py:172` | `settings.valid_api_keys` | FACT |
| 生产启动校验 | `main.py:43` / `config.py:102-123` | 全部 settings 字段 | FACT |
| Worker 队列 | `worker/queue.py:20` | `settings.redis_url` | FACT |

### 2.2 API Key 明文读取路径

| 场景 | 文件路径 | 行为 | 是否经过权限检查 | 证据 |
|---|---|---|---|---|
| 创建 API Key（返回一次明文） | `auth/api_key_service.py:104` | 返回 `(ApiKey, plaintext)` | 路由层检查 `api_key.manage` | FACT |
| 认证校验（比对哈希） | `auth/api_key_service.py:144-148` | `SELECT * FROM api_keys WHERE key_hash = :digest` | 内部函数，无暴露明文 | FACT |
| 撤销 API Key | `auth/api_key_service.py:194-200` | `UPDATE api_keys SET status='revoked'` | 路由层权限检查 | FACT |
| 列表查询（含 key_prefix） | `routers/api_keys.py` | 返回 key_prefix（前 12 字符） | org 归属 + 权限 | FACT |

### 2.3 **不存在的读取路径**（关键）

| 读取场景 | 是否存在 | 证据 |
|---|---|---|
| Secret 元数据读取 API（GET /api/v1/secrets） | ❌ 不存在 | 全仓库 `glob routers/*secret*` 无结果 | NOT_FOUND |
| Secret 明文读取 API | ❌ 不存在 | 同上 | NOT_FOUND |
| Secret 轮换 API | ❌ 不存在 | 同上 | NOT_FOUND |
| Secret 紧急撤销 API | ❌ 不存在 | 同上 | NOT_FOUND |
| Secret 管理 Service | ❌ 不存在 | 全仓库搜索 class Secret 无结果 | NOT_FOUND |
| 数据库密钥轮转动机制 | ❌ 不存在 | 同上 | NOT_FOUND |
| 密钥备份 | ❌ 不存在 | 同上 | NOT_FOUND |

---

## 3. Secret 明文泄露风险点

### 3.1 日志中可能泄露的位置

| 位置 | 文件路径 | 风险 | 脱敏机制 | 状态 |
|---|---|---|---|---|
| AuditMiddleware query 参数 | `core/audit.py:25-43` | ✅ 有 `_SENSITIVE_PARAMS` 白名单（password/token/secret/api_key 等）→ 替换为 `***` | ✅ 已实现 | PASS |
| AuditMiddleware path | `core/audit.py:67` | 路径不含密钥值 | N/A | PASS |
| 审计 user_agent | `core/audit.py:76` | 一般不含密钥（最大 500 字符） | ⚠️ 理论上恶意 UA 可注入，但极少见 | LOW |
| LLM 调用日志 | `adapters/http_client.py:146,107,126,218` | 只记录 provider/model/status/latency/error_code，**不记录 Authorization header 内容** | ✅ 已实现 | PASS |
| 生产启动日志 | `main.py:56-60` | 只输出 `app_env / rbac_strict / require_api_key` 等标志位，**不输出密钥值** | ✅ 已实现 | PASS |
| config.py validate_production | `config.py:102-123` | 只输出错误消息，不输出值 | ✅ 已实现 | PASS |
| auth.middleware 日志 | `middleware.py:195-198` | 记录 `auth_type / user_id / brand / path`，不记录 token 值 | ✅ 已实现 | PASS |
| 异常 traceback | 全仓库 | ❌ **Traceback 可能含本地变量值**（如 headers dict 中的 Authorization） | ❌ 无统一脱敏 | **MEDIUM** |
| httpx 请求对象 | http_client.py | ❌ `httpx.Client` 的 debug 日志可能打印完整请求头 | ❌ 无 | **MEDIUM** |

### 3.2 API 响应中可能泄露的位置

| 端点 | 文件路径 | 风险 | 状态 |
|---|---|---|---|
| `/api/v1/auth/login` | `routers/auth.py` | 返回 JWT token —— **这是正常功能**，非泄露 | PASS（设计内） |
| `/api/v1/auth/refresh` | `routers/auth.py` | 同上 | PASS（设计内） |
| `/api/v1/api_keys` 列表 | `routers/api_keys.py` | 返回 key_prefix（前 12 字符） —— 已脱敏 | PASS |
| `/api/v1/api_keys` 创建 | `routers/api_keys.py` | 返回完整明文一次 —— **这是设计内**，创建后不再返回 | PASS（设计内） |
| `/api/v1/config` 或类似 | ❌ 不存在 | 无全量配置返回 API | PASS |
| `/api/v1/debug` | ❌ 不存在 | 无调试 API | PASS |

---

## 4. 生产环境 .env 泄露风险

### 4.1 风险点清单

| 风险点 | 说明 | 证据 | 风险等级 |
|---|---|---|---|
| **服务器磁盘 .env 文件** | .env 明文存在磁盘上；运维人员、docker exec、备份脚本可能读取 | INFERENCE | **HIGH** |
| **Docker Compose / Dockerfile ENV** | 静态密钥写进 Dockerfile 会在镜像层暴露 | `docker-compose.prod.yml` 需审查 | MEDIUM |
| **Git 仓库** | .env 被 git add 会永久泄露；.gitignore 应已保护 | FACT（有 .gitignore） | LOW（但需持续维护） |
| **CI/CD 日志** | GitHub Actions 日志可能打印 .env 值 | `.github/workflows/ci.yml` 需审查 | MEDIUM |
| **Docker inspect** | 容器环境变量可被 `docker inspect` 读取 | INFERENCE | HIGH |
| **PostgreSQL pg_settings** | `password_encryption`、连接串等可能暴露 | UNKNOWN | LOW |

---

## 5. 现有 Secret 权限分层差距（核心）

### 5.1 权限码存在性核查

| 权限代码 | Phase 3D.3C 定义 | Permission 表中存在 | 实际控制点 | 调用入口 | 独立审批 | 审计 | 撤销 | 差距 | 证据 |
|---|---|---|---|---|---|---|---|---|---|
| SECRET.METADATA.READ | ✅ | ❌ NOT_FOUND | 不存在 | 不存在 | N/A | N/A | N/A | **必须新建** | 全仓库搜索无 SECRET category |
| **SECRET.VALUE.READ** | ✅ | ❌ NOT_FOUND | 不存在（config.py 属性直接读） | 不存在 | N/A | N/A | N/A | **核心强制分层缺口** | 无独立管理入口 |
| SECRET.ROTATE | ✅ | ❌ NOT_FOUND | 不存在 | 不存在 | N/A | N/A | N/A | **必须新建** | 无轮换 API |
| SECRET.REVOKE | ✅ | ❌ NOT_FOUND | 不存在（API Key 有 revoked_at 但其他无） | api_keys 表有撤销 | N/A | API Key 有审计（audit_logs 自动记录） | API Key 有 | **部分实现（仅限 API Key）** | api_key.py:48-55 |

### 5.2 当前 API Key 的 Secret 权限覆盖情况

| 能力 | 是否实现 | 证据 |
|---|---|---|
| API Key 哈希存储 | ✅ SHA-256 | api_key_service.py:29-30 |
| API Key 明文仅创建时返回一次 | ✅ | api_key_service.py:104 |
| API Key 作用域（org/brand/permission 交集） | ✅ | api_key_service.py:107-137 |
| API Key 撤销 | ✅ revoked_at + status=revoked | api_key_service.py:194-200 |
| API Key 过期 | ✅ expires_at 校验 | api_key_service.py:151-158 |
| API Key 有效期自动失效 | ✅ 认证时校验 | 同上 |
| API Key 轮换 | ❌ 不存在（只能删旧建新） | api_key_service.py 无 rotate |
| 撤销后权限立即失效 | ⚠️ 有（revoke_api_key 更新 DB，下次 authenticate 读 DB 生效） | api_key_service.py:140-162 |
| 撤销审计 | ✅（audit_logs 中间件自动记录 DELETE 请求） | core/audit.py |

### 5.3 其他 Secret（JWT_SECRET / DB_PASSWORD / LLM_API_KEY）的治理现状

| Secret | 是否有轮换机制 | 是否有撤销机制 | 是否有时间绑定 | 是否有审批流程 | 是否有审计 | 证据 |
|---|---|---|---|---|---|---|
| JWT_SECRET | ❌ 无 | ❌ 只能改 .env + 重启 | ❌ 无 | ❌ 无 | ❌ 无 | config.py:83 |
| DB_PASSWORD | ❌ 无 | ❌ 只能改 .env + 重启 + PG ALTER | ❌ 无 | ❌ 无 | ❌ 无 | config.py:29 |
| LLM_API_KEY | ❌ 无 | ⚠️ 供应商后台撤销 + 本地 .env 删 | ❌ 无 | ❌ 无 | ❌ 无 | config.py:50 |
| EMBEDDING_API_KEY | ❌ 无 | 同上 | ❌ 无 | ❌ 无 | ❌ 无 | config.py:45 |
| REDIS_URL（可能含密码） | ❌ 无 | ❌ 只能改 .env + 重启 | ❌ 无 | ❌ 无 | ❌ 无 | config.py:34 |
| API_KEYS 静态列表 | ❌ 无单独轮换 | ❌ 只能改 .env + 重启 | ❌ 无 | ❌ 无 | ❌ 无 | config.py:68 |

---

## 6. SECRET.VALUE.READ 强制分层核心差距

### 6.1 问题描述

Phase 3D.3C 设计强制要求：

> `SECRET.METADATA.READ ≠ SECRET.VALUE.READ`。元数据查看可以常规授予；内容读取必须独立审批 + 最小化范围 + 全程审计 + 时间绑定。

**当前现状**：

- 没有独立 Secret 管理模块；
- `.env` 文件中的密钥由所有进程内代码**直接通过 `settings.xxx` 明文读取**；
- 无法区分"谁读了元数据"vs"谁读了明文"；
- 没有审批流程控制谁能看明文；
- 没有时间绑定（读到的权限永久有效）；
- 没有最小化范围（能读就能读全部）。

### 6.2 必须新建的组件（P2 范围）

| 组件 | 说明 | 现有可复用 |
|---|---|---|
| Secret ORM 模型 | 存储元数据 + 加密的密文 + 审计字段 | 可参考 api_keys 表设计 |
| Secret Repository / Service | 封装读取 + 写入 + 加密 | ❌ 无 |
| SECRET.METADATA.READ 权限码 | 可常规授予 | ❌ 无 |
| SECRET.VALUE.READ 权限码 | 强制独立审批 | ❌ 无 |
| Secret 元数据 API | GET /api/v1/secrets（列表/详情） | ❌ 无 |
| Secret 明文读取 API | GET /api/v1/secrets/{id}/value（强制权限+审批） | ❌ 无 |
| Secret 轮换 API | POST /api/v1/secrets/{id}/rotate | ❌ 无 |
| Secret 紧急撤销 API | POST /api/v1/secrets/{id}/revoke | ❌ 无 |
| 加密存储 | 使用 AES-256-GCM 或等价方案；主密钥需 KMS | ❌ 无 |
| 审计钩子 | 每次明文读取自动记录 user_id + brand_id + secret_id | audit_logs 中间件可扩展 |
| 时间绑定 | VALUE.READ 临时授权有效期 15-60 分钟 | ❌ 无 |

### 6.3 现有 API Key 可以复用的设计经验

| API Key 设计 | Secret 可复用 | 证据 |
|---|---|---|
| SHA-256 哈希不可逆 | 密文+盐（不是哈希） | api_key_service.py:29-30 |
| org/brand/permission 交集校验 | 密文访问权限链 | api_key_service.py:107-137 |
| revoked_at + status 双保险 | Secret 也需要 | api_key_service.py:48-55 |
| expires_at 时间绑定 | 必须有 | api_key_service.py:151-158 |
| 审计中间件自动记录 | 可扩展 | core/audit.py |

---

## 7. 风险汇总

| 风险 | 等级 | 说明 | 证据 |
|---|---|---|---|
| **生产 .env 文件明文** | **HIGH** | 所有密钥明文存在磁盘上 | config.py 默认值确认有明文 |
| **服务器运维者能直接读所有密钥** | **HIGH** | 登录服务器 = 读 .env = 全部密钥 | INFERENCE |
| **无 SECRET.VALUE.READ 强制分层** | **HIGH** | 任何有读权限的代码段都能直接拿明文 | FACT |
| **JWT_SECRET 无轮换机制** | **HIGH** | 泄露后只能重启全集群 | FACT |
| **无统一 Secret 管理界面/API** | **MEDIUM** | 全走 .env + 代码属性访问 | NOT_FOUND |
| **API Key 只能删旧建新不能原地轮换** | **LOW** | 对绝大多数场景够用 | api_key_service.py 无 rotate |
| **异常 traceback 可能泄露敏感值** | **MEDIUM** | 默认 Python traceback 包含局部变量 | INFERENCE |
| **httpx debug 可能泄露 Authorization 头** | **LOW** | http_client.py 只记录响应，不记录请求头 | FACT |
| **config.py 启动日志只输出标志不输出值** | **GOOD** | ✅ | main.py:56-60 |
| **audit_logs 对 query 参数脱敏** | **GOOD** | ✅ | audit.py:25-43 |

---

*证据索引：同阶段 BASELINE_INVENTORY / TENANT_RLS_AUDIT / IDENTITY_CONTEXT_AUDIT / IMPLEMENTATION_PLAN*
