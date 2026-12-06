# Production Readiness P0 — 仓库基线清单与岗位/RBAC 实现状态

| 项 | 值 |
|---|---|
| 任务 | Production Readiness P0 Baseline Assessment（只读调查） |
| 仓库 | `D:\Brand AI Growth Engine` |
| Branch | `master` |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 证据等级 | FACT（代码/迁移直接证明）/ INFERENCE（多事实推导）/ UNKNOWN（无法确认）/ NOT_FOUND（已检查范围内未找到） |
| 调查边界 | **严格只读，不修改任何文件、不执行任何数据库操作、不执行 Git 写操作** |
| Gate 1 状态 | BLOCKED（本次调查不改变） |

---

## 0. Git 基线快照

**调查前状态**（本次调查执行前的工作区快照）：

| 指标 | 值 | 证据 |
|---|---|---|
| Branch | master | `git branch --show-current` |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `git rev-parse HEAD` |
| staged 文件 | 0 | `git status --porcelain=v1` 无 staged 行 |
| tracked modified | 24 | 详见下方清单 |
| untracked | ~85 个 | 阶段 17 报告、e2e、测试、治理文档 |
| merge/rebase | 无 | 无 MERGE_HEAD/REBASE_HEAD 迹象 |
| `git diff --check` | CRLF 警告若干，无代码冲突 | |

**Tracked Modified 清单**（24 个）：
`.gitignore`、`backend/app/auth/middleware.py`、`backend/app/auth/resolver.py`、
`frontend/package-lock.json`、`frontend/package.json`、
`frontend/src/app/ai-metrics/page.tsx`、`frontend/src/app/ai-tests/page.tsx`、
`frontend/src/app/audits/page.tsx`、`frontend/src/app/authority/page.tsx`、
`frontend/src/app/brands/page.tsx`、`frontend/src/app/competitors/page.tsx`、
`frontend/src/app/content/page.tsx`、`frontend/src/app/dashboard/page.tsx`、
`frontend/src/app/facts/page.tsx`、`frontend/src/app/growth/page.tsx`、
`frontend/src/app/knowledge/page.tsx`、`frontend/src/app/login/page.tsx`、
`frontend/src/app/products/page.tsx`、`frontend/src/app/questions/page.tsx`、
`frontend/src/app/reports/page.tsx`、`frontend/src/app/search/page.tsx`、
`frontend/src/lib/api.ts`、`frontend/src/lib/auth.ts`

**本次调查过程中状态变化**：无（全部操作为只读 Grep/Glob/Read/Shell，无 Git 写操作）。

**调查结束状态**：与调查前完全一致。

---

## 1. 项目模块清单

### 1.1 后端目录

| 目录/文件 | 模块 | 证据 |
|---|---|---|
| `backend/app/adapters/` | AI Provider 统一抽象（LLM/Embedding/HTTP Client） | FACT |
| `backend/app/auth/` | RBAC + JWT + API Key 双轨认证 | FACT |
| `backend/app/core/` | 配置、日志、限流、安全头、审计中间件 | FACT |
| `backend/app/db/` | SQLAlchemy 引擎/会话 | FACT |
| `backend/app/models/` | 20+ ORM 模型 | FACT |
| `backend/app/routers/` | 20+ FastAPI 路由模块 | FACT |
| `backend/app/schemas/` | Pydantic 校验模型 | FACT |
| `backend/app/[业务模块]/` | audits / ai_visibility / content_factory / growth / knowledge 等 | FACT |
| `backend/alembic/versions/` | 13 个迁移（0001–0013） | FACT |
| `backend/requirements.txt` | Python 依赖 | FACT |
| `backend/pytest.ini` | 测试配置 | FACT |

### 1.2 前端目录

| 目录/文件 | 模块 | 证据 |
|---|---|---|
| `frontend/src/app/` | 18 个业务页面（App Router） | FACT |
| `frontend/src/components/` | ProtectedRoute、SideNav、状态组件 | FACT |
| `frontend/src/lib/` | api.ts、auth.ts（Token 管理/刷新） | FACT |
| `frontend/src/middleware.ts` | Next.js Edge Runtime 路由守卫 | FACT |

### 1.3 基础设施目录

| 目录/文件 | 模块 | 证据 |
|---|---|---|
| `docker-compose*.yml` | dev/prod/e2e 三套 | FACT |
| `deployment/` | Nginx 配置 + 备份脚本 | FACT |
| `.github/workflows/ci.yml` | GitHub Actions CI | FACT |
| `workers/main.py` | ARQ Worker 入口 | FACT |

