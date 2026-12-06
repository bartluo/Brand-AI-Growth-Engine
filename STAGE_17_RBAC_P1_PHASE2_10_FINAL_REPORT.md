# Stage 17 / RBAC P1 / Phase 2.10 — Final Report

**PREVIOUS_HEAD**：17ac204c36c590d780b07eb737223770ce364673
**AUDIT_HEAD**：待定（本轮结束时）
**SOURCE_INVESTIGATION_BASELINE**：3196152（auth 模块最后一次源码变化）
**权威源**：BUSINESS_DECISION_REGISTER (b1bcaea) + TEST_DESIGN (b1bcaea) + 源码 (3196152)
**报告日期**：2026-12-06

---

## 一、Phase 2.10 目标与实际达成

Phase 2.9 独立审查发现：
1. V-4 状态过度宣称（PROVEN → 正确状态是 CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED）
2. Phase 2.9 DAG 4 处虚构依赖（未对照 Register）
3. Phase 2.9 测试映射错误（TAK-12/13 原始设计明确标注"非安全漏洞"）
4. None 输入不可达（Pydantic 拦截），Phase 2.9 声称"4 种输入"错误

Phase 2.10 目标：定点修复以上治理错误，不做业务签署，不改源码。

---

## 二、Phase 2.10 修改清单（7 份新建治理文档）

| # | 文件 | 内容 |
|---|---|---|
| 1 | PHASE2_10_BASELINE_AUDIT.md | HEAD 基线区分（PREVIOUS / AUDIT / DOC_REV_BASELINE / SRC_INV_BASELINE）+ 权威源声明 |
| 2 | PHASE2_10_V4_SECURITY_PROOF_STATUS.md | V-4 从 PROVEN 降级为 CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED + 4 种输入实际可达矩阵（3 种可达，None 不可达）+ 修复方案（显式子集检查，独立于 RBAC-D7）|
| 3 | PHASE2_10_TEST_ID_RECONCILIATION.md | 42 项测试逐项从原始 TEST_DESIGN.md 核实 + 纠正 TAK-12/13 分类 |
| 4 | PHASE2_10_DECISION_DAG_VALIDATION.md | 以 Register 阻塞链为唯一权威源重建 DAG + 拓扑验证（14 节点 6 边无环）+ 纠正 4 处 Phase 2.9 虚构依赖 |
| 5 | PHASE2_10_SCOPE_CONSISTENCY_AUDIT.md | 六类 Scope 统一定义 + 12 份文档交叉审计全部一致 |
| 6 | PHASE2_10_CROSS_DOCUMENT_AUDIT.md | 13 份全量核对矩阵 + 历史文件保留原则 |
| 7 | **本文件** | Phase 2.10 Final Report |

---

## 三、V-4 安全证明状态（Phase 2.10 纠正 Phase 2.9 错误）

| 项 | Phase 2.9 错误声称 | Phase 2.10 核实（CODE_CONFIRMED）|
|---|---|---|
| 四种输入 | 省略/None/[]/非空 | **None 不可达**（Pydantic `list[str] = Field(default_factory=list)` 拦截 JSON null）|
| 实际可达输入 | — | 省略→[](Pydantic) + 显式[] + 显式非空 = **3 种** |
| 运行时空列表行为 | — | `if []:` falsy → **回退 Key 角色全量权限**（api_key_service.py L122-125）|
| create_key 校验覆盖 | 声称"四重保护" | **V-1~V-4 全部未修** — create_key L87-128 不调 _resolve_requester_org、不查 role_rank、不查创建者权限子集（CODE_CONFIRMED）|
| 安全不变量当前满足？ | 声称 PROVEN | **不满足** — 需要 V-3 扩展显式子集检查 + V-4 显式白名单校验（设计在数学上成立但未实施）|
| 最终状态 | ❌ PROVEN（过度宣称）| ✅ **CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED** |

**Phase 2.10 V-4 修复设计（数学证明独立于 RBAC-D7）：**

```
对省略/[] 输入：
  Key_perms = _role_permissions(body.role_code)
  修复后强制检查：Key_perms.issubset(_role_permissions(creator_brand_role))
  → 独立于 RBAC-D7 等级包含假设
  → 即使等级高≠权限集合大，显式子集检查仍有效

对非空列表输入：
  Key_perms = set(body.permission_codes) ∩ _role_permissions(body.role_code)
  修复后强制检查：body.permission_codes ⊆ _role_permissions(creator_brand_role)
  → 自然满足 Key_perms ⊆ creator_perms
```

