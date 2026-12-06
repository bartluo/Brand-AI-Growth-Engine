# Stage 17 / RBAC P1 — Implementation Authorization Checklist (Phase 2.9)

**清单编号**：RBAC-P1-AUTH-001-R3
**发布日期**：2026-12-06
**HEAD 基线**：b6e3bbdadf722a02850646c28b82a0d656a9fbdf
**文档版本**：Phase 2.9 — 8 项独立审查缺陷已修复
**Phase 2.9 修订**：DAG 重建（7 级层次）+ V-4 Reproof 补全 + Scope 统一 6 类 + HEAD 更新

---

## 第零部分：版本与 Git 基线

| 项 | 值 |
|---|---|
| 远程仓库 | `https://github.com/bartluo/Brand-AI-Growth-Engine.git` |
| 分支 | master |
| 当前 HEAD | `23f88e865b8694b11e47426a6e6da4b4c521ea79`（Phase 2.9） |
| 源码调查基线 | `319615241cb33f961905653af0ec831e7060aab1`（auth 模块最后一次源码变化）|
| 工作树状态 | 干净 |

### RBAC P1 Phase 2 完整提交链

```
3196152  文档起点 — Post-Commit Audit + RBAC Cross-Brand Investigation
  │
  ├─ 5dbe791  Phase 2 — 六份设计文档初版
  ├─ 2885896  Phase 2.1 — 六份交叉一致性修复
  ├─ 8a984fd  Phase 2.2 — JWT/API Key 双通道修复
  ├─ 6249fc9  Phase 2.3 — Threat Model 风险证据
  ├─ 01057a3  Phase 2.4 — 逐品牌创建者授权
  ├─ e7c78d9  Phase 2.5 — 清除 6 项虚构设计
  ├─ 9dcafe8  Phase 2.6 — Scope + Resource Guard + Session + 权限子集
  ├─ b1bcaea  Phase 2.6 v7 — require_permission 回退删除 + declare_scope Depends
  └─ 733000c  AUTHORIZATION_CHECKLIST 初版
              ← 本轮 Phase 2.8 重构在此之上
```

---

## 第一部分：强制安全修复确认

> 本部分基于 Phase 2.8 源码**再次核实**的 10 项安全缺陷。每项明确区分：源码事实 / 技术修复 / 是否依赖业务决策。
> 全部由 Phase 2.6 v7 设计方案覆盖（已推送 HEAD=b1bcaea）。

### V-1：create_key restricted 类型缺少组织归属校验

| 字段 | 值 |
|---|---|
| **源码事实** | `api_keys.py` L85~128：create_key **未调用** `_resolve_requester_org(ctx, body.org_id)`（revoke_key L154 已调用）|
| **技术修复** | 在 create_key 中 `_resolve_requester_org(ctx, body.org_id)`（与 revoke_key 对称）|
| **安全不变量** | 非 super_admin 用户不能为自己**不属于**的组织创建 API Key |
| **是否依赖业务决策** | **否** — 标准安全实践；_resolve_requester_org 已存在且 revoke_key 已用 |
| **关联源码行号** | `api_keys.py` L74~83（已存在可复用函数）|
| **验收证据** | create_key 请求非 super_admin + 非本组织 org_id → HTTP 403 with "无权管理组织 X 的 API Key" |

### V-2：create_key 缺少品牌归属 + 创建者品牌权限校验

| 字段 | 值 |
|---|---|
| **源码事实** | `api_key_service.py` L77~84：已校验品牌在组织内（Brand.org_id == org_id）|
| **缺失部分** | (a) 无 `ResolvedUser.brand_role(bid)` 校验创建者在每个目标品牌的实际角色 (b) 无品牌 membership 检查 |
| **技术修复** | Restricted 模式：逐 bid 执行 `resolved.brand_role(bid) is not None`（resolver.py L148~153 方法已存在）|
| **安全不变量** | 创建者必须在每个目标品牌拥有有效授权（brand_roles 中存在该品牌条目）|
| **是否依赖业务决策** | **否** — "品牌管理员管理品牌内 Key" 是默认安全策略 |
| **关联源码行号** | `resolver.py` L148~153 `brand_role(bid)` 方法已实现 |