---

## 2. 现有 RBAC 数据模型（仓库真实存在）

### 2.1 ORM 模型

| 模型 | 表名 | 迁移版本 | 文件路径 | 证据等级 |
|---|---|---|---|---|
| User | users | 0011 | `backend/app/models/rbac.py:28-40` | FACT |
| Organization | organizations | 0011 | `backend/app/models/rbac.py:14-26` | FACT |
| Team | teams | 0011 | `backend/app/models/rbac.py:43-54` | FACT |
| Role | roles | 0011 | `backend/app/models/rbac.py:56-66` | FACT |
| Permission | permissions | 0011 | `backend/app/models/rbac.py:68-77` | FACT |
| RolePermission | role_permissions | 0011 | `backend/app/models/rbac.py:79-86` | FACT |
| TeamMember | team_members | 0011 | `backend/app/models/rbac.py:88-98` | FACT |
| UserOrgMember | user_org_members | 0011 | `backend/app/models/rbac.py:100-110` | FACT |
| UserBrandPermission | user_brand_permissions | 0011 | `backend/app/models/rbac.py:112-123` | FACT |
| ApiKey | api_keys | 0012 | `backend/app/models/api_key.py:21-62` | FACT |

**关键发现 — 不存在的模型**：

| 预期模型 | 是否存在 | 搜索范围 | 证据等级 |
|---|---|---|---|
| Position | ❌ 不存在 | 全仓库搜索 `class Position` / `position_id` / `ORG-00` / `GOV-01` 无结果 | NOT_FOUND |
| SoDRule | ❌ 不存在 | 同上 | NOT_FOUND |
| AuthorizationPolicy | ❌ 不存在 | 同上 | NOT_FOUND |
| HighRiskOperation | ❌ 不存在 | 同上 | NOT_FOUND |
| Secret（含 SECRET.VALUE） | ❌ 不存在 | 同上；只有 config.py 中的 JWT_SECRET 环境变量引用 | NOT_FOUND |

### 2.2 现有 6 个系统角色代码定义

来源：`backend/alembic/versions/0011_rbac_complete.py:189-242`（种子数据 `_SEED_ROLES()`）

| role_code | name | system | 权限绑定方式 | Resolver 行为 | 证据 |
|---|---|---|---|---|---|
| **super_admin** | Super Admin | ✅ | **无 role_permission 行**（绕过绑定） | `is_super_admin=True` → 直接返回全部 Permission + 全部 Brand | `resolver.py:66-77` |
| org_admin | Organization Admin | ✅ | role_permissions 绑定（31 条） | 正常路径：org → team → brand | `0011_rbac_complete.py:193-201` |
| brand_manager | Brand Manager | ✅ | role_permissions 绑定 | 单 Brand 范围 | `0011_rbac_complete.py:202-209` |
| content_editor | Content Editor | ✅ | role_permissions 绑定 | 内容/知识库/AI 测试 | `0011_rbac_complete.py:210-217` |
| analyst | Analyst | ✅ | role_permissions 绑定 | 只读 + 报告导出 | `0011_rbac_complete.py:218-225` |
| viewer | Viewer | ✅ | role_permissions 绑定 | 纯只读 | `0011_rbac_complete.py:226-228` |

**Role 优先级**：`backend/app/auth/resolver.py:30-37`
```python
ROLE_PRIORITY = {
    "super_admin": 6, "org_admin": 5, "brand_manager": 4,
    "content_editor": 3, "analyst": 2, "viewer": 1,
}
```

### 2.3 现有 45 个权限码清单

**第一批（0011 迁移种子，31 个）**：`backend/alembic/versions/0011_rbac_complete.py:148-180`

| category | 权限码 |
|---|---|
| brand（5） | brand.view, brand.edit, brand.delete, brand.manage_members, brand.create |
| content（6） | content.view, content.edit, content.publish, content.delete, content.strategy |
| ai（3） | ai_test.view, ai_test.run, ai_test.delete |
| knowledge（4） | knowledge.view, knowledge.upload, knowledge.edit, knowledge.delete |
| growth（4） | growth.view, growth.run, growth.edit, growth.approve |
| report（4） | report.view, report.export, cost.view, audit.view |
| org（6） | org.view, org.edit, team.view, team.edit, team.delete, org.manage_users |

