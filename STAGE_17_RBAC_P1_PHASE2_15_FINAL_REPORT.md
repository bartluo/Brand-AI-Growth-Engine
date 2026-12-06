# STAGE 17 — RBAC P1 — Phase 2.15 Final Report

| Git 四元组 | 值 |
|---|---|
| PREVIOUS_PHASE_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| AUDIT_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |
| 本轮工作树 | 初始干净 → 修改 `generate_pairs.py` + 新建 `test_generate_pairs.py` + 新建 10 份 md → **尚未 commit** |

---

## 0. 执行摘要

Phase 2.15 的核心工作是**重建 `generate_pairs.py` 的 Register 解析链路**，删除 Phase 2.14 遗留的三组硬编码关系常量（`REGISTER_RELATED` / `REGISTER_PREREQUISITE` / `D7_AMBIGUOUS_NODES`），改用三个从 Register 原文动态解析的函数：`parse_related_from_matrix(lines)` / `parse_prerequisite_from_tree(lines)` / `detect_d7_ambiguity(lines)`。

重建后：
- **输出与 Phase 2.14 完全一致**（RELATED=3, PREREQUISITE=4, UNCLASSIFIED=9, NO_DECLARED=75, TOTAL=91），但数据来源**真实**。
- 20 项 pytest 测试**全部 PASS**，覆盖解析正确性、失败关闭（exit 11/13）、边界、确定性、交叉验证。
- 15 项脚本 assert**全部 PASS**。
- `backend/` 下 **0 变更**，Migration **0 变更**，业务测试 **0 变更**。

**最终状态**: `GOVERNANCE_CORRECTION_COMPLETED_PENDING_BUSINESS_CONFIRMATION`

---

## 1. Git 与文件变更

### 1.1 HEAD 位置

- 前序阶段 HEAD = `3e774b2553d4d977890a54213256dff663476524`
- 本轮**尚未 commit**，工作树未提交

### 1.2 修改文件清单

| 文件 | 变更类型 | 变更内容 |
|---|---|---|
| `generate_pairs.py` | **修改** | 删除三硬编码常量 → 新增三解析函数 + 失败关闭增强 + 15 项 assert + 完整 CLI 输出 |
| `test_generate_pairs.py` | **新建** | 20 项 pytest 测试，覆盖解析/去重/失败关闭/确定性/交叉 |
| 10 份治理文档 | **新建** | 见下文 |

### 1.3 治理文档清单（本轮新建 10 份）

| # | 文件名 | 内容 |
|---|---|---|
| 1 | `STAGE_17_RBAC_P1_PHASE2_15_BASELINE_AUDIT.md` | Git 四元组、改动清单 |
| 2 | `STAGE_17_RBAC_P1_PHASE2_15_D7_AUTHORITY_RECONCILIATION.md` | D7 歧义节点清单与阻塞链覆盖核对 |
| 3 | `STAGE_17_RBAC_P1_PHASE2_15_RELATION_SOURCE_EVIDENCE_REGISTER.md` | 10 条明确来源关系逐条 evidence |
| 4 | `STAGE_17_RBAC_P1_PHASE2_15_RELATION_STATISTICS_REPORT.md` | 四类统计 |
| 5 | `STAGE_17_RBAC_P1_PHASE2_15_CANONICAL_91_PAIR_MATRIX.md` | 91 对完整矩阵 |
| 6 | `STAGE_17_RBAC_P1_PHASE2_15_PARSER_TEST_REPORT.md` | **本批次后 5 份之一**（20 项测试记录） |
| 7 | `STAGE_17_RBAC_P1_PHASE2_15_ORGANIZATION_ALL_SOURCE_FACT_AUDIT.md` | **本批次后 5 份之二**（路由层/Service 层源码事实） |
| 8 | `STAGE_17_RBAC_P1_PHASE2_15_PHASE214_ERRATA.md` | **本批次后 5 份之三**（5 项被证伪结论） |
| 9 | `STAGE_17_RBAC_P1_PHASE2_15_CROSS_DOCUMENT_CONSISTENCY_AUDIT.md` | **本批次后 5 份之四**（10 项交叉审计 + 三版对比） |
| 10 | `STAGE_17_RBAC_P1_PHASE2_15_FINAL_REPORT.md` | **本文件** |