### V-3：create_key 无角色上限校验

| 字段 | 值 |
|---|---|
| **源码事实** | `create_key` 无 `role_rank` 比较 |
| **源码依据** | `resolver.py` L30~41 定义 ROLE_PRIORITY dict（6 级：super_admin=6 / org_admin=5 / brand_manager=4 / content_editor=3 / analyst=2 / viewer=1）|
| **⚠️ 关键限制** | **role_rank 等级≠权限集合包含** — ROLE_PRIORITY 是角色等级排序，不保证等级高的角色权限码集合包含等级低的 |
| **技术修复（Phase 2.6 v7 设计）** | (a) `role_rank(body.role) ≤ role_rank(creator_brand_role)` + (b) permission_codes 显式子集校验（步骤 4 独立于 role_rank）|
| **安全不变量** | Key 最终权限 ⊆ 创建者目标品牌可授予权限 |
| **是否依赖业务决策** | role_rank 本身：否（数值比较）；等级包含关系假设：**RBAC-D7 签署后完全确认** |

### V-4：create_key permission_codes 无显式子集校验

| 字段 | 值 |
|---|---|
| **源码事实** | `api_keys.py` L107~112：只校验码**存在**（不校验创建者是否拥有）|
| **运行时行为** | `api_key_service.py` L122~125：`if record.permission_codes:` 空数组是 falsy → 取全部 role_perms（不是交集）|
| **技术修复** | 在 create_key 中加 `body.permission_codes ⊆ creator_brand_perms` 显式子集校验 |
| **安全不变量** | 创建者不能授权自己不拥有的权限码 |
| **是否依赖业务决策** | 子集校验本身：**否** — 强制；空数组语义：**APIKEY-D4（已记录）**|

### KP-1：JWT permission_codes = 全局并集（跨品牌泄漏）

| 字段 | 值 |
|---|---|
| **源码事实** | `resolver.py` L122~131：全局并集所有品牌/组织角色的权限码 |
| **技术修复** | AuthContext 新增 `per_brand_permissions: dict[bid, set[perm]]`；middleware._build_jwt_context 填充；require_permission 使用 per_brand_permissions 而非全局 permission_codes |
| **安全不变量** | 品牌 A 的权限码不能用于品牌 B |
| **是否依赖业务决策** | 否 — 跨品牌隔离是最小权限 |

### KP-2：require_permission 无目标品牌意识

| 字段 | 值 |
|---|---|
| **源码事实** | `dependencies.py` L112~135：使用全局 permission_codes，无 per-brand 检查 |
| **技术修复** | (a) 新增 `declare_scope(scope)` Depends（写入 ctx.auth_scope）(b) require_permission 内部按 scope 分支 (c) BRAND/RESOURCE_BRAND scope 先提取目标品牌 → per_brand_permissions |
| **安全不变量** | require_permission 严格按目标品牌检查；无目标品牌 → fail-closed 403 |
| **是否依赖业务决策** | fail-closed 行为：**RBAC-D8（推荐选项 A）**|

### 架构 A：AuthContext 缺少 per-brand 数据

| 字段 | 值 |
|---|---|
| **源码事实** | `context.py` 仅有：permission_codes(全局), role_code(全局), brand_ids(集合) |
| **技术修复** | 新增 `roles_by_brand: dict[bid, role_code]` + `per_brand_permissions: dict[bid, set[perm]]` + `auth_scope: str | None` |
| **是否依赖业务决策** | 否 — 纯数据结构扩展 |

### 架构 B：require_permission 无 brand_id 回退全局权限

