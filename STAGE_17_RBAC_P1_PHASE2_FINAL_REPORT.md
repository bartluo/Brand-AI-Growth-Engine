# Stage 17 / RBAC P1 / Phase 2.1 — Final Report

**文档提交 HEAD**：`5dbe791872a40df06ad5bf112cfea7cae12a219c`
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`
**本轮修订日期**：2026-12-06
**审计性质**：只读文档修订 + 源码证据核验 + 跨文档一致性纠错
**前序**：RBAC P1 Phase 1（跨品牌权限隔离调查）+ Phase 2（设计草案）

---

## 一、本轮真实 HEAD 确认

| 项 | 值 |
|---|---|
| **当前 HEAD** | `5dbe791872a40df06ad5bf112cfea7cae12a219c` |
| **父提交** | `319615241cb33f961905653af0ec831e7060aab1` |
| **源码调查基于** | `3196152`（6 份 Phase 2 设计文档提交的前一个提交，包含所有 Phase 2 设计的源码）|
| **文档编写 HEAD** | `5dbe791`（6 份 Phase 2 设计文档提交到的 HEAD）|
| **源码提交变化（3196152→5dbe791）** | **仅新增 6 份设计 Markdown 文件**。无 Python/TS/JS/SQL 源码变化。源码证据完全有效。|
| **工作树** | 干净（本轮修订的 6 份文件待 commit）|

---

## 二、六份文件修订清单（Phase 2 → Phase 2.1）

| # | 文件 | 主要修订 |
|---|---|---|
| 1 | PERMISSION_SCOPE_INVENTORY | v1→v2：**从摘要式改为逐路由完整清单**（20 router 模块 ~95 条路由全量列出方法+路径+权限码+brand_id 来源+作用域+风险+源码行号）；**修正 API Key vs JWT 风险分布**（API Key 无 KP-1 漏洞，只有 api_keys.py 路由自身作用域未定义）|
| 2 | API_KEY_AUTHORIZATION_DESIGN | v1→v2：**完整 API Key 授权链**（从 AuthMiddleware 到 api_key_service._build_context_from_record 到 require_permission 全链路）；**CODE_CONFIRMED/UNKNOWN/INFERENCE 三级证据标记**；**JWT vs API Key 对比表**（交集 vs 并集；严格 scoped_brand_ids vs 全品牌并集）|
| 3 | BUSINESS_DECISION_REGISTER | 统一编号：**RBAC-D1~D8（8 项）+ APIKEY-D1~D10（6 项 = 共 14 项）**；**关联矩阵**（说明决策依赖）；**实施前置条件优先级**（RBAC-D7→D6→D1 必须先明确）|
| 4 | TEST_DESIGN | **保留 v1 的 T1~T15**；**新增 7 个 API Key 专用用例 TAK-1~TAK-7**（创建者权限校验 / scoped_brand_ids 越权 / 白名单提权 / 交集验证 / organization_all 无品牌 / 创建者降级 / Key 撤销）|
| 5 | REMEDIATION_DESIGN | **保留三方案比较**；明确方案二（实时查询）的 JWT + API Key 双通道要求；**API Key 修复范围缩小**（不需要解决 KP-1，只需修复 api_keys.py 路由作用域）|
| 6 | FINAL_REPORT（本文件）| **完整重写**：明确 Phase 2 vs Phase 2.1 差异；交叉一致性结果；完整授权链审查 |

---

## 三、六文件交叉一致性检查结果

### 1. Git HEAD 引用

| 文件 | 文档编写 HEAD | 源码调查基线 | 一致？ |
|---|---|---|---|
| PERMISSION_SCOPE_INVENTORY | 5dbe791 | 3196152 | ✅ v2 已修正 |
| API_KEY_AUTHORIZATION_DESIGN | 5dbe791 | 3196152 | ✅ v2 已修正 |
| BUSINESS_DECISION_REGISTER | 5dbe791 | 3196152 | ✅ |
| TEST_DESIGN | 5dbe791 | 3196152 | ✅ |
| REMEDIATION_DESIGN | 5dbe791 | 3196152 | ✅ |
| FINAL_REPORT（本文件）| 5dbe791 | 3196152 | ✅ |

### 2. 业务决策编号

| 编号 | 登记册 | API Key 文档 | 测试设计 | Final Report | 一致？ |
|---|---|---|---|---|---|
| RBAC-D1 | ✅ | — | ✅ | ✅ | ✅ |
| RBAC-D6 | ✅ | ✅ | ✅ | ✅ | ✅ |
| RBAC-D7 | ✅ | ✅ | ✅ | ✅ | ✅ |
| RBAC-D8 | ✅ | ✅ | ✅ | ✅ | ✅ |
| APIKEY-D1 | ✅ | ✅ | ✅ | ✅ | ✅ |
| APIKEY-D2 | ✅ | ✅ | — | ✅ | ✅ |
| APIKEY-D7 | ✅ | ✅ | ✅（TAK-2/3）| ✅ | ✅ |

**结论**：编号统一。v1 的 AK-D1~D6 分散引用已在 v2 归并。

### 3. 风险分布（API Key vs JWT）

| 漏洞 | JWT | API Key | 登记册引用 | 一致？ |
|---|---|---|---|---|
| KP-1 permission_codes 并集 | ✅ 存在 | ❌ **不存在** | PERM_INVENTORY §三 | ✅ v2 已统一 |
| KP-2 require_permission 无 brand_id | ✅ 存在 | ✅ 存在 | REMEDIATION_DESIGN | ✅ |
| KP-5 api_key.manage 无作用域 | N/A | ✅ 存在 | RBAC-D6 | ✅ |

### 4. 覆盖完整度

| 项 | 数量 |
|---|---|
| 扫描 router 模块 | 21 |
| 列出路由 | **~95** |
| 有 require_permission/require_role | ~82 |
| 有 require_resource_brand | ~32 |
| 有品牌上下文（brand_id 或资源）| ~65 |
| 未覆盖 | **0** |

---

## 四、JWT 授权链审查结果

### 完整链路（源码证据）

```
JWT → AuthMiddleware.decode_token() → ResolvedUser.load() → AuthContext
  → BrandAccessMiddleware.can_access_brand() → require_permission/require_role
  → Router handler
