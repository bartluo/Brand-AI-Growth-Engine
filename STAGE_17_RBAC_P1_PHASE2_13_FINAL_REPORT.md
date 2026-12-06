# Stage 17 / RBAC P1 / Phase 2.13 — Final Report

**PREVIOUS_HEAD**：868b6191531d9edad83aa1090505ab12fc701d0f
**REMOTE_MASTER_HEAD**：868b6191531d9edad83aa1090505ab12fc701d0f（一致）
**AUDIT_HEAD**：待定（本轮结束时）
**SOURCE_INVESTIGATION_BASELINE**：3196152（auth 模块自 Phase 2.6 后无变更）
**LOCAL_WORKTREE_STATUS**：干净（本地验证）
**报告日期**：2026-12-06

---

## 一、Phase 2.13 目标与独立审查拒绝理由

| Phase 2.12 独立审查拒绝 | Phase 2.13 结果 |
|---|---|
| 91 组节点对重复统计 + 分类冲突 | ✅ 脚本生成规范化对 + 优先级互斥分类（4+7+8+72=91，0 冲突）|
| org_all 未追踪 super_admin 分支 | ✅ api_keys.py L92-93 完整追踪 — super_admin 跳过所有 org_all 校验 |
| org_all 未证明创建者逐品牌权限约束 | ✅ 条件拆除 — 强制 NOT_PROVEN |
| D7 权威解释冲突 | ✅ Register 三处声明交叉验证 + 优先级 |
| D7-D5 分类错误 | ✅ RELATED（关联矩阵 L50）|

---

## 二、Phase 2.13 交付（12 份治理文档）

| # | 文件 | 核心 |
|---|---|---|
| 1 | BASELINE_AUDIT | HEAD 四元组 + auth SHA 未变 |
| 2 | 91_PAIR_CANONICAL_RELATION_MATRIX | **脚本生成 91 对 + 4/7/8/72 分类** |
| 3 | RELATION_EVIDENCE_REGISTER | 每条关系原始证据链 |
| 4 | D7_AUTHORITY_RECONCILIATION | Register 三处声明交叉验证 + 优先级 |
| 5 | D7_BUSINESS_CONFIRMATION_REQUEST | A/B 选项对比 + 正式业务确认请求 |
| 6 | ORGANIZATION_ALL_SOURCE_SECURITY_AUDIT | **Phase 2.13 核心 — super_admin + org_admin 分支完整追踪** |
| 7 | ORGANIZATION_ALL_BRANCH_ANALYSIS | 三分支安全评估 |
| 8 | SECURITY_INVARIANT_ASSESSMENT | 4 项强制不变量状态（全部 NOT_PROVEN/NOT_IMPLEMENTED）|
| 9 | I2_FAIL_CLOSED_AUDIT | RBAC-D1 未决时 org_all 不被禁止 — NOT_ENFORCED |
| 10 | TEST_SCOPE_EVIDENCE_REVALIDATION | TAK-12 编号复用 + Scope INHERITED |
| 11 | CROSS_DOCUMENT_CONSISTENCY_AUDIT | 12 项审计全部通过 |
| 12 | **本文件** | Phase 2.13 汇总 |

---

## 三、91 组规范化关系矩阵（脚本验证）

```
PREREQUISITE:  4 条 （D7→D1, D7→D6, D7→D8, D6→APIKEY-D7）
RELATED:       7 条 （RBAC-D1↔D2/D3, RBAC-D2↔D3/D4, RBAC-D5↔D7, RBAC-D8↔APIKEY-D9, APIKEY-D1↔D10）
UNCLASSIFIED:  8 条 （D7 歧义相关，Register 未声明但 L63 文字暗示）
NO_DECLARED:  72 条 （Register 完全未提及）
─────────────────────
TOTAL:         91    ✅ UNIQUE_PAIR_COUNT=91
```

**Phase 2.12 错误**：
- RELATED 错误登记了 9 条无证据关系 → Phase 2.13 纠正为 NO_DECLARED
- D7-D5 错误标记为 UNCLASSIFIED → Phase 2.13 纠正为 RELATED

---

## 四、D7 权威关系结论

| D7 ↔ | Phase 2.13 分类 | 证据 |
|---|---|---|
| D1 | **PREREQUISITE** | 阻塞链 L66 → |
| D6 | **PREREQUISITE** | 阻塞链 L64 → |
| D8 | **PREREQUISITE** | 阻塞链 L67 → |
| D5 | **RELATED** | 关联矩阵 L50 |
| D2/D3/D4/APIKEY-D1/D2/D4/D9/D10 | **UNCLASSIFIED** | 关联矩阵未声明 + 阻塞链未展开 |

**Phase 2.13 DAG（4 条正式 PREREQUISITE）**：
```
Level 0 (10): RBAC-D2, D3, D4, D5, D7 ⭐ + APIKEY-D1, D2, D4, D9, D10
Level 1 (3):  RBAC-D1, D6, D8
Level 2 (1):  APIKEY-D7
```

---

## 五、Organization_All 安全证明（Phase 2.13 核心纠正）

### Phase 2.12 错误

Phase 2.12 只追踪了 org_admin 创建者分支（分支 B），**完全遗漏了 super_admin 创建者分支（分支 A）**：

```python
# api_keys.py L92-93 — Phase 2.12 未追踪
if body.brand_scope_mode == "organization_all":
    if not ctx.is_super_admin:   # ← super_admin 跳过下面所有校验
        if ctx.org_id != body.org_id: ...
        if ctx.role_code != "org_admin": ...
```