| 字段 | 值 |
|---|---|
| **源码事实** | Phase 2.5 初版设计中存在此问题（Phase 2.6 v7 已删除）|
| **Phase 2.6 v7 修复** | BRAND/RESOURCE_BRAND scope 无法解析目标品牌 → raise 403，绝不回退 |
| **是否依赖业务决策** | fail-closed 行为：**RBAC-D8（推荐选项 A）**|

### 架构 C：declare_scope Depends 缺失

| 字段 | 值 |
|---|---|
| **源码事实** | require_permission 当前不知道路由属于哪个 Scope |
| **技术修复** | 新增 `declare_scope(scope)` Depends；每个受保护路由 `dependencies=[Depends(declare_scope("BRAND"))]` |
| **是否依赖业务决策** | Scope 分类方案：**RBAC-D7（最核心决策）**|

### 架构 D：Resource Guard 只检查品牌访问资格，不检查品牌操作权限

| 字段 | 值 |
|---|---|
| **源码事实** | `resource_guard.py` 当前只有 `require_resource_brand()` → `ctx.can_access_brand(resource.brand_id)` |
| **技术修复** | 新增 `require_resource_permission(resource_model, resource_id_param, *required_perms)` → DB 查资源 → 取真实 brand_id → per_brand_permissions |
| **安全不变量** | "能访问品牌"≠"能操作品牌资源" |
| **是否依赖业务决策** | 否 — 最小权限分层 |

### 强制安全修复签署

| 签署 | 姓名 | 角色 | 日期 | 确认"同意 Phase 2.6 v7 设计方案修复以上 10 项" |
|---|---|---|---|---|
| 项目负责人 | 罗聪 | Project Lead |  | □ |
| 架构负责人 |  | Tech Lead |  | □ |
| 安全负责人 |  | Security Lead |  | □ |

---

## 第二部分：业务决策签署

> 14 项决策全部 `PENDING`（本轮 Phase 2.8 不替业务负责人选择）。每项列出：选项、推荐选项、推荐理由、负责角色。
> **当前状态**：**全部未签署** = **阻塞实施**。

### RBAC-D 系列（8 项）

---

#### RBAC-D1：org_admin 是否天然继承组织下全部品牌权限？

| 字段 | 值 |
|---|---|
| 选项 | A) 是（隐式继承）/ B) 否（品牌权限显式分配）/ C) 混合（有组织入口但不继承具体操作）|
| 推荐 | **C) 混合** |
| 推荐理由 | org_admin 有组织管理入口（品牌创建、品牌归属管理），但不自动继承每个品牌的具体操作权限（如 content.edit、growth.run）。品牌操作权限必须显式在该品牌上有角色。符合最小权限。|
| 负责角色 | 产品负责人 + 安全负责人 + 项目负责人 |
| 关联源码 | `resolver.py` L79~95（当前 org_admin 路径会把组织下全部 brand_ids 加入 accessible_brand_ids）|
| 前置决策 | **无**（D1 是 D7 的前置之一）|
| 阻塞级别 | 🔴 **最核心** |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### RBAC-D2：TeamMember 角色是否自动传递到 team 下全部品牌？

| 字段 | 值 |
|---|---|
| 选项 | A) 是 / B) 否 / C) 可配置（auto_propagate_roles 开关）|
| 推荐 | **A) 是** |
| 推荐理由 | TeamMember 的业务语义就是"团队内所有人对团队覆盖品牌有相同角色"。这是团队管理的核心能力。|
| 负责角色 | 产品负责人 |
| 关联源码 | `resolver.py` L96~109（当前 brand_roles 聚合已包含 TeamMember）|
| 前置决策 | **无** |
| 阻塞级别 | 🟡 中等 |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### RBAC-D3：同一品牌 UBP vs TeamMember 冲突时角色优先级？