```

### 漏洞定位

| 漏洞 | 位置 | 行号 | 等级 | 证据 |
|---|---|---|---|---|
| **KP-1 permission_codes 全品牌并集** | resolver.py | L120~131 | **P1** | UNION of ALL roles across ALL brands |
| **KP-2 require_permission 无 brand_id 感知** | dependencies.py | L112~135 | **P1** | 只查全局 permission_codes |
| **KP-3 AuthContext 缺 per-brand 权限** | context.py | L18~29 | 架构缺失 | 无 permissions_by_brand |
| **KP-4 require_role 无 brand_id 感知** | dependencies.py | L89~109 | **P1** | 只查全局 role_code |
| **KP-5 api_key.manage 无作用域** | api_keys.py | L85~149 | **P1** | 无 brand_id/org_id 路由参数 |

---

## 五、API Key 授权链审查结果

### 完整链路（源码证据）

```
API Key header → AuthMiddleware → authenticate_db_key() → key_hash 查 api_keys 表
  → status/revoked_at/expires_at 校验 → _build_context_from_record()
  → brand_scope_mode + scoped_brand_ids → permission_codes 白名单 ∩ 角色权限
  → AuthContext → BrandAccessMiddleware → require_permission/require_role → Router
```

### 安全边界（CODE_CONFIRMED）

| 约束 | 源码 | 行号 | 说明 |
|---|---|---|---|
| role_code ≠ super_admin | api_key_service.py | L68~69 | 强制拒绝 |
| 品牌归属校验（跨组织禁止）| api_key_service.py | L77~84 | 创建时校验每个品牌 |
| permission_codes ∩ role_perms（防提权）| api_key_service.py | L121~125 | **交集不是并集** |
| revoked_at/status/expires_at 每次校验 | api_key_service.py | L149~158 | 即时生效 |
| is_super_admin 恒 False | api_key_service.py | L135 | 不聚合 |
| scoped_brand_ids 严格受限 | api_key_service.py | L113~118 | BrandAccessMiddleware 正确使用 |

### 未决（UNKNOWN）

| 项 | 说明 | 关联决策 |
|---|---|---|
| **创建者权限校验** | create_api_key 无 created_by 用户授权校验逻辑 → 理论上 viewer 可创建 brand_manager Key | APIKEY-D7 |
| **创建者降级 Key 是否收缩** | ApiKey 无 creator_role_snapshot；权限独立实体 | APIKEY-D1 |
| **api_keys.py 路由作用域** | 三个路由均无 brand_id/org_id，RBAC-D6 未决 | RBAC-D6 |

### 关键修正（Phase 2→Phase 2.1）

**Phase 2 错误假设**：API Key 与 JWT 有同样的跨品牌漏洞。
**Phase 2.1 修正**：API Key **不存在 KP-1 漏洞**（permission_codes 是交集），**不存在 KP-4 漏洞**（role_code 是固定单值）。API Key 只有：(a) api_keys.py 路由自身作用域未定义（KP-5）；(b) 创建者权限未校验（APIKEY-D7）。

---

## 六、T1~T22 完整测试覆盖

### 测试分组

| 分组 | 编号 | 数量 | 目的 |
|---|---|---|---|
| JWT 跨品牌隔离 | T1~T11 | 11 | 覆盖 KP-1~KP-4 |
| API Key 安全 | TAK-1~TAK-7 | 7 | 覆盖创建者权限 + scoped_brand_ids + 白名单提权 + Key 撤销 |
| 系统级隔离 | T12~T15 | 4 | super_admin vs 品牌级 |
| **总计** | | **22** | |

### T1~T11（JWT 跨品牌）

| 编号 | 场景 | 预期 | 覆盖漏洞 | 依赖决策 |
|---|---|---|---|---|
| T1 | A=manager / B=viewer → B edit | 403 | KP-1, KP-2 | — |
| T2 | A=viewer / B=manager → A edit | 403 | KP-1, KP-2 | — |
| T3 | org_admin / viewer 跨 org | 403 | KP-1 | RBAC-D1, RBAC-D5 |
| T4 | 缺失 brand_id 的 API Key 请求 | 取决于组织 | API Key | RBAC-D8 |
| T5 | 降级后旧 JWT | 403 | KP-1（Resolver 修复后）| — |
| T6 | viewer → api_keys 管理 | 403 | KP-5 | RBAC-D6 |
| T7 | TeamMember + UBP 混合授权 | 取决于优先级 | KP-3 | RBAC-D3 |
| T8 | org_admin vs brand_manager 冲突 | 取决于继承 | KP-1 | RBAC-D1 |
| T9 | 多品牌批量操作 | 逐品牌授权 | KP-2 | RBAC-D8 |
| T10 | 资源 ID 访问其他品牌 | 403（per-brand 修复后）| KP-2 | — |
| T11 | 无 brand_id 的品牌请求 | 403（fail-closed）| KP-2 | RBAC-D8 |

### TAK-1~TAK-7（API Key 专用）

| 编号 | 场景 | 预期 | 覆盖漏洞 | 依赖决策 |
|---|---|---|---|---|
| TAK-1 | organization_all API Key + 无 brand_id 请求 | FAIL-CLOSED 或 ORG_ONLY | API Key | RBAC-D6, APIKEY-D9 |
| TAK-2 | viewer 创建 brand_manager API Key | 403 或 允许（取决于校验）| APIKEY-D7 | APIKEY-D7 |
| TAK-3 | API Key permission_codes 白名单提权尝试 | 被交集拦截（已有保护）| KP-5 | — |
| TAK-4 | API Key 请求非 scoped_brand_ids 品牌 | 403（BrandAccessMiddleware 拦截）| 边界 | — |
| TAK-5 | organization_all API Key 无品牌请求 | 取决于决策 | APIKEY-D9 | APIKEY-D9 |
| TAK-6 | 创建者降级 → API Key 权限是否收缩 | 取决于决策 | APIKEY-D1 | APIKEY-D1 |
| TAK-7 | API Key revoke → 旧凭据 | 401（即时）| 撤销（已有保护）| — |

### 状态

**全部 22 个用例 = NOT_RUN**（本轮只设计，不执行）。

---

## 七、剩余设计缺陷

| # | 缺陷 | 影响 | 优先级 |
|---|---|---|---|
| D-1 | **RBAC-D7 + RBAC-D6 + RBAC-D1 未签署** | 阻塞实施 | P0 |
| D-2 | **create_api_key 无创建者授权校验**（APIKEY-D7）| viewer 可创建更高权限 Key | **P0**（CODE_PATH_CONFIRMED 缺失校验逻辑）|
| D-3 | middleware.py L81 `next(iter(resolved.org_roles))` org_id 不确定 | multi-org 用户 ctx.org_id 不稳定 | P1 |
| D-4 | api_keys.py 路由无 brand_id/org_id 作用域 | RBAC-D6 未决前 api_keys.py 无法修复 | P1 |
| D-5 | 无真实运行复现验证 | 所有漏洞基于静态代码分析 | P2（修复后应做 T1 最小集复现）|
| D-6 | require_resource_brand 只做 membership 不检查 per-brand role | 修复 require_permission 后自动缓解 | P2 |

---

## 八、实施前置条件（阻塞链）

```
RBAC-D7 三层权限分类明确
  ├─ RBAC-D6 api_key.manage 作用域明确
  │     └─ RBAC-D1 org_admin 继承规则明确
  │           └─ APIKEY-D7 创建者权限校验明确
  │                 └─ 修复方案正式选定（架构师签字）
  │                       └─ 正式书面修复授权（项目负责人签字）
  │                             └─ 测试数据库准备（DBA + 开发）
  │                                   └─ RBAC P1 代码实施 + T1~T22 测试
  │                                         └─ 独立复核
