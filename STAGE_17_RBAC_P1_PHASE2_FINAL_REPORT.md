# Stage 17 / RBAC P1 / Phase 2.3 — Final Report

**文档提交 HEAD**：当前待提交（本修订前 HEAD=8a984fd）
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`
**本轮修订日期**：2026-12-06

---

## 一、Git 基线

| 项 | 值 |
|---|---|
| 本轮修订前 HEAD | `8a984fd629433ef7c9d9397ad073c7bfdff9cd95` |
| 上轮文档 HEAD | `2885896ab0ac3f1fc6a22c92c9d7ae8e335b9d26` |
| 源码调查基线 | `3196152`（auth 模块最后一次源码变化）|
| 3196152→8a984fd Python 变化 | **0**（7 次提交全是 Markdown 设计）|
| 工作树 | 6 份修订文件待提交 |

---

## 二、本轮关键源码发现（修正 Phase 2.2 错误假设）

| # | 发现 | Phase 2.2 假设 | 实际源码 | 影响 |
|---|---|---|---|---|
| **1** | `resolver.brand_role(bid)` | **需要新增** | **已存在**（resolver.py L148~153）| JWT per-brand 修复只改 require_permission，**不需要** Resolver 改动 |
| **2** | create_key org 归属校验 | 完全没有 | **部分有**：organization_all 有 ctx.org_id+org_admin 校验（api_keys.py L92~97）；**restricted 类型无任何校验** | V-1 漏洞范围**缩小**到 restricted 类型 |
| **3** | create_key permission_codes 校验 | 没有 | **有存在性校验**（api_keys.py L107~112 校验码存在于 Permission 表）| 但**不是交集校验** — V-4 是交集缺失不是存在性缺失 |
| **4** | revoke_key vs create_key 对比 | 两者都无 | revoke_key L154 **调用** `_resolve_requester_org`；create_key **从未调用** | V-1 定位更精确 |

---

## 三、JWT 授权链（最终架构）

```
JWT → AuthMiddleware.decode_token() → _build_jwt_context
  │                                      │
  │                                      └─ ResolvedUser(user_id).load()
  │                                           ├─ brand_roles[bid] = highest_role (L135)
  │                                           ├─ ✅ brand_role(bid) 便捷方法 (L148)
  │                                           ├─ ❌ permission_codes = UNION (L120~131) ← 漏洞
  │                                           └─ primary_role() = 全局最高 (L164)
  │
  ▼
AuthContext(auth_type="jwt", user_id=有, role_code=全局最高, permission_codes=并集, brand_ids=并集)
  │
  ▼
BrandAccessMiddleware → require_permission ★ 修复点
```

**修复 require_permission**：
```
if ctx.auth_type == "jwt":
    resolved = ResolvedUser(ctx.user_id)
    resolved.load()  # 每次查库
    role = resolved.brand_role(target_brand)  # ★ 已有方法
    if role is None: raise 403
    per_brand_perms = _role_permissions(db, role)
    if not any(c in per_brand_perms for c in codes): raise 403
```

---

## 四、API Key 授权链（最终架构）

```
API Key header → authenticate_db_key
  ├─ SHA-256 哈希 → api_keys 表查询
  ├─ status + revoked_at + expires_at 即时校验
  │
  └─ _build_context_from_record
       ├─ brand_ids: organization_all 或 restricted+scoped_brand_ids（严格）
       ├─ permission_codes: role_perms ∩ record.permission_codes（交集）
       ├─ role_code: 固定单值
       ├─ user_id: None（★ 关键）
       └─ is_super_admin: False
  │
  ▼
AuthContext(auth_type="api_key", user_id=None, permission_codes=交集, brand_ids=严格受限)
  │
  ▼