| 字段 | 值 |
|---|---|
| 选项 | A) 取最高等级（当前行为）/ B) UBP 优先（显式覆盖团队）/ C) 拒绝冲突 |
| 推荐 | **B) UBP 优先** |
| 推荐理由 | UBP 是显式品牌级别授权（通常更精确），应优先于 TeamMember 团队级别隐式授权。UBP 降级可以精确撤回，不影响团队其他成员。|
| 负责角色 | 产品负责人 |
| 关联源码 | `resolver._set_brand_role()` |
| 前置决策 | RBAC-D2 |
| 阻塞级别 | 🟡 中等 |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### RBAC-D4：Team 是否允许跨组织关联品牌？

| 字段 | 值 |
|---|---|
| 选项 | A) 不允许（Team.org_id 必须等于 Team.brand.org_id）/ B) 允许 |
| 推荐 | **A) 不允许** |
| 推荐理由 | 组织是租户边界，跨组织 Team 会破坏组织隔离。api_key_service.py L77~84 已有品牌 org 归属校验，保持一致。|
| 负责角色 | 产品负责人 |
| 关联源码 | `api_key_service.py` L77~84；Team.org_id 字段 |
| 前置决策 | **无** |
| 阻塞级别 | 🟢 低 |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### RBAC-D5：多组织用户默认 org 选择规则？

| 字段 | 值 |
|---|---|
| 选项 | A) 全局最高角色 org / B) 登录时选 / C) 请求头显式指定 / D) 不设默认（组织级请求必须显式）|
| 推荐 | **D) 不设默认** |
| 推荐理由 | 最安全。组织级请求必须显式指定 target_org_id，require_permission ORGANIZATION scope 用 `ctx.org_roles[target_org_id]` 检查。彻底消除 `next(iter(resolved.org_roles), None)` 任意选择 bug。|
| 负责角色 | 产品负责人 + 安全负责人 |
| 关联源码 | `middleware.py` L81 `ctx.org_id = next(iter(...))`（**潜在 bug，需修正**）|
| 前置决策 | **无** |
| 阻塞级别 | 🟡 中等 |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### RBAC-D6：api_key.manage 权限作用域？

| 字段 | 值 |
|---|---|
| 选项 | A) SYSTEM（仅 super_admin）/ B) ORGANIZATION（org_admin 管组织内）/ C) BRAND（brand_manager 管品牌内）/ D) 分层（super_admin 全局 + org_admin 组织内 + brand_manager 品牌内）|
| 推荐 | **D) 分层** |
| 推荐理由 | (a) super_admin 全局管理（审计全部 Key）(b) org_admin 管理组织内所有 Key（含 organization_all）(c) brand_manager 只能管理自己品牌的 restricted Key。与 RBAC-D1/D7 三层分类一致。|
| 负责角色 | 产品 + 安全 + 架构 |
| 关联源码 | `api_keys.py` 全部路由（当前统一用 require_permission("api_key.manage")）|
| 前置决策 | **RBAC-D7**（三层分类定义 api_key.manage 是否属于 SYSTEM/ORG/BRAND 各有一份）|
| 阻塞级别 | 🔴 **核心** |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### RBAC-D7：权限码三层最终分类？

| 字段 | 值 |
|---|---|
| 选项 | 见下方权限码列表 |
| 推荐 | **严格按业务层级划分**（见下方）|
| **推荐分类** | **SYSTEM**（super_admin 独占）：audit_log.view/export, platform.user.manage, platform.role.manage, platform.config.view, rbac.role.list, rbac.permission.list, api_key.system.manage<br>**ORGANIZATION**（org_admin + platform_admin）：org.view, org.edit, org.member.manage, org.team.manage, org.brand.create, api_key.org.manage<br>**BRAND**（brand_manager 及以下）：brand.view/edit, content.view/edit/publish, authority.view/edit, growth.run/view, knowledge.view/edit, website_audit.run/view, api_key.brand.manage |
| 推荐理由 | 每个权限码只有一个归属层级。跨层读取用显式授权（如 org_admin 需要品牌级只读权限时，通过 D1 决策授予品牌 membership 而非继承）。|
| 负责角色 | 产品负责人 + 架构负责人 + 安全负责人 |
| 关联源码 | `RolePermission` 表；当前**无 scope 字段**（需确认是否需要加）|
| 前置决策 | **RBAC-D1, D2, D3**（角色继承规则影响权限归属）|
| 阻塞级别 | 🔴 **最核心（所有决策的前提）**|
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### RBAC-D8：无 brand_id 的品牌级请求 fail-closed？

