# OPERATIONS.md — 运维手册

> Brand AI Growth Engine v1.0（含 Stage 16 RBAC 安全加固）

---

## 一、本地开发环境启动

### 前置条件

- Docker Desktop 运行中（PostgreSQL 容器 `bage-postgres:5434` + Redis `bage-redis:6380`）
- Python 3.12 + 项目根目录 `.venv` 已创建
- Node.js 22（前端）

### 启动后端

```powershell
# 1) 确保 .env 在项目根目录（POSTGRES_PORT=5434, JWT_SECRET 已配置）
# config.py 会自动搜索 CWD + 父目录

# 2) 启动（开发模式，热重载）
cd d:\Brand AI Growth Engine\backend
$env:PYTHONPATH = "d:\Brand AI Growth Engine\backend"
& "d:\Brand AI Growth Engine\.venv\Scripts\uvicorn.exe" app.main:app --host 127.0.0.1 --port 8000 --reload

# 3) 启动（生产模式，不带 reload）
$env:PYTHONPATH = "d:\Brand AI Growth Engine\backend"
& "d:\Brand AI Growth Engine\.venv\Scripts\uvicorn.exe" app.main:app --host 127.0.0.1 --port 8000
```

### 启动前端

```powershell
cd d:\Brand AI Growth Engine\frontend
npm.cmd run dev
# http://localhost:3000
```

### 健康检查

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health   # → {"status":"ok"}
Invoke-RestMethod http://127.0.0.1:8000/ready    # → service ready
# Swagger UI: http://127.0.0.1:8000/docs
```

### 清理测试数据（仅开发环境）

```powershell
# 所有业务表清空，保留 RBAC seed + alembic_version
# backend/scripts/ 下有 _cleanup_data.py 可复用
```

---

## 二、生产部署 Checklist

### 必填环境变量

| 变量 | 说明 | 示例 |
|------|------|------|
| `JWT_SECRET` | **必须强随机 ≥32 字符** | `openssl rand -hex 32` |
| `RBAC_STRICT` | 生产必 `true` | `true` |
| `POSTGRES_PASSWORD` | 强随机 | ≥32 字符 |
| `LLM_API_KEY` | 真实生产 Key | — |
| `API_KEYS` | 至少一把生产专用 Key | — |
| `POSTGRES_HOST/PORT/USER/DB` | DB 连接 | — |

### 首次部署

```bash
# 后端（Docker Compose 生产）
docker compose -f docker-compose.prod.yml up -d --build

# 数据库迁移（已有 11 个 Alembic 版本，含 RBAC seed）
docker compose -f docker-compose.prod.yml run --rm backend alembic upgrade head

# 健康检查
curl -sS https://api.yourbrand.ai/ready | jq

