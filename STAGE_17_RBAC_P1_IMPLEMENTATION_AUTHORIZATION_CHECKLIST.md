# Stage 17 / RBAC P1 — Implementation Authorization Checklist

**清单编号**：RBAC-P1-AUTH-001
**发布日期**：2026-12-06
**适用基线**：HEAD = b1bcaea
**文档版本**：v1

---

## 清单目的

本清单为 RBAC P1 跨品牌权限隔离修复（AuthContext per-brand + JWT per-brand + API Key create_key V-1~V-4）的**正式实施授权签署**提供逐项依据。

**不包含**：P0-A.3 System Identity、生产部署、Alembic migration、生产数据库变更、密钥生成。

---

## 第一部分：强制安全修复 — 不需业务签署

> 以下修复是 Phase 2 静态代码分析确认的**明确安全底线缺陷**，不依赖业务决策即可实施。产品负责人和项目负责人只需确认"同意修复"即可，不需要选择业务选项。

| # | 漏洞 | 源码位置 | 修复范围 | 风险说明 | 同意修复 ✓ |
|---|---|---|---|---|---|
| 🔴 **V-1** | create_key restricted 类型缺少目标组织归属校验 | `api_keys.py` L87~128（vs revoke_key L154 已调用）| api_keys.py 加 `_resolve_requester_org(ctx, body.org_id)` | viewer 可在无 org 归属的情况下创建 brand_manager Key | □ |
| 🔴 **V-2** | create_key 缺少品牌归属 + 创建者品牌权限校验 | `api_keys.py` L87~128 | 逐品牌：`brand.org_id == body.org_id` + `ResolvedUser.brand_role(bid) != None` | viewer 理论上可给自己无 membership 的品牌创建 Key | □ |
| 🔴 **V-3** | create_key 无角色上限校验 | `api_keys.py` L87~128 | `role_rank(body.role) ≤ role_rank(creator_brand_role)` | 创建者可创建高于自身品牌角色的 Key | □ |
| 🔴 **V-4** | create_key 无 permission_codes 显式子集校验 | `api_keys.py` L107~112 | `body.permission_codes ⊆ creator_brand_perms` | 创建者可授权自己不拥有的权限码 | □ |
| 🔴 **KP-1** | JWT permission_codes = 全局并集（跨品牌泄漏）| `resolver.py` L122~131 | middleware + require_permission 改为 per-brand | 单品牌 viewer 可继承另一品牌 manager 权限码 | □ |
| 🔴 **KP-2** | require_permission 无目标品牌意识 | `dependencies.py` L112~135 | AuthContext 加 `per_brand_permissions` + `declare_scope` Depends | 所有品牌级请求都用全局权限并集 | □ |
| 🟡 **架构** | AuthContext 缺少 per-brand 数据 | `context.py` | 新增 `roles_by_brand` + `per_brand_permissions` + `auth_scope` 字段 | 修复 KP-1/KP-2 的前置条件 | □ |
| 🟡 **架构** | require_permission 无 brand_id 时回退全局权限 | `dependencies.py` L175-180 | BRAND/RESOURCE_BRAND scope → fail-closed 403 | Phase 2.5 残留设计缺陷 | □ |
| 🟡 **架构** | 新增 declare_scope Depends | `dependencies.py` | 每个受保护路由显式声明 Scope | Scope 强制化前置条件 | □ |
| 🟡 **架构** | Resource Guard 只检查品牌访问资格，不检查品牌操作权限 | `resource_guard.py` + 新增 | require_resource_permission 分离双检查 | user 可访问但不可操作的品牌资源被错误授权 | □ |

### 强制安全修复确认

| 签署 | 姓名 | 角色 | 日期 |
|---|---|---|---|
| 项目负责人（罗聪） |  |  |  |
| 架构负责人 |  |  |  |
| 安全负责人 |  |  |  |

---

## 第二部分：必须签署的业务决策

> 以下 14 项决策**阻塞实施**。每项必须由指定角色书面签署明确选项，才能进入编码。

### RBAC-D* 系列（8 项）

---

#### RBAC-D1：org_admin 是否天然继承组织下全部品牌权限？

**选项**：
- A) 是 — org_admin 自动获得组织下所有品牌的最高权限（隐式继承）
- B) 否 — org_admin 只获得组织管理权限，品牌权限必须显式分配
- C) 混合 — org_admin 有组织下品牌管理入口，但不继承每个品牌的具体操作权限

**影响范围**：所有 org_admin 用户的品牌级操作；RBAC-D2、RBAC-D3 的前置条件
**关联源码**：`resolver.py` L79~95（当前 brand_roles 聚合逻辑：所有 membership 取最高）
**关联漏洞**：KP-1（如果 org_admin 继承全部品牌权限，KP-1 影响范围扩大）
**阻塞级别**：🔴 **核心**（阻塞 RBAC-D7 三层分类）