| 字段 | 值 |
|---|---|
| 选项 | A) fail-closed 403（推荐）/ B) 默认品牌 / C) 推断 |
| 推荐 | **A) fail-closed** |
| 推荐理由 | 最小权限原则的最低要求。品牌级操作必须明确目标品牌。Phase 2.6 v7 设计已选定此方案。|
| 负责角色 | 安全负责人 |
| 关联源码 | `dependencies.py` require_permission |
| 前置决策 | **无** |
| 阻塞级别 | 🔴 高 |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

### APIKEY-D 系列（6 项）

---

#### APIKEY-D1：创建者降级后 Key 权限是否跟随收缩？

| 字段 | 值 |
|---|---|
| 选项 | A) 动态收缩（需 creator_role_snapshot）/ B) 否（Key 独立实体，手动 revoke）/ C) 可选 mode |
| 推荐 | **C) 可选 mode** |
| 推荐理由 | 默认 B（Key 独立，简化长期维护）；关键 Key 可设 A（动态收缩，安全性更高）。两种模式都需要审计记录。|
| 负责角色 | 产品 + 安全 |
| 关联源码 | `api_key_service.py` L127~137（ApiKey 无 creator_role_snapshot）|
| 前置决策 | **无** |
| 阻塞级别 | 🟡 中等 |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### APIKEY-D2：是否允许 role_code=super_admin 的 System API Key？

| 字段 | 值 |
|---|---|
| 选项 | A) 需要（CI/CD 用）/ B) 不需要（CI/CD 用专用机制）|
| 推荐 | **B) 不需要** |
| 推荐理由 | super_admin 是最高权限，API Key 难以提供 MFA 保护。CI/CD 环境用短期 Service Account Token + IP whitelist + 专用 scope。|
| 负责角色 | 安全负责人 |
| 关联源码 | `api_key_service.py` L68~69（当前拒绝 super_admin — 保持）|
| 前置决策 | **无** |
| 阻塞级别 | 🟢 低 |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### APIKEY-D4：空白 permission_codes 语义？

| 字段 | 值 |
|---|---|
| 选项 | A) None 和 [] 都取角色全部权限（当前）/ B) []=空权限 / C) []=警告 |
| 推荐 | **A) 保持当前行为** + API 文档明确 |
| 推荐理由 | 当前 api_key_service.py L122-125 的 `if record.permission_codes:` 语义：None → [] → falsy → 取角色全部权限。行为确定，只需文档明确。|
| 负责角色 | 产品负责人 |
| 关联源码 | `api_key_service.py` L95 + L122-125 |
| 前置决策 | **无** |
| 阻塞级别 | 🟢 低（语义模糊但不是安全漏洞）|
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### APIKEY-D7（重定义）：是否允许独立委托授权机制？

| 字段 | 值 |
|---|---|
| 选项 | A) 不允许（严格逐品牌校验）/ B) 允许但需独立审计 |
| 推荐 | **A) 不允许** |
| 推荐理由 | 基础校验 I-1 已强制执行（V-1~V-4），额外委托机制引入复杂度和审计负担。业务需要时应走正式的短期 Key 创建流程而非绕过权限链。|
| 负责角色 | 安全负责人 + 产品负责人 |
| 关联源码 | `api_keys.py` L87~128 |
| 前置决策 | **RBAC-D6** |
| 阻塞级别 | 🟢 低 |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### APIKEY-D9：organization_all API Key 无 brand_id 请求？

