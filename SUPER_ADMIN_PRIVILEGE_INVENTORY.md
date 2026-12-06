# Phase 3D.3C-A — 现有 super_admin 权限事实清单

| 项 | 值 |
|---|---|
| 性质 | 只读代码调查结果；**不是变更计划** |
| 基线 | `master` / `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 标记 | **DESIGN_ONLY / NO_PERSON_ASSIGNED / NO_ACCESS_GRANTED / NOT_IMPLEMENTED** |
| 调查范围 | `backend/app/` 下所有 Python 文件 |
| 调查方法 | Grep `is_super_admin` / `super_admin` / `require_role("super_admin")` + 逐文件读取 |

---

## 0. 清单总览

| 权限领域 | 发现的 super_admin 特权点 | 证据等级 | 状态 |
|---|---:|---|---|
| 数据来源（User 表字段） | 1 | FACT | — |
| 核心权限解析（resolver.py 全量绕过） | 3 | FACT | 🔴 极高风险 |
| AuthContext 统一上下文放行 | 3 | FACT | 🔴 极高风险 |
| 依赖注入层放行（role + permission） | 2 | FACT | 🔴 极高风险 |
| 资源守卫放行（品牌 + 组织） | 2 | FACT | 🔴 极高风险 |
| 中间件 + JWT + API Key 边界 | 5 | FACT | 🟡 中风险 |
| 路由层硬拦截（require_role） | 3 | FACT | 🟢 现有守卫 |
| 路由层软拦截（ctx.is_super_admin if） | 7 | FACT | 🟡 中风险 |
| 业务路由绕过（品牌/竞品/知识库） | 3 | FACT | 🟡 中风险 |
| **总计** | **29 项可证实特权** | — | — |

### 未知项（标记 UNKNOWN / NOT_FOUND）

| 领域 | 状态 | 说明 |
|---|---|---|
| 数据库直接权限（DB 超用户） | **UNKNOWN** | 代码中无 DB 连接层 super_admin 绕过证据；但 User.is_super_admin 字段存在，可能被迁移脚本/手动 SQL 使用 |
| Secret 内容直接读取 | **UNKNOWN** | 代码中有 `jwt_secret` 配置，但无业务 Secret 存储/读取路径的代码证据 |
| 审计内容绕过 | **FACT（有限）** | audit_logs.py L24/L100 用 require_role("super_admin") 守卫，super_admin 能看但**普通 authenticated 用户被拒绝**——这是正确的守卫，但守卫对象是 super_admin 而不是 GOV-01/GOV-03 |
| 绕过 RBAC 的 API Key 路径 | **FACT（已确认安全）** | api_key_service.py L135 硬编码 `is_super_admin=False` → API Key 无法获得 super_admin 特权 ✅ |

---

## 1. 数据来源

### User.is_super_admin 字段

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/models/rbac.py` |
| 行号 | **L37** |
| 代码 | `is_super_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)` |
| 当前行为 | User 表中一个布尔字段；所有 super_admin 特权判断的数据来源 |
| 证据等级 | **FACT** |
| 风险 | 🔴 极高（单点开关，一处布尔控制 29 项特权） |

---

## 2. 核心权限解析层（resolver.py — 全量绕过）

### 2.1 全量 Permission + Brand 加载

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/resolver.py` |
| 行号 | **L66-L77** |
| 代码 | `self.is_super_admin = bool(user.is_super_admin)` → `if self.is_super_admin: self.permission_codes = {row[0] for row in db.execute(select(Permission.code)).all()}` + `self.accessible_brand_ids = {b[0] for b in db.execute(select(Brand.id)).all()}` → `self.roles.append("super_admin")` |
| 当前行为 | super_admin 用户 load() 时：**全量 SELECT Permission 表 + 全量 SELECT Brand 表**，跳过所有 Team/Org/UserBrandPermission 层级 |
| 影响范围 | 所有 API 端点、所有品牌、所有权限码 |
| 证据等级 | **FACT** |
| 风险 | 🔴 极高 |

### 2.2 can_access_brand 直接返回

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/resolver.py` |
| 行号 | **L141-L146** |
| 代码 | `def can_access_brand(...)` → `if self.is_super_admin: return True` |
| 当前行为 | 品牌访问判定直接放行 super_admin |
| 证据等级 | **FACT** |
| 风险 | 🔴 极高 |

