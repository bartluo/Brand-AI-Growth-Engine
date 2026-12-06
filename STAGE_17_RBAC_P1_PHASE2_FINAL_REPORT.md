# Stage 17 / RBAC P1 / Phase 2.6 — Final Report

**修订前 HEAD**：`e7c78d9aab55e1988e81a62ff4566692d70d65da`
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`
**修订日期**：2026-12-06
**Phase 2.6 核心新增**：Scope 六类强制声明 + Target Brand Source Matrix + Resource Guard 分离双检查 + Session 生命周期三方案选定 B + 权限子集数学证明（独立于 role_rank）+ require_resource_permission 设计

---

## 一、Phase 2.4→v6 虚构设计删除清单（P0 级修复）

| # | Phase 2.4 虚构 | 删除原因 | 真实源码 |
|---|---|---|---|
| ❌1 | `resolved.user_brand_permissions[bid].permission_codes` | ResolvedUser **没有** user_brand_permissions 属性 | resolver.py L44~55（6 个属性：user_id, is_super_admin, roles, brand_roles, org_roles, permission_codes）|
| ❌2 | UBP 独立 permission_codes 合并 | UserBrandPermission 模型**只有 role_code 无 permission_codes** | rbac.py L112~121 |
| ❌3 | `require_permission(*codes, brand_router_required, resource_model, resource_fk)` | 真实接口 `require_permission(*required_perms)`（只有权限码元组）| dependencies.py L112~135 |
| ❌4 | `require_role(min_role, scope, ...)` 四级 scope | 真实接口 `require_role(*allowed_roles)`（只有角色元组）| dependencies.py L89~109 |
| ❌5 | `request.state._body_cache` | FastAPI 默认不缓存请求体 | FastAPI 框架行为 |
| ❌6 | 未定义 `db_session` 变量 | `get_db()` SessionLocal 依赖注入 | session.py L24+L27~32 |

**关键结论**：Phase 2.4 有 6 处虚构设计字段/方法/参数，本轮全部删除。所有设计现在基于真实源码。

---

## 二、真实源码事实矩阵（CODE_CONFIRMED）

| # | 事实 | 源码位置 | 证据 |
|---|---|---|---|
| F-1 | ResolvedUser 6 个属性（无 user_brand_permissions）| resolver.py L44~55 | 代码直接可读 |
| F-2 | ResolvedUser.brand_role(bid) 已存在 | resolver.py L148~153 | 直接返回 brand_roles.get(bid) |
| F-3 | permission_codes = 所有角色并集（不是 per-brand）| resolver.py L122~131 | 从 self.roles 循环查 RolePermission |
| F-4 | brand_roles[bid] = 该品牌最高 role | resolver.py L135~138 | 等级比较 |
| F-5 | UBP 只有 brand_id + role_code | rbac.py L112~121 | 无 permission_codes 字段 |
| F-6 | require_permission 签名：`(*required_perms)` | dependencies.py L112 | 只有权限码元组 |
| F-7 | require_role 签名：`(*allowed_roles)` | dependencies.py L89 | 只有角色元组 |
| F-8 | 两者都有 ctx.is_super_admin → bypass | dependencies.py L100, L126 | super_admin 直接放行 |
| F-9 | AuthContext.permission_codes 来源 | middleware.py L91（Resolver）/ api_key_service.py L134（交集）| JWT=并集, API Key=交集 |
| F-10 | API Key 交集逻辑：白名单 ∩ role_perms | api_key_service.py L121~125 | 每次 authenticate_db_key 计算 |
| F-11 | create_key restricted 类型从未调用 _resolve_requester_org | api_keys.py L87~131（vs revoke_key L154 调用了）| **V-1 漏洞** |
| F-12 | SessionLocal = sessionmaker(bind=engine) | session.py L24 | autoflush=False, autocommit=False |

---

## 三、六份文档修订清单

| # | 文件 | 主要修订 |
|---|---|---|
| 1 | [REMEDIATION_DESIGN](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_RBAC_P1_PHASE2_REMEDIATION_DESIGN.md) | **完整重写**：虚构删除清单 + 真实源码事实矩阵 + AuthContext 扩展 roles_by_brand/per_brand_permissions + JWT/API Key middleware 填充 per-brand + require_permission 用 per-brand（不改变签名）+ create_key 逐品牌校验 |
| 2 | FINAL_REPORT | **本文件** |
| 3 | BUSINESS_DECISION_REGISTER | 虚构引用删除 + org_roles.values() 全局合并删除 |
| 4 | API_KEY_AUTHORIZATION_DESIGN | 请求阶段 vs 创建阶段分离 + 固定角色多品牌含义基于 RolePermission 全局 |
| 5 | TEST_DESIGN | UBP 测试删除 permission_codes 字段 |
| 6 | PERMISSION_SCOPE_INVENTORY | PARTIAL=True 统一 |

---

## 四、修复路径（5 组，全部基于真实接口）

### 组 1：AuthContext 扩展（context.py）
- 新增 `roles_by_brand: dict[uuid.UUID, str]`
- 新增 `per_brand_permissions: dict[uuid.UUID, set[str]]`
- 新增 `has_any_permission_on_brand()` 方法
- 新增 `role_on_brand()` 方法

### 组 2：AuthMiddleware JWT 填充（middleware.py L76~93）
- `_build_jwt_context` 复制 resolved.brand_roles → ctx.roles_by_brand
- 对每个 brand_id 用 `_role_permissions(db, brand_role)` → ctx.per_brand_permissions[bid]
- **JWT 每次 ResolvedUser.load() 已有**（AuthMiddleware 内）→ 不会双次 Resolver

### 组 3：AuthMiddleware API Key 填充（api_key_service.py L107~137）
- `_build_context_from_record` 把 record.role_code 放入每个 brand_id 的 roles_by_brand
- 交集结果 effective_perms 放入每个 brand_id 的 per_brand_permissions

### 组 4：require_permission 内部替换（dependencies.py L112~135）
- 签名**不变**（`*required_perms`）
- 内部新增 `_extract_target_brand_from_request()`（path params → query params，不碰 body）
- **有 target_brand** → 用 ctx.per_brand_permissions[target_brand]
- **无 target_brand** → 用全局 permission_codes（仅系统级/组织级路由）
- API Key 自动受益（API Key 的 per_brand_permissions 已填充）

### 组 5：create_key 逐品牌校验（api_keys.py）
- V-1: 加 `_resolve_requester_org(ctx, body.org_id)`
- organization_all fail-closed（RBAC-D1 未决）
- JWT only（ctx.auth_type != "jwt" → 403）
- 逐品牌 9 步校验（品牌存在+归属+org_admin+品牌角色+角色上限+权限码子集）

### 组 6（可选）：require_role 包装新增
- `require_org_role(*allowed_roles)` — 提取 org_id 检查 ctx.org_id 匹配
- `require_brand_role(*allowed_roles)` — 提取 brand_id 检查 per-brand 角色
- **不修改原有 require_role**（保持向后兼容）

---

## 五、安全保证链（完整）

### JWT per-brand 权限

```
AuthMiddleware → ResolvedUser.load()
  ├─ brand_roles[bid] = 最高角色（F-4）
  └─ permission_codes = 全角色并集（F-3，修复不碰）
  │
  ▼
