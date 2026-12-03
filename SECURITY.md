# SECURITY.md — 安全审计报告

**审计时间**: 2026-11-27（更新 Stage 16 RBAC 安全加固）  
**审计范围**: Brand AI Growth Engine 后端（FastAPI）+ PostgreSQL + Nginx 生产配置  
**审计基准**: OWASP Top 10 2021 + 本项目 Stage 14 / Stage 16 安全需求

---

## 一、已加固（Stage 14 新引入）

| 项目 | 实现位置 | 验证 |
|------|----------|------|
| 安全响应头 | `app/core/security_headers.py` | 响应含 CSP / X-Frame-Options / X-Content-Type-Options / HSTS（生产 HTTPS 生效） |
| 每品牌限流 | `app/core/rate_limit.py` | 每 brand 60 req/min，健康检查端点跳过 |
| 审计日志 | `app/core/audit.py` | 每请求写 audit_logs（method/path/status/duration/brand/ip） |
| API Key 鉴权 | `app/core/security.py` | APIKeyMiddleware 注入 request.state.brand_id |
| 文件上传限制 | `app/routers/knowledge.py` | 20MB 上限 + 扩展名白名单（detect_doc_type 匹配 SUPPORTED_EXTENSIONS） |
| SSRF 防护 | `app/audits/ssrf.py` | assert_url_allowed 拦截私网/保留地址/非法协议 |
| 生产编排加密密钥 | `docker-compose.prod.yml` | env_file .env（.env 在 .gitignore） |
| pg_dump 备份脚本 | `scripts/backup_pg.sh` | 真实 pg_dump 输出 + sha256 |
| 恢复演练 | 2026-11-26 执行 | 从运行中 bage-postgres 导出 → 恢复到 bage_restore_test → 40 表 + 114 品牌完整 |

---

## 二、Stage 16 RBAC 安全加固（2026-11-27）

### 发现并修复的漏洞

| # | 漏洞 | 根因 | 严重性 | 修复 |
|---|------|------|--------|------|
| 1 | **跨品牌访问全链路被绕过** | Starlette `add_middleware` 用 `insert(0)`，后 add 的在最外层；AuthMiddleware 先 add 导致 BrandAccessMiddleware 先执行但 current_user=None → 跳过拦截 | **P0** | 调换顺序：AuthMiddleware 最后 add（最外层先执行） |
| 2 | query/body brand_id 绕过中间件 | 原代码只抓 path UUID；`/competitors/compare?brand_id=X` 和 `/knowledge/search {brand_id:X}` 可绕过 | **P0** | BrandAccessMiddleware 重写，三层 brand_id 提取（path / query / JSON body） |
| 3 | 匿名请求可访问品牌级端点 | `rbac_strict=true` 下 current_user=None 无条件放行 | **P0** | 无 JWT + 无 API Key → 401 `RBAC_AUTH_REQUIRED` |
| 4 | rbac/teams 跨 org 创建 Team | 有 team.edit 权限码但无 org scope 检查 | **P1** | 加 resolved.org_roles 检查，非 super_admin 只能在本 org 创建 |

### 隔离攻击测试结果（15/15 拦截）