**Phase 2.10 安全不变量最终状态：**

| 不变量 | 设计证明 | 源码实施 | 测试执行 |
|---|---|---|---|
| P_key_effective ⊆ P_creator_grantable | ✅ CONDITIONAL_DESIGN_PROOF | ❌ NOT_IMPLEMENTED | ❌ NOT_RUN |

---

## 四、None / [] / 非空行为矩阵（Phase 2.10 重建）

| 输入形式 | 请求层 Pydantic | create_key L107 校验 | DB 存储 | api_key_service.py L122 条件 | 运行时 effective | 安全结论 |
|---|---|---|---|---|---|---|
| 字段省略 | default_factory→[] | `if []:` falsy → 跳过 | [] | falsy → else | role_perms(Key角色全量) | ⚠️ 未校验 Key 角色等级 |
| **JSON null** | **422 ValidationError** | N/A | N/A | N/A | N/A | **不可达** |
| 显式 [] | [] | `if []:` falsy → 跳过 | [] | falsy → else | 同上 | 同上 |
| 显式非空 | list | truthy → 校验码存在性（不校验创建者拥有）| list | truthy → 交集 | list ∩ role_perms | ⚠️ 白名单未校验创建者 |

---

## 五、42 项测试覆盖审查（Phase 2.10 从原始 TEST_DESIGN.md 逐项核实）

| 分组 | 数量 | NOT_RUN | 覆盖安全不变量 | Phase 2.9 错误 |
|---|---|---|---|---|
| T1~T15（JWT per-brand）| 15 | ✅ | I-3 | 无 |
| TAK-1~TAK-8（V-1~V-4）| 8 | ✅ | I-1 | 无 |
| TAK-9~TAK-11（正常成功）| 3 | ✅ | — | 无 |
| **TAK-12~TAK-14（空白语义）** | 3 | ✅ | APIKEY-D4 语义 | ⚠️ **Phase 2.9 错误归入 V-4 漏洞** → 原始设计明确标注"非安全漏洞" |
| TAK-15~TAK-20（已正确边界）| 6 | ✅ | — | 无 |
| TAK-21~TAK-22（生命周期）| 2 | ✅ | APIKEY-D1/D10 | 无 |
| TAK-23（JWT vs API Key）| 1 | ✅ | I-1 + I-3 | 无 |
| TAK-24~TAK-25（多品牌）| 2 | ✅ | — | 无 |
| TAK-26~TAK-27（无 brand_id）| 2 | ✅ | D6 + D8 + D9 | 无 |
| **总计** | **42** | ✅ 全部 NOT_RUN | | |

---

## 六、14 项业务决策 DAG（Phase 2.10 以 Register 阻塞链为权威源）

**拓扑验证结果（Kahn 算法）：**
| 项 | 值 |
|---|---|
| 节点总数 | 14 |
| 边总数 | 6 |
| 是否存在环 | **否** ✅ |
| 无法排序节点 | **0** |

**层级：**
```
Level 0（8 项，无前置 — 可先行）
  RBAC-D2, RBAC-D3, RBAC-D4, RBAC-D5,
  RBAC-D7 ⭐（最核心，Register 声明"所有决策的前提"）,
  APIKEY-D1, APIKEY-D2, APIKEY-D4

Level 1（3 项，前置 RBAC-D7）
  RBAC-D1, RBAC-D6, RBAC-D8

Level 2（2 项，前置 D6/D8）
  APIKEY-D7, APIKEY-D9

Level 3（1 项，保守关联 D1）
  APIKEY-D10
```

**Phase 2.9 虚构依赖纠正（4 处）：**

| # | Phase 2.9 虚构 | Register 权威 | Phase 2.10 纠正 |
|---|---|---|---|
| 1 | RBAC-D3 前置 D2 | Register 无声明 | D3 放入 Level 0 |
| 2 | RBAC-D1 前置 D2/D3 | Register 明确仅前置 **D7** | D1 仅前置 D7 |
| 3 | APIKEY-D7 Level 0 | Register 阻塞链明确前置 **RBAC-D6** | APIKEY-D7 放入 Level 2 |
| 4 | RBAC-D8 Level 0 | Register 阻塞链明确前置 **RBAC-D7** | RBAC-D8 放入 Level 1 |
| 5 | APIKEY-D9 前置 D1 | Register 仅写"关联 D8"，无前置 D1 | APIKEY-D9 保守放 Level 2 |

