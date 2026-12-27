# P4-M35 生产部署手册（P4-M35-PRODUCTION-CLOSURE-R1 更新）

本手册描述 Brand AI Growth Engine 的生产候选部署。所有步骤可执行，命令基于
`docker-compose.prod.yml`、`.env.production.example` 与后端启动校验 `validate_production()`。
**P4-M35-PRODUCTION-CLOSURE-R1 起，部署前必须执行 `scripts/m35_preflight.sh`（preflight 门禁），
且真实生产部署须取得 OAR 授权（见 `PRODUCTION_BLOCKERS_AND_EXIT_CRITERIA.md`）。**

## 1. 组件拓扑（以实际 `docker-compose.prod.yml` 为准）

| 组件 | 服务名 | 暴露 | 数据卷 | 健康检查 | 说明 |
|------|--------|------|--------|----------|------|
| PostgreSQL 16 + pgvector | `postgres` | 内网 5432 | `pgdata_prod` | `pg_isready` | 数据持久化 |
| pg_backup（加密备份） | `pg_backup` | 无 | `backup_data` | 启动即执行一次加密备份 | 每日 03:00 UTC 自动加密 dump，保留 30 天 |
| Redis 7 | `redis` | 内网 6379（带密码） | `redisdata_prod` | `redis-cli ping` | 队列/缓存/限流；AOF 持久化 |
| FastAPI 后端 | `backend` | 内网 8000（nginx 反代） | `app_storage` | `/ready` | `/api/v1/*`、`/health`、`/ready`、`/live`、`/metrics` |
| ARQ Worker | `worker` | 无 | `app_storage` | Redis 连接 | 消费 `arq:queue`，执行异步任务 |
| n8n | `n8n` | 内网 5678（**无公网端口**） | `n8n_data` | `/healthz` | 编排（14 个工作流），回调 HMAC+nonce 鉴权 |
| Next.js 前端 | `frontend` | 内网 3000（nginx 反代） | — | — | 统一工作台 |
| Nginx | `nginx` | 80/443 | `./deployment/certs` | — | TLS 终止、安全 Header、/metrics 内网白名单 |

> 关键：生产**仅暴露 80/443**（Nginx）；8000/3000/5432/6379/5678 均为容器内网，不经公网。
> n8n 不经 Nginx 暴露公网，仅内网访问。`pg_backup` 为独立服务，无公网端口。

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
# 4) 生成备份加密密钥（外部 Secret 保管）
openssl rand -hex 32
```

> 必填清单与安全要求见 `env-config.md`。**生产必须设置** `N8N_ENCRYPTION_KEY`（缺失则 n8n
> 生成临时密钥导致已存凭证不可恢复，compose fail-closed）、`N8N_WEBHOOK_SECRET`、
> `BACKUP_ENCRYPTION_KEY`（缺失则 pg_backup 拒绝备份）、`SYSTEM_IDENTITY_*`。

## 4. 部署前 preflight（P4-M35-PRODUCTION-CLOSURE-R1 新增）

```bash
# 工程配置检查 + 生产授权门禁检查（缺必要配置 fail-closed，不输出 Secret）
./scripts/m35_preflight.sh --check all --format json --output preflight_report.json
# 仅工程检查 / 仅授权检查
./scripts/m35_preflight.sh --check engineering
./scripts/m35_preflight.sh --check authorization
```

> **最终状态**：即使工程配置全部通过，只要 OAR/RLS/外部证据未完成，最终状态仍为 **BLOCKED**
> （`overall_status=BLOCKED_AUTHORIZATION`）。preflight 不自动执行数据库变更、不创建角色、
> 不启用 RLS、不启动服务、不部署工作流。

## 5. 启动前校验

```bash
# 后端启动校验（缺关键配置会拒绝启动，而非静默使用不安全默认值）
python -c "from app.core.config import settings; errs=settings.validate_production(); assert not errs, errs"
# Compose 配置解析（缺必填变量 fail-closed 退出非零）
docker compose --env-file .env.production -f docker-compose.prod.yml config >/dev/null
```

校验项（失败则拒绝启动）：`SYSTEM_IDENTITY_PRIVATE_KEY`、`SYSTEM_IDENTITY_SUBJECT`、
`SYSTEM_IDENTITY_OPERATIONS`、`N8N_WEBHOOK_SECRET`、`N8N_ENCRYPTION_KEY`、
`BACKUP_ENCRYPTION_KEY`、`JWT_REVOCATION_ENABLED=true`、`SECRET_KEY`、Redis 密码等。

### 5.1 R1 生产安全加固校验（fail-closed）

| 检查项 | 要求 | 违反后果 |
|---|---|---|
| Redis 密码 | `redis://:<强密码>@...`（无密码/弱密码拒绝） | 启动拒绝 |
| PostgreSQL 密码 | 非弱密码（非 `bage_dev_password` 等默认值） | 启动拒绝 |
| 签发私钥位置 | 仅 `backend` 持有 `SYSTEM_IDENTITY_PRIVATE_KEY`；`worker` **不注入**该变量 | worker 系统任务执行拒绝（无公钥验签路径降级） |
| 备份加密 | `BACKUP_ENCRYPTION_KEY` 外部 Secret；生产缺失则 `exit 9` 拒绝备份/恢复 | 拒绝（不明文降级） |
| n8n 加密密钥 | `N8N_ENCRYPTION_KEY` 外部 Secret；缺失拒绝启动 | 拒绝（凭证不可恢复风险） |