### 1.4 未变更清单

| 维度 | 数量 | 说明 |
|---|---|---|
| `backend/` 下 .py 文件 | **0** | 本轮只修改根目录治理脚本 |
| Alembic Migration | **0** | 本轮不涉及 DB Schema 变更 |
| backend 业务测试 | **0** | 本轮不涉及业务逻辑变更 |
| Phase 2.13/2.14 历史文档 | **0** | 历史冻结，不做就地修改 |

---

## 2. generate_pairs.py 重建关键事实

### 2.1 删除的硬编码常量（Phase 2.14 残留）

| 常量 | 原值 | Phase 2.15 处理 |
|---|---|---|
| `REGISTER_RELATED` | 3 条 tuple | **删除** → 改由 `parse_related_from_matrix(lines)` 从 Register §三 解析 |
| `REGISTER_PREREQUISITE` | 4 条 tuple | **删除** → 改由 `parse_prerequisite_from_tree(lines)` 从 Register §四 解析 |
| `D7_AMBIGUOUS_NODES` | 9 节点 list | **删除** → 改由 `detect_d7_ambiguity(lines)` 从 L63 文字检测 |

### 2.2 新增的三个解析函数

| 函数 | 输入 | 输出 | 验证机制 |
|---|---|---|---|
| `parse_related_from_matrix(lines)` | Register 全文行列表 | RELATED 3 条 + 解析错误 | 双节点同时出现在原文行（L166–L171） |
| `parse_prerequisite_from_tree(lines)` | Register 全文行列表 | PREREQUISITE 4 条 + 解析错误 | ASCII 树缩进递归下降 + 父子节点原文验证（L314–L327） |
| `detect_d7_ambiguity(lines)` | Register 全文行列表 | (found, excerpt, line_no) | L63 "所有决策的前提" 文字检测（L361–L372） |

### 2.3 分类优先级（严格互斥）

```
1. PREREQUISITE          — 方向明确（§四 阻塞链）
2. RELATED                — 关联矩阵双节点验证（§三）
3. UNCLASSIFIED(D7 歧义)  — RBAC-D7 且不在阻塞链/关联矩阵中（L63 泛化声明）
4. NO_DECLARED           — 前三类均未命中
```

### 2.4 失败关闭 exit codes

| Exit Code | 触发条件 | 代码位置 |
|---|---|---|
| 1 | Register 文件不存在 | L67 |
| 2 | Register 过短（<10 行） | L73 |
| 11 | §三 关联矩阵解析错误 | L571–L573 |
| 12 | §四 阻塞链解析错误 | L574–L576 |
| 13 | RELATED 解析数 < 2 | L579–L581 |
| 14 | PREREQUISITE 解析数 < 1 | L582–L584 |
| 15 | 解析到的节点不在 NODES_SET | L594–L597 |
| 20 | 15 项 assert 全部失败 | L707 |

---

## 3. 真实解析结果

### 3.1 四类统计

| 类型 | 数量 | 来源 |
|---|---|---|
| **PREREQUISITE** | **4** | §四 阻塞链 ASCII 树 |
| **RELATED** | **3** | §三 关联矩阵 Markdown 表格 |
| **UNCLASSIFIED_PENDING_CONFIRMATION** | **9** | L63 "所有决策的前提" 歧义 + 排除已明确声明 |
| **NO_DECLARED_RELATIONSHIP** | **75** | §三 + §四 完整检查后未命中 |
| **TOTAL** | **91** | C(14,2) = 91 |

### 3.2 4 条 PREREQUISITE（Register 阻塞链声明）

| 方向 | Register 行 |
|---|---|
| RBAC-D7 → RBAC-D6 | L63–L64 |
| RBAC-D7 → APIKEY-D7 | L63–L65 |
| RBAC-D7 → RBAC-D1 | L63–L66 |
| RBAC-D7 → RBAC-D8 | L63–L67 |