### 2.3 has_permission 直接返回

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/resolver.py` |
| 行号 | **L155-L159** |
| 代码 | `def has_permission(code)` → `if self.is_super_admin: return True` |
| 当前行为 | 权限码判定直接放行 super_admin |
| 证据等级 | **FACT** |
| 风险 | 🔴 极高 |

---

## 3. AuthContext 统一上下文（context.py — 三处放行）

### 3.1 can_access_brand

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/context.py` |
| 行号 | **L35-L45** |
| 代码 | `if self.is_super_admin: return True` |
| 当前行为 | AuthContext 层面品牌访问放行（与 resolver.can_access_brand 重复） |
| 证据等级 | **FACT** |
| 风险 | 🔴 极高 |

### 3.2 has_permission + has_any_permission

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/context.py` |
| 行号 | **L47-L55** |
| 代码 | 两个方法都有 `if self.is_super_admin: return True` |
| 当前行为 | AuthContext 层面权限码放行（与 resolver.has_permission 重复） |
| 证据等级 | **FACT** |
| 风险 | 🔴 极高 |

---

## 4. 依赖注入层放行（dependencies.py — 两处）

### 4.1 require_role

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/dependencies.py` |
| 行号 | **L89-L109**，关键 **L100-L101** |
| 代码 | `async def _check(request)` → `if ctx.is_super_admin: return True` |
| 当前行为 | 任何 `require_role(any_role)` 守卫对 super_admin 直接放行 |
| 证据等级 | **FACT** |
| 风险 | 🔴 极高 |

### 4.2 require_permission

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/dependencies.py` |
| 行号 | **L112-L135**，关键 **L126-L127** |
| 代码 | `async def _check(request)` → `if ctx.is_super_admin: return True` |
| 当前行为 | 任何 `require_permission(any_perm)` 守卫对 super_admin 直接放行 |
| 证据等级 | **FACT** |
| 风险 | 🔴 极高 |

---

## 5. 资源守卫层放行（resource_guard.py — 两处）

### 5.1 require_resource_brand

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/resource_guard.py` |
| 行号 | **L59-L60** |
| 代码 | `if ctx.is_super_admin: return` |
| 当前行为 | 品牌归属守卫直接放行 super_admin（资源级 403 拦截对 super_admin 失效） |
| 证据等级 | **FACT** |
| 风险 | 🔴 极高 |

### 5.2 require_resource_org

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/resource_guard.py` |
| 行号 | **L101-L102** |
| 代码 | `if ctx.is_super_admin: return` |
| 当前行为 | 组织归属守卫直接放行 super_admin |
| 证据等级 | **FACT** |
| 风险 | 🔴 极高 |

---

## 6. 中间件 + JWT + API Key 边界

### 6.1 中间件层面处理

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/middleware.py` |
| 行号 | **L92**（is_super_admin 写入 AuthContext）+ **L124**（JWT payload 回显）+ **L191**（另一处检查） |
| 当前行为 | is_super_admin 从 DB User 字段加载 → 写入 AuthContext → 所有后续守卫读取这个值 |
| 证据等级 | **FACT** |
| 风险 | 🟡 中（正常数据流，但数据来源本身有风险） |

