# 部署指南（DEPLOYMENT）

## 1. 架构

生产由 6 个容器组成（`docker-compose.prod.yml`）：

| 服务 | 镜像/构建 | 职责 |
|---|---|---|
| postgres | pgvector/pgvector:pg16 | 业务数据 + 向量索引（命名卷持久化） |
| redis | redis:7-alpine | 队列 + AOF 持久化（appendfsync everysec） |
| backend | 本地构建（含 Chromium） | FastAPI + 健康检查 |
| worker | 同 backend 镜像 | arq 异步任务 |
| frontend | 本地构建（Next standalone 服务） | 管理后台 |
| nginx | nginx:1.27-alpine | TLS 终止、反向代理、安全响应头 |

## 2. 环境变量

复制样例并填写真实值，**切勿提交 `.env`**：

```bash
cp .env.example .env
```

生产必填：

| 变量 | 说明 |
|---|---|
| `POSTGRES_PASSWORD` | 强随机数据库密码 |
| `REQUIRE_API_KEY` | 生产必须 `true` |
| `API_KEYS` | 一把或多把随机密钥（逗号分隔），可用 `python -c "import secrets;print('bage_'+secrets.token_urlsafe(32))"` 生成 |
| `LLM_BASE_URL/LLM_MODEL/LLM_API_KEY` | 模型供应商配置 |
| `EMBEDDING_*` | 向量模型（默认本地哈希可离线，生产建议替换为真实 Embedding） |
| `AUDIT_ALLOW_PRIVATE` | 生产必须 `false` |

前端密钥通过 `frontend/.env.local` 的 `NEXT_PUBLIC_API_KEY` 注入；
生产经 Nginx 同源代理时建议改为后端会话/网关鉴权，避免把长期密钥下发浏览器。

## 3. TLS 证书

1. 将 `fullchain.pem`、`privkey.pem` 放到 `deployment/certs/`；
2. 自动签发可用 certbot，HTTP-01 校验目录挂载于 `deployment/certbot`；
3. Nginx 已配置 HTTP→HTTPS 跳转与 TLSv1.2/1.3。

## 4. 部署步骤

```bash
# 1) 构建并启动
docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml up -d

# 2) 数据库迁移
bash deployment/migrate.sh

# 3) 健康检查
curl https://<域名>/ready
```

## 5. 持久化与备份

- 命名卷：`pgdata_prod`、`redisdata_prod`、`app_storage`（上传文件与原始回答）；
- 每日备份：`bash deployment/backup.sh`（pg_dump 压缩 + Redis BGSAVE，保留 14 天）；
- 建议把 `backups/` 同步到对象存储并定期做恢复演练。

## 6. 日志

- Nginx：JSON 结构化访问日志；
- 后端/Worker：stdout，由 Docker 日志驱动采集；
- 业务执行轨迹：数据库 `task_logs`、各模块历史表。

## 7. 当前部署限制（本机验证）

受网络限制，本环境无法从 Docker Hub 拉取 nginx 镜像做容器实测；
nginx.conf 已通过括号配平与人工评审，未执行 `nginx -t`。
生产首次部署前应在可联网环境执行 `docker compose build` 与 `nginx -t` 复核。