### 3.3 3 条 RELATED（Register 关联矩阵声明）

| Pair | Register 行 |
|---|---|
| APIKEY-D1 ↔ APIKEY-D10 | **L56** |
| APIKEY-D9 ↔ RBAC-D8 | **L53** |
| APIKEY-D7 ↔ RBAC-D6 | **L51** |

### 3.4 9 条 UNCLASSIFIED（D7 歧义节点）

涉及 D7 的歧义节点：**D2, D3, D4, D5, APIKEY-D1, APIKEY-D2, APIKEY-D4, APIKEY-D9, APIKEY-D10**

---

## 4. 测试结果

### 4.1 治理脚本测试（`test_generate_pairs.py`）

| 维度 | 值 |
|---|---|
| 框架 | pytest 9.1.1 |
| 测试总数 | **20** |
| 结果 | **20/20 PASSED** ✅ |
| 执行时间 | ~0.06s |
| 隔离性 | 不连接 DB、不调用业务 API、纯离线治理脚本测试 |

覆盖：解析正确性（T1/T1b/T2/T3/T4）、失败关闭（T5/T6/T10/T13/T14）、边界去重（T7/T8）、D7 歧义（T9）、行号范围（T12）、总和守恒（T15）、交叉事实（T11/T16）。

### 4.2 脚本自身断言（15 项）

A1–A15 **全部 PASS**。包括节点数/对数锁定、无重复、五类之和、RELATED 双节点验证、PREREQUISITE 方向验证、字典序确定性、证据行号范围、无未知节点、D7 歧义无擅自解决、NO_DECLARED 数守恒。

---

## 5. Organization_All 源码事实纠正

### 5.1 路由层实际做了什么

| 检查 | 状态 |
|---|---|
| `require_permission("api_key.manage")` — 权限码存在性（**不查请求者是否拥有**） | ✅ 已实现 |
| `role_code != super_admin` 硬拒绝 | ✅ 已实现 |
| `organization_all → super_admin 或 (org_admin + 同 org)` | ✅ 已实现 |
| 角色存在性查 Role 表 | ✅ 已实现 |
| 权限码存在性查 Permission 表 | ✅ 已实现 |
| `created_by=ctx.user_id` 传给 Service | ✅ 已实现 |
| **V-3** 权限码是否被创建者拥有 | ❌ **未实现** |

### 5.2 Service 层实际做了什么

| 检查 | 状态 |
|---|---|
| `created_by: uuid.UUID \| None` 接收创建者 ID | ✅ 已实现（L52） |
| `role_code != super_admin` 再次硬拒绝 | ✅ 已实现（L68–L69） |
| `brand_scope_mode` 枚举合法性 | ✅ 已实现（L70–L71） |
| `organization_all` 不允许 scoped_brand_ids | ✅ 已实现（L72–L73） |
| 显式品牌必须归属 org | ✅ 已实现（L77–L84） |
| **V-1** created_by 有效性 | ❌ **未实现** |
| **V-2** AuthContext 感知 | ❌ **未实现** |
| 权限码是 role 可用权限的子集 | ❌ **未实现** |

### 5.3 安全状态

```
ORGANIZATION_ALL_SECURITY_STATUS = NOT_PROVEN
```

---

## 6. 固定最终状态

| 状态变量 | 值 | 说明 |
|---|---|---|
| `RBAC_D7_SCOPE` | `AMBIGUOUS_PENDING_CONFIRMATION` | L63 "所有决策的前提" vs 阻塞链仅 3 项展开，保留歧义 |
| `D7_BUSINESS_DECISION` | `NOT_SIGNED` | 业务负责人尚未确认 D7 真实范围 |
| `ORGANIZATION_ALL_SECURITY_STATUS` | `NOT_PROVEN` | V-1/V-2/V-3 三个不变式未满足 |
| `I2_FAIL_CLOSED_STATUS` | `NOT_ENFORCED` | 本轮只覆盖治理脚本自身的失败关闭；业务层 I2 需独立验证 |
| `IMPLEMENTATION_AUTHORIZATION` | `NOT_AUTHORIZED` | 本轮是治理纠正，不是业务代码修改 |
| `TEST_EXECUTED` | `NOT_RUN` | backend 业务测试**未执行**（本轮不涉及业务代码变更） |
| `GOVERNANCE_SCRIPT_TEST_EXECUTED` | **YES** | `pytest test_generate_pairs.py -v` |
| `GOVERNANCE_SCRIPT_TEST_PASSED` | **YES** | 20/20 PASS |