---

## 七、六类 Scope 一致性（Phase 2.10 审计）

| Scope | 统一定义 | 12 份文档交叉审计 |
|---|---|---|
| SYSTEM | super_admin 系统级 | ✅ 全部一致 |
| ORGANIZATION | 需明确 target_org，fail-closed | ✅ |
| BRAND | 需明确 target_brand，fail-closed 403 | ✅ |
| RESOURCE_BRAND | DB 查 resource.brand_id，fail-closed | ✅ |
| USER | 需认证但不需要 Scope 级权限 | ✅ |
| PUBLIC | 无需认证 | ✅ |

**USER ≠ PUBLIC**：USER 需要认证（require_authenticated），PUBLIC 不需要。Phase 2.10 强制约束禁止合并。

---

## 八、文档基线矩阵（Phase 2.10）

| 文件 | 真实 HEAD | 文档版本 | 权威领域 | 与 Phase 2.10 一致 |
|---|---|---|---|---|
| BUSINESS_DECISION_REGISTER.md | b1bcaea | Phase 2.5 v6 | **14 项决策唯一权威** | ✅ Phase 2.10 DAG 以此为准 |
| TEST_DESIGN.md | b1bcaea | Phase 2.5 v6 | **42 项测试唯一权威** | ✅ Phase 2.10 TEST_ID_RECONCILIATION 以此为准 |
| REMEDIATION_DESIGN.md | b1bcaea | Phase 2.6 v7（正文）| 技术设计唯一权威 | ✅ |
| Phase 2.9 治理文档 | 23f88e8 / 17ac204 | Phase 2.9 | 历史治理报告 | Phase 2.10 保留为历史 + 新建文件覆盖纠正 |
| Phase 2.10 新建 | 待定 | Phase 2.10 | 本轮权威 | ✅ |

---

## 九、交叉审计结果（Phase 2.10 执行）

| 审计项 | Phase 2.9 问题 | Phase 2.10 结果 |
|---|---|---|
| 1. V-1~V-4 对应安全不变量 | ⚠️ V-4 过度宣称 PROVEN | ✅ 正确状态 CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED |
| 2. APIKEY-D4 与 V-4 | ✅ 一致 | ✅ 一致 |
| 3. V-3 权限集合证明 | 独立于 RBAC-D7 ✅ | ✅ Phase 2.10 V4_REPROOF 确认独立 |
| 4. Phase 2.6 v7 版本 | ✅ 正文完整 | ✅ |
| 5. DAG | ⚠️ 4 处虚构 | ✅ Register 权威 + 拓扑验证无环 |
| 6. Scope 六类 | ✅ 一致 | ✅ |
| 7. AuthContext 字段 | ✅ 一致 | ✅ |
| 8. Resource Guard | ✅ 一致 | ✅ |
| 9. 多组织授权 | ✅ 一致 | ✅ |
| 10. 42 项测试覆盖 | ⚠️ Phase 2.9 映射错误 | ✅ 原始设计逐项核实 |
| 11. 测试授权状态 | ✅ NOT_RUN | ✅ NOT_RUN |
| 12. 实施授权条件 | ✅ NOT_AUTHORIZED | ✅ NOT_AUTHORIZED |
| 13. Git HEAD | ⚠️ 过期 | ✅ 区分 PREVIOUS / AUDIT / DOC_REV / SRC_INV |

---

## 十、剩余 P0/P1/P2

| 级别 | 项 | Phase 2.10 状态 | 下一步 |
|---|---|---|---|
| **P0** | V-1~V-4 源码修复未实施 | DESIGN_ONLY / NOT_IMPLEMENTED | 等待业务决策 + 正式实施授权后进入代码实施 |
| **P0** | 14 项业务决策全部 PENDING | PENDING | 签署启动 |
| **P0** | 正式实施授权 8 项前置 | NOT_AUTHORIZED | 强制修复签署 + 技术设计批准 + 安全/架构负责人确认 + 项目负责人批准 |
| **P1** | 42 项测试全部 NOT_RUN | NOT_RUN | 测试执行授权 + 实施后执行 |
| **P1** | APIKEY-D4 业务决策 | PENDING（推荐 A）| 业务签署 |
| **P2** | 历史报告 HEAD 过期（保留为历史）| 历史证据（不修改）| 接受历史状态 |
| **P2** | Scope Inventory PARTIAL=True（无自动注册表证据）| 历史正确状态 | 实施后验证 |