### 6.2 JWT payload

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/jwt.py` |
| 行号 | **L25 + L35**（写入）+ **L60**（解码） |
| 代码 | `create_access_token(user_id, is_super_admin)` → payload 包含 `"is_super_admin": is_super_admin` |
| 当前行为 | JWT 中包含 is_super_admin 声明 → 中间件解码后直接信任 |
| 证据等级 | **FACT** |
| 风险 | 🟡 中（如果 JWT 密钥泄露，攻击者可伪造 super_admin） |

### 6.3 API Key 硬编码安全

| 属性 | 值 |
|---|---|
| 文件 | `backend/app/auth/api_key_service.py` |
| 行号 | **L107-L137**，关键 **L135** |
| 代码 | 解析为 AuthContext 时硬编码 `is_super_admin=False` |
| 当前行为 | ✅ **API Key 无法获得 super_admin 特权** — 这是正确的安全边界 |
| 证据等级 | **FACT** |
| 风险 | 🟢 低 |

---

## 7. 路由层硬拦截（require_role("super_admin") — 三处）

这些是路由端点声明**只允许** super_admin 访问：

| 路由 | 文件 | 行号 | 当前行为 | 证据等级 |
|---|---|---|---|---|
| `GET /api/v1/audit-logs` | `routers/audit_logs.py` | **L24** | 审计日志列表 — 仅 super_admin | FACT |
| `GET /api/v1/audit-logs/stats` | `routers/audit_logs.py` | **L100** | 审计日志统计 — 仅 super_admin | FACT |
| `POST /api/v1/rbac/users` | `routers/rbac.py` | **L368**（grep 定位） | 创建新用户 — 仅 super_admin | FACT |

> **说明**：这些路由用 `require_role("super_admin")` 硬拦截。super_admin 能访问，但**任何非 super_admin 用户（包括 org_admin/brand_manager）被拒绝**。这在当前代码中是正确的"最小化暴露"守卫，但在未来收敛方案中需要改为 GOV-01/SYS-02 等目标岗位专属权限。

---

## 8. 路由层软拦截（ctx.is_super_admin — 七处）

这些路由有 `if ctx.is_super_admin: return` 软拦截（super_admin 跳过检查，其余用户执行普通逻辑）：

| 文件 | 行号 | 当前行为 | 证据等级 |
|---|---|---|---|
| `routers/rbac.py` | **L39** | `_assert_org_access()` 中 super_admin 跳过组织校验 | FACT |
| `routers/rbac.py` | **L99** | 组织列表 super_admin 不过滤（能看到全部组织） | FACT |
| `routers/rbac.py` | **L200** | 用户创建权限检查 | FACT |
| `routers/rbac.py` | **L381 + L387** | 创建用户时 is_super_admin 字段可被设置 | FACT |
| `routers/api_keys.py` | **L76 + L93 + L139** | API Key 管理：super_admin 能创建/查看/禁用所有 API Key | FACT |
| `routers/auth.py` | **L165 + L181 + L199** | 登录/刷新 Token 时返回 is_super_admin 状态 | FACT |
| `routers/brands.py` | **L34 + L60** | 品牌路由：super_admin 跳过品牌归属校验 | FACT |

---

## 9. 业务路由绕过

| 文件 | 行号 | 当前行为 | 证据等级 |
|---|---|---|---|
| `routers/competitors.py` | **L24** | super_admin 跳过品牌归属校验 | FACT |
| `routers/knowledge.py` | **L27** | super_admin 跳过品牌归属校验 | FACT |

---

## 10. 代码中不存在的权限点（已检查 NOT_FOUND）

| 预期权限 | 代码中是否存在 | 说明 |
|---|---|---|
| DB 直接权限控制（PG GRANT/REVOKE 代码） | **NOT_FOUND** | 仓库 Python 代码中无数据库层权限管理实现（迁移脚本可能有，但不在 Phase 3D.3C-A 范围内） |
| 业务 Secret 存储/读取 API | **NOT_FOUND** | 代码中只有 `jwt_secret` 配置项（config.py），无业务 Secret 存储/读取路径 |
| 高风险操作四阶段状态机 | **NOT_FOUND** | 代码中无 HIGH_RISK.REQUEST/APPROVE/EXECUTE/VERIFY 流程 |
| DB.ROLE.MANAGE / DB.ACL.MANAGE | **NOT_FOUND** | 代码中无显式 DB 角色或 ACL 管理端点 |
| SECRET.VALUE.READ 独立权限点 | **NOT_FOUND** | 代码中无 Secret 内容读取的独立权限守卫 |
| DB 迁移执行权限 | **UNKNOWN** | 迁移脚本在 `backend/migrations/` 下，未检查 |
| 独立授权/独立验证权限 | **NOT_FOUND** | GOV-02/GOV-03 对应的系统权限不存在 |

---

## 11. 风险汇总

| 风险类别 | 数量 | 严重度 | 说明 |
|---|---:|---|---|
| 全量绕过（permission + brand 直接全量加载） | 2 | 🔴 极高 | resolver.py L66-77 单点控制所有权限 |
| 守卫层绕过（context + dependencies + resource_guard） | 7 | 🔴 极高 | 四层守卫全对 super_admin 放行 |
| 路由层软绕过 | 10 | 🟡 中 | 各路由 super_admin 跳过普通逻辑 |
| 路由层硬拦截（当前是正确守卫，但依赖 super_admin） | 3 | 🟡 中 | 守卫对象需要从 super_admin 改为目标岗位专属权限 |
| 代码中缺失的权限点 | 6+ | ⚪ 信息性 | 3C 定义的权限编码在代码中尚未实现 |
| API Key 安全边界 | 1 | 🟢 低 | 已硬编码 is_super_admin=False ✅ |