**第二批（0012 迁移种子，14 个）**：`backend/alembic/versions/0012_api_key_scoping_audit_context.py:25-40`

| category | 权限码 |
|---|---|
| product（2） | product.view, product.edit |
| competitor（2） | competitor.view, competitor.edit |
| authority（2） | authority.view, authority.edit |
| fact（2） | fact.view, fact.edit |
| question（2） | question.view, question.edit |
| website_audit（2） | website_audit.view, website_audit.run |
| report（1） | dashboard.view |
| org（1） | api_key.manage |

**总计：45 个权限码**。

**关键缺失分类**：

| Phase 3D.3C 设计分类 | 现有是否存在 | 证据 |
|---|---|---|
| SECRET.*（元数据+明文分离） | ❌ 不存在 | 无 secret/ 分类；无 SECRET.VALUE.READ |
| DB.*（数据库权限） | ❌ 不存在 | 无 DB.METADATA.READ / DB.MIGRATION.EXECUTE / DB.ACL.MANAGE |
| IDENTITY.*（用户身份） | ❌ 不存在 | 无 IDENTITY.CREATE / IDENTITY.DISABLE / ROLE.ASSIGN |
| HIGH_RISK.*（四阶段 SoD） | ❌ 不存在 | 无 HIGH_RISK.REQUEST/APPROVE/EXECUTE/VERIFY/REVOKE |
| POSITION.*（岗位管理） | ❌ 不存在 | 无 POSITION.CREATE/UPDATE/ASSIGN/REVOKE |
| MEMBERSHIP.* | ❌ 不存在 | 无 MEMBERSHIP.MANAGE |
| SECURITY.* | ❌ 不存在 | 无 SECURITY.POLICY.MANAGE / SECURITY.AUDIT.READ |
| AUDIT.*（GOV-01 独立复核） | ❌ 不存在 | audit.view 存在但非 AUDIT.RECORD.READ / AUDIT.EVIDENCE.READ |

---

## 3. super_admin 实际权限链追踪

### 3.1 授权链完整追踪

```
请求 → AuthMiddleware
       → request.state.auth.is_super_admin = bool(user.is_super_admin)
       → BrandAccessMiddleware
       → if ctx.is_super_admin → 直接放行所有品牌（不查 brand_ids）
       → Resolver.load()
       → if self.is_super_admin:
           self.permission_codes = {全部 Permission.code}    ← 绕过 role_permission 绑定
           self.accessible_brand_ids = {全部 Brand.id}       ← 绕过 Team/Org 关系
           return                                            ← 不往下走 org/team/brand 路径
       → API 路由
       → Depends(require_role("super_admin")) 或 Depends(require_permission(...))
       → super_admin 自动通过所有 require_role 和 require_permission 检查
       → Service 层直接查 DB（无额外身份过滤）
```

### 3.2 super_admin 绕过权限的具体代码位置

| 绕过点 | 文件:行号 | 行为 | 证据 |
|---|---|---|---|
| **Resolver 全量权限** | `resolver.py:68-77` | `is_super_admin` → 直接 SELECT * FROM permissions，不走 role_permission | FACT |
| **Resolver 全量品牌** | `resolver.py:74` | 直接 SELECT * FROM brands，不走 org/team 关系 | FACT |
| **BrandAccess 全量品牌** | `middleware.py:191` | `if ctx.is_super_admin: return call_next(request)` | FACT |
| **require_role 自动通过** | `dependencies.py:100,126` | `if ctx.is_super_admin: return` | FACT |
| **RBAC 路由 org 放行** | `routers/rbac.py:39,99,200` | `if ctx.is_super_admin: ...` | FACT |
| **Brands 列表放行** | `routers/brands.py:34` | `if not ctx.is_super_admin: 才按 org 过滤` | FACT |
| **competitors/knowledge 放行** | `routers/competitors.py:24, routers/knowledge.py:27` | `if ctx.user_id is not None and not ctx.is_super_admin: ...` | FACT |
| **Audit Logs 仅 super_admin** | `routers/audit_logs.py:24,100` | 显式 `require_role("super_admin")` 但 super_admin 也能看全部（无 brand_id 过滤） | FACT |
| **API Key 组织内放行** | `routers/api_keys.py:76,93,139` | super_admin 不受 org 边界约束 | FACT |

### 3.3 super_admin 实际拥有的权限（未收敛）

