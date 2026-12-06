# Stage 17 / RBAC P1 / Phase 2 — Business Decision Register

**审查 HEAD**：`319615241cb33f961905653af0ec831e7060aab1`
**文档性质**：业务决策登记册（不替业务负责人决策）
**目的**：将所有无法由技术/审计/AI 自行确定的问题正式提交业务方审议

---

## 决策编号规则

| 前缀 | 领域 |
|---|---|
| RBAC-D | RBAC 核心授权规则 |
| APIKEY-D | API Key 模型 |
| ORG-D | 组织 / 团队层级 |
| BRAND-D | 品牌与组织关系 |
| SCOPE-D | 权限码作用域 |

---

## RBAC-D1：org_admin 是否天然继承组织下全部品牌权限

| 项 | 值 |
|---|---|
| **问题** | UserOrgMember(org_A, org_admin) 是否自动在 org_A 所有品牌上拥有全部品牌级权限码？ |
| **选项 A** | 是（保持当前 Resolver 行为：org_admin → 所有 brand_ids + 全量 org_admin 权限码） |
| **选项 B** | 否（org_admin 仅管组织层级权限；品牌权限需通过 UserBrandPermission 单独授予） |
| **当前代码事实** | Resolver.load() L79~95：org_admin 会把 org 下所有 brand 加入 accessible_brand_ids，但 permission_codes 是全局并集 |
| **修复后行为差异** | 若选 B：Resolver.permissions_by_brand[bid] 不会自动包含 org_admin 权限码；只有 UBP/TeamMember 才授予品牌级权限 |
| **影响范围** | 所有 org_admin 用户的品牌级操作（content, growth, knowledge, ai_tests 等）|
| **负责角色** | **产品负责人 + 安全负责人** |
| **当前状态** | **BUSINESS_DECISION_REQUIRED** |
| **签署要求** | 产品负责人 + 安全负责人 双签署 |

---

## RBAC-D2：TeamMember 角色如何作用于团队下品牌

| 项 | 值 |
|---|---|
| **问题** | TeamMember(team_X, role=R) 是否自动把 role=R 作用于 team 关联的所有品牌？ |
| **选项 A** | 是（保持当前 Resolver 行为：team → 关联 brands → 每个 brand 上 role=R）|
| **选项 B** | 否（Team 只组织成员，角色单独通过 UBP 授予）|
| **当前代码事实** | Resolver.load() L96~109：TeamMember 把 team.brands 逐个加入 brand_roles |
| **影响范围** | 所有 TeamMember 授权的用户 |
| **负责角色** | **产品负责人** |
| **当前状态** | **BUSINESS_DECISION_REQUIRED** |
| **签署要求** | 产品负责人签署 |

---

## RBAC-D3：UserBrandPermission 与 TeamMember 冲突时的优先级

| 项 | 值 |
|---|---|
| **问题** | 同一品牌 brand_X 上，UBP(user_1, brand_X, brand_manager) 与 TeamMember(team_X, viewer) 同时存在时，取哪个角色？ |
| **选项 A** | 取最高优先级（当前实现：brand_manager > viewer）|
| **选项 B** | UserBrandPermission 优先（显式授权高于隐式团队授权）|
| **选项 C** | 拒绝冲突（创建时检测，禁止同时存在）|
| **当前代码事实** | Resolver._set_brand_role() 用 max(role_rank(existing), role_rank(new)) → 取最高 |
| **影响范围** | 混合授权路径的用户 |
| **负责角色** | **产品负责人 + 安全负责人** |
| **当前状态** | **BUSINESS_DECISION_REQUIRED** |

---

## RBAC-D4：跨组织的 TeamMember 是否允许

| 项 | 值 |
|---|---|
| **问题** | Team 是否可以关联不同 org 的品牌？即 Team 本身是否可以跨组织？ |
| **选项 A** | 不允许（Team 绑定 org，所有 team member 只看到 org 内品牌）|
| **选项 B** | 允许（Team 可跨 org 关联品牌，成员可跨 org 看到授权的品牌）|
| **当前代码事实** | 模型中 Team 可能有 org_id 外键；需要确认是否 unique constraint 阻止跨 org |
| **当前状态** | **BUSINESS_DECISION_REQUIRED** |

---

## RBAC-D5：多组织用户的默认组织选择

| 项 | 值 |
|---|---|
| **问题** | 用户同时属于 org_A 和 org_B（UOM × 2）时，JWT 中 org_id 是哪个？|
| **选项 A** | 全局最高角色所在的 org（当前 middleware.py L81: `next(iter(resolved.org_roles))` 不保证顺序）|
| **选项 B** | 登录时用户选择默认 org |
| **选项 C** | 请求头显式指定 org_id |
| **当前代码事实** | `next(iter(resolved.org_roles))` — **不保证顺序**（dict 在 Python 3.7+ 按插入顺序，但 ResolvedUser.org_roles 的构造顺序取决于 membership 查询顺序）|
| **严重度** | **P1** — 可能导致 ctx.org_id 不确定 |
| **当前状态** | **BUSINESS_DECISION_REQUIRED** |

---

## RBAC-D6：api_key.manage 权限作用域