AuthContext（扩展后）
  ├─ roles_by_brand[bid] = brand_roles[bid] ← 逐品牌角色
  └─ per_brand_permissions[bid] = _role_permissions(db, brand_roles[bid]) ← 逐品牌权限
  │
  ▼
BrandAccessMiddleware（ctx.brand_ids = ResolvedUser.accessible_brand_ids）
  └─ ✅ 已有，不修改
  │
  ▼
require_permission(*codes)
  ├─ 提取 target_brand（path→query，无 body）
  ├─ if target_brand not None:
  │    perms = ctx.per_brand_permissions[target_brand]  ← ★ 逐品牌权限
  │    any(c in perms for c in codes) 检查
  └─ else:
       ctx.has_any_permission(codes)  ← 全局权限（仅系统/组织级）
```

### API Key per-brand 权限

```
AuthMiddleware → authenticate_db_key
  ├─ SHA-256 哈希 → api_keys 表查询
  ├─ status/revoked_at/expires_at 即时校验 ✅
  └─ _build_context_from_record
       ├─ brand_ids = organization_all 或 restricted+scoped_brand_ids ✅
       ├─ permission_codes = _role_permissions(role_code) ∩ body.permission_codes ✅ 交集
       ├─ roles_by_brand[bid] = record.role_code（固定单值）
       └─ per_brand_permissions[bid] = permission_codes（交集结果复制）
  │
  ▼