BrandAccessMiddleware → require_permission（直接用 ctx.permission_codes）
```

**API Key 不在请求时跨品牌 — 漏洞在创建时（V-1~V-4）**：

| 漏洞 | 影响范围 | CODE_CONFIRMED |
|---|---|---|
| **V-1** | restricted 类型无 org 归属校验 | ✅ api_keys.py L87~131（create_key 从未调用 _resolve_requester_org）|
| **V-2** | 无品牌归属校验（scoped_brand_ids）| ✅ create_key 无任何品牌检查 |
| **V-3** | 无角色上限校验 | ✅ 无代码检查 role_rank(body.role_code) ≤ creator_role_rank |
| **V-4** | 无权限码交集校验 | ✅ L107~112 只校验码存在，不校验创建者是否拥有 |

**已有的正确校验**（保留）：
- ✅ role_code ≠ super_admin（api_keys.py L88~89）
- ✅ organization_all → org_admin + org_id 归属（L92~97）
- ✅ 角色存在（L100~104）
- ✅ permission_codes 存在于 Permission 表（L107~112）
- ✅ service 层双保险 role_code≠super_admin（api_key_service.py L68~69）

---

## 五、安全不变量（强制执行，不交由业务决策）

> **API Key 不得获得超过创建者在目标组织和目标品牌范围内有权授予的权限。**

V-1~V-4 的创建者权限校验是**明确的安全底线缺陷**，不是业务偏好，**不依赖 RBAC-D1~D8 任何业务决策**。

---

## 六、Business Decision Register（最终编号 10 项）

| 编号 | 问题 | 状态 | 说明 |
|---|---|---|---|
| RBAC-D1 | org_admin 是否天然继承组织下全部品牌权限？| **UNKNOWN** | 业务决策 |
| RBAC-D2 | TeamMember 角色是否自动传递到 team 下全部品牌？| **UNKNOWN** | 业务决策 |
| RBAC-D3 | 同一品牌 UBP vs TeamMember 冲突时角色优先级？| **UNKNOWN** | 业务决策 |
| RBAC-D4 | Team 是否允许跨组织？| **UNKNOWN** | 业务决策 |
| RBAC-D5 | 多组织用户默认 org 选择规则？| **UNKNOWN** | middleware.py L81 bug |
| **RBAC-D6** | **api_key.manage 权限作用域（SYSTEM/ORG/BRAND）？**| **UNKNOWN（核心）**| 阻塞 api_keys.py 路由修复 |
| **RBAC-D7** | **权限码三层最终分类？**| **UNKNOWN（核心）**| 阻塞所有修复方向 |
| **RBAC-D8** | **无 brand_id 的品牌级请求 fail-closed？**| **UNKNOWN（核心）**| JWT + API Key 通用安全 |
| APIKEY-D1 | 创建者降级后 Key 是否跟随收缩？| **UNKNOWN** | 业务决策（非安全底线）|
| APIKEY-D2 | 是否允许 role_code=super_admin 的 System API Key？| **UNKNOWN** | 业务决策 |
| APIKEY-D4 | 空白 permission_codes 语义？| **UNKNOWN** | 语义模糊（非安全漏洞）|
| APIKEY-D7 | 创建者权限校验机制（V-1~V-4 修复后是否保留特殊委托？）| **UNKNOWN** | V-1~V-4 修复是强制安全底线，APIKEY-D7 只讨论"是否允许特殊委托"|
| APIKEY-D9 | organization_all Key 无 brand_id 请求？| **UNKNOWN** | 业务决策 |
| APIKEY-D10 | 创建者删除后 Key 行为？| **UNKNOWN** | 业务决策 |

**明确废弃的编号**（Phase 2.2 曾声称 D1~D10 共 10 项，实际只有 6 项定义）：
- ~~APIKEY-D3~~：不存在（被 RBAC-D7 覆盖）
- ~~APIKEY-D5~~：不存在（被 RBAC-D7 覆盖）
- ~~APIKEY-D6~~：不存在（被 RBAC-D6 覆盖）
- ~~APIKEY-D8~~：不存在（被 APIKEY-D1 覆盖）

---

## 七、测试矩阵（最终 30 项）

### JWT 跨品牌隔离（T1~T15 = 15 项）

| 编号 | 场景 | 预期修复后 | 覆盖漏洞 | 执行状态 |
|---|---|---|---|---|
| T1 | A=manager / B=viewer → B 编辑 | 403 | KP-1, KP-2 | NOT_RUN |
| T2 | A=viewer / B=manager → A 编辑 | 403 | KP-1, KP-2 | NOT_RUN |
| T3 | Org A admin / Org B viewer → 跨组织管理 | 403 | KP-1 | NOT_RUN |
| T4 | 缺失 brand_id 写请求 | 403（fail-closed）| KP-2 | NOT_RUN |
| T5 | 角色降级 + 旧 JWT | 403 | KP-1（Resolver）| NOT_RUN |
| T6 | viewer → api_keys 管理 | 403 | KP-5 | NOT_RUN |
| T7 | TeamMember + UBP 同一品牌混合 | 200（per-brand 取最高）| KP-3 | NOT_RUN |
| T8 | org_admin vs brand_manager 冲突 | 取决于 RBAC-D1 | KP-1 | NOT_RUN |
| T9 | 多品牌批量写（部分成功部分失败）| 逐品牌授权 | KP-2 | NOT_RUN |
| T10 | 资源 ID 访问其他品牌 | 403 | KP-2 | NOT_RUN |
| T11 | Super_admin vs 品牌级隔离 | super_admin 全通，manager 跨品牌拒绝 | KP-2 | NOT_RUN |
| T12 | 缺失 org_id 的组织级请求 | 取决于 fail-closed | KP-2 | NOT_RUN |
| T13 | 同一用户多组织不同角色 | 取决于 ctx.org_id 确定性 | KP-1 | NOT_RUN |
| T14 | 品牌转移组织后旧授权 | 取决于 membership 更新 | KP-1 | NOT_RUN |
| T15 | 系统级权限 vs 品牌级权限隔离 | 系统级 require_role super_admin 全通，品牌级 per-brand 隔离 | KP-2 | NOT_RUN |

### API Key 安全（TAK-1~TAK-15 = 15 项）

| 编号 | 场景 | 分类 | 覆盖漏洞 | 执行状态 |
|---|---|---|---|---|
| TAK-1 | 有 api_key.manage 但无目标 org 权限 → create_key restricted | A | V-1 | NOT_RUN |
| TAK-2 | 有 org 权限但无目标品牌权限 → create_key restricted | B | V-2 | NOT_RUN |
| TAK-3 | 有品牌权限但试图创建更高角色 Key | C | V-3 | NOT_RUN |
| TAK-4 | 试图授予创建者不拥有的 permission_codes | D | V-4 | NOT_RUN |
| TAK-5 | 正常授权创建成功 | E | 边界 | NOT_RUN |
| TAK-6 | 空白 permission_codes 省略字段 → 角色全部权限 | 语义 | — | NOT_RUN |
| TAK-7 | 空白 permission_codes 显式 [] → 角色全部权限 | 语义 | — | NOT_RUN |
| TAK-8 | organization_all Key + 无 brand_id 请求 | 边界 | RBAC-D9 | NOT_RUN |
| TAK-9 | organization_all Key 跨组织访问 | 边界（已正确拦截）| C-2 | NOT_RUN |
| TAK-10 | scoped_brand_ids 越权访问其他品牌 | 边界（已正确拦截）| C-6 | NOT_RUN |
| TAK-11 | 创建者降级后 Key 权限 | 生命周期 | APIKEY-D1 | NOT_RUN |
| TAK-12 | 创建者删除后 Key 行为 | 生命周期 | APIKEY-D10 | NOT_RUN |
| TAK-13 | revoke 后旧凭据 | 撤销（已正确）| C-5 | NOT_RUN |
| TAK-14 | expires_at 边界 | 过期（已正确）| C-5 | NOT_RUN |
| TAK-15 | RolePermission 修改后旧 Key effective_perms 自动变化 | 联动（已正确）| C-3 | NOT_RUN |

**总计：T15 + TAK15 = 30 项，全部 NOT_RUN**

---

## 八、跨文档一致性检查（12 维度）

| # | 检查 | 结果 |
|---|---|---|
| 1 | Git HEAD 引用 | ✅ 6 份文件明确区分：提交 HEAD=8a984fd / 源码基线=3196152 |
| 2 | 业务决策编号 | ✅ RBAC-D1~D8（8）+ APIKEY-D1/D2/D4/D7/D9/D10（6）= 14 项，废弃编号明确标记 |
| 3 | JWT 双通道架构 | ✅ Resolver.brand_role() 已存在 |
| 4 | API Key 创建者权限校验 | ✅ V-1~V-4 明确 restricted 类型缺失 + organization_all 已有校验 |
| 5 | 空白 permission_codes 语义 | ✅ None 和 [] 都是角色全部权限（api_key_service.py L122）|
| 6 | T/TAK 数量 | ✅ T15 + TAK15 = **30 项** |
| 7 | 测试执行状态 | ✅ 全部 NOT_RUN |
| 8 | 决策依赖无循环 | ✅ 依赖链 RBAC-D7 → D6/D1/D8 → APIKEY-D7 单向 |
| 9 | 路由覆盖率 | ✅ 20 业务 router + health = ~95 条路由逐路由清单（PARTIAL=False）|
| 10 | 漏洞等级 | ✅ V-1~V-4 = P0；KP-1/KP-2 = P1（仅 JWT 路径）|
| 11 | 安全底线 vs 业务决策分离 | ✅ V-1~V-4 强制修复（不依赖决策）；RBAC-D1/D6/D7 业务决策 |
| 12 | 所有结论标记 | ✅ CODE_CONFIRMED / DESIGN_PROPOSAL / UNKNOWN |

---

## 九、路由覆盖率

| 项 | 值 | 证据 |
|---|---|---|
| 扫描 router 模块 | 21（含 __init__）| Glob backend/app/routers/*.py |
| 业务 router | 20 | 不含 __init__.py |
| 列出路由 | **~95 条** | PERMISSION_SCOPE_INVENTORY 逐路由清单 |
| 有 require_permission | ~78 | Grep 扫描 |
| 有 require_role | 4 | rbac.py POST /users + audit_logs 全部 |
| 有 require_resource_brand | ~32 | content, growth, knowledge, ai_tests, authority, competitors, facts, products, questions |
| 公开路由 | ~6 | auth, health |
| PARTIAL | **False** | 所有 require_permission/require_role 路由均已列出 |

---

## 十、进入代码实施前置条件

| 优先级 | 前置 | 负责方 | 状态 |
|---|---|---|---|
| 🔴 **强制** | **V-1~V-4 create_key 创建者权限校验** | 开发 | 待实施（不依赖业务决策）|
| 🔴 **强制** | **JWT per-brand 修复（require_permission + require_role）**| 开发 | 待实施（利用已有 resolver.brand_role()）|
| 🔴 **必须** | **RBAC-D7**: 权限码三层分类 | 架构 + 产品 | UNKNOWN |
| 🔴 **必须** | **RBAC-D6**: api_key.manage 作用域 | 架构 + 安全 + 产品 | UNKNOWN |
| 🟡 **建议** | RBAC-D8: 无 brand_id fail-closed | 产品 + 安全 | UNKNOWN |
| 🟡 **建议** | RBAC-D1: org_admin 继承规则 | 产品 + 安全 | UNKNOWN |
| 🟡 **签署** | 修复方案选定 | 架构负责人 | 未签署 |
| 🟡 **签署** | 正式书面修复授权 | 项目负责人 | 未签署 |

---

## 十一、最终声明

> **文档修订 ≠ 代码修复 ≠ 安全验收通过 ≠ 生产就绪**
> **JWT 和 API Key 必须分开进入 require_permission**（JWT→Resolver.brand_role()，API Key→ctx.permission_codes 交集）
> **resolver.brand_role() 已存在**（resolver.py L148）— 不需要新增
> **V-1~V-4 是强制安全底线，不依赖业务决策**
> **RBAC-D1~D8 + APIKEY-D1/D2/D4/D7/D9/D10 是业务决策，全部 UNKNOWN**

---

**最终状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED / NOT_READY_FOR_IMPLEMENTATION
**强制安全修复**：V-1~V-4 create_key 创建者权限校验 + JWT per-brand 修复（两项都不依赖业务决策）
**业务决策阻塞**：RBAC-D7 + RBAC-D6 + RBAC-D1 + RBAC-D8（4 项必须明确）
**停止**：完成六份文档修订后立即停止，等待项目负责人审查、业务决策签署和正式书面实施授权。
