# Stage 17 / RBAC P1 / Phase 2.10 — Test ID Reconciliation

**PREVIOUS_HEAD**：17ac204
**SOURCE_INVESTIGATION_BASELINE**：3196152
**权威源**：`STAGE_17_RBAC_P1_PHASE2_TEST_DESIGN.md`（HEAD=b1bcaea）
**核实日期**：2026-12-06
**关键修正**：Phase 2.9 引入了若干错误映射（如将 TAK-12/13 归入安全漏洞），Phase 2.10 直接对照原始设计逐项核实

---

## 测试状态定义

| 状态 | 含义 | 本轮 |
|---|---|---|
| TEST_DESIGNED | 测试设计已存在 | ✅ 42 项 |
| TEST_AUTHORIZED | 测试执行授权已批准 | ❌ 0 项 |
| TEST_EXECUTED | 测试实际运行过 | ❌ 0 项 |
| TEST_PASSED | 测试执行后 PASS | ❌ N/A |
| NOT_RUN | 未执行 | ✅ 全部 42 项 |

---

## 完整测试映射（Phase 2.10 从原始 TEST_DESIGN.md 逐项核实）

### JWT 跨品牌隔离测试（T1~T15 = 15 项）

| Test ID | 原始设计标题 | 原始测试目标 | 对应安全不变量 | 原始源码位置 | 当前覆盖状态 | 缺失场景 |
|---|---|---|---|---|---|---|
| T1 | Brand A manager / Brand B viewer → B 编辑拒绝 | per-brand 权限隔离 | I-3（JWT per-brand）| resolver.py L120~131, dependencies.py L112~135 | ✅ 设计覆盖 | — |
| T2 | Brand A viewer / Brand B manager → A 编辑拒绝 | per-brand 反向 | I-3 | 同上 | ✅ | — |
| T3 | Org A org_admin / Org B viewer → 跨组织管理拒绝 | 多组织隔离 | RBAC-D1, RBAC-D5 | middleware.py L81 | ✅ | — |
| T4 | 缺失 brand_id 的品牌写请求 → fail-closed | Scope fail-closed | RBAC-D8 | content.py L84~120 | ✅ | — |
| T5 | 角色降级 + 旧 JWT → 不得保留权限 | 撤销即时生效 | Session 生命周期 | resolver.py | ✅ | — |
| T6 | viewer 不得访问 API Key 管理 | api_key.manage 作用域 | RBAC-D6 | api_keys.py L85~128 | ✅ | — |
| T7 | TeamMember + UBP 同一品牌混合 | 混合授权取最高 | RBAC-D3 | resolver._set_brand_role() | ✅ | — |
| T8 | org_admin 与 brand_manager 冲突 | org_admin 继承规则 | **RBAC-D1** | resolver.py L79~95 | ✅ 取决于 D1 | — |
| T9 | 多品牌批量写（部分成功部分失败）| 逐品牌检查 | KP-2 | 服务层 | ✅ | — |
| T10 | 通过资源 ID 访问其他品牌资源 | Resource Guard per-brand | resource_guard.py | resource_guard.py L26~66 | ✅ | — |
| T11 | Super_admin vs 品牌级隔离 | SYSTEM Scope | — | audit-logs | ✅ | — |
| T12 | 缺失 org_id 的组织级请求 | 组织级列表行为 | — | rbac.py L95~104 | ✅ | — |
| T13 | 多组织用户 ctx.org_id 确定性 | 中间件 next(iter) 风险 | **RBAC-D5** | middleware.py L81 | ✅ | — |
| T14 | 品牌转移组织后旧授权 | 品牌归属变化 | Session 生命周期 | resolver.py | ✅ | — |
| T15 | 系统级权限 vs 品牌级权限隔离 | SYSTEM vs BRAND Scope | RBAC-D7 | rbac.py L283 | ✅ | — |

### API Key 测试（TAK-1~TAK-27 = 27 项）