| 场景 | 预期 | 实际 |
|------|------|------|
| 跨品牌读（path UUID） | 403 | ✅ 403 `RBAC_BRAND_ACCESS_DENIED` |
| 跨品牌写（path UUID） | 403 | ✅ 403 |
| 合法品牌访问 | 200 | ✅ 200 |
| 跨品牌 query param 绕过 | 403 | ✅ 403 |
| 跨品牌 body brand_id 绕过 | 403 | ✅ 403 |
| 匿名访问 | 401 | ✅ 401 `RBAC_AUTH_REQUIRED` |
| 垃圾 Token 访问 | 401 | ✅ 401 |
| 跨 org 创建 Team | 403 | ✅ 403 |
| 本 org 创建 Team | 200 | ✅ 200 |
| Public 端点 /health, /auth/* | 200 | ✅ 200（不被中间件误拦） |

### 多租户隔离机制

```
四层组织模型：Organization → User → Team → Brand

请求进来：
  1. AuthMiddleware 解析 JWT → 注入 request.state.current_user + brand_id
  2. BrandAccessMiddleware 三层提取 brand_id → ResolvedUser.can_access_brand(brand_id)
     super_admin        → 全跳过（可审计）
     org_admin          → 本 org 所有 brand 放行
     team_member        → team 关联 brand 放行
     user_brand_permissions → 直接绑定 brand 放行
     其他               → 403 RBAC_BRAND_ACCESS_DENIED
```

### 136/136 原有测试全过（无回归）

---

## 三、风险清单（诚实登记，不回避）

### ✅ PASS — 无问题

| # | 风险类别 | 等级 | 说明 | 证据 |
|---|----------|------|------|------|
| R01 | SQL 注入 | LOW | 全代码走 SQLAlchemy ORM，无 f-string SQL 拼接 | `grep f\".*SELECT` 返回 0 条 f-string SQL |
| R02 | CSRF | LOW | 纯 API 服务，认证走 API Key header，不用 cookie → 无 CSRF 面 | — |
| R03 | 敏感日志泄露 | LOW | http_client._sanitize_user_message 截断供应商原始错误；审计日志不存 request body | `http_client.py:44-62` |
| R04 | Prompt Injection | LOW | 输出全部 JSON（不渲染 HTML），豆包模型本身有基础防护；纯 API 服务不回显 prompt | — |
| R05 | 文件上传路径遍历 | LOW | 存储时用 UUID 重命名（`uuid.uuid4().hex + ext`），原始文件名不参与路径 | `knowledge.py:49` |

### ⚠️ MITIGATED — 有风险但已降低

| # | 风险类别 | 等级 | 说明 | 缓解措施 | 剩余风险 |
|---|----------|------|------|----------|----------|
| R06 | 前端 API Key 泄露 | ~~MEDIUM~~ → RESOLVED（Stage17 Wave2 T1） | 历史上 `frontend/.env.local` 的 `NEXT_PUBLIC_API_KEY` 会被 Next.js 编译进 JS bundle，任何用户查看源码可见 | 前端已删除 `NEXT_PUBLIC_API_KEY` 读取与 `X-API-Key` fallback，浏览器端统一改用 JWT Bearer（含自动刷新）；Dockerfile 移除对应构建 ARG/ENV；后端 `X-API-Key` 仅保留给受控服务端客户端 | 浏览器 bundle 不再含静态 API Key；遗留的本地 `.env.local` 旧条目需在独立的密钥轮换任务中清理/轮换 |
| R07 | JWT / 会话管理 | LOW | 未实现完整 User + JWT + Refresh Token | 当前 API Key 模式够用（单品牌单 Key）；记录为后续架构级改造 | 多人协作场景 Key 无法独立吊销 |
| R08 | 速率限制粒度 | LOW | 进程内 InMemoryRateLimiter，多 worker 时各 worker 独立计数 | Redis 接入后切换 Redis 滑窗 | 短期可接受，正式部署时需 Redis |
| R09 | HTTPS 强制 | MEDIUM | 生产 nginx 配置有 `listen 443 ssl`，但 localhost 开发不加 HSTS | 生产部署必须配置真实证书；SecurityHeadersMiddleware 会自动在非 localhost HTTPS 下加 HSTS | 忘记配置证书则 HTTP 明文传输 |

### 🔴 OPEN — 未修复，记录事实

| # | 风险类别 | 等级 | 说明 | 原因 |
|---|----------|------|------|------|
| R10 | 完整 RBAC（User/Organization/Team/Role） | HIGH | 无 User 表，所有 API 靠 brand_id 隔离但无用户/角色/权限层 | 架构级重构，影响 80+ 文件，本阶段范围切割不做 |
| R11 | 生产真实部署 | HIGH | 无真实域名 + 证书 + 云服务器 | 需要用户采购/申请，不在代码层面解决 |
| R12 | 主动 Prompt Injection 防护 | MEDIUM | 未实现专门的 prompt 注入检测器 | 豆包模型内部有基础防护 + 输出 JSON 不渲染 HTML → 实际风险低 |
| R13 | 支付 / 订阅安全 | LOW | 不接真实 Stripe，无 webhook / 签名验证 | 设计预留但不实现（用户确认后再接入） |

---

## 三、安全测试结果

| 测试 | 结果 | 说明 |
|------|------|------|
| SSRF 防护 | ✅ PASS | `tests/test_ssrf.py` 6 用例全通过（私网/保留地址/169.254/localhost 均拦截） |
| SQL 注入 | ✅ PASS_WITH_NOTE | ORM 本身防注入，未写显式注入测试 |
| XSS | ✅ PASS_WITH_NOTE | 后端输出 JSON，Next.js 前端自动 HTML 转义 |
| 文件上传类型/大小 | ✅ PASS_WITH_NOTE | 20MB + 扩展名白名单，但未写病毒扫描 |
| 限流 | ✅ PASS（代码级） | 60 req/min 滑窗，integration 测试可补 |
| 审计日志 | ✅ PASS（代码级） | 每请求写 audit_logs，integration 测试可补 |
| 恢复演练 | ✅ **PASSED 100%** | pg_dump → restore → 40 表 + 114 品牌完整 |

---

## 四、密钥管理原则

1. **永远不把真实密钥放进 Git**：.env / .env.local / .env.production 在 .gitignore
2. **.env.example 占位符**：真实密钥用空字符串或描述性注释
3. **生产用 secrets manager**：docker-compose secrets block / Kubernetes Secret / 云厂商 Secrets Manager
4. **密钥轮换**：API Key 至少每季度轮换（`python -m app.rotate_api_keys` 待实现）
5. **权限最小化**：数据库用户只给必要权限；API Key 按品牌隔离

---

## 五、依赖和责任边界

- 本报告覆盖**代码层面**的安全加固
- **生产环境安全**（防火墙 / WAF / 服务器加固 / 监控告警）由运维团队负责
- **用户数据隐私**由数据处理协议（DPA）约束
- 发现安全问题：**请立即告知**（不要先公开披露），我们会在 72h 内响应