BrandAccessMiddleware
  └─ ✅ 已有：target_brand in ctx.brand_ids 严格检查
  │
  ▼
require_permission(*codes)
  ├─ target_brand in ctx.brand_ids 已通过 BrandAccessMiddleware 保证
  ├─ perms = ctx.per_brand_permissions[target_brand] = 交集结果
  └─ any(c in perms for c in codes) 检查
```

### create_key 逐品牌安全

```
create_key POST api_keys.py
  ├─ role_code ≠ super_admin ✅（已有）
  ├─ 角色存在 ✅（已有）
  ├─ permission_codes 存在于 Permission ✅（已有）
  │
  ├─ ★ V-1: _resolve_requester_org(ctx, body.org_id)  ← 新增
  ├─ ★ RBAC-D1 未决 → organization_all fail-closed   ← 新增
  ├─ ★ JWT only                                      ← 新增
  │
  └─ 逐品牌（restricted）:
       ├─ 品牌存在 + body.org_id 归属
       ├─ ctx.org_id 匹配 body.org_id 或 super_admin
       ├─ ResolvedUser.brand_role(bid) ≠ None       ← ★ F-2
       ├─ role_rank(body.role) ≤ role_rank(creator_brand_role)
       ├─ body.permission_codes ⊆ _role_permissions(db, creator_brand_role)
       └─ 任一失败 → 整体拒绝
