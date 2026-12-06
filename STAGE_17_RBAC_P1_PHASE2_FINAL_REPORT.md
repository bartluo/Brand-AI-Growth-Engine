# Stage 17 / RBAC P1 / Phase 2.4 — Final Report

**修订前 HEAD**：`6249fc97b8f1d932880a32f75aa42b38e3a85d5a`
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`
**修订日期**：2026-12-06

---

## 一、Git 基线

| 项 | 值 |
|---|---|
| 修订前 HEAD | `6249fc97b8f1d932880a32f75aa42b38e3a85d5a` |
| 源码调查基线 | `3196152`（auth 模块最后一次源码变化）|
| 工作树 | 6 份 Phase 2.4 修订文件待提交 |

---

## 二、v4→v5 六份文档修订清单

| # | 文件 | 主要修订 |
|---|---|---|
| 1 | REMEDIATION_DESIGN | **完整重写**：创建者授权**逐目标品牌**（删除全局聚合校验）+ organization_all fail-closed + require_permission 双通道完整设计（含 `_extract_target_brand` 7 步实现）+ require_role 双通道完整设计 |
| 2 | API_KEY_AUTHORIZATION_DESIGN | HEAD 修正；风险结论重新校准（请求阶段 ✅ 安全 vs 创建阶段 ❌ V-1~V-4）|
| 3 | BUSINESS_DECISION_REGISTER | HEAD 修正；**强制安全不变量移出 BUSINESS_DECISION_REQUIRED**；APIKEY-D7 重定义为"委托机制"|
| 4 | TEST_DESIGN | HEAD 修正；创建者权限测试全部改为**逐品牌场景** |
| 5 | PERMISSION_SCOPE_INVENTORY | HEAD 修正；**路由覆盖降级为 PARTIAL=True** |
| 6 | FINAL_REPORT | **本文件** |

---

## 三、强制安全不变量（不交由业务决策）

| 不变量 | 修复 | 强制执行理由 |
|---|---|---|
| **API Key 不得超过创建者在目标品牌的权限** | SF-1~SF-5 逐品牌校验 | 明确安全底线缺陷，不是产品偏好 |
| **organization_all 在 RBAC-D1 未决前 fail-closed** | raise HTTPException 403 | org_admin 继承规则未确定时不能开放 |
| **JWT per-brand 权限检查** | require_permission + require_role 双通道 | 利用已有 resolver.brand_role()，不修改 Resolver 聚合逻辑 |

---

## 四、JWT 双通道授权链（最终）

```
JWT → AuthMiddleware → ResolvedUser(user_id).load()
  │
  ├─ ✅ brand_roles[bid] = highest_role (L135)
  ├─ ✅ brand_role(bid) 便捷方法 (L148) ← 修复点利用
  ├─ ❌ permission_codes = UNION (L120~131) ← 修复不碰这个
  │
  ▼
AuthContext → BrandAccessMiddleware → require_permission ★ 修复点
  │
  ├─ path → query → body → resource DB → _extract_target_brand()
  │
  └─ JWT 路径:
       resolved = ResolvedUser(ctx.user_id); resolved.load()
       role_on_brand = resolved.brand_role(target_brand)  ← 已有方法
       per_brand_perms = _role_permissions(db, role_on_brand) + ubp
       if not any(c in per_brand_perms for c in codes): raise 403
