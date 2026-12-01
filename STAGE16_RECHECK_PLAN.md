# STAGE16_RECHECK_PLAN — 阶段16独立验收计划

> 生成时间：2026-11-27 ｜ 验收人：独立技术验收（AI 代理）｜ 原则：只采信真实运行证据

---

## 1. 当前项目真实结构（实测）

### 1.1 版本管理状态 ⚠ 重要发现

```
分支: master
最近提交: 38eb568 阶段9: 全系统联调与生产部署
工作区: 104 行变更 = 36 个已修改文件(M) + 68 个未跟踪文件(??)
```

**阶段10～16 的全部代码（含 RBAC M15、阶段16安全修复、前端登录/菜单/按钮权限、审计日志）均未提交到 git。**
风险：无版本回滚点、无法审计变更差异、单点丢失风险。本次验收以**磁盘代码 + 数据库真实数据 + 真实运行结果**为准，不以 git 历史为准。

### 1.2 运行环境（实测）

| 服务 | 状态 | 地址 |
|---|---|---|
| bage-postgres | healthy (docker) | 127.0.0.1:5434 |
| bage-redis | healthy (docker) | 127.0.0.1:6380 |
| 后端 uvicorn | 运行中 | 127.0.0.1:8000 |
| 前端 next dev | 运行中 | 127.0.0.1:3000 |

### 1.3 RBAC 相关代码位置（实测存在）

| 模块 | 路径 |
|---|---|
| RBAC 数据模型 | backend/app/models/rbac.py（Organization/User/Team/UserOrgMember/TeamMember/Role/Permission/UserBrandPermission） |
| JWT 服务 | backend/app/auth/jwt.py |
| 密码服务 | backend/app/auth/password.py |
| 角色解析器 | backend/app/auth/resolver.py（ResolvedUser） |
| 依赖注入 | backend/app/auth/dependencies.py（get_current_user/require_role/require_permission） |
| 认证中间件 | backend/app/auth/middleware.py（AuthMiddleware + BrandAccessMiddleware） |
| RBAC 路由 | backend/app/routers/rbac.py、auth.py |
| 中间件注册 | backend/app/main.py |
| 审计中间件 | backend/app/core/audit.py |
| 限流中间件 | backend/app/core/rate_limit.py |
| 安全头 | backend/app/core/security_headers.py |
| 前端认证 | frontend/src/lib/auth.ts、api.ts、middleware.ts、components/side-nav.tsx |
| 前端页面 | login/register/audit-logs + 12 个业务页按钮权限 |
| RBAC 迁移 | backend/alembic/versions/0011_rbac_complete.py（未提交） |

## 2. 阶段16已有实现（代码层实测）

1. **6 角色体系**：super_admin / org_admin / brand_manager / content_editor / analyst / viewer
2. **31 权限码 + 82 角色权限映射**（DB 实测，见 §3）
3. **中间件链**（main.py 实测注册顺序，Starlette 后 add 先执行）：
   `Auth(最外层先执行) → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders`
4. **BrandAccessMiddleware**：三层 brand_id 提取（path UUID / query / JSON body），super_admin 放行，无 JWT+无 APIKey → 401 RBAC_AUTH_REQUIRED，越权 → 403 RBAC_BRAND_ACCESS_DENIED，body 读取后回写 request._body
5. **4 个 P0/P1 修复**（会话记录）：中间件顺序反转、query/body brand_id 绕过、匿名 200、/rbac/teams 跨 org 创建
6. **前端 P0-P3**：登录/注册闭环、middleware 路由守卫、6 角色菜单过滤、25 动作按钮权限、JWT 自动 refresh、审计日志页（super_admin only）
7. **生产门禁**：validate_production()（APP_ENV=production 时校验 JWT_SECRET/RBAC_STRICT/CORS）——实测能拦截 3 项弱配置

## 3. 数据库真实 RBAC 数据（实测 2026-11-27）