```

---

## 九、关键声明

> **文档修订完成 ≠ 漏洞已修复 ≠ 业务决策已签署 ≠ 实施授权已获得**
> **REVIEW-CHECK PASS ≠ GATE 授权关闭 ≠ 生产就绪**
> **静态代码分析确认 ≠ 真实运行复现**

---

## 十、停止声明

本轮完成六份 Phase 2.1 修订文档后立即停止。

| 禁止项 | 状态 |
|---|---|
| ❌ 代码修改 | 未执行 |
| ❌ 数据库连接/迁移 | 未执行 |
| ❌ 测试写操作 | 未执行 |
| ❌ Git 写操作 | 未执行（6 份修订文件待用户授权提交）|
| ❌ 业务决策签署 | 未执行 |
| ❌ RBAC P1 实施 | 未执行 |
| ❌ P0-A.3 启动 | 未执行 |

**等待项目负责人审查 + 14 项业务决策明确 + 正式书面修复授权。**

---

**最终状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED / NOT_READY_FOR_IMPLEMENTATION
**未签署决策**：**14 项全部 BUSINESS_DECISION_REQUIRED**（RBAC-D1~D8 + APIKEY-D1~D10）
**阻塞实施的核心未决**：RBAC-D7 + RBAC-D6 + RBAC-D1 + APIKEY-D7