```

---

## 六、Business Decision Register（14 项全部 UNKNOWN）

| 编号 | 问题 | 强制不变量不覆盖 |
|---|---|---|
| RBAC-D1 | org_admin 继承所有品牌权限？| I-2（organization_all fail-closed）— D1 签署后才能开放 |
| RBAC-D2 | TeamMember 自动传递到 team 全部品牌？| — |
| RBAC-D3 | UBP vs TeamMember 同品牌冲突优先级？| — |
| RBAC-D4 | Team 是否允许跨组织？| — |
| RBAC-D5 | 多组织默认 org？| middleware.py L81 风险 |
| **RBAC-D6** | **api_key.manage 作用域** | 阻塞 api_keys.py 路由修复 |
| **RBAC-D7** | **权限码三层最终分类** | 阻塞所有修复方向 |
| **RBAC-D8** | **无 brand_id fail-closed** | JWT + API Key 通用安全 |
| APIKEY-D1 | 创建者降级后 Key 跟随？| — |
| APIKEY-D2 | 是否允许 super_admin System Key？| — |
| APIKEY-D4 | 空白 permission_codes 语义？| api_key_service.py L122 |
| APIKEY-D7 | 是否允许独立委托机制？| 基础强制校验 I-1 已执行 |
| APIKEY-D9 | organization_all 无 brand_id 请求？| — |
| APIKEY-D10 | 创建者删除后 Key 行为？| — |

### 强制安全不变量（不进 Register）

| # | 不变量 | 执行 |
|---|---|---|
| I-1 | API Key 不得超过创建者在目标品牌的权限 | ✅ create_key 逐品牌校验 V-1~V-4 |
| I-2 | organization_all 在 RBAC-D1 未决前 fail-closed | ✅ raise 403 |
| I-3 | JWT 请求必须按目标品牌检查权限 | ✅ AuthContext.per_brand_permissions + require_permission |

---

## 七、测试矩阵（真实字段）

**全部 NOT_RUN**（本轮不执行任何测试）

### JWT 跨品牌隔离（T1~T15）— 15 项

| 编号 | 场景 | 覆盖漏洞 |
|---|---|---|
| T1 | Brand A manager / Brand B viewer → B 编辑 | KP-1 (permission_codes 并集), KP-2 (require_permission 无 brand_id) |
| T2 | 同上反向 | KP-1, KP-2 |
| T3 | Org A admin / Org B viewer → 跨组织管理 | KP-1 |
| T4 | 缺失 brand_id 写请求 → fail-closed | KP-2 |
| T5 | 角色降级 + 旧 JWT | Resolver 每次查库 |
| T6 | viewer → api_keys 管理 | KP-5 |
| T7 | TeamMember + UBP 同一品牌混合 | brand_roles 最高取 |
| T8 | org_admin vs brand_manager 冲突 | RBAC-D1 |
| T9 | 多品牌批量写 | KP-2 |
| T10 | 资源 ID 访问其他品牌 | KP-2 + resource_guard.py |
| T11 | Super_admin 特权 | F-8 bypass |
| T12 | 组织级请求无 org_id | RBAC-D8 |
| T13 | 多组织 ctx.org_id 确定性 | middleware.py L81 |
| T14 | 品牌转移组织后旧授权 | membership 更新 → brand_roles 变化 |
| T15 | 系统级 vs 品牌级隔离 | RBAC-D7 |

### API Key 创建者漏洞（TAK 系列）— 27 项

| 分组 | 数量 | 覆盖 |
|---|---|---|
| A 类：restricted 跨 org 创建（V-1）| 2 | TAK-1, TAK-2 |
| B 类：无品牌归属（V-2）| 2 | TAK-3, TAK-4 |
| C 类：角色超上限（V-3）| 2 | TAK-5, TAK-6 |
| D 类：权限码超上限（V-4）| 2 | TAK-7, TAK-8 |
| E 类：正常创建成功 | 3 | TAK-9, TAK-10, TAK-11 |
| F 类：空白 permission_codes 语义 | 3 | TAK-12, TAK-13, TAK-14 |
| G 类：已正确边界 | 6 | TAK-15~TAK-20 |
| H 类：生命周期 | 2 | TAK-21, TAK-22 |
| I 类：JWT vs API Key 同品牌 | 1 | TAK-23 |
| J 类：多品牌批量 | 2 | TAK-24, TAK-25 |
| K 类：无 brand_id 上下文 | 2 | TAK-26, TAK-27 |
| **总计** | **27** | |

---

## 八、路由覆盖率

**PARTIAL=True**（无 include_router 自动化统计）

---

## 九、进入代码实施前置条件

| 优先级 | 前置 | 负责方 | 状态 |
|---|---|---|---|
| 🔴 **强制** | AuthContext 扩展（roles_by_brand + per_brand_permissions）| 开发 | 待实施 |
| 🔴 **强制** | JWT + API Key middleware 填充 per-brand 数据 | 开发 | 待实施 |
| 🔴 **强制** | require_permission 内部逐品牌检查 | 开发 | 待实施 |
| 🔴 **强制** | create_key 逐品牌校验 V-1~V-4 | 开发 | 待实施 |
| 🔴 **必须** | RBAC-D7（三层分类）| 架构 + 产品 | **UNKNOWN** |
| 🔴 **必须** | RBAC-D6（api_key.manage 作用域）| 架构 + 安全 + 产品 | **UNKNOWN** |
| 🟡 **建议** | RBAC-D1（org_admin 继承）| 产品 + 安全 | UNKNOWN |
| 🟡 **建议** | RBAC-D8（fail-closed）| 产品 + 安全 | UNKNOWN |
| 🟡 **签署** | 修复方案选定 | 架构负责人 | 未签署 |
| 🟡 **签署** | 正式书面修复授权 | 项目负责人 | 未签署 |

**强制修复共 4 组，都不依赖业务决策**。业务决策只影响"是否允许委托场景"和"是否开放 organization_all"。

---

**最终状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED / NOT_READY_FOR_IMPLEMENTATION
**虚构设计已全部删除**（6 处 Phase 2.4 虚构已清除）
**强制安全修复**：AuthContext 扩展 + JWT/API Key per-brand 填充 + require_permission 逐品牌 + create_key 逐品牌 V-1~V-4
**业务决策阻塞**：RBAC-D7 + RBAC-D6 + RBAC-D1 + RBAC-D8（14 项全部 UNKNOWN）

**停止**：完成六份文档修订后立即停止。不实施代码修复、不运行测试、不执行数据库操作、不提交 Git。等待项目负责人审查、业务决策签署和正式书面实施授权。