| Test ID | 原始设计标题 | 原始测试目标 | 对应安全不变量 | 原始源码位置 | 当前覆盖状态 | 缺失场景 |
|---|---|---|---|---|---|---|
| **A 类 — V-1 org 归属** |
| TAK-1 | restricted 类型跨 org 创建 | 创建者必须属于目标 org | **V-1 漏洞** | api_keys.py vs revoke_key L154 | ✅ 直接覆盖 V-1 | — |
| TAK-2 | restricted 跨 org + 越权角色 | V-1 拦截先触发 | **V-1** | 同上 | ✅ | — |
| **B 类 — V-2 品牌归属** |
| TAK-3 | scoped_brand_ids 包含创建者无权限的品牌 | 逐品牌 membership 检查 | **V-2 漏洞** | api_keys.py create_key | ✅ 直接覆盖 V-2 | — |
| TAK-4 | scoped_brand_ids 包含跨组织品牌 | 品牌 org_id 校验 | **V-2** | api_keys.py + api_key_service.py L77~84 | ✅ | — |
| **C 类 — V-3 角色上限** |
| TAK-5 | brand_manager 创建 org_admin Key | role_rank 比较 | **V-3 漏洞** | resolver.py L30-41 ROLE_PRIORITY | ✅ 直接覆盖 V-3 | — |
| TAK-6 | brand_manager 创建 super_admin Key | 已被 L88-89 拒绝 | **V-3（已修）** | api_keys.py L88~89 | ✅ 已正确拒绝 | — |
| **D 类 — V-4 权限码交集** |
| TAK-7 | 授予不存在的权限码 | 已被 L107~112 拒绝 | V-4（已修） | api_keys.py L107~112 | ✅ 已正确拒绝 | — |
| TAK-8 | 授予创建者不拥有的权限码（空交集）| 创建者权限交集校验 | **V-4 漏洞** | api_keys.py create_key | ✅ 直接覆盖 V-4 | — |
| **E 类 — 正常授权成功** |
| TAK-9 | restricted 创建成功 | 正向路径验证 | — | create_key | ✅ | — |
| TAK-10 | organization_all 创建成功 | organization_all 正向 | I-2 当前已禁用 | L92~97 | ✅（当前 fail-closed）| — |
| TAK-11 | restricted + 显式白名单交集 | 白名单交集正向 | — | api_key_service.py L122~125 | ✅ | — |
| **F 类 — 空白 permission_codes（⚠️ 原始设计明确标注"非安全漏洞，语义模糊"）** |
| TAK-12 | **省略字段**（Pydantic default_factory）| 省略 → 运行时 role_perms | ⚠️ **APIKEY-D4 语义，非漏洞** | api_key_service.py L122~125 | ✅ 设计覆盖 | Phase 2.9 错误归入 V-4 |
| TAK-13 | **显式空数组** | 空数组 → role_perms | ⚠️ 同上 | 同上 | ✅ | 同上 |
| TAK-14 | **显式白名单** | 白名单 → 交集 | 交集防提权 | 同上 | ✅ | — |
| **G 类 — 已正确边界验证（当前源码已正确）** |
| TAK-15 | revoke 后旧凭据 → 401 | 正确 | — | api_key_service.py L149 | ✅ 已正确 | — |
| TAK-16 | expires_at 边界 | 正确 | — | api_key_service.py L151~158 | ✅ | — |
| TAK-17 | scoped_brand_ids 越权其他同 org 品牌 | 正确（BrandAccessMiddleware）| — | middleware.py | ✅ | — |
| TAK-18 | organization_all 跨组织访问 | 正确（record.org_id 限制）| — | api_key_service.py L113~116 | ✅ | — |
| TAK-19 | RolePermission 修改后旧 Key 自动变化 | 正确（每次查 _role_permissions）| Session 生命周期 | api_key_service.py L121 | ✅ | — |
| TAK-20 | API Key 系统级接口访问 | 正确（is_super_admin=False 恒为 False）| — | api_key_service.py L127~137 | ✅ | — |
| **H 类 — 生命周期（业务决策）** |
| TAK-21 | 创建者降级后 Key 权限 | 业务决策 APIKEY-D1 | — | api_key_service.py | ✅ 设计覆盖 | — |
| TAK-22 | 创建者删除后 Key 行为 | 业务决策 APIKEY-D10 | — | ApiKey FK SET NULL | ✅ | — |
| **I 类 — JWT vs API Key 一致性** |
| TAK-23 | JWT brand_manager(X)/viewer(Y) vs API Key viewer(Y) | 修复后 per-brand 统一 | I-3 + I-1 | resolver.py | ✅ | — |
| **J 类 — 多品牌 Key** |
| TAK-24 | Key 多品牌同时操作 | 跨 scoped_brand_ids | — | api_key_service.py L113~118 | ✅ | — |
| TAK-25 | Key 单品牌批量两品牌 | BrandAccessMiddleware 拦截 | — | middleware.py | ✅ | — |
| **K 类 — 无 brand_id 上下文** |
| TAK-26 | organization_all Key 无 brand_id 品牌请求 | fail-closed 或 org-only | RBAC-D6 + APIKEY-D9 | 取决于 D9 | ✅ 设计覆盖 | — |
| TAK-27 | restricted Key 无 brand_id | fail-closed 403 | **RBAC-D8** | content.py | ✅ | — |