| 项 | 值 |
|---|---|
| **问题** | api_key.manage 是系统级、组织级还是品牌级权限？|
| **选项 A** | **SYSTEM** — 仅 super_admin 可管理所有 API Key |
| **选项 B** | **ORGANIZATION** — org_admin 可管理组织内全部 API Key（推荐）|
| **选项 C** | **BRAND** — brand_manager 只能管理品牌作用域内的 API Key |
| **当前代码事实** | api_keys.py `require_permission("api_key.manage")` — 无 brand_id，无 org_id 路由参数 |
| **业务影响** | 决定 api_keys.py 路由如何修复（是否需要加 org_id / brand_id 路由参数）|
| **负责角色** | **架构师 + 安全负责人 + 产品负责人** |
| **当前状态** | **BUSINESS_DECISION_REQUIRED** |
| **签署要求** | 架构师 + 安全负责人 双签署 |

---

## RBAC-D7：系统级权限 vs 品牌级权限的明确分类

| 项 | 值 |
|---|---|
| **问题** | 每个权限码最终属于哪个层级？影响修复方案中"无 brand_id 路由是否允许"|
| **当前代码事实** | 所有权限码目前都走全局 permission_codes，无层级区分 |
| **三层分类草案** | 见 PERMISSION_SCOPE_INVENTORY.md §二 |
| **需要确认的核心权限码** | api_key.manage, brand.create, org.view/edit, team.view/edit |
| **当前状态** | **BUSINESS_DECISION_REQUIRED** |
| **负责角色** | **架构师 + 产品负责人** |

---

## RBAC-D8：无 brand_id 的品牌级资源请求如何处理

| 项 | 值 |
|---|---|
| **问题** | POST /content/assets/generate body 未指定 brand_id 时，是否应该允许？ |
| **选项 A** | **fail-closed** — 品牌级权限 + 无 brand_id → 一律拒绝（推荐）|
| **选项 B** | 使用用户默认品牌（第一个可访问 brand）|
| **选项 C** | 按请求中隐含上下文推断 |
| **修复后默认** | 方案二天然 fail-closed（无 brand_id 解析 → require_permission 拒绝品牌级权限）|
| **当前状态** | **BUSINESS_DECISION_REQUIRED** |

---

## APIKEY-D1：API Key 创建者降级后 Key 是否跟随收缩

| 项 | 值 |
|---|---|
| **问题** | user_1 创建 API Key 后从 brand_manager 降级为 viewer，Key 的权限是否应该自动收缩？|
| **选项 A** | 是（Key 跟随创建者实时权限变化，每次请求重新计算交集）|
| **选项 B** | 否（Key 是独立实体，创建者只管理生命周期）|
| **模型字段支持** | 现有 ApiKey 模型**不支持**自动收缩（无 user_id FK）|
| **修改模型？** | 若选 A：需要在 ApiKey 增加 creator_role_snapshot 字段 + middleware 实时校验 |
| **当前状态** | **BUSINESS_DECISION_REQUIRED** |

---

## APIKEY-D2：是否需要 System API Key

| 项 | 值 |
|---|---|
| **问题** | 是否需要允许 role_code=super_admin 的 System API Key（CI/CD 自动化）？|
| **选项 A** | 需要（支持 CI/CD / Worker 自动化场景）|
| **选项 B** | 不需要（只用 User JWT + 有限权限 API Key）|
| **当前模型** | role_code 服务层强制 ≠ super_admin |
| **当前状态** | **BUSINESS_DECISION_REQUIRED** |

---

## 决策状态汇总

| 编号 | 问题 | 负责角色 | 状态 | 签署要求 |
|---|---|---|---|---|
| **RBAC-D1** | org_admin 继承品牌权限 | 产品 + 安全 | **UNKNOWN** | 双签署 |
| **RBAC-D2** | Team 角色作用范围 | 产品 | **UNKNOWN** | 单签署 |
| **RBAC-D3** | UBP vs TeamMember 冲突 | 产品 + 安全 | **UNKNOWN** | 双签署 |
| **RBAC-D4** | 跨 org Team | 产品 | **UNKNOWN** | 单签署 |
| **RBAC-D5** | 多 org 默认 org 选择 | 产品 + 架构 | **UNKNOWN** | 双签署 |
| **RBAC-D6** | api_key.manage 作用域 | 架构 + 安全 + 产品 | **UNKNOWN** | 双签署 |
| **RBAC-D7** | 权限码层级分类 | 架构 + 产品 | **UNKNOWN** | 双签署 |
| **RBAC-D8** | 无 brand_id fail-closed | 产品 + 安全 | **UNKNOWN** | 双签署 |
| **APIKEY-D1** | Key 跟随创建者降级 | 产品 + 安全 | **UNKNOWN** | 双签署 |
| **APIKEY-D2** | 是否需要 System API Key | 产品 + 架构 | **UNKNOWN** | 双签署 |

---

## 决策签署登记表

| 编号 | 问题 | 产品负责人 | 安全负责人 | 架构负责人 | 项目负责人 | 日期 | 签署文件 |
|---|---|---|---|---|---|---|---|
| RBAC-D1 | | | | — | | | |
| RBAC-D2 | | | — | — | | | |
| RBAC-D3 | | | | — | | | |
| RBAC-D4 | | | — | — | | | |
| RBAC-D5 | | — | | | | | |
| RBAC-D6 | | | | | | | |
| RBAC-D7 | | | — | | | | |
| RBAC-D8 | | | | — | | | |
| APIKEY-D1 | | | | | | | |
| APIKEY-D2 | | — | | | | | |

**状态**：所有 10 项均为 **BUSINESS_DECISION_REQUIRED**
**修复实施前置条件**：**至少 RBAC-D1, RBAC-D6, RBAC-D7 三项必须明确**（这三项决定核心架构方向）