| 能力 | 是否可用 | 证据 |
|---|---|---|
| 访问所有品牌的数据 | ✅ 是（绕过 BrandAccessMiddleware） | FACT |
| 执行所有 45 个 permission_code | ✅ 是（Resolver 全量 SELECT） | FACT |
| 查看所有审计日志（无 brand 过滤） | ✅ 是 | FACT |
| 创建/管理用户（require_role super_admin） | ✅ 是 | FACT |
| 管理 API Key（跨组织） | ✅ 是 | FACT |
| **读取 Secret 明文** | ❌ 不存在（无 Secret 管理模块，无 API） | FACT |
| **执行数据库 DDL（CREATE/DROP）** | ❌ 代码层无此入口，但静态证据不足（数据库身份权限 UNKNOWN） | UNKNOWN |
| **激活 RLS / 管理 Policy** | ❌ 代码层无此入口 | NOT_FOUND |
| **执行 Secret 轮换/撤销** | ❌ 不存在 | NOT_FOUND |
| **审批高风险操作** | ❌ 代码层无此机制 | NOT_FOUND |
| **批准自身操作（No Self-Approval 违反风险）** | ⚠️ 无审批机制所以无此检查，但 super_admin 自己给自己加权限在设计上被允许（require_role super_admin 不限制申请人） | INFERENCE |

---

## 4. 16 岗位 vs 数据库/代码对照表

基线：Phase 3D.3C 已定义 16 岗位。所有岗位：POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED。

| position_code | position_name | defined_in_document | defined_in_database | defined_in_code | mapped_to_system_role | person_assigned | effective_authorization | 证据 | status |
|---|---|---|---|---|---|---|---|---|---|
| ORG-00 | 总经理 | ✅ | ❌ Position 模型不存在 | ❌ | ❌ | ❌ | ❌ | 全仓库无 class Position；db 表无 positions | **DOCUMENT_ONLY** |
| ORG-01 | 项目负责人 | ✅ | ❌ | ❌ | ⚠️ 部分映射 org_admin | ❌ | ❌ | resolver.py:30 org_admin role 存在但不等价 | **PARTIAL** |
| ORG-02 | 运营负责人 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| ORG-03 | 数据库负责人（DBO） | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| ORG-04 | 安全负责人 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| GOV-01 | 独立复核与监督负责人 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| GOV-02 | 独立授权审批负责人 | ✅ | ❌ | ❌ | ❌（super_admin 部分功能但未收敛） | ❌ | ❌ | resolver.py super_admin 角色优先级 6 | **PARTIAL（需收敛）** |
| GOV-03 | 独立执行验证负责人 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| SYS-01 | 系统管理员 | ✅ | ❌ | ❌ | ❌（super_admin 部分功能） | ❌ | ❌ | — | **PARTIAL（需收敛）** |
| SYS-02 | 用户与组织管理员 | ✅ | ❌ | ❌ | ⚠️ org_admin 部分 | ❌ | ❌ | — | **PARTIAL** |
| SYS-03 | 系统审计人员 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | audit_logs 仅 super_admin，无独立角色 | **DOCUMENT_ONLY** |
| SYS-04 | 自动化服务账户管理员 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| BIZ-01 | 业务负责人 | ✅ | ❌ | ❌ | ✅ brand_manager | ❌ | ❌（仅 role 存在，权限未验证完整） | resolver.py:30 有 brand_manager | **PARTIAL** |
| BIZ-02 | 业务操作人员 | ✅ | ❌ | ❌ | ⚠️ content_editor | ❌ | ❌ | — | **PARTIAL** |
| BIZ-03 | 只读查看人员 | ✅ | ❌ | ❌ | ✅ analyst / viewer | ❌ | ❌ | — | **PARTIAL** |
| BIZ-04 | 外部协作人员 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |

**汇总**：16 个岗位中，**没有任何一个在数据库中有 Position 表或在代码中有 position_id 常量**。仅 GOV-02（super_admin 权限过度集中）、SYS-01（super_admin 部分）、ORG-01（org_admin 部分）、BIZ-01/BIZ-02/BIZ-03（映射到现有系统角色）有**部分间接映射**，但映射关系未文档化且权限范围不匹配。

---

## 5. 38 权限 vs 数据库/代码对照表

基线：Phase 3D.3C 已定义 7 大类 38 项权限。

### 5.1 A. 组织管理权限（7 项）