---

## 7. 20 个强制问题逐一回答

### Q1：本轮是否修改了 backend/ 下任何 .py 文件？
**回答**: NO。`generate_pairs.py` 和 `test_generate_pairs.py` 都在仓库根目录，不在 `backend/` 内。
**分类**: SOURCE_FACT

### Q2：本轮是否新增了 Alembic Migration？
**回答**: NO。无 DB Schema 变更。
**分类**: SOURCE_FACT

### Q3：Phase 2.14 的三组硬编码常量是否已删除？
**回答**: YES。`REGISTER_RELATED` / `REGISTER_PREREQUISITE` / `D7_AMBIGUOUS_NODES` 全部删除。
**分类**: SOURCE_FACT

### Q4：RELATED 现在来自 Register 原文还是硬编码？
**回答**: Register 原文。由 `parse_related_from_matrix(lines)` 从 §三 关联矩阵 Markdown 表格解析。
**分类**: SOURCE_FACT

### Q5：PREREQUISITE 方向如何从 Register 推导？
**回答**: 由 `parse_prerequisite_from_tree(lines)` 从 §四 阻塞链 ASCII 树的缩进层级递归下降推导父子方向。
**分类**: SOURCE_FACT

### Q6：D7 歧义节点清单现在如何生成？
**回答**: `detect_d7_ambiguity(lines)` 检测 L63 "所有决策的前提" 文字后，在 `build_all_pairs()` 中自动选出 D7 已明确声明（阻塞链 + 关联矩阵）之外的所有 D7-pair 标记为 UNCLASSIFIED。
**分类**: SOURCE_FACT

### Q7：分类优先级是什么？
**回答**: PREREQUISITE > RELATED > UNCLASSIFIED(D7 歧义) > NO_DECLARED。严格互斥。
**分类**: DERIVED_RESULT（优先级在 `build_all_pairs()` L388–L392 注释定义）

### Q8：91 对是否完整覆盖所有 14 节点的无向组合？
**回答**: YES。`EXPECTED_PAIR_COUNT = C(14,2) = 91`，A3 断言 `len(results) == 91`，A4/A5 断言唯一且无重复，T2c 遍历所有 combinations 覆盖。
**分类**: SOURCE_FACT

### Q9：14 节点完整吗？是否增删？
**回答**: YES，节点集合固定为 `NODES = ("RBAC-D1"... "RBAC-D8", "APIKEY-D1", "APIKEY-D2", "APIKEY-D4", "APIKEY-D7", "APIKEY-D9", "APIKEY-D10")`。Phase 2.10–2.15 未变更。
**分类**: SOURCE_FACT

### Q10：真实解析出的 PREREQUISITE 有几条？方向？
**回答**: 4 条。方向由阻塞链确定：D7→D1 / D7→D6 / D7→D8 / D7→APIKEY-D7。
**分类**: SOURCE_FACT

### Q11：真实解析出的 RELATED 有几条？各自 Register 行号？
**回答**: 3 条。APIKEY-D1↔APIKEY-D10 L56 / APIKEY-D9↔RBAC-D8 L53 / APIKEY-D7↔RBAC-D6 L51。
**分类**: SOURCE_FACT

### Q12：UNCLASSIFIED 的 9 组是否全部涉及 D7？
**回答**: YES。A14 断言强制所有 UNCLASSIFIED_PENDING_CONFIRMATION 都含 RBAC-D7；T9 断言精确 9 组且每组都含 RBAC-D7。
**分类**: SOURCE_FACT