| 签署 | 选择 A / B / C | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 产品负责人 |  |  |  |  |
| 安全负责人 |  |  |  |  |
| 项目负责人 |  |  |  |  |

---

#### RBAC-D2：TeamMember 角色是否自动传递到 team 下全部品牌？

**选项**：
- A) 是 — TeamMember.role_code 自动作用于 team.brand_ids 每个品牌
- B) 否 — TeamMember 只表示团队身份，品牌权限需额外 UBP 分配
- C) 可配置 — Team 可设置 "auto_propagate_roles" 开关

**关联源码**：`resolver.py` L96~109（当前 brand_roles 聚合：UBP + TeamMember 合并取最高）

| 签署 | 选择 A / B / C | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 产品负责人 |  |  |  |  |

---

#### RBAC-D3：同一品牌 UBP vs TeamMember 冲突时角色优先级？

**选项**：
- A) 取最高等级（当前行为）
- B) UBP 优先（显式覆盖团队角色）
- C) 拒绝冲突（返回 400 并要求管理员澄清）

**关联源码**：`resolver._set_brand_role()`（当前取最高等级）

| 签署 | 选择 A / B / C | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 产品负责人 |  |  |  |  |

---

#### RBAC-D4：Team 是否允许跨组织关联品牌？

**选项**：
- A) 不允许 — Team.org_id 必须等于 Team.brand.org_id
- B) 允许 — Team 可跨组织，品牌归属由 brand.org_id 独立决定

**关联源码**：Team.org_id 字段；创建 Team 时 org_id 与 brand_id 关系校验

| 签署 | 选择 A / B | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 产品负责人 |  |  |  |  |

---

#### RBAC-D5：多组织用户默认 org 选择规则？

**选项**：
- A) 全局最高角色所在 org（当前 `next(iter(resolved.org_roles), None)` 隐含此行为但不确定）
- B) 用户登录时显式选择
- C) 请求头显式指定 `X-Target-Org-Id`
- D) 不设默认 — 组织级请求必须显式指定 target_org_id

**关联源码**：`middleware.py` L81 `ctx.org_id = next(iter(resolved.org_roles), None)`（**此行为不确定，存在潜在 bug**）
**阻塞级别**：🟡 中等（与 RBAC-D7 独立但影响 ORG scope 实现）

| 签署 | 选择 A / B / C / D | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 产品负责人 |  |  |  |  |
| 安全负责人 |  |  |  |  |

---

#### RBAC-D6：api_key.manage 权限作用域？（🔴 核心）

**选项**：
- A) SYSTEM — 只有 super_admin 可管理 API Key
- B) ORGANIZATION — org_admin 可管理组织内所有 Key，super_admin 全局管理
- C) BRAND — brand_manager 只能管理自己品牌的 Key（组织内其他品牌的 Key 不可见）
- D) 分层 — super_admin 全局 / org_admin 组织内 / brand_manager 品牌内（完整三层）

**影响范围**：`api_keys.py` 路由权限 + RBAC-D7 三层分类 + create_key 创建者校验 V-2 的边界
**关联源码**：`api_keys.py` L85~149（当前 require_permission("api_key.manage") 使用全局权限码）
**阻塞级别**：🔴 **核心**（阻塞 api_keys.py 路由修复方向）

| 签署 | 选择 A / B / C / D | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 产品负责人 |  |  |  |  |
| 安全负责人 |  |  |  |  |
| 架构负责人 |  |  |  |  |

---

#### RBAC-D7：权限码三层最终分类？（🔴 最核心）

**问题说明**：当前 RolePermission 表没有 scope 字段。需要明确：

**选项（权限码按 Scope 归类）**：
- **SYSTEM 层**（仅 super_admin / platform_admin）：audit_log.view, audit_log.export, platform.user.manage, platform.role.manage, platform.config.view, api_key.system.manage（如果 RBAC-D6=A）
- **ORGANIZATION 层**（org_admin / platform_admin）：org.view, org.edit, org.member.manage, org.team.manage, api_key.org.manage（如果 RBAC-D6=B 或 D）
- **BRAND 层**（brand_manager 及以下）：brand.view, brand.edit, content.view, content.edit, content.publish, authority.view, authority.edit, growth.run, growth.view, knowledge.view, knowledge.edit, website_audit.run, website_audit.view, api_key.brand.manage（如果 RBAC-D6=C 或 D）
- **跨层规则**：brand_manager 是否自动获得组织级只读权限？org_admin 是否自动获得组织内品牌的管理权限（RBAC-D1 答案）？

