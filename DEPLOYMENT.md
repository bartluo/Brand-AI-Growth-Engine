# DEPLOYMENT.md — 部署指南

**适用**: 把 Brand AI Growth Engine 部署到生产服务器  
**诚实标记**: 本文档基于当前代码 + `docker-compose.prod.yml` 编写。**实际部署前必须替换占位符**
（域名、证书、真实密钥），并执行 `scripts/m35_preflight.sh`。**生产准入当前为 BLOCKED**——
真实部署须取得 OAR 授权（见 `docs/ops/PRODUCTION_BLOCKERS_AND_EXIT_CRITERIA.md`）。

---

## 一、前置条件（必须）

| 项 | 说明 | 状态 |
|----|------|------|
| Linux 服务器 | Ubuntu 22.04+ / Debian 12，8 vCPU / 16GB RAM / 100GB SSD | 🔴 需采购 |
| 域名 | 如 api.yourbrand.ai + app.yourbrand.ai | 🔴 需采购 |
| Docker + docker compose v2 | 在生产机安装 | 🔴 需配置 |
| SMTP 服务器 | 可选，用于告警 | 🟡 可选 |
| 对象存储（S3/OSS） | 可选，用于备份异地存储 | 🟡 可选 |
| 外部 Secret 保管 | `BACKUP_ENCRYPTION_KEY` / `N8N_ENCRYPTION_KEY` / `SYSTEM_IDENTITY_PRIVATE_KEY` 等经 Secret 管理器保管 | 🔴 需配置 |

## 二、生产环境变量

```bash
cp .env.production.example .env.production
# 编辑以下必填项（示例值为占位，切勿使用）：
POSTGRES_PASSWORD=<强随机密码>
REDIS_URL=redis://:<强Redis密码>@redis:6379
REDIS_PASSWORD=<强Redis密码>
BACKUP_ENCRYPTION_KEY=<openssl rand -hex 32>
SYSTEM_IDENTITY_PRIVATE_KEY=<Ed25519 base64>
SYSTEM_IDENTITY_SUBJECT=<已登记主体>
SYSTEM_IDENTITY_OPERATIONS=worker.execute,...
N8N_WEBHOOK_SECRET=<openssl rand -hex 32>
N8N_ENCRYPTION_KEY=<openssl rand -hex 32>
API_KEYS=<受控服务端密钥>
REQUIRE_API_KEY=true
```

> **重要**：`.env.production` **绝对不要** commit 到 Git。
> 推荐做法：在服务器上手动创建，权限设为 `chmod 600 .env.production`。
> 必填清单与安全要求见 `docs/ops/env-config.md`。

## 三、部署前检查（preflight，P4-M35-PRODUCTION-CLOSURE-R1）

```bash
# 工程配置 + 生产授权门禁（缺必要配置 fail-closed，不输出 Secret；输出 JSON 报告）
bash scripts/m35_preflight.sh --check all --format json --output preflight_report.json
```

> preflight 最终状态：即使工程配置全部通过，只要 OAR/RLS/外部证据未完成，仍为 **BLOCKED**。
> preflight 不自动执行数据库变更、不创建角色、不启用 RLS、不启动服务、不部署工作流。

## 四、Docker 生产部署

```bash
# 克隆代码（如果在服务器上）
git clone <your-repo-url> /opt/bage
cd /opt/bage

# 1. 准备证书目录（先占位，之后替换真实证书）
mkdir -p deployment/certs
# 用 certbot 申请 Let's Encrypt 证书：
# apt-get install -y certbot python3-certbot-nginx
# certbot certonly --standalone -d api.yourbrand.ai -d app.yourbrand.ai
# 复制到 deployment/certs/:
# cp /etc/letsencrypt/live/api.yourbrand.ai/fullchain.pem deployment/certs/
# cp /etc/letsencrypt/live/api.yourbrand.ai/privkey.pem deployment/certs/
echo "证书占位：部署时替换为 fullchain.pem / privkey.pem" > deployment/certs/README.txt

# 2. 数据库迁移（先执行，确保结构就绪）
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm backend \
  sh -c "cd /app && python -m alembic upgrade head"

# 3. 启动（生产编排）
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build

# 4. 健康检查
curl https://api.yourbrand.ai/ready     # 期望 {"status":"ok"}
curl https://api.yourbrand.ai/health    # 期望 {"status":"healthy"}
curl https://api.yourbrand.ai/live      # 期望 200
```

## 五、编排架构（以实际 docker-compose.prod.yml 为准）

```
外部请求
  │
  ▼
Nginx（:80, :443，TLS 终止）
  │  静态前端      │ /api/* 反向代理
  ▼                ▼
Frontend容器      Backend容器（FastAPI）
                     │  ├─ 健康检查 /ready /health /live /metrics
                     │  ├─ API Key 鉴权 + JWT
                     │  ├─ 限流（品牌级）
                     │  ├─ 审计日志（每请求写 DB）
                     │  └─ AI 成本埋点（成功/失败）
                     ▲           ▲            ▲
                     │           │            │
              PostgreSQL     Redis       Worker（arq）        n8n（编排，内网 5678）
              (pgvector)    (AOF持久化)  │                     │
                     │        session/q  └── AI 调用/文档/知识   └── 14 工作流，回调 HMAC+nonce
                     │
              pg_backup（每天 03:00 UTC 加密 dump 到 /backups，保留 30 天，缺密钥 fail-closed）
```