> R1 约束：**禁止** Worker 持有签发私钥（私钥隔离）；系统身份任务在生产缺少凭证/
> 签发失败/身份失效时**拒绝执行**，不回退 ARQ HMAC 信任链（fail-closed）。

## 6. 首次部署

```bash
# 1) 数据库迁移（先执行，确保结构就绪）
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm backend \
  sh -c "cd /app && python -m alembic upgrade head"
# 2) 启动全部服务（依赖健康后自动连接）
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
# 3) 等待健康
sleep 20 && docker compose --env-file .env.production -f docker-compose.prod.yml ps
```

> 迁移失败处理：`upgrade head` 失败时**不回滚已建结构**，先检查 Alembic 版本与失败原因；
> 若为不可逆迁移，先确认备份与恢复方案（见 `rollback.md` §3）。

## 7. 启动后验证

```bash
curl -fsS http://127.0.0.1/ready      # 期望 {"status":"ok"}
curl -fsS http://127.0.0.1/health     # 期望 {"status":"healthy"}
curl -fsS http://127.0.0.1/live       # 期望 200
curl -fsS http://127.0.0.1/metrics    # 期望 200，含 postgres/redis/workers/queue/backup
# Worker Redis 连接
docker compose --env-file .env.production -f docker-compose.prod.yml exec worker \
  python -c "import redis,os;c=redis.from_url(os.environ['REDIS_URL']);c.ping();print('redis ok')"
# n8n 健康
docker compose --env-file .env.production -f docker-compose.prod.yml exec n8n \
  wget -qO- http://localhost:5678/healthz
# 前端访问
curl -fsS http://127.0.0.1/           # 期望 200（HTML）
```

## 8. n8n 初始化与工作流导入（P4-M35-PRODUCTION-CLOSURE-R1）

详见 `N8N_PRODUCTION_DEPLOYMENT.md`。要点：初始化管理员（非默认凭证）→ 配置
`BAGE_N8N_HEADER_AUTH` 凭证 → `scripts/m35_n8n_import.sh --dir workflows/n8n`（幂等/dry-run）
→ 绑定参数 → 验证 Webhook 签名（`x-bage-signature`/`x-bage-timestamp`/`x-bage-nonce`）→
手动/定时执行 → 检查日志 → 失败恢复。**真实 n8n 部署与运行验证当前为 NOT_VERIFIED。**

## 9. 反向代理与安全 Header

`nginx.conf` 已配置：TLS、HSTS、CSP（`frame-ancestors 'none'`）、`X-Content-Type-Options`、
`Permissions-Policy`、`/metrics` 与 `/live` 仅内网白名单。生产必须确认：
- 仅 443 对外，8000/3000/5432/6379/5678 不暴露公网
- 数据库/Redis 绑定内网（`docker-compose.prod.yml` 已用内网网段）
- n8n 不经 Nginx 暴露公网

## 10. 升级部署

```bash
git pull origin master
docker compose --env-file .env.production -f docker-compose.prod.yml build
docker compose --env-file .env.production -f docker-compose.prod.yml up -d
# 迁移（如有新迁移）
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm backend \
  sh -c "cd /app && python -m alembic upgrade head"
# 验证健康
curl -fsS http://127.0.0.1/ready
```

> 升级前：执行 preflight + 确认备份（`m35_backup_restore.sh backup` + `m35_backup_storage.sh backup`）。
> 升级失败：按 `rollback.md` 回滚应用版本或数据库结构，**不得默认全部迁移可安全 downgrade**。

## 11. 回滚

见 `rollback.md`。**必须区分三类**：应用版本回滚（`git checkout <SHA>` + 重建）、
数据库结构回滚（仅可逆迁移，先备份确认）、数据恢复（从加密备份恢复，绝不自动删数据）。

## 12. 环境隔离

`development` / `test` / `staging` / `production` 通过 `APP_ENV` 区分。
- `production`：`validate_production()` 强制（缺配置拒绝启动、禁止 FakeAuth、禁止测试中间件）
- 生产 **禁止** 默认密钥、弱密码、测试凭证、默认管理员账号（启动校验拦截）
- 生产配置只经环境变量 / Secret 注入（.env.production 不进 Git）
