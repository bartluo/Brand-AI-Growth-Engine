# DEPLOYMENT.md — 部署指南

**适用**: 把 Brand AI Growth Engine 部署到生产服务器  
**诚实标记**: 本文档基于当前代码 + docker-compose.prod.yml 编写。**实际部署前必须替换占位符**（域名、证书、真实密钥）

---

## 一、前置条件（必须）

| 项 | 说明 | 状态 |
|----|------|------|
| Linux 服务器 | Ubuntu 22.04+ / Debian 12，8 vCPU / 16GB RAM / 100GB SSD | 🔴 需采购 |
| 域名 | 如 api.yourbrand.ai + app.yourbrand.ai | 🔴 需采购 |
| Docker + docker compose v2 | 在生产机安装 | 🔴 需配置 |
| SMTP 服务器 | 可选，用于告警 | 🟡 可选 |
| 对象存储（S3/OSS） | 可选，用于备份异地存储 | 🟡 可选 |

## 二、生产环境变量

```bash
cp .env.example .env.production
# 编辑以下必填项（示例值为占位，切勿使用）：
POSTGRES_PASSWORD=ChangeMe_StrongRandomPassword_xyz
LLM_API_KEY=ark-xxxxxxxx-xxxxxxxx-xxxxxxxx-xxxxxxxxxxxxxxxx
API_KEYS=bage_replace_with_32_char_random_key
REQUIRE_API_KEY=true
NEXT_PUBLIC_API_BASE=https://api.yourbrand.ai
NEXT_PUBLIC_API_KEY=bage_same_key_as_backend
```

> **重要**：.env.production **绝对不要** commit 到 Git。
> 推荐做法：在服务器上手动创建，权限设为 `chmod 600 .env.production`。

## 三、Docker 生产部署

```bash
# 克隆代码（如果在服务器上）
git clone <your-repo-url> /opt/bage
cd /opt/bage

# 1. 准备证书目录（先占位，之后替换真实证书）
mkdir -p deployment/certs
# 用 certbot 申请 Let's Encrypt 证书：
# apt-get install -y certbot python3-certbot-nginx
# certbot certonly --standalone -d api.yourbrand.ai -d app.yourbrand.ai
# 证书会在 /etc/letsencrypt/live/api.yourbrand.ai/
# 复制到 deployment/certs/:
# cp /etc/letsencrypt/live/api.yourbrand.ai/fullchain.pem deployment/certs/
# cp /etc/letsencrypt/live/api.yourbrand.ai/privkey.pem deployment/certs/
echo "证书占位：部署时替换为 fullchain.pem / privkey.pem" > deployment/certs/README.txt

# 2. 启动（生产编排）
docker compose -f docker-compose.prod.yml up -d --build

# 3. 初始化数据库
docker compose -f docker-compose.prod.yml run --rm backend alembic upgrade head

# 4. 健康检查
curl https://api.yourbrand.ai/ready
# 应返回 {"status":"ok","postgres":"ok"} 之类
```

## 四、编排架构

```
外部请求
  │
  ▼
Nginx（:80, :443）
  │  静态前端    │  /api/* 反向代理
  ▼              ▼
Frontend容器    Backend容器（FastAPI）
                    │  ├─ 健康检查
                    │  ├─ API Key 鉴权
                    │  ├─ 限流（品牌级 60/min）
                    │  ├─ 审计日志（每请求写 DB）
                    │  └─ AI 成本埋点（成功/失败）
                    ▲           ▲
                    │           │
              PostgreSQL     Redis           Worker（arq）
              (pgvector)    (session/q)      │
                            │                └── AI 调用 / 文档处理 / 知识入库
                            │
              pg_backup（每天 03:00 UTC dump 到 /backups）
```

## 五、服务资源限制（docker-compose.prod.yml 已配置）

| 服务 | CPU | 内存 | 说明 |
|------|-----|------|------|
| backend | 1.0 | 1g | API 服务 |
| worker | 1.0 | 1g | arq 任务队列 |
| postgres | unlimited | 由主机决定 | 数据密集型 |
| redis | unlimited | 256m 推荐 | session / rate limit |
| nginx | unlimited | 256m 推荐 | 反向代理 |

## 六、端口映射

| 端口 | 目标 | 说明 |
|------|------|------|
| 80 → 80 | Nginx | HTTP，自动 301 到 HTTPS |
| 443 → 443 | Nginx | HTTPS（需真实证书） |
| 5432（容器内部） | PostgreSQL | **不对外暴露** |
| 6379（容器内部） | Redis | **不对外暴露** |

## 七、滚动更新

```bash
git pull origin main
docker compose -f docker-compose.prod.yml build backend frontend worker
# 零停机：先启新后停旧
docker compose -f docker-compose.prod.yml up -d --no-deps backend frontend worker
# 数据库迁移（如有新版本）
docker compose -f docker-compose.prod.yml run --rm backend alembic upgrade head
```

## 八、回滚

```bash
git checkout <previous-commit>
docker compose -f docker-compose.prod.yml up -d --no-deps backend frontend worker
# 数据库回滚（谨慎，破坏性操作）
docker compose -f docker-compose.prod.yml run --rm backend alembic downgrade -1
```

## 九、日志

```bash
# 实时看 API 日志
docker compose -f docker-compose.prod.yml logs -f backend

# 只看今天的 audit log（进入 postgres 容器）
docker compose -f docker-compose.prod.yml exec postgres psql -U bage -c \
  "SELECT method, path, status_code, duration_ms FROM audit_logs WHERE created_at > now() - interval '1 day' ORDER BY created_at DESC LIMIT 50;"

# pg_backup 日志
docker compose -f docker-compose.prod.yml logs -f pg_backup
```

---

## 诚实部署说明

以下**不能**通过本部署指南解决，需要用户提供：

- ✅ docker-compose.prod.yml（已写好）
- ✅ nginx.conf（已写好）
- ✅ .env.production 模板（.env.example 已写好）
- ❌ 真实域名 / 证书 / 云服务器
- ❌ certbot 自动化续期脚本（nginx.conf 里配置 location /.well-known/acme-challenge，certbot 负责）
- ❌ 云安全组 / 防火墙规则（只开放 80 + 443，5432 / 6379 不对外）
- ❌ 自动监控 / 告警（Prometheus + Grafana / 云监控）

在真实云服务器上执行本文档之前，**必须先替换所有占位符**（域名、证书、密钥）。
