# P4-M35 环境配置手册

本手册列出生产候选的全部关键配置项（M35-01），标注必填/可选/默认值与安全要求。
配置仅经环境变量 / Secret 注入（`.env.production` 不进 Git）。模板见 `.env.production.example`。

## 1. 环境隔离

| 变量 | 必填 | 生产值 | 默认 | 说明 |
|------|------|--------|------|------|
| `APP_ENV` | 是 | `production` | `dev` | `production` 触发 `validate_production()` 强校验 |
| `LOG_LEVEL` | 可选 | `INFO` | `INFO` | 日志级别 |

## 2. 数据库（PostgreSQL 16 + pgvector）

| 变量 | 必填 | 生产值 | 默认 | 说明 |
|------|------|--------|------|------|
| `POSTGRES_HOST` | 是 | 内网 IP | `127.0.0.1` | 禁止公网 |
| `POSTGRES_PORT` | 是 | 5432 | 5432 | |
| `POSTGRES_DB` | 是 | 业务库名 | `bage` | |
| `POSTGRES_USER` | 是 | `bage_app`（最小权限） | `bage` | 生产用 `bage_app`，非超管 |
| `POSTGRES_PASSWORD` | 是 | Secret | `bage_dev_password` | **禁止弱/开发默认值** |

生产启动校验强制 `POSTGRES_PASSWORD` 非弱；应用账号禁止 DDL/超级用户
（见 `scripts/m35_db_least_privilege.sql`，BLOCKED 需 OAR 授权）。

## 3. Redis

| 变量 | 必填 | 生产值 | 默认 | 说明 |
|------|------|--------|------|------|
| `REDIS_URL` | 是 | `redis://:密码@内网:6379` | `redis://127.0.0.1:6379` | 生产必须带密码，`docker-compose.prod.yml` 的 `REDIS_PASSWORD` 必填（`:?` 校验） |
| `REDIS_PASSWORD` | 是 | Secret | 空 | compose 强制非空 |

## 4. JWT / 认证（阶段 15 + P4-M35）

| 变量 | 必填 | 生产值 | 默认 | 说明 |
|------|------|--------|------|------|
| `JWT_SECRET` | 是 | ≥32B 随机 | `dev-insecure-...` | **生产禁止默认值**；启动校验拒绝默认 |
| `REQUIRE_API_KEY` | 是 | `true` | `false` | 生产强制 |
| `JWT_REVOCATION_ENABLED` | 是 | `true` | 默认 | 生产强制 `true`（jti + token_version 吊销） |

## 5. 系统身份（P4-M35）

| 变量 | 必填 | 生产值 | 默认 | 说明 |
|------|------|--------|------|------|
| `SYSTEM_IDENTITY_PRIVATE_KEY` | 是 | Ed25519 base64 | 空 | 仅签发方持有，绝不进 Worker/Git；缺失拒绝签发 |
| `SYSTEM_IDENTITY_SUBJECT` | 是 | 已登记主体 | 空 | 凭证 subject 不可由任意字符串决定 |
| `SYSTEM_IDENTITY_OPERATIONS` | 是 | `worker.execute,...` | 空 | scope 默认拒绝，空则拒绝启动 |

## 6. n8n 回调（P4-M35）

| 变量 | 必填 | 生产值 | 默认 | 说明 |
|------|------|--------|------|------|
| `N8N_WEBHOOK_SECRET` | 是 | ≥32B 随机 | 空 | HMAC 回调签名；缺失回调拒绝（fail-closed） |
| `N8N_API_URL` | 可选 | 实例地址 | 空 | 仅状态展示 |
| `N8N_API_KEY` | 可选 | 只读 Key | 空 | 仅状态展示，不写回 |
| `N8N_ENCRYPTION_KEY` | 是（生产） | 32B 随机（`openssl rand -hex 32`） | 空 | n8n 凭证加密密钥；**丢失则已存凭证无法解密恢复（不可逆）**；compose `:?` fail-closed 缺失拒绝启动 |

## 7. Worker / 队列

| 变量 | 必填 | 生产值 | 默认 | 说明 |
|------|------|--------|------|------|
| `ARQ_MAX_JOBS` | 可选 | 按资源 | 16 | Worker 最大并发 |

## 8. 外部平台连接器

| 变量 | 必填 | 说明 |
|------|------|------|
| `LLM_API_KEY` / `EMBEDDING_API_KEY` | 是（若启用） | 经 Secret 注入，**禁止写 Git** |
| `LLM_PROVIDER` / `EMBEDDING_PROVIDER` | 可选 | 未启用时 `none`，生产不预置测试凭证 |

## 9. 文件 / 附件存储

| 变量 | 必填 | 生产值 | 默认 | 说明 |
|------|------|--------|------|------|
| `UPLOAD_DIR` | 可选 | 持久卷路径 | `./storage/uploads` | 生产挂载持久卷，容器外存储 |

## 10. 启动校验（fail-closed）

`validate_production()` 在 `APP_ENV=production` 时强制：缺任一必填、使用默认/弱密钥、
`JWT_REVOCATION_ENABLED` 非 true、系统身份配置缺失 → **拒绝启动**，不静默使用不安全默认值。

## 11. 环境矩阵

| 配置 | development | test | staging | production |
|------|-------------|------|---------|------------|
| `APP_ENV` | dev | test | staging | production |
| 强制生产校验 | 否 | 否 | 是 | 是 |
| FakeAuth / Mock | 允许 | 允许 | 禁止 | 禁止 |
| 默认 JWT secret | 允许 | 允许 | 禁止 | 禁止 |
| 系统身份必填 | 否 | 否 | 是 | 是 |
| `audit_allow_private` | 是 | 是 | false | false |

> staging 视为准生产：启用 `validate_production()` 但可连接非正式实例（供演练）。
> 真正 `production` 全量强制。