**影响范围**：**所有权限码的最终 scope 定义**；RolePermission 表是否需要 scope 字段；create_key 创建者校验 V-3 的等级比较是否有效
**关联源码**：`RolePermission` 模型；`resolver.py` L122~131（permission_codes 聚合）
**阻塞级别**：🔴 **最核心**（所有其他决策的前提）

| 签署 | 确认以上分类或提出修改 | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 产品负责人 |  |  |  |  |
| 架构负责人 |  |  |  |  |
| 安全负责人 |  |  |  |  |

---

#### RBAC-D8：无 brand_id 的品牌级请求 fail-closed？

**选项**：
- A) fail-closed — 直接拒绝 403（Phase 2.6 v7 设计已选定）
- B) 默认品牌 — 使用用户"主品牌"（需要定义主品牌逻辑）
- C) 推断 — 根据用户 membership 推断唯一品牌（不明确时 fail-closed）

**关联源码**：`dependencies.py` require_permission（无 brand_id 处理分支）
**阻塞级别**：🔴 高（Phase 2.6 v7 已按 A 设计；业务签署确认）

| 签署 | 选择 A / B / C | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 安全负责人 |  |  |  |  |

---

### APIKEY-D* 系列（6 项）

---

#### APIKEY-D1：创建者降级后 Key 权限是否跟随收缩？

**选项**：
- A) 是 — 需要 `ApiKey.creator_role_snapshot` 字段存储创建时角色；创建者降级时 Key 权限自动收缩到 `min(current_creator_perms, snapshot_perms)`
- B) 否 — API Key 是独立实体，权限不随创建者变化；创建者降级后需要**手动 revoke 再重新创建**
- C) 可选 — `ApiKey.mode` 字段：frozen（锁定创建时权限）/ dynamic（跟随创建者）

**关联源码**：`api_key_service.py` L127~137（当前 ApiKey 无 creator_role_snapshot）
**阻塞级别**：🟡 中等（不阻塞强制安全修复，影响长期安全）

| 签署 | 选择 A / B / C | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 产品负责人 |  |  |  |  |
| 安全负责人 |  |  |  |  |

---

#### APIKEY-D2：是否允许 role_code=super_admin 的 System API Key？

**选项**：
- A) 需要 — CI/CD Pipeline 使用；需独立审计机制
- B) 不需要 — super_admin 只能通过 JWT + MFA；CI/CD 用专用 secret 注入机制

**关联源码**：`api_key_service.py` L68~69（当前 create_key 拒绝 super_admin）

| 签署 | 选择 A / B | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 安全负责人 |  |  |  |  |

---

#### APIKEY-D4：空白 permission_codes 语义？

**当前行为**：api_key_service.py L122 中 `if record.permission_codes:` 把 `None` 和 `[]` 都视为 falsy → 取 `_role_permissions(body.role_code)` 全部权限

**选项**：
- A) 保持当前 — None 和 [] 都取角色全部权限（简单清晰）
- B) 严格区分 — None = 取角色全部权限；[] = 空权限（拒绝创建或只读）
- C) 警告 — 创建时 permission_codes=[] 返回 warning 但仍取角色全部权限

**关联源码**：`api_key_service.py` L95 + L122
**阻塞级别**：🟢 低（语义模糊但不是安全漏洞）

| 签署 | 选择 A / B / C | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 产品负责人 |  |  |  |  |

---

#### APIKEY-D7（重定义）：是否允许独立"委托授权"机制？

> **注意**：V-1~V-4 强制基础校验**无条件执行**，不依赖此项决策。此项仅讨论"创建者无权创建时，是否有特殊机制放行"。

**选项**：
- A) 不允许 — 严格逐品牌校验，创建者权限不足一律拒绝（**推荐**）
- B) 允许但需独立审计 — 创建者签署书面委托书 + Key 带委托审计记录 + 每次使用有委托者签名日志

**关联源码**：`api_keys.py` L87~128（V-1~V-4 校验逻辑）
**阻塞级别**：🟢 低（基础校验 I-1 已强制执行）

| 签署 | 选择 A / B | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 安全负责人 |  |  |  |  |
| 产品负责人 |  |  |  |  |

---

#### APIKEY-D9：organization_all API Key 无 brand_id 请求？

**当前状态**：RBAC-D1 未决 → fail-closed 禁止创建（I-2 强制不变量）

**RBAC-D1 签署后选择**：
- A) 仅允许组织级权限操作（如 org.member.manage），品牌级操作仍需显式 brand_id
- B) 允许（前提：RBAC-D1 确认 org_admin 继承所有品牌权限）
- C) 不允许无品牌上下文的任何请求