### Phase 2.13 完整追踪

| 分支 | 身份 | org_all 校验 | 安全不变量 |
|---|---|---|---|
| **A (super_admin)** | ctx.is_super_admin=True | **跳过所有 L93-97 校验** | 理论上成立（role_code 限制 + 运行时裁剪）但无显式校验 |
| **B (org_admin)** | ctx.is_super_admin=False + role_code=org_admin | L94 org_id 匹配 + L96-97 role_code 校验 | 条件性成立（依赖 RBAC-D7 等级包含）|
| **C (其他)** | — | L96-97 → 403 拒绝 | ✅ 被拒绝 |

### 强制结论

```
ORGANIZATION_ALL_SECURITY_STATUS = NOT_PROVEN
SECURITY_INVARIANT_VIOLATION = POTENTIAL_SOURCE_LEVEL_VIOLATION
```

原因：
1. Service 层 `create_api_key` 签名**无 creator 参数** — 不知道创建者是谁
2. AuthContext 无 per-brand 字段 — 架构上无法实现 per-brand 权限隔离
3. super_admin 分支**无显式创建者逐品牌权限校验** — 完全依赖隐含等级包含假设
4. I-2 fail-closed（RBAC-D1 未决时禁止 org_all）**当前源码未实现**

### 强制不变量 I-2

```
I2_FAIL_CLOSED_STATUS = NOT_ENFORCED
I2_BUSINESS_APPROVAL = NOT_SIGNED
```

---

## 六、auth 模块架构缺陷（Phase 2.11/2.12/2.13 一致）

| 缺陷 | 源码位置 | Phase 2.13 状态 |
|---|---|---|
| AuthContext 缺失 roles_by_brand / per_brand_permissions / auth_scope | context.py | ❌ 未变 |
| resolver.permission_codes 全局并集（KP-1/KP-2）| resolver.py L120-131 | ❌ 未变 |
| require_permission 用全局并集 | dependencies.py | ❌ 未变 |
| middleware L81 next(iter) 多 org bug | middleware.py L81 | ❌ 未变 |
| Resource Guard 只有品牌层隔离 | resource_guard.py | ❌ 未变 |
| api_key_service.py 无 creator 参数 | api_key_service.py L55 | ❌ 未变 |

---

## 七、最终综合状态

| 项目 | Phase 2.13 结果 |
|---|---|
| Git 基线 | ✅ PREVIOUS_HEAD = REMOTE_MASTER_HEAD = 868b619 |
| 91 组节点对 | ✅ UNIQUE_PAIR_COUNT=91 / DUPLICATE=0 |
| 关系分类 | ✅ 4 PREREQUISITE + 7 RELATED + 8 UNCLASSIFIED + 72 NO_DECLARED |
| D7 歧义 | ❌ **AMBIGUOUS_PENDING_CONFIRMATION** |
| org_all 安全 | ❌ **NOT_PROVEN**（super_admin 分支无显式校验 + Service 层无 creator 参数）|
| I-2 fail-closed | ❌ **NOT_ENFORCED** |
| Restricted V-4 | ⚠️ CONDITIONAL_DESIGN_PROOF（已继承 Phase 2.11）|
| Scope 源码 | ❌ BRAND/ORGANIZATION NOT_IMPLEMENTED |
| 源码变更 | ✅ 零 |
| 业务签署 | ✅ 不执行（14/14 PENDING）|
| 实施授权 | ✅ 不产生 |

### 综合状态

**`GOVERNANCE_CORRECTION_PENDING`**

---

## 八、Phase 2.8 → 2.13 治理演进（完整轨迹）

| Phase | HEAD | 独立审查结果 | 关键纠正 |
|---|---|---|---|
| 2.8 | b6e3bbd | — | 5 部分授权清单 |
| 2.9 | 23f88e8 | — | 8 缺陷修复 |
| 2.10 | 1a75f3e | — | V-4 状态纠正 |
| 2.11 | 524c3f7 | — | DAG 纠正 + Scope 源码审计 |
| 2.12 | 868b619 | **NOT ACCEPTED** | — |
| **2.13** | 待定 | **待定** | ✅ 91 对规范化 + super_admin 分支追踪 + I-2 明确 + D7 三处声明 |

---

## 九、下一步建议

| 优先级 | 任务 | 阻塞 |
|---|---|---|
| **P0** | D7 业务确认（产品+架构负责人）| UNCLASSIFIED 的 8 项决策 |
| **P0** | RBAC-D1 签署（org_admin 继承规则）| org_all V-4 条件性证明 |
| **P0** | Service 层添加 creator 参数（源码实施前置）| Restricted + org_all |
| **P1** | I-2 fail-closed 实现（create_key 加 RBAC-D1 签署检查）| org_all 安全 |
| **P1** | AuthContext 扩展 per-brand 字段 | Scope per-brand 实现 |
| **P1** | 14 项业务决策正式签署 | 实施授权前置 |

---

## 十、执行声明

```
源码变更: 0（auth 模块自 3196152 后无变更）
测试执行: NOT_RUN
业务签署: 不执行
实施授权: 不产生
Push: 未经项目负责人明确授权，不自动推送
```

**停止**。等待项目负责人审查 + 明确 git add/commit/push 授权。

---

**— Phase 2.13 Final Report 结束 —**