| 字段 | 值 |
|---|---|
| 当前强制 | **RBAC-D1 未决前 fail-closed**（I-2 不变量）|
| RBAC-D1 签署后选项 | A) 仅组织级权限 / B) 按 D1 答案处理 / C) 不允许无品牌上下文 |
| 推荐 | **C) 不允许无品牌上下文**（organization_all 也必须显式 brand_id；"全部品牌"通过批量 scope 而非无上下文请求）|
| 负责角色 | 安全负责人 |
| 关联源码 | `api_key_service.py` L113~116 |
| 前置决策 | **RBAC-D1**（D1 签署后才能解除 fail-closed）|
| 阻塞级别 | 🟡 中等 |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

#### APIKEY-D10：创建者删除后 Key 行为？

| 字段 | 值 |
|---|---|
| 选项 | A) 自动 revoke / B) 保留 created_by=null（当前 FK SET NULL）/ C) 保留不变 |
| 推荐 | **A) 自动 revoke** |
| 推荐理由 | 创建者已删除 → Key 应自动失效。保留 Key 存在审计追踪断裂和权限泄漏风险。|
| 负责角色 | 产品 + 安全 |
| 关联源码 | ApiKey.created_by FK SET NULL |
| 前置决策 | APIKEY-D1 |
| 阻塞级别 | 🟡 中等 |
| 当前状态 | **PENDING** |
| 签署 | □ |

---

## 第三部分：技术设计批准（不等于实施授权）

> Phase 2.6 v7 技术设计（HEAD=b1bcaea）覆盖以下 7 项架构决策。每项需**技术负责人**确认"设计可行、无技术矛盾"。

| # | 技术设计 | Phase 2.6 v7 方案 | 设计依据 | 技术负责人确认 |
|---|---|---|---|---|
| T-1 | AuthContext per-brand 扩展 | `roles_by_brand` + `per_brand_permissions` + `auth_scope` 新增字段 | context.py 当前字段不足 | □ |
| T-2 | JWT per-brand 权限填充 | _build_jwt_context 内部 ResolvedUser.load() 后填充 per-brand | middleware.py + resolver.py L148-153 | □ |
| T-3 | declare_scope Depends | 新增函数，写入 ctx.auth_scope | FastAPI 依赖注入机制 | □ |
| T-4 | require_permission Scope 分支 | require_permission 内部按 ctx.auth_scope 分 5 类处理 | dependencies.py | □ |
| T-5 | Resource Guard 分离双检查 | 新增 require_resource_permission（DB 查资源 → 取品牌 → per_brand_permissions）| resource_guard.py 现有 require_resource_brand | □ |
| T-6 | Session 生命周期方案 B | Resolver 内部 SessionLocal + _role_permissions 独立 SessionLocal | session.py + resolver.py | □ |
| T-7 | API Key 创建者逐品牌校验 | create_key 逐 bid 执行 (a) 品牌 org 归属 (b) 创建者 membership (c) role_rank (d) permission_codes 子集 | api_keys.py + resolver.py L148-153 | □ |

| 技术设计批准签署 | 姓名 | 角色 | 日期 |
|---|---|---|---|
| 架构负责人 |  | Tech Lead |  |
| 安全负责人 |  | Security Lead |  |

---

## 第四部分：正式实施授权（需要全部前置条件满足）

