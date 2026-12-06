# Stage 17 / RBAC P1 / Phase 2.8 — Design Version Matrix

**HEAD 基线**：733000c
**源码调查基线**：3196152
**生成日期**：2026-12-06

---

## 唯一权威版本矩阵

| # | 文件 | 最新 HEAD | 文档版本 | Phase | 可作为实施依据 | 备注 |
|---|---|---|---|---|---|---|
| 1 | [REMEDIATION_DESIGN](https://github.com/bartluo/Brand-AI-Growth-Engine/blob/master/STAGE_17_RBAC_P1_PHASE2_REMEDIATION_DESIGN.md) | b1bcaea | v7 | 2.6 v7 | ✅ **YES** | require_permission 删除回退 + declare_scope Depends 设计 |
| 2 | [FINAL_REPORT](https://github.com/bartluo/Brand-AI-Growth-Engine/blob/master/STAGE_17_RBAC_P1_PHASE2_FINAL_REPORT.md) | 9dcafe8 | v7 | 2.6 | ✅ **YES** | REMEDIATION_DESIGN 的配套审查报告 |
| 3 | [BUSINESS_DECISION_REGISTER](https://github.com/bartluo/Brand-AI-Growth-Engine/blob/master/STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md) | b1bcaea | v7 | 2.6 v7 | ✅ **YES** | 14 项决策唯一权威编号源 |
| 4 | [PERMISSION_SCOPE_INVENTORY](https://github.com/bartluo/Brand-AI-Growth-Engine/blob/master/STAGE_17_RBAC_P1_PHASE2_PERMISSION_SCOPE_INVENTORY.md) | b1bcaea | v7 | 2.6 v7 | ✅ **YES** | Scope 强制声明模型 + 路由清单（PARTIAL=True，无自动注册表证据）|
| 5 | [API_KEY_AUTHORIZATION_DESIGN](https://github.com/bartluo/Brand-AI-Growth-Engine/blob/master/STAGE_17_RBAC_P1_PHASE2_API_KEY_AUTHORIZATION_DESIGN.md) | b1bcaea | v7 | 2.6 v7 | ✅ **YES** | API Key 创建者权限 + 权限交集逻辑 + 空白 permission_codes 语义 |
| 6 | [TEST_DESIGN](https://github.com/bartluo/Brand-AI-Growth-Engine/blob/master/STAGE_17_RBAC_P1_PHASE2_TEST_DESIGN.md) | b1bcaea | v7 | 2.6 v7 | ✅ **YES** | T1~T15 + TAK-1~TAK-27 = 42 项（全部 NOT_RUN）|
| 7 | [IMPLEMENTATION_AUTHORIZATION_CHECKLIST](https://github.com/bartluo/Brand-AI-Growth-Engine/blob/master/STAGE_17_RBAC_P1_IMPLEMENTATION_AUTHORIZATION_CHECKLIST.md) | 733000c | R2 | 2.8 | ✅ **YES** | 本轮重构为 5 部分（Phase 2.8 权威授权基准）|
| 8 | CROSS_BRAND_ISOLATION_AUDIT | 3196152 | v1 | 1 | 参考 | 漏洞调查报告（历史证据）|
| 9 | POST_COMMIT_AUDIT_ROUND_1 | 7b5a91e | v1 | Post-Commit | 参考 | 253 文件变更审计 |

---

## 版本演进历史（Phase 2.0 → 2.8）

| Phase | Commit | 关键变化 | 遗留问题 |
|---|---|---|---|
| 2.0 | 5dbe791 | 六份设计文档初版 | 虚构 ResolvedUser 字段；role_rank 直接用于权限包含 |
| 2.1 | 2885896 | 六份交叉一致性修复 | API Key 创建者权限未深入 |
| 2.2 | 8a984fd | JWT/API Key 双通道修复 + API Key 安全审计 | V-1~V-4 首次定位 |
| 2.3 | 6249fc9 | 最终 Remediation Design + create_key 漏洞审计 | 架构仍有残留虚构 |
| 2.4 | 01057a3 | 逐品牌创建者授权 + require_role 双通道 | Session 生命周期未解决；role_rank 等级包含假设 |
| 2.5 | e7c78d9 | **清除 6 项虚构设计**（request.state._body_cache / user_brand_permissions[bid].permission_codes 等）| require_permission 残留"无 brand_id → 回退全局权限" |
| 2.6 | 9dcafe8 + b1bcaea | **Scope 强制声明** + **Resource Guard 分离** + **Session 生命周期方案 B 选定** + **权限子集数学证明（独立于 role_rank）** + **删除 require_permission 回退** | 全部设计闭环，无虚构 |
| 2.8 | 733000c → 当前 | **授权清单重构**（5 部分分离：强制修复 / 业务决策 / 技术设计 / 实施授权 / 测试授权）| 业务决策全部未签署 |

---

## 状态判定

| 维度 | 状态 | 原因 |
|---|---|---|
| 技术设计一致性 | ✅ 已闭环 | Phase 2.6 v7 所有 P0 设计已解决（Scope / Resource Guard / Session / 权限子集证明）|
| 技术设计 vs 源码事实 | ✅ 已核实 | 无虚构字段、方法、Middleware 行为（Phase 2.5 已清除）|
| 业务决策签署 | ❌ **14/14 PENDING** | 全部未签署（阻塞实施）|
| 强制安全修复签署 | ❌ **0/10** | 未开始签署（第一部分）|
| 技术设计批准 | ❌ **0/7** | 未开始确认（第三部分）|
| 实施授权 | ❌ **NOT_AUTHORIZED** | 8 项前置条件全部未满足 |
| 测试执行 | ❌ **NOT_AUTHORIZED** | 42 项全部 NOT_RUN |

**整体结论**：`GOVERNANCE_CORRECTED / BUSINESS_DECISIONS_PENDING`
治理文件已完成 Phase 2.8 重构，可进入业务决策签署流程。**不能授权实施**。

---

## 交叉审计清单（Phase 2.8 执行）

| 审计项 | Phase 2.8 结果 | 证据 |
|---|---|---|
| AUTH 清单与技术设计 | ✅ 一致 | 第一部分 10 项强制修复 对应 REMEDIATION_DESIGN v7 |
| AUTH 清单与业务决策 | ✅ 一致 | 14 项决策 对应 BUSINESS_DECISION_REGISTER v7 |
| V-1~V-4 对应安全不变量 | ✅ 完整 | I-1~I-4 四项不变量分别覆盖 |
| D1~D8 决策冲突 | ✅ 无冲突 | DECISION_DEPENDENCY_MATRIX 已建模 |
| AuthContext 字段一致性 | ✅ 一致 | 三份文件（REMEDIATION / FINAL_REPORT / BUSINESS_DECISION_REGISTER）引用相同字段列表 |
| Scope 定义一致性 | ✅ 一致 | 六份文件引用相同 6 类 Scope |
| Resource Guard 设计一致性 | ✅ 一致 | REMEDIATION_DESIGN §五 与 PERMISSION_SCOPE_INVENTORY 交叉引用 |
| 测试设计覆盖安全不变量 | ✅ 覆盖 | 42 项测试全部 NOT_RUN，设计文档覆盖 V-1~V-4 + KP-1~KP-2 |
| Git HEAD 一致性 | ✅ 一致 | 所有 Phase 2.6+ 文档 HEAD 统一为 b1bcaea/9dcafe8（分别标明）|
| NOT_RUN / NOT_IMPLEMENTED 无虚假 | ✅ 无虚假 | 全部 42 项测试 = NOT_RUN；全部技术设计 = DESIGN_PROPOSED |
| 业务决策未签署状态 | ✅ 无虚假 | 全部 14 项 = PENDING，无自行选择 |
| 实施授权范围清晰 | ✅ 清晰 | 第四部分明确"NOT_AUTHORIZED" + 8 项前置条件 + 实施范围 |

---

**— 文档结束 —**