---

## 十一、Phase 2.10 最终结论

**`GOVERNANCE_CORRECTED / BUSINESS_DECISIONS_PENDING`**

| 维度 | 状态 |
|---|---|
| 技术设计 | ✅ **Phase 2.6 v7 闭环 + Phase 2.10 V-4 正确状态（CONDITIONAL_DESIGN_PROOF）|
| 治理文件 | ✅ **Phase 2.10 7 份新文档 + 历史保留** — 无 P0 缺陷 |
| 业务决策 | ❌ **14/14 PENDING** |
| 实施授权 | ❌ **NOT_AUTHORIZED**（8 项前置全部未满足）|
| 测试执行 | ❌ **全部 NOT_RUN** |
| V-4 状态 | ❌ **IMPLEMENTATION_NOT_VERIFIED**（设计成立但源码未实施 + 未测试）|

**与 Phase 2.8/2.9 结论相同 — 但 Phase 2.10 纠正了 Phase 2.9 的过度宣称和虚构依赖**。

---

## 十二、Phase 2.10 与 Phase 2.9 的关键差异

| 项 | Phase 2.9 | Phase 2.10 |
|---|---|---|
| V-4 最终状态 | ❌ PROVEN（过度宣称）| ✅ CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED |
| None 输入 | ❌ 声称 4 种输入 | ✅ None 不可达（Pydantic 拦截），实际 3 种可达 |
| TAK-12/13 分类 | ❌ 归入 V-4 安全漏洞 | ✅ 原始设计明确标注"非安全漏洞，APIKEY-D4 语义决策" |
| DAG 权威源 | Phase 2.9 自制（4 处虚构）| ✅ **Register 阻塞链为唯一权威源** + 拓扑验证 |
| D3 前置 | ❌ 虚构前置 D2 | ✅ D3 无前置 |
| D1 前置 | ❌ 虚构前置 D2/D3 | ✅ D1 仅前置 D7（Register 明确）|
| APIKEY-D7 前置 | ❌ 错误 Level 0 | ✅ 正确 Level 2（前置 RBAC-D6）|
| D8 前置 | ❌ 错误 Level 0 | ✅ 正确 Level 1（前置 RBAC-D7）|

---

## 十三、下一阶段建议

### 业务决策签署（Phase 2.10 DAG 权威路径）

```
立即 → Level 0（8 项并行，无前置）
  RBAC-D2/D3/D4/D5/D7 ⭐ + APIKEY-D1/D2/D4

↓ Level 1（3 项，前置 D7）
  RBAC-D1/D6/D8

↓ Level 2（2 项，前置 D6/D8）
  APIKEY-D7/D9

↓ Level 3（1 项，保守关联 D1）
  APIKEY-D10
```

### 正式实施授权前置条件（8 项全部必须有证据）

1. **强制安全修复 10 项三方签署同意**（罗聪 + 架构负责人 + 安全负责人）
2. **14 项业务决策全部 APPROVED**
3. **7 项技术设计双负责人确认**
4. **安全负责人独立代码复核**（V-1~V-4 + KP-1~KP-2）
5. **架构负责人设计一致性确认**
6. **项目负责人正式批准实施范围**
7. **创建 feature/rbac-p1-per-brand-auth 分支**
8. **42 项测试 seed 数据准备**

### 实施范围（Phase 2.10 再次声明）

| 模块 | 改动 | 文件 |
|---|---|---|
| AuthContext 扩展 | + roles_by_brand, per_brand_permissions, auth_scope | backend/app/auth/context.py |
| JWT 填充 per-brand | _build_jwt_context | backend/app/auth/middleware.py |
| API Key 填充确认 | _build_context_from_record | backend/app/auth/api_key_service.py |
| require_permission 内部 per-brand | 按 ctx.auth_scope 分支 | backend/app/auth/dependencies.py |
| declare_scope Depends | 新增 | backend/app/auth/dependencies.py |
| create_key V-1~V-4 校验 | 新增 _resolve_requester_org + brand membership + role_rank + 权限子集 + 显式子集检查（空列表回退）| backend/app/routers/api_keys.py |
| 所有路由 declare_scope | 新增 Depends | ~20 个路由文件 ~95 条路由 |

**停止**。等待业务决策签署 + 正式实施授权。

---

**— Phase 2.10 Final Report 结束 —**