> ⚠️ **本部分只有在以下 8 项全部满足时才能签署**：
> 1. 第一部分 10 项强制安全修复已三方签署同意
> 2. 第二部分 14 项业务决策已全部正式签署（PENDING → APPROVED）
> 3. 第三部分 7 项技术设计已双负责人确认
> 4. 安全负责人已完成独立代码复核（V-1~V-4 + KP-1~KP-2）
> 5. 架构负责人已确认设计一致性（无 Phase 2.5 残留虚构）
> 6. 项目负责人确认实施范围和禁止事项
> 7. 实施分支：新分支 `feature/rbac-p1-per-brand-auth`
> 8. 实施范围：backend/app/auth/** + backend/app/routers/api_keys.py

| 前置条件 | 状态 | 证据 |
|---|---|---|
| (1) 强制安全修复签署 | ❌ | 第一部分签署栏全部空白 |
| (2) 业务决策签署 | ❌ | 第二部分 14 项全部 PENDING |
| (3) 技术设计确认 | ❌ | 第三部分签署栏空白 |
| (4) 安全复核 | ❌ | 未执行 |
| (5) 架构一致性确认 | ❌ | 未执行 |
| (6) 实施范围确认 | ❌ | 未确认 |
| (7) 实施分支 | ⏸️ 待创建 | 规划为 `feature/rbac-p1-per-brand-auth` |
| (8) 实施范围 | ⏸️ 待确认 | 8 个文件（auth 目录 5 个 + api_keys.py + 路由 require_permission 调用点）|

| 正式实施授权签署 | 姓名 | 角色 | 日期 |
|---|---|---|---|
| 项目负责人 | 罗聪 | Project Lead |  |
| 架构负责人 |  | Tech Lead |  |
| 安全负责人 |  | Security Lead |  |
| 产品负责人 |  | Product Lead |  |
| 业务负责人 |  | Business Owner |  |

**实施授权当前状态**：**NOT_AUTHORIZED**（8 项前置条件全部未满足）

---

## 第五部分：测试执行授权（独立于代码实施授权）

> 本轮不执行测试。测试授权单独管理。

| 项 | 值 |
|---|---|
| 测试范围 | T1~T15（JWT）+ TAK-1~TAK-27（API Key）= 42 项（全部 NOT_RUN）|
| 测试环境 | 开发/隔离数据库（不连接生产）|
| 测试数据 | 需要前置：至少 2 组织 × 4 品牌 × 多种角色的 seed 数据 |
| 测试执行人 | 待指定（开发或 QA）|
| 测试审查人 | 安全负责人 |
| 破坏性测试 | **不允许**（任何测试不得修改生产数据或真实 Key）|

**测试执行授权当前状态**：**NOT_AUTHORIZED**

---

## 附录 A：强制安全不变量（不进入业务决策）

| 编号 | 不变量 | Phase 2.6 v7 修复方案 |
|---|---|---|
| I-1 | API Key 有效权限 ≤ 创建者目标品牌可授予权限 | V-3 role_rank + V-4 permission_codes 子集 + api_key_service.py L123 交集（三重保护）|
| I-2 | RBAC-D1 未决前禁止创建 organization_all Key | api_keys.py create_key fail-closed 403 |
| I-3 | JWT 品牌级请求必须按目标品牌检查权限 | require_permission BRAND scope 分支 + per_brand_permissions |
| I-4 | API Key restricted 类型必须校验创建者 org 归属 | V-1 create_key 加 _resolve_requester_org |

## 附录 B：V-3 权限子集数学证明（独立于 RBAC-D7）

```
对每个 scoped_brand_id = bid:

(1) role_rank(body.role) ≤ role_rank(creator_brand_role)     ← 等级比较
(2) body.permission_codes ⊆ _role_permissions(creator_role) ← 显式白名单
(3) Key_perms = body.permission_codes ∩ _role_permissions(body.role) ← api_key_service.py L123

∴ Key_perms ⊆ body.permission_codes ⊆ _role_permissions(creator_role)
∴ Key_perms ⊆ P_creator(bid)   ← 独立于 role_rank 等级包含假设（仅需步骤 2+3）
```

**安全结论**：即使 RBAC-D7 未签署（等级高≠权限集合大），步骤 (2) 白名单校验 + 步骤 (3) 交集校验**仍然独立有效**。RBAC-D7 签署后步骤 (1) 作为额外早期拒绝。

---

**— 文档结束 —**