---

## Phase 2.9 测试映射错误修正（Phase 2.10）

| Phase 2.9 错误 | Phase 2.10 纠正 | 原始设计证据 |
|---|---|---|
| TAK-12/13 归入 V-4 安全漏洞 | **非安全漏洞，APIKEY-D4 语义决策** | 原始 TEST_DESIGN.md L303 明确标注"F 类：非安全漏洞，语义模糊" |
| 声称 None 与 [] 差异需要专项测试 | None 在当前源码不可达（Pydantic 拦截）| api_keys.py L35 `default_factory=list` + list[str] 类型 |
| Phase 2.9 映射缺少 G/H/I/J/K 类分组信息 | 原始设计分组完整：A/B/C/D（漏洞）+ E（成功）+ F（语义）+ G（已正确）+ H（生命周期）+ I（一致性）+ J（多品牌）+ K（无 brand_id）| 原始 TEST_DESIGN.md L253-348 |

---

## 42 项覆盖率统计

| 分组 | 数量 | NOT_RUN | 覆盖强制安全不变量 |
|---|---|---|---|
| T1~T15（JWT 跨品牌隔离）| 15 | ✅ | I-3（JWT per-brand）|
| TAK-1~TAK-8（V-1~V-4 漏洞）| 8 | ✅ | I-1（API Key 权限）|
| TAK-9~TAK-11（正常成功）| 3 | ✅ | — |
| TAK-12~TAK-14（空白语义）| 3 | ✅ | APIKEY-D4（语义）|
| TAK-15~TAK-20（已正确边界）| 6 | ✅ | — |
| TAK-21~TAK-22（生命周期）| 2 | ✅ | APIKEY-D1/D10 |
| TAK-23（JWT vs API Key）| 1 | ✅ | I-1 + I-3 |
| TAK-24~TAK-25（多品牌）| 2 | ✅ | — |
| TAK-26~TAK-27（无 brand_id）| 2 | ✅ | RBAC-D6/D8 + APIKEY-D9 |
| **总计** | **42** | ✅ 全部 NOT_RUN | |

---

## 新增测试建议（PROPOSED / NOT_IMPLEMENTED / NOT_RUN）

| # | 建议测试 | 原因 | 对应不变量 |
|---|---|---|---|
| 建议-1 | **KEY 角色权限集合与创建者权限集合非嵌套场景** — 比如创建者权限 `{a,b,c}`，Key 角色权限 `{b,c,d}`，显式子集检查能否识别不通过 | 当前 V-3 修复只比较 role_rank，Phase 2.10 V4_REPROOF 已声明显式子集检查 | I-1 |
| 建议-2 | **多组织用户 + 不同品牌角色** — Org A brand_manager(X)/Org B viewer(Y) 创建 Key 时，create_key 的 DAG 检查是否正确基于 body.org_id 隔离 | 覆盖 RBAC-D5 场景 | I-1 |
| 建议-3 | **TOCTOU — 创建者在创建过程中被降级** — 并发场景下验证 | Session 生命周期安全边界 | I-1 |
| 建议-4 | **权限撤销后的 Key 即时失效** — 测试 TAK-19 的反向：先创建 Key，再删 RolePermission，再验证旧 Key | Session 生命周期 | I-1 |

这些测试标记为 **PROPOSED**，必须在实施前添加到测试设计。

---

**— 文档结束 —**
