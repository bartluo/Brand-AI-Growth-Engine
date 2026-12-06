# Stage 17 / RBAC P1 / Phase 2.9 — Design Version Matrix (REVISED)

**HEAD 基线**：23f88e8（Phase 2.9 — 8 项缺陷修复后）
**上一 HEAD**：b6e3bbd（Phase 2.8）
**源码调查基线**：3196152
**生成日期**：2026-12-06
**修订日期**：2026-12-06（Phase 2.9 核实版本真实性）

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
| 7 | [IMPLEMENTATION_AUTHORIZATION_CHECKLIST](https://github.com/bartluo/Brand-AI-Growth-Engine/blob/master/STAGE_17_RBAC_P1_IMPLEMENTATION_AUTHORIZATION_CHECKLIST.md) | 23f88e8 | R3 | 2.9 | ✅ **YES** | Phase 2.8 重构 5 部分 + Phase 2.9 修订 HEAD + DAG + Scope + V-4 |
| 8 | CROSS_BRAND_ISOLATION_AUDIT | 3196152 | v1 | 1 | 参考 | 漏洞调查报告（历史证据）|
| 9 | POST_COMMIT_AUDIT_ROUND_1 | 7b5a91e | v1 | Post-Commit | 参考 | 253 文件变更审计 |

---

## 版本演进历史（Phase 2.0 → 2.9）

| Phase | Commit | 关键变化 | 遗留问题 |
|---|---|---|---|
| 2.0 | 5dbe791 | 六份设计文档初版 | 虚构 ResolvedUser 字段；role_rank 直接用于权限包含 |
| 2.1 | 2885896 | 六份交叉一致性修复 | API Key 创建者权限未深入 |
| 2.2 | 8a984fd | JWT/API Key 双通道修复 + API Key 安全审计 | V-1~V-4 首次定位 |
| 2.3 | 6249fc9 | 最终 Remediation Design + create_key 漏洞审计 | 架构仍有残留虚构 |
| 2.4 | 01057a3 | 逐品牌创建者授权 + require_role 双通道 | Session 生命周期未解决；role_rank 等级包含假设 |
| 2.5 | e7c78d9 | **清除 6 项虚构设计** | require_permission 残留"无 brand_id → 回退全局权限" |
| 2.6 | 9dcafe8 + b1bcaea | **Scope 强制声明** + **Resource Guard 分离** + **Session 方案 B** + **权限子集数学证明** + **删除 require_permission 回退** | 全部设计闭环，无虚构 |
| 2.8 | 733000c → b6e3bbd | **授权清单重构 5 部分** + 决策矩阵 + 版本矩阵 + 最终报告 | 8 项独立审查缺陷（V-4 证明/依赖循环/Scope 分类/HEAD 过期）|
| **2.9** | **23f88e8** | **8 项缺陷修复**：V-4 Reproof + DAG 重建 + Scope 6 类统一 + HEAD 全量更新 + 交付补齐 | **业务决策 14/14 仍 PENDING** |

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

## 交叉审计清单（Phase 2.9 执行 — 14 项全量覆盖）

| 审计项 | Phase 2.8 结果 | Phase 2.9 结果 | Phase 2.9 修复 | 证据 |
|---|---|---|---|---|
| AUTH 清单与技术设计 | ✅ 一致 | ✅ 一致 | HEAD 更新 + Scope 统一 | CHECKLIST R3 + REMEDIATION_DESIGN b1bcaea |
| AUTH 清单与业务决策 | ✅ 一致 | ✅ 一致 | DAG 重建消除循环 | DECISION_DEPENDENCY_MATRIX (Level 0-5) |
| V-1~V-4 对应安全不变量 | ⚠️ V-4 NOT_PROVEN | ✅ V-4 PROVEN | V4_REPROOF.md 4 种输入重建 | V4_REPROOF §四 最终证明 |
| APIKEY-D4 与 V-4 | ✅ | ✅ | APIKEY-D4 重新定义 A 选项 | V4_REPROOF §三 |
| D1~D8 决策冲突 | ⚠️ D7→D1→D7 循环 | ✅ 无循环 | DAG 重建（D7 最核心独立）| DECISION_DEPENDENCY_MATRIX |
| APIKEY-D1/D10 循环 | ⚠️ 声称互相依赖 | ✅ 独立 | 证明 D1(降级)≠D10(删除) | DECISION_DEPENDENCY_MATRIX |
| AuthContext 字段一致性 | ✅ 一致 | ✅ 一致 | — | REMEDIATION_DESIGN §二 |
| **六种 Scope 定义** | ⚠️ 部分文件 5 类 | ✅ **统一 6 类** | Phase 2.9 GOVERNANCE_CORRECTION | GOVERNANCE_CORRECTION P1-6 |
| Resource Guard 设计 | ✅ 一致 | ✅ 一致 | — | REMEDIATION_DESIGN §五 |
| 多组织授权 | ✅ 一致 | ✅ 一致 | — | REMEDIATION_DESIGN §六 |
| 42 项测试覆盖不变量 | ✅ 覆盖 | ✅ 覆盖 | V-4 Reproof 补充 | TEST_AUTHORIZATION_REVIEW |
| **测试授权状态** | ✅ NOT_RUN | ✅ NOT_RUN | — | TEST_AUTHORIZATION_REVIEW |
| **实施授权条件** | ✅ NOT_AUTHORIZED | ✅ NOT_AUTHORIZED | — | CHECKLIST R3 第四部分 |
| **Git HEAD 一致性** | ⚠️ 多处 733000c | ✅ **全部 23f88e8** | CHECKLIST L17 + 本文件 | HEAD=23f88e8 |

---

**— 文档结束 —**