| permission_code | defined_in_document | defined_in_database | defined_in_code | effective_in_api | 证据 | status |
|---|---|---|---|---|---|---|
| ORG.VIEW | ✅ | ⚠️ org.view | ✅ | ✅（org 路由） | 0011 seed | **PARTIAL（名称不同）** |
| ORG.MANAGE | ✅ | ⚠️ org.edit | ✅ | ✅ | 0011 seed | **PARTIAL** |
| ORG.POLICY.APPROVE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| POSITION.CREATE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| POSITION.UPDATE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| POSITION.ASSIGN | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| POSITION.REVOKE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |

### 5.2 B. 用户与身份权限（7 项）

| permission_code | defined_in_document | defined_in_database | defined_in_code | effective_in_api | 证据 | status |
|---|---|---|---|---|---|---|
| IDENTITY.VIEW | ✅ | ❌（org.view 部分覆盖） | ⚠️ | ⚠️ | — | **PARTIAL** |
| IDENTITY.CREATE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| IDENTITY.UPDATE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| IDENTITY.DISABLE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| MEMBERSHIP.MANAGE | ✅ | ⚠️ org.manage_users | ✅ | ✅ | 0011 seed | **PARTIAL（名称不同）** |
| ROLE.ASSIGN | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| ROLE.REVOKE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |

### 5.3 C. 业务权限（6 项）

| permission_code | defined_in_document | defined_in_database | defined_in_code | effective_in_api | 证据 | status |
|---|---|---|---|---|---|---|
| BUSINESS.VIEW | ✅ | ⚠️ brand.view + content.view 等 | ✅ | ✅ | 0011 seed | **PARTIAL（用细粒度替代）** |
| BUSINESS.CREATE | ✅ | ⚠️ content.edit 等 | ✅ | ✅ | 0011 seed | **PARTIAL** |
| BUSINESS.UPDATE | ✅ | ⚠️ brand.edit + content.edit | ✅ | ✅ | 0011 seed | **PARTIAL** |
| BUSINESS.DELETE | ✅ | ⚠️ brand.delete + content.delete | ✅ | ✅ | 0011 seed | **PARTIAL** |
| BUSINESS.APPROVE | ✅ | ⚠️ growth.approve | ✅ | ✅ | 0011 seed | **PARTIAL** |
| BUSINESS.EXPORT | ✅ | ⚠️ report.export | ✅ | ✅ | 0011 seed | **PARTIAL** |

### 5.4 D. 数据库权限（8 项）

| permission_code | defined_in_document | defined_in_database | defined_in_code | effective_in_api | 证据 | status |
|---|---|---|---|---|---|---|
| DB.METADATA.READ | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| DB.DATA.READ | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| DB.DATA.WRITE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| DB.MIGRATION.EXECUTE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| DB.BACKUP.EXECUTE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| DB.RESTORE.EXECUTE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| DB.ROLE.MANAGE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| DB.ACL.MANAGE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |

### 5.5 E. 安全权限（8 项）

| permission_code | defined_in_document | defined_in_database | defined_in_code | effective_in_api | 证据 | status |
|---|---|---|---|---|---|---|
| SECURITY.POLICY.VIEW | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| SECURITY.POLICY.MANAGE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| SECRET.METADATA.READ | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| **SECRET.VALUE.READ** | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY（强制分层核心缺口）** |
| SECRET.ROTATE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| SECRET.REVOKE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| SECURITY.AUDIT.READ | ✅ | ⚠️ audit.view | ✅ | ✅ | 0011 seed | **PARTIAL** |
| SECURITY.INCIDENT.MANAGE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |

### 5.6 F. 审计与监督权限（6 项）

| permission_code | defined_in_document | defined_in_database | defined_in_code | effective_in_api | 证据 | status |
|---|---|---|---|---|---|---|
| AUDIT.RECORD.READ | ✅ | ⚠️ audit.view | ✅ | ⚠️（仅 super_admin） | 0011 seed；audit_logs.py:24 | **PARTIAL** |
| AUDIT.EVIDENCE.READ | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| AUDIT.REVIEW.CREATE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| AUDIT.FINDING.CREATE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| AUDIT.REMEDIATION.REVIEW | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| AUDIT.REPORT.APPROVE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |

### 5.7 G. 高风险授权权限（5 项）

| permission_code | defined_in_document | defined_in_database | defined_in_code | effective_in_api | 证据 | status |
|---|---|---|---|---|---|---|
| HIGH_RISK.REQUEST | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| HIGH_RISK.APPROVE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| HIGH_RISK.EXECUTE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| HIGH_RISK.VERIFY | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |
| HIGH_RISK.REVOKE | ✅ | ❌ | ❌ | ❌ | — | **DOCUMENT_ONLY** |