> 生产**仅暴露 80/443**（Nginx）；8000/3000/5432/6379/5678 均为容器内网，不经公网。
> n8n 不经 Nginx 暴露公网，仅内网访问。`pg_backup` 无公网端口。

## 六、服务资源限制（docker-compose.prod.yml 已配置）

| 服务 | CPU | 内存 | 说明 |
|------|-----|------|------|
| backend | 1.0 | 1g | API 服务 |
| worker | 1.0 | 1g | arq 任务队列 |
| n8n | 1.0 | 1g | 编排（14 工作流） |
| postgres | unlimited | 由主机决定 | 数据密集型 |
| redis | unlimited | 256m 推荐 | session / rate limit |
| nginx | unlimited | 256m 推荐 | 反向代理 |
| pg_backup | unlimited | 512m 推荐 | 加密备份 |

## 七、端口映射

| 端口 | 目标 | 说明 |
|------|------|------|
| 80 → 80 | Nginx | HTTP，自动 301 到 HTTPS |
| 443 → 443 | Nginx | HTTPS（需真实证书） |
| 5432（容器内部） | PostgreSQL | **不对外暴露** |
| 6379（容器内部） | Redis | **不对外暴露** |
| 5678（容器内部） | n8n | **不对外暴露**（仅内网） |

## 八、n8n 部署与工作流导入

见 `docs/ops/N8N_PRODUCTION_DEPLOYMENT.md`。要点：初始化管理员（非默认凭证）→ 配置
`BAGE_N8N_HEADER_AUTH` 凭证 → `scripts/m35_n8n_import.sh --dir workflows/n8n`（幂等/dry-run）
→ 绑定参数 → 验证 Webhook 签名 → 手动/定时执行 → 检查日志 → 失败恢复。
**真实 n8n 部署与运行验证当前为 NOT_VERIFIED。**

## 九、滚动更新

```bash
git pull origin master
docker compose --env-file .env.production -f docker-compose.prod.yml build backend frontend worker n8n
# 零停机：先启新后停旧
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --no-deps backend frontend worker n8n
# 数据库迁移（如有新版本；升级前先执行 preflight + 确认备份）
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm backend \
  sh -c "cd /app && python -m alembic upgrade head"
```

## 十、回滚（区分三类）

| 类型 | 操作 | 说明 |
|------|------|------|
| 应用版本回滚 | `git checkout <previous-commit>` + 重建 | 不动数据库结构 |
| 数据库结构回滚 | `alembic downgrade -1` | **仅可逆迁移**；先备份确认，不可逆迁移禁止 downgrade |
| 数据恢复 | `m35_backup_restore.sh restore` | 从加密备份恢复，绝不自动删数据 |

> 详见 `docs/ops/rollback.md`。回滚脚本**不得自动删除数据**。

## 十一、日志

```bash
# 实时看 API 日志
docker compose -f docker-compose.prod.yml logs -f backend

# 只看今天的 audit log（进入 postgres 容器）
docker compose -f docker-compose.prod.yml exec postgres psql -U bage -c \
  "SELECT method, path, status_code, duration_ms FROM audit_logs WHERE created_at > now() - interval '1 day' ORDER BY created_at DESC LIMIT 50;"

# pg_backup 日志
docker compose -f docker-compose.prod.yml logs -f pg_backup

# n8n 日志
docker compose -f docker-compose.prod.yml logs -f n8n
```

---

## 诚实部署说明

以下**不能**通过本部署指南解决，需要用户提供：

- ✅ docker-compose.prod.yml（已写好，含 n8n / pg_backup / worker）
- ✅ nginx.conf（已写好）
- ✅ .env.production 模板（.env.production.example 已写好）
- ✅ scripts/m35_preflight.sh（部署前检查，已写好并测试）
- ✅ scripts/m35_backup_restore.sh / m35_backup_storage.sh（加密备份，已写好并测试）
- ✅ scripts/m35_n8n_import.sh（n8n 工作流导入，dry-run 已验证）
- ❌ 真实域名 / 证书 / 云服务器
- ❌ certbot 自动化续期脚本（nginx.conf 里配置 location /.well-known/acme-challenge，certbot 负责）
- ❌ 云安全组 / 防火墙规则（只开放 80 + 443，5432 / 6379 / 5678 不对外）
- ❌ 自动监控 / 告警（Prometheus + Grafana / 云监控）
- ❌ OAR 授权 / 外部证据（EV-EXT-01~07）——生产准入仍 BLOCKED

在真实云服务器上执行本文档之前，**必须先替换所有占位符**（域名、证书、密钥），
并取得 OAR 授权。