### Q13：RELATE 和 PREREQUISITE 是否有交叉覆盖？
**回答**: 有 3 对（RBAC-D7↔D1, D7↔D6, D7↔D8）在关联矩阵中被声明为 RELATED，但在阻塞链中被声明为 PREREQUISITE。由于分类优先级 PREREQUISITE > RELATED，最终分类取 PREREQUISITE，RELATED 仅剩 3 对无方向声明的。
**分类**: DERIVED_RESULT

### Q14：失败关闭测试覆盖了哪些 exit code？
**回答**: T10 覆盖 exit 1（Register 不存在）、T5 覆盖 exit 2（文件过短）、T6 覆盖 exit 11（非法节点解析错误）、T13/T14 覆盖 exit 13/14（RELATED 或 PREREQUISITE 计数不足）。
**分类**: SOURCE_FACT

### Q15：20 项测试的隔离性声明？
**回答**: `test_generate_pairs.py` 只 import `generate_pairs` 模块，不连接 DB、不调用业务 API、不修改 backend/ 下任何文件。临时 Register 通过 `tempfile.mkstemp` 创建、`os.unlink` 清理。与 `backend/tests/` 下的业务测试严格隔离。
**分类**: SOURCE_FACT

### Q16：路由层 `require_permission("api_key.manage")` 实际做了什么检查？
**回答**: 只查权限码 `"api_key.manage"` 是否存在于 Permission 表中，**不查请求者是否真正拥有该码**。
**分类**: SOURCE_FACT（`api_keys.py` L86 依赖注入 + `dependencies.py` 实现）

### Q17：Service 层不检查哪些安全不变式？
**回答**: V-1（created_by 对应用户是否存在）、V-2（AuthContext 感知）、权限码是否是 role 可用权限的子集、权限码是否是 created_by 自身权限的子集。
**分类**: SOURCE_FACT（`api_key_service.py` L47–L104 全量通读）

### Q18：D7 的业务状态是什么？
**回答**: `NOT_SIGNED`。Register L63 写的是"所有决策的前提"但阻塞链只展开了 3 项，冲突未被业务负责人裁决，保留 `AMBIGUOUS_PENDING_CONFIRMATION`。
**分类**: BUSINESS_DECISION_PENDING

### Q19：organization_all 的安全不变式 ORG_ALL-3（权限码包含关系）是否满足？
**回答**: NO。路由层和 Service 层均未检查 Key 的 permission_codes 是否是请求者自身拥有权限集合的子集。
**分类**: SOURCE_FACT + DERIVED_RESULT

### Q20：本轮最终状态是什么？
**回答**: `GOVERNANCE_CORRECTION_COMPLETED_PENDING_BUSINESS_CONFIRMATION`。治理脚本从硬编码重建为 Register 动态解析，测试全 PASS；但 D7 业务状态、organization_all 安全状态均未闭环，backend 业务测试未执行。
**分类**: BUSINESS_DECISION_PENDING（最终状态是治理层自我评估，非业务签字）

---

## 8. 下一步建议

| 优先级 | 行动 | 负责方 |
|---|---|---|
| P0 | 提交 Phase 2.15 commit（需签名确认） | 治理负责人 |
| P0 | 业务负责人签署 D7 真实范围 | 业务负责人 |
| P1 | 规划 V-1/V-2/V-3 安全不变式修复方案 | 安全负责人 |
| P1 | 执行 backend 业务测试（当前为 NOT_RUN） | QA 负责人 |
| P2 | 将 Phase 2.15 文档合并到仓库主分支 | Git 管理员 |

---

**执行声明**: 本 Final Report 由 `python generate_pairs.py`（exit 0, 15/15 assert PASS）、`python -m pytest test_generate_pairs.py -v`（20/20 PASS）、手动逐行核对 `api_keys.py` L85–L131 和 `api_key_service.py` L47–L104、Glob 匹配 Phase 2.13/2.14/2.15 文档清单、Grep 搜索硬编码常量零命中驱动。**未修改 backend/ 下任何文件，未修改 Phase 2.13/2.14 历史文档，本轮尚未 commit。**

*报告生成时间：2026-12-06*