---

## 6. 关键差距汇总

| 差距 | 说明 | 证据等级 | 影响 |
|---|---|---|---|
| **Position 模型完全不存在** | 16 岗位无数据库表、无 ORM 类、无种子数据 | FACT | P1 落库的前置依赖 |
| **SECRET.VALUE.READ 强制分层未实现** | 当前无独立 Secret 管理模块；现有 api_key.manage 权限范围模糊 | FACT | P2 的核心改造对象 |
| **DB.ROLE.MANAGE / DB.ACL.MANAGE 不存在** | 数据库权限无独立权限码 | FACT | P1 必须新建 |
| **HIGH_RISK.* 四阶段 SoD 不存在** | 无 Request/Approve/Execute/Verify 分离机制 | FACT | P1 必须新建 |
| **super_admin 权限过度集中** | 绕过 role_permission 绑定；能访问所有品牌；无 SoD 约束 | FACT（resolver.py:68-77） | P1 必须收敛 |
| **现有 45 个权限码与新 38 权限体系名称不一致** | brand.view ≠ BUSINESS.VIEW；无强制映射文档 | INFERENCE | 迁移时需对齐 |
| **org_admin 角色无独立 SoD 约束** | 可以批准自己的操作（无 No Self-Approval 检查） | INFERENCE | P1 必须加 |

---

## 7. 现有 API 和 Service 绕过 RBAC 风险

### 7.1 公开路径列表

来源：`backend/app/auth/middleware.py:46-52`、`backend/app/core/rate_limit.py:46`、`backend/app/core/audit.py:49`

| 路径 | 公开原因 | 风险评估 |
|---|---|---|
| `/health`, `/ready`, `/live`, `/metrics`, `/openapi.json`, `/docs`, `/redoc` | 健康检查/文档 | 低 |
| `/api/v1/auth/register`, `/api/v1/auth/login`, `/api/v1/auth/refresh` | 登录注册 | 中（暴力破解风险） |
| `/api/v1/plans` | 套餐信息公开查询 | 低 |

### 7.2 BrandAccessMiddleware 三层品牌提取

来源：`backend/app/auth/middleware.py:209-255`

| 提取层 | 实现 | 覆盖范围 |
|---|---|---|
| Path UUID | 仅 `/api/v1/brands/{uuid}` 路径 | 品牌资源自身 |
| Query brand_id | 所有带 `?brand_id=` 的请求 | 所有品牌过滤查询 |
| JSON Body brand_id | POST/PUT/PATCH 请求 | 创建/更新 |

**关键限制**：`_BRAND_PATH_PREFIX = "/api/v1/brands/"`，只有这个前缀下的 UUID 才会被当作 brand_id 拦截。其他资源路由（如 `/api/v1/facts/{fact_id}`）的 UUID 不会被误判为 brand_id —— 但也意味着这些路由**依赖端点级依赖**来做品牌隔离。

### 7.3 Worker 任务品牌隔离风险

来源：`backend/app/worker/queue.py:23-106`

| 任务类型 | 入队参数 | 是否携带 brand_id | 是否验证任务归属 | 风险 |
|---|---|---|---|---|
| process_document | document_id | 间接（document.brand_id） | ❌ 无显式验证 | 低（document 本身有 brand_id 字段） |
| run_website_audit | audit_id | 间接 | ❌ 同上 | 低 |
| run_ai_test_task | run_id | 间接 | ❌ 同上 | 低 |
| generate_content_asset | asset_id | 间接 | ❌ 同上 | 低 |
| run_growth_agent | run_id | 间接（run.brand_id） | ❌ 同上 | 低 |

**Worker 身份传递缺失**：所有 Worker 任务在入队时**不传递 user_id / org_id / 权限上下文**。Worker 进程用独立的 SessionLocal 查 DB（`growth/orchestrator.py:41` `SessionLocal()`），不经过 BrandAccessMiddleware。

**影响**：Worker 执行时不经过中间件的品牌隔离和权限检查，完全依赖数据模型自身的 `brand_id` 字段过滤。如果管道内某个函数有全表查询（无 `WHERE brand_id`），就存在跨品牌数据泄露风险。

---

*证据索引：详见同阶段的 SECRET_ACCESS_AUDIT / TENANT_RLS_AUDIT / IDENTITY_CONTEXT_AUDIT / IMPLEMENTATION_PLAN*