```
roles=6  permissions=31  role_permissions=82（无重复/无孤儿/无无效码，实测 SQL 校验通过）
users=4  brands=6  plans=4  ai_platforms=4
```

角色→权限映射（实测逐行核数）：analyst=9、brand_manager=24、content_editor=12、org_admin=31、viewer=6，合计 82。
**super_admin 无 role_permissions 行**：以 JWT `is_super_admin` 布尔旗标在代码层无条件放行（设计决定，验收时评估其风险）。

## 4. 阶段16已有测试（实测）

- tests/ 共 19 个测试文件（含 m12/m13/m14 及纯逻辑单测）
- 阶段16 期间曾达 **136/136 通过**（会话记录，含 15 场景隔离攻击脚本——该临时脚本已删除，本次需重建重放）
- 本次验收前发现并已修复：test_m13/test_m14 依赖固定 UUID 品牌 `9c17ffa4-...`，Stage16 数据清理 TRUNCATE 后外键级联失败 → 新增 tests/conftest.py 幂等 seed → **m13+m14 实测 25/25 通过**
- 前端 `next build` 实测 22 路由 + middleware 通过

## 5. 尚未确认的实现（本次必须真实运行验证）

| # | 待验证项 | 手段 |
|---|---|---|
| U1 | 全量 pytest 当前真实通过数 | 全量运行，记录原始输出 |
| U2 | 15 场景多租户隔离攻击是否全部拦截 | 重建隔离攻击脚本（HTTP 层），strict=true 下重放 |
| U3 | 120 个 API 端点中无权限保护的裸奔端点清单 | 静态扫描 routers 与 OpenAPI routes 对比 |
| U4 | 角色提权路径（用户禁用/移出 org 后权限是否立即失效） | ResolvedUser 代码审查 + 定向 HTTP 测试 |
| U5 | rbac_strict 当前值与真实拦截一致性 | 读 .env + strict=true 重启后端复测 |
| U6 | 审计日志完整性（跨品牌 403 是否留痕） | audit_logs 表查证 |
| U7 | 限流按 brand 生效（60 req/min） | 实测打满触发 429 |
| U8 | 前端权限菜单/按钮与后端权限码口径一致性 | 矩阵比对（前端 ACTION_ROLES vs 后端 31 码） |

## 6. 本次验收执行计划（顺序执行，证据留档）

1. **A 角色权限核验**（已完成 DB 侧）+ resolver/dependencies 代码审查（越权路径 U4）
2. **B 全量 pytest**（U1）
3. **C 隔离攻击重放**（U2）：临时切 RBAC_STRICT=true 重启后端 → 15 场景 HTTP 攻击 → 记录每场景实际状态码 → 恢复环境
4. **D API 权限扫描**（U3）：提取全部路由 → 逐一标注保护方式（require_permission / get_current_user / BrandAccess 覆盖 / 公开）
5. **E 核心机制核验**（U5/U6/U7）：JWT 解析、API Key 白名单、中间件顺序、审计留痕、限流触发
6. **F 前端口径比对**（U8）
7. **输出 STAGE16_ACCEPTANCE_RECHECK.md**：逐项 PASS/FAIL/PARTIAL/NOT VERIFIED + 最终结论（PASS / CONDITIONAL PASS / FAIL / BLOCKED）

## 7. 环境限制与安全边界（如实声明）

1. `RBAC_STRICT=false` 是当前 .env 实测值（本地开发宽松模式）——隔离测试需临时置 true，测后恢复原值；这本身将作为验收发现记录（见 U5）
2. 所有攻击测试仅对本地 docker 数据库/本机服务执行，不触生产
3. DB 数据为 Stage16 清理后的种子+本会话新增测试数据；不影响隔离逻辑判定（判定依据是拦截状态码，不是数据内容）
4. `.env` 中真实 API Key 存在（REQUIRE_API_KEY=true）——报告中不外泄密钥值
5. 临时脚本（隔离攻击）放 backend/scripts/ 下，验收后可删；不影响被测代码