**关联源码**：`api_key_service.py` L113~116（当前 _resolve_brand_scope 处理 organization_all）

| 签署 | 选择 A / B / C | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 安全负责人 |  |  |  |  |

---

#### APIKEY-D10：创建者删除后 Key 行为？

**选项**：
- A) 自动 revoke — 在用户删除 Hook 中查找 created_by=user_id 的 Key 并 revoke
- B) 保留 created_by=null（当前 FK SET NULL 行为）— 运营手动处理
- C) 保留不变 — Key 独立实体，与创建者解耦

**关联源码**：ApiKey.created_by FK SET NULL

| 签署 | 选择 A / B / C | 姓名 | 角色 | 日期 |
|---|---|---|---|---|
| 产品负责人 |  |  |  |  |
| 安全负责人 |  |  |  |  |

---

## 第三部分：实施授权正式批准

> 以下签署表示：
> 1. 同意第一部分列出的 10 项强制安全修复。
> 2. 第二部分的 14 项业务决策已全部明确选择。
> 3. 授权开发团队按 Phase 2.6 v7 设计规格实施代码修改。
> 4. 授权执行 42 项 NOT_RUN 回归测试。
> 5. 本授权**不包含**：P0-A.3 System Identity、生产部署、Alembic migration、生产数据库变更、生产密钥生成。

| 签署 | 姓名 | 角色 | 日期 |
|---|---|---|---|
| 项目负责人 | 罗聪 | Project Lead |  |
| 架构负责人 |  | Tech Lead |  |
| 安全负责人 |  | Security Lead |  |
| 产品负责人 |  | Product Lead |  |
| 业务负责人（品牌业务线） |  | Business Owner |  |

---

## 第四部分：阻塞链与前置条件汇总

```
实施授权（本清单所有签署完成）
  │
  ├─ 强制安全修复（第一部分，独立签署）
  │     ├─ V-1 create_key org 归属校验
  │     ├─ V-2 create_key 品牌归属 + 权限
  │     ├─ V-3 create_key 角色上限
  │     ├─ V-4 create_key permission_codes 交集
  │     ├─ KP-1 JWT per-brand
  │     ├─ KP-2 require_permission per-brand
  │     └─ AuthContext + declare_scope + Resource Guard 架构
  │
  └─ 业务决策（第二部分，全部签署）
        ├─ 🔴 RBAC-D7 三层权限分类（最核心，所有决策前提）
        ├─ 🔴 RBAC-D6 api_key.manage 作用域
        ├─ 🔴 RBAC-D1 org_admin 继承
        ├─ 🔴 RBAC-D8 fail-closed
        ├─ RBAC-D2 TeamMember 传递
        ├─ RBAC-D3 角色冲突优先级
        ├─ RBAC-D4 Team 跨组织
        ├─ RBAC-D5 多组织 org 选择
        ├─ APIKEY-D1/D2/D4/D7/D9/D10（6 项）
        └─ 42 项回归测试（NOT_RUN）执行
```

---

## 附录 A：关联文档索引

| 文档 | HEAD | 用途 |
|---|---|---|
| [RBAC P1 Phase 2.6 Remediation Design](https://github.com/bartluo/Brand-AI-Growth-Engine) | b1bcaea | 技术设计规格（实施依据）|
| [RBAC P1 Phase 2 Business Decision Register](https://github.com/bartluo/Brand-AI-Growth-Engine) | b1bcaea | 本清单业务决策唯一权威编号源 |
| [RBAC Cross-Brand Isolation Investigation](https://github.com/bartluo/Brand-AI-Growth-Engine) | 3196152 | 漏洞调查报告 |
| [Post-Commit Audit Round 1](https://github.com/bartluo/Brand-AI-Growth-Engine) | 7b5a91e | 253 文件变更审计 |

---

## 附录 B：术语对照

| 术语 | 全称 | 说明 |
|---|---|---|
| JWT | JSON Web Token | 用户登录签发的令牌 |
| API Key | Application Programming Interface Key | API 访问密钥，独立于用户 |
| Org / Organization | — | 组织（租户）|
| Brand | — | 品牌（业务资源归属单位）|
| Resolver | `auth/resolver.py` | 用户身份解析器 |
| RolePermission | — | 角色-权限码关联表 |
| UBP | UserBrandPermission | 用户品牌权限记录（只有 role_code）|
| V-1~V-4 | create_key 4 项漏洞 | 创建者校验缺失 |
| KP-1~KP-2 | JWT 2 项漏洞 | 跨品牌权限聚合 |

---

**— 文档结束 —**
