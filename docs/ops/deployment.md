# P4-M35 部署手册

本手册描述 Brand AI Growth Engine 的生产候选部署（M35-01）。所有步骤可执行，命令基于
`docker-compose.prod.yml`、`.env.production.example` 与后端启动校验 `validate_production()`。

## 1. 组件拓扑

| 组件 | 服务名 | 暴露 | 说明 |
|------|--------|------|------|
| FastAPI 后端 | `backend` | 内网 8000（nginx 反代） | `/api/v1/*`、`/health`、`/ready`、`/live`、`/metrics` |
| Next.js 前端 | `frontend` | 内网 3000（nginx 反代） | 统一工作台 |
| PostgreSQL 16 + pgvector | `db` | 内网 5432 | 数据持久化（`db_data` 卷） |
| Redis | `redis` | 内网 6379（带密码） | 队列/缓存/速率限制 |
| ARQ Worker | `worker` | 无 | 消费 `arq:queue`，执行异步任务 |
| n8n | `n8n` | 内网 5678（可选） | 编排（M34 工作流），回调签名鉴权 |
| Nginx | `nginx` | 80/443 | TLS 终止、安全 Header、/metrics 内网白名单 |

## 2. 前置要求

- Docker Engine + Docker Compose v2
- 域名 DNS 指向本机（TLS 由 nginx 证书管理）
- Secret 注入：私钥、密钥通过受控 Secret 管理器或部署机环境注入，**禁止写入 Git**

## 3. 环境准备

```bash
# 1) 从模板复制生产环境配置（模板不含真实 Secret，仅占位符）
cp .env.production.example .env.production
# 2) 填写全部 __FILL_*__ 占位符（见 env-config.md 必填清单）
# 3) 生成系统身份 Ed25519 私钥（base64）
python -c "import base64;from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey;from cryptography.hazmat.primitives import serialization;print(base64.b64encode(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.Raw,serialization.PrivateFormat.Raw,serialization.NoEncryption())).decode())"
```

## 4. 启动前校验

```bash
# 后端启动校验（缺关键配置会拒绝启动，而非静默使用不安全默认值）
# 见 backend/app/core/config.py validate_production()
python -c "from app.core.config import settings; errs=settings.validate_production(); assert not errs, errs"
```

校验项（失败则拒绝启动）：`SYSTEM_IDENTITY_PRIVATE_KEY`、`SYSTEM_IDENTITY_SUBJECT`、
`SYSTEM_IDENTITY_OPERATIONS`、`N8N_WEBHOOK_SECRET`、`JWT_REVOCATION_ENABLED=true`、
`SECRET_KEY`、Redis 密码等。

### 4.1 R1 生产安全加固校验（fail-closed）

| 检查项 | 要求 | 违反后果 |
|---|---|---|
| Redis 密码 | `redis://:<强密码>@...`（无密码/弱密码拒绝） | 启动拒绝 |
| PostgreSQL 密码 | 非弱密码（非 `bage_dev_password` 等默认值） | 启动拒绝 |
| 签发私钥位置 | 仅 `backend` 持有 `SYSTEM_IDENTITY_PRIVATE_KEY`；`worker` **不注入**该变量 | worker 启动仍可，但 system 任务执行将拒绝（无公钥验签路径降级） |
| Worker 验签公钥 | Worker 仅用受信任公钥（按 key_id 从 `system_identity_keys`）验签 | 无 |
| 生产 JWT | 新 Token 必含 `iss`/`aud`/`type`/`exp`/`jti`；缺失必要 claims 拒绝 | 401 |
| 备份加密 | `BACKUP_ENCRYPTION_KEY` 外部 Secret；生产缺失则 `exit 9` 拒绝备份/恢复 | 拒绝（不明文降级） |

> R1 约束：**禁止** Worker 持有签发私钥（私钥隔离 R1-03）；系统身份任务在
> 生产环境缺少凭证/签发失败/身份失效时**拒绝执行**，不回退 ARQ HMAC 信任链
> （R1-01 fail-closed）。

## 5. 启动

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
# 等待依赖健康后执行迁移（应用启动自动执行，或手动）：
docker compose --env-file .env.production -f docker-compose.prod.yml exec backend \
  sh -c "cd /app && python -m alembic upgrade head"
```

## 6. 启动后验证

```bash
# 健康 / 就绪 / 存活
curl -fsS http://127.0.0.1/ready      # 期望 {"status":"ok"}
curl -fsS http://127.0.0.1/health     # 期望 {"status":"healthy"}
curl -fsS http://127.0.0.1/live       # 期望 200
# 监控指标（内网白名单）
curl -fsS http://127.0.0.1/metrics    # 期望 200，含 postgres/redis/workers/queue/backup
```

## 7. 反向代理与安全 Header

`nginx.conf` 已配置：TLS、HSTS、CSP（`frame-ancestors 'none'`）、`X-Content-Type-Options`、
`Permissions-Policy`、`/metrics` 与 `/live` 仅内网白名单。生产必须确认：
- 仅 443 对外，8000/3000/5432/6379/5678 不暴露公网
- 数据库/Redis 绑定内网（`docker-compose.prod.yml` 已用 `127.0.0.1` 或内网网段）

## 8. 环境隔离

`development` / `test` / `staging` / `production` 通过 `APP_ENV` 区分。
- `production`：`validate_production()` 强制（缺配置拒绝启动、禁止 FakeAuth、禁止测试中间件）
- 生产 **禁止** 默认密钥、弱密码、测试凭证、默认管理员账号（启动校验拦截）
- 生产配置只经环境变量 / Secret 注入（.env.production 不进 Git）

## 9. 回滚

见 `rollback.md`。核心：`git checkout <上一候选版本>` + `alembic downgrade` 到对应迁移。
