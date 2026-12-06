# Stage 17 / RBAC P1 / Phase 2 — Business Decision Register (v2)

**文档提交 HEAD**：`5dbe791872a40df06ad5bf112cfea7cae12a219c`
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`
**统一编号体系**：RBAC-D* = RBAC 核心规则 | APIKEY-D* = API Key 模型 | 单一权威编号来源

---

## 零、v1→v2 修订说明

| 问题 | v2 修复 |
|---|---|
| API Key 文档使用 AK-D1~D6 编号 | 统一为 APIKEY-D1~D8 |
| APIKEY-D1/D2 与 RBAC-D* 编号无关联说明 | 关联矩阵 |
| 登记册是唯一权威编号源，但之前六份文件引用不一致 | 每份文件必须引用登记册编号 |

---

## 统一决策清单（14 项）

### RBAC-D* 系列（8 项）

| 编号 | 问题 | 选项 | 影响范围 | 负责角色 | 签署 | 状态 | 关联设计 | 关联测试 |
|---|---|---|---|---|---|---|---|---|
| **RBAC-D1** | org_admin 是否天然继承组织下全部品牌权限？| A) 是（保持现状）B) 否（品牌权限单独授予）| 所有 org_admin 用户的品牌级操作 | 产品 + 安全 | 双签署 | **UNKNOWN** | PERM_INVENTORY §二 IH-1 | T3, T8 |
| **RBAC-D2** | TeamMember 角色如何作用于团队下品牌？| A) 自动传递（现状）B) Team 只组织成员，角色单独授予 | 所有 TeamMember 授权路径 | 产品 | 单签署 | **UNKNOWN** | IH-2 | T7, T8 |
| **RBAC-D3** | 同一品牌 UBP vs TeamMember 冲突时取哪个角色？| A) 取最高（现状）B) UBP 优先 C) 拒绝冲突 | 混合授权路径 | 产品 + 安全 | 双签署 | **UNKNOWN** | IH-3 | T7 |
| **RBAC-D4** | 跨组织的 TeamMember 是否允许？| A) 不允许 B) 允许 | Team 组织边界 | 产品 | 单签署 | **UNKNOWN** | IH-4 | — |
| **RBAC-D5** | 多组织用户的默认 org 选择？| A) 全局最高角色 org B) 登录时用户选 C) 请求头显式指定 | middleware.py L81 bug（next(iter) 不确定）| 产品 + 架构 | 双签署 | **UNKNOWN** | IH-5 | T3 |
| **RBAC-D6** | **api_key.manage 权限作用域**？| A) SYSTEM（仅 super_admin）B) ORGANIZATION（org_admin 管组织内）**C) BRAND**（brand_manager 管品牌内）| api_keys.py 路由修复方向 | **架构 + 安全 + 产品** | 双签署 | **UNKNOWN**（核心未决）| APIKEY_DESIGN §五, PERM_INVENTORY AK-1~3 | T6, TAK-1 |
| **RBAC-D7** | 权限码三层最终分类（SYSTEM/ORG/BRAND）| 见 PERM_INVENTORY §二 草案 | 全部权限码 | 架构 + 产品 | 双签署 | **UNKNOWN** | PERM_INVENTORY §二 | T15 |
| **RBAC-D8** | 无 brand_id 的品牌级资源请求？| A) fail-closed（推荐）B) 用默认品牌 C) 推断 | 所有 body 中无 brand_id 的路由 | 产品 + 安全 | 双签署 | **UNKNOWN** | 修复方案原则 | T11 |

### APIKEY-D* 系列（6 项）

| 编号 | 问题 | 选项 | 影响范围 | 负责角色 | 签署 | 状态 | 关联设计 | 关联测试 |
|---|---|---|---|---|---|---|---|---|
| **APIKEY-D1** | API Key 创建者降级后 Key 是否跟随收缩？| A) 是（需 creator_role_snapshot + 实时校验）B) 否（Key 是独立实体）| creator 权限绑定 | 产品 + 安全 | 双签署 | **UNKNOWN** | APIKEY_DESIGN U-2 | T13, TAK-6 |
| **APIKEY-D2** | 是否允许 System API Key（super_admin 特权）？| A) 需要 B) 不需要 | api_key_service.py L68~69 | 产品 + 架构 | 双签署 | **UNKNOWN** | APIKEY_DESIGN §四 | — |
| **APIKEY-D7** | 创建时是否验证创建者在目标 org 和目标品牌上的授权？| A) 是（viewer 不能创建 brand_manager Key）B) 否（Key 独立于创建者）| api_key_service.py L47~104 | 安全 + 产品 | 双签署 | **UNKNOWN**（当前代码**无校验**）| APIKEY_DESIGN U-1/U-7 | TAK-2, TAK-3 |
| **APIKEY-D8** | 是否需要 User API Key（跟随用户 membership）？| A) 需要 B) 不需要 | 需新字段 + middleware 集成 | 产品 + 架构 | 双签署 | **UNKNOWN** | APIKEY_DESIGN §四 | — |
| **APIKEY-D9** | organization_all API Key 无 brand_id 请求是否允许？| A) 拒绝（fail-closed）B) 仅组织级操作 C) 允许 | API Key 全局作用域 | 产品 + 安全 | 双签署 | **UNKNOWN** | APIKEY_DESIGN U-5 | TAK-5 |
| **APIKEY-D10** | API Key 创建者被删除后的 Key 行为？| A) 自动 revoke B) 保留但 created_by=null C) 保留不变 | SET NULL 当前行为 | 安全 | 单签署 | **UNKNOWN** | APIKEY_DESIGN U-3 | TAK-7 |

---

## 关联矩阵

| 决策 | 关联决策 | 说明 |
|---|---|---|
| **RBAC-D6** | APIKEY-D7, RBAC-D7 | api_key.manage 作用域依赖三层权限分类 + 创建者授权 |
| **RBAC-D1** | RBAC-D7 | org_admin 是否继承品牌权限依赖三层分类 |
| **RBAC-D8** | APIKEY-D9 | 无 brand_id fail-closed 同时影响 JWT 和 API Key |
| **APIKEY-D1** | APIKEY-D7 | 创建者是否被自动降级依赖创建者权限是否被校验 |
| **RBAC-D7** | RBAC-D1, RBAC-D6 | 三层分类是其他决策的基础 |

---

## 实施前置条件（按优先级）

| # | 决策 | 阻塞什么 |
|---|---|---|
| 🔴 **必须先明确** | **RBAC-D7**（三层权限分类）| 所有修复方案的前提 |
| 🔴 **必须先明确** | **RBAC-D6**（api_key.manage 作用域）| api_keys.py 路由修复方向 |
| 🔴 **必须先明确** | **RBAC-D1**（org_admin 继承规则）| Resolver 层修复方向 |
| 🟡 建议先明确 | **APIKEY-D7**（创建者权限校验）| 防止 Key 提权 |
| 🟡 建议先明确 | **RBAC-D8**（无 brand_id fail-closed）| JWT + API Key 通用安全 |

---

## 签署登记表

| 编号 | 问题 | 产品 | 安全 | 架构 | 项目 | 日期 | 文件 |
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
| APIKEY-D7 | | | | | | | |
| APIKEY-D8 | | — | | | | | |
| APIKEY-D9 | | | | — | | | |
| APIKEY-D10 | | | — | — | | | |

---

**状态**：全部 14 项 **BUSINESS_DECISION_REQUIRED**
**统一编号**：RBAC-D1~D8 + APIKEY-D1~D10（共 14 项）
**阻塞实施**：**RBAC-D7 + RBAC-D6 + RBAC-D1 三项必须明确**