# Swagger 验证中间件链正确执行
curl -sS https://api.yourbrand.ai/openapi.json | head -c 200
```

### Checklist

- [ ] `.env.production` 全部必填项已填写
- [ ] `JWT_SECRET` 强随机 ≥32 字符（禁止默认值）
- [ ] `RBAC_STRICT=true`（禁止生产用 false）
- [ ] `POSTGRES_PASSWORD` 强随机
- [ ] 证书文件在 `deployment/certs/fullchain.pem` + `privkey.pem`
- [ ] 迁移 `alembic upgrade head` 成功
- [ ] `/ready` 返回 OK
- [ ] 前后端可访问（API + Next.js）
- [ ] RBAC 6 角色 × 31 权限码已 seed（可查 `SELECT COUNT(*) FROM roles, permissions, role_permissions`）

---

## 三、RBAC 安全配置（Stage 16 新增）

### 中间件链顺序（**关键！顺序错 = 安全全失效**）

```
请求进来 → AuthMiddleware → BrandAccessMiddleware → RateLimitMiddleware → AuditMiddleware → route
```

`main.py` 里 **AuthMiddleware 必须最后 add**（FastAPI 后 add 的在最外层，最先执行）：

```python
# ✅ 正确顺序（Stage 16 验证过）
app.add_middleware(RateLimitMiddleware)
app.add_middleware(AuditMiddleware)
app.add_middleware(BrandAccessMiddleware)   # 内层：后执行，读 current_user
app.add_middleware(AuthMiddleware)          # 外层：先执行，注入 current_user
```

### BrandAccessMiddleware 三层 brand_id 提取

| 优先级 | 位置 | 场景 |
|--------|------|------|
| 1 | URL path UUID | `/brands/{id}`, `/products/{id}` |
| 2 | query param `brand_id=` | `/competitors/compare?brand_id=X` |
| 3 | JSON body `"brand_id"` | `/knowledge/search`, `/content/topics` |

### RBAC_STRICT=true 下的行为

| 场景 | 响应 |
|------|------|
| 匿名请求品牌级端点 | 401 `RBAC_AUTH_REQUIRED` |
| 跨品牌访问（path/query/body） | 403 `RBAC_BRAND_ACCESS_DENIED` |
| 跨组织 Team 管理 | 403 |
| super_admin 跨组织 | 放行（可审计） |
| Public 端点 `/health`, `/auth/*`, `/openapi.json` | 放行 |

### 6 系统角色速查

| 角色 | 品牌级 | 组织级 | 管理权限 |
|------|--------|--------|---------|
| super_admin | 跨所有 | 跨所有 | 全局 |
| org_admin | 本 org 内所有 brand | 管理 Team/Member | org 范围 |
| brand_manager | 单个 brand | ❌ | brand 范围 |
| content_editor | 写内容（不能发布） | ❌ | ❌ |
| analyst | 只读 + 运行 audit/test | ❌ | ❌ |
| viewer | 只读所有数据 | ❌ | ❌ |

### 常见 RBAC 故障排查

```bash
# 故障：跨品牌访问没被拦 → 检查中间件顺序
docker compose logs --tail=50 backend | grep -i "middleware\|brand_access_denied"
# 正确日志应有 "brand_access_denied user=X brand=Y path=Z" → 403

# 故障：登录后 JWT payload brand_ids=[]
# → 检查 UserOrgMember 数据是否正确：
psql -U bage -d bage -c "SELECT * FROM user_org_members WHERE user_id='<uuid>'"

# 故障：生产启动时匿名请求没返回 401
# → 检查 .env.production RBAC_STRICT=true
docker compose exec backend env | grep RBAC_STRICT
```

---

## 四、日常运维速查

| 场景 | 命令 |
|------|------|
| 启动生产 | `docker compose -f docker-compose.prod.yml up -d --build` |
| 重启后端 | `docker compose -f docker-compose.prod.yml restart backend` |
| 查看实时日志 | `docker compose -f docker-compose.prod.yml logs -f backend` |
| 数据库迁移 | `docker compose run --rm backend alembic upgrade head` |
| 健康检查 | `curl -sS https://api.yourbrand.ai/ready` |
| API Key 校验 | `curl -H "X-API-Key: <key>" https://api.yourbrand.ai/health` |
| 手动备份 | `bash scripts/backup_pg.sh` |
| 手动恢复 | `bash scripts/restore_pg.sh /path/to/backup.sql.gz` |

### 测试数据清理（开发/验收后）

```python
# 清理脚本在 backend/scripts/_cleanup_data.py（需要时临时创建）
# 清空 39 张业务表 + 保留 RBAC seed
python scripts/_cleanup_data.py
# 清理后只剩 roles/permissions/role_permissions/ai_platforms/plans/alembic_version
```

---

## 五、常见故障排查

### 故障 1：backend 启动但 /ready 超时

```bash
docker compose -f docker-compose.prod.yml logs --tail=100 backend
# 常见：Postgres 还没 ready → 等一会再检查
# 或：JWT_SECRET 没配置 → Stage 16 生产必配
docker compose -f docker-compose.prod.yml exec backend env | grep JWT
```

### 故障 2：AI 调用 429 配额耗尽

```bash
curl -sS https://api.yourbrand.ai/api/v1/ai-costs/<brand_id>
# 供应商配额耗尽，不是我们限流 → 换 API Key 或升级套餐
```

### 故障 3：限流误伤

```bash
# 查看谁被限流
docker compose -f docker-compose.prod.yml exec postgres psql -U bage -c \
  "SELECT path, count(*) FROM audit_logs WHERE created_at > now() - interval '10 min' GROUP BY path ORDER BY count DESC;"
# 当前默认 60 req/min/brand
```

### 故障 4：登录 401 INVALID_TOKEN 或 403 RBAC_BRAND_ACCESS_DENIED

```bash
# 检查 JWT 是否过期
curl -H "Authorization: Bearer <token>" https://api.yourbrand.ai/api/v1/brands
# → 401 expired → refresh_token 换取新 access_token
# → 403 RBAC_BRAND_ACCESS_DENIED → 该用户无权访问此 brand（正常行为）

# 手动 decode JWT 检查 payload
docker compose -f docker-compose.prod.yml exec backend \
  python -c "from app.auth.jwt import decode_token; import sys; print(decode_token(sys.argv[1], expected_type='access'))" <token>
```

### 故障 5：Postgres 连接 pool 耗尽

```bash
# 查看当前连接数
docker compose exec postgres psql -U bage -c "SELECT count(*), state FROM pg_stat_activity GROUP BY state;"
# uvicorn 配置了 pool_size=10, max_overflow=20，正常最大 30
# 连接耗尽 → 通常是 Session 没正确 close → 查 app/db/session.py
```

### 故障 6：Worker 不处理任务

```bash
docker compose logs -f worker
# 常见：Redis REDIS_URL 错 → docker compose exec redis redis-cli ping
```

---

## 六、紧急操作

| 场景 | 操作 |
|------|------|
| 全站挂了 | `docker compose -f docker-compose.prod.yml restart` 全部 |
| AI 调用全挂 | 临时换 `LLM_API_KEY` 或品牌设置里禁用 AI |
| 数据库异常 | 停写入 → 评估恢复备份（参考 BACKUP_AND_RECOVERY.md） |
| **API Key 泄露** | 立即改 `.env.production` 的 `API_KEYS` → 重启 backend → 轮换所有 client Key |
| **JWT_SECRET 泄露** | **立即轮换**：改 `.env.production` → 重启 backend → 所有现有 JWT 自动失效 |
| **用户 Token 被偷** | 改用户密码（刷新 JWT）；Stage 17 引入 Token Blacklist 后用 Redis 撤销 |

---

## 七、版本发布流程

```
1. git checkout -b release/x.y.z
2. 修改代码 + 写 Alembic migration（如 DB 变更）
3. 本地跑完整测试：pytest tests/ -q — 全部通过才能进下一步
4. git push + 创建 PR（Code Review）
5. Merge 到 main
6. 生产机：git pull → docker compose build → docker compose up -d --no-deps
7. 如有新 migration：docker compose run --rm backend alembic upgrade head
8. curl /ready 验证 + 手测登录/品牌列表/跨品牌拦截
9. 失败？git checkout <上一个 commit> → docker compose up -d 回滚
```

### 发布后必须验证的 RBAC 检查

```bash
# 验证中间件顺序没被改坏（Stage 16 历史事故）
curl -H "Authorization: Bearer <user_A_token>" https://api.yourbrand.ai/brands/<brand_B_id>
# → 必须返回 403 RBAC_BRAND_ACCESS_DENIED

# 验证匿名访问没被放开
curl https://api.yourbrand.ai/brands/<any_id>
# → 必须返回 401 RBAC_AUTH_REQUIRED（RBAC_STRICT=true 下）
```

---

## 八、职责边界

| 事项 | 负责方 |
|------|--------|
| 代码部署 | 开发 |
| 服务器/网络 | 运维 |
| SSL 证书续期 | 运维（certbot 自动续期） |
| 数据库日常 | 运维 + 开发 |
| RBAC / 权限体系 | 开发 |
| JWT_SECRET / API Key 管理 | 运维 + 安全负责人 |
| 支付渠道管理 | 业务负责人 |
| 客户支持 | 客户成功团队 |

---

## 九、已知限制（Stage 17 优化项）

| 限制 | 影响 | 计划 |
|------|------|------|
| 无 Token Blacklist | 用户被移出 org/team 后 JWT 最多 60min 才过期 | Stage 17 Redis 实现 |
| 登录无 IP/账号级限流 | 暴力破解防护较弱 | Stage 17 IP rate limit |
| 密码策略简单（仅 min_length=6） | 弱密码风险 | Stage 17 复杂度要求 |
| 前端权限仅 UX 层 | 必须依赖后端强制（已做） | Stage 17 前端菜单/按钮过滤 |
| RBAC_STRICT 无启动校验 | 可能误开 false | Stage 17 生产启动强制 |

---

**诚实说明**：本文档基于 Stage 16 加固后代码编写。真实生产还需要监控告警、on-call 值班、SLA、变更管理。当前为"就绪"状态，后续逐步完善。