```

**不修改 Resolver.load() 的 UNION 行为**（per-brand 数据 brand_roles 已完整），只在 require_permission 内部绕过全局 permission_codes，直接用 per-brand 结果。

---

## 五、API Key 授权链（请求 vs 创建分离结论）

### 请求阶段 — ✅ 安全

| 维度 | 证据 |
|---|---|
| 显式品牌范围 | api_key_service.py L113~118（严格 scoped_brand_ids）|
| 权限交集 | L121~125（白名单 ∩ role_perms）|
| 固定角色 | L132（不聚合）|
| 请求阶段校验 | BrandAccessMiddleware + require_permission 用 ctx.permission_codes（交集）|

### 创建阶段 — ❌ V-1~V-4 漏洞

| 漏洞 | 修复 |
|---|---|
| V-1 restricted 无 org 归属 | 加 `_resolve_requester_org` |
| V-2 无品牌归属校验 | 逐品牌 org 归属 + membership + 存在性 |
| V-3 无角色上限 | 逐品牌 role_rank 比较（不用全局 primary_role）|
| V-4 无权限码交集 | 逐品牌 creator_brand_perms ∩ body.permission_codes |

### 固定角色多品牌业务含义

当前模型 RolePermission **全局统一** → 同一 role_code 在所有品牌权限相同。如果未来按品牌差异化，固定 role_code 不再足够 — 需业务决策（不在本轮）。

---

## 六、创建者授权逐品牌设计（核心）

### 9 步（对每个 scoped_brand_id）

1. 品牌存在 → 2. 品牌属于 body.org_id → 3. 去重 → 4. 创建者 org_admin → 5. creator_brand_role = resolver.brand_role(bid)（★ 不用 primary_role）→ 6. role_rank(body.role) ≤ role_rank(creator_brand_role) → 7. creator_brand_perms = _role_permissions(creator_brand_role) ∪ ubp_perms → 8. body.permission_codes ⊆ creator_brand_perms → 9. 任一失败整体拒绝

### 禁止

- 用 `primary_role()`（全局聚合）作为逐品牌角色依据
- 用全局 `permission_codes` 并集作为逐品牌权限依据
- 品牌 A 的权限用于品牌 B
- 在 RBAC-D1 未决前开放 organization_all

---

## 七、require_permission 完整设计

| 项 | 设计 |
|---|---|
| 目标品牌提取 | `_extract_target_brand()` 7 步：path→query→body→resource DB |
| JWT 通道 | ResolvedUser + brand_role(bid) + _role_permissions(db, role) + ubp_perms 合并 |
| API Key 通道 | 直接用 ctx.permission_codes（交集）+ BrandAccessMiddleware 已拦截越权 brand_ids |
| 无目标品牌 | fail-closed（brand_router_required=True）或 用 org 角色权限（SYSTEM/ORG 级）|
| 撤销即时 | JWT 每次 ResolvedUser.load() 查库；API Key 每次查 revoked_at |
| DB Session | require_permission 内部创建 SessionLocal，with 块使用后关闭 |

### require_role 分级

| scope | JWT | API Key |
|---|---|---|
| system | ctx.is_super_admin | ❌ API Key 无法访问系统级 |
| org | resolved.org_roles[target_org] | role_rank(ctx.role_code) ≥ min_role |
| brand | resolved.brand_role(target_brand) | role_rank(ctx.role_code) ≥ min_role + brand 存在于 ctx.brand_ids |
| user | get_auth_context 即可 | 同 |

---

## 八、Business Decision Register（14 项全部 UNKNOWN）

| 编号 | 问题 | 核心 |
|---|---|---|
| RBAC-D1 | org_admin 是否天然继承所有品牌权限？| **阻塞 organization_all 开放** |
| RBAC-D2 | TeamMember 自动传递到 team 全部品牌？| |
| RBAC-D3 | UBP vs TeamMember 同品牌冲突优先级？| |
| RBAC-D4 | Team 是否允许跨组织？| |
| RBAC-D5 | 多组织默认 org？| middleware.py L81 bug |
| **RBAC-D6** | **api_key.manage 权限作用域** | 阻塞 api_keys.py 路由修复 |
| **RBAC-D7** | **权限码三层最终分类** | 阻塞所有修复方向 |
| **RBAC-D8** | **无 brand_id fail-closed** | JWT + API Key 通用安全 |
| APIKEY-D1 | 创建者降级后 Key 跟随？| |
| APIKEY-D2 | 是否允许 super_admin System Key？| |
| APIKEY-D4 | 空白 permission_codes 语义？| 语义模糊（非安全漏洞）|
| APIKEY-D7（重定义）| 是否允许独立委托授权机制？| 已强制基础校验，此项改为委托场景 |
| APIKEY-D9 | organization_all 无 brand_id 请求？| |
| APIKEY-D10 | 创建者删除后 Key 行为？| |

---

## 九、测试矩阵（42 项全部 NOT_RUN）

| 分组 | 数量 | 覆盖 |
|---|---|---|
| JWT 跨品牌隔离 T1~T15 | 15 | KP-1, KP-2 |
| API Key 创建者漏洞 A~D 类 TAK-1~TAK-8 | 8 | V-1~V-4 |
| 创建成功 E 类 TAK-9~11 | 3 | 边界 |
| 空白语义 F 类 TAK-12~14 | 3 | api_key_service.py L122 |
| 已正确边界 G 类 TAK-15~20 | 6 | revoke/expires/scoped_brand_ids/RolePermission 联动 |
| 生命周期 H 类 TAK-21~22 | 2 | APIKEY-D1/D10 |
| JWT vs API Key 一致 I 类 TAK-23 | 1 | 修复后双通道统一 |
| 多品牌 J 类 TAK-24~25 | 2 | 批量 |
| 无 brand_id 上下文 K 类 TAK-26~27 | 2 | RBAC-D6/D8/APIKEY-D9 |
| **总计** | **42** | 全部 NOT_RUN |

---

## 十、路由覆盖率

**PARTIAL=True**（无 include_router 注册表自动化统计，人工估计 ~95 条）

| 项 | 值 |
|---|---|
| 扫描 router 模块 | 21（含 __init__）|
| 业务 router | 20 |
| 列出路由 | ~95 条 |
| PARTIAL | **True** |
| 原因 | 无自动注册表统计工具，人工估计 |

---

## 十一、强制修复 vs 业务决策分离

| 类别 | 数量 | 说明 |
|---|---|---|
| **强制安全修复**（不依赖业务决策）| 2 组 | (1) JWT per-brand require_permission + require_role (2) create_key 逐品牌校验 V-1~V-4 |
| **业务决策**（RBAC-D1~D8 + APIKEY×6）| 14 项 | 全部 UNKNOWN |

---

## 十二、进入代码实施前置条件

| 优先级 | 前置 | 负责方 | 状态 |
|---|---|---|---|
| 🔴 **强制** | JWT per-brand 修复 | 开发 | 待实施 |
| 🔴 **强制** | create_key 逐品牌校验 V-1~V-4 | 开发 | 待实施 |
| 🔴 **必须** | RBAC-D7（三层分类）| 架构 + 产品 | UNKNOWN |
| 🔴 **必须** | RBAC-D6（api_key.manage 作用域）| 架构 + 安全 + 产品 | UNKNOWN |
| 🟡 **建议** | RBAC-D1（org_admin 继承）| 产品 + 安全 | UNKNOWN |
| 🟡 **建议** | RBAC-D8（fail-closed）| 产品 + 安全 | UNKNOWN |
| 🟡 **签署** | 修复方案选定 | 架构负责人 | 未签署 |
| 🟡 **签署** | 正式书面修复授权 | 项目负责人 | 未签署 |

---

**最终状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED / NOT_READY_FOR_IMPLEMENTATION
**强制安全修复**：JWT per-brand（require_permission + require_role 双通道）+ create_key 逐品牌校验（V-1~V-4）— 都不依赖业务决策
**阻塞业务决策**：RBAC-D7 + RBAC-D6 + RBAC-D1 + RBAC-D8

**停止**：完成六份文档修订后立即停止。不实施代码修复、不运行测试、不执行数据库操作、不提交 Git。等待项目负责人审查、业务决策签署和正式书面实施授权。
