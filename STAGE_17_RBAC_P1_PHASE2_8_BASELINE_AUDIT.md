# Stage 17 / RBAC P1 / Phase 2.9 — Baseline Audit

**HEAD 基线**：b6e3bbdadf722a02850646c28b82a0d656a9fbdf
**Previous HEAD**：733000c9f84cd180b9b3ad389a56b0bf2a641fca
**源码调查基线**：319615241cb33f961905653af0ec831e7060aab1
**工作树状态**：干净
**审计日期**：2026-12-06

---

## Git 历史（HEAD=b6e3bbd）

```
b6e3bbd  Phase 2.8 — Authorization Governance Correction（4 files +791/-258）
733000c  Authorization Checklist 初版
b1bcaea  Phase 2.6 v7 — require_permission 回退删除 + declare_scope Depends
9dcafe8  Phase 2.6 — Scope + Resource Guard + Session + 权限子集
e7c78d9  Phase 2.5 — 清除 6 项虚构设计
01057a3  Phase 2.4 — 逐品牌创建者授权
6249fc9  Phase 2.3 — 最终 Remediation Design + 漏洞审计
8a984fd  Phase 2.2 — 双通道修复 + API Key 审计
2885896  Phase 2.1 — 六份交叉一致性修复
5dbe791  Phase 2 — 跨品牌隔离设计
3196152  文档起点 — Post-Commit Audit + 漏洞报告
```

---

## Phase 2 六份设计文档 Git 事实核查（Phase 2.9 重新核实）

| # | 文件 | 最新 HEAD | 最后修改提交说明 | 实际标题中的 Phase 编号 | 正文是否包含 Phase 2.6 v7 关键内容 | 可作为实施依据 |
|---|---|---|---|---|---|---|
| 1 | REMEDIATION_DESIGN.md | b1bcaea | Phase 2.6 v7 — 删除 require_permission 回退 + declare_scope Depends | Phase 2.4→v6（标题未更新到 v7）| ✅ **是**：Phase 2.6 v7 核心修订在 b1bcaea 中已追加到正文（§四~§七），标题未改但正文完整 | ✅ YES |
| 2 | FINAL_REPORT.md | 9dcafe8 | Phase 2.6 — Scope + Resource Guard + Session | Phase 2.6 | ✅ **是**：9dcafe8 是 Phase 2.6 主提交，b1bcaea 未触及此文件 | ✅ YES |
| 3 | BUSINESS_DECISION_REGISTER.md | b1bcaea | Phase 2.6 v7 — HEAD 统一到 9dcafe8 | Phase 2.5 v6 | ✅ **是**：14 项决策编号 + I-1~I-3 不变量完整 | ✅ YES |
| 4 | PERMISSION_SCOPE_INVENTORY.md | b1bcaea | Phase 2.6 v7 — HEAD 修正 + PARTIAL=True 降级 | Phase 2.5 | ✅ **是**：PARTIAL=True 已明确 | ✅ YES |
| 5 | TEST_DESIGN.md | b1bcaea | Phase 2.6 v7 — HEAD 修正 | Phase 2.5 | ✅ **是**：42 项 NOT_RUN 完整 | ✅ YES |
| 6 | API_KEY_AUTHORIZATION_DESIGN.md | b1bcaea | Phase 2.6 v7 — HEAD 统一 | Phase 2.5 v6 | ✅ **是**：创建者权限 V-1~V-4 完整 | ✅ YES |

**重要发现**：Phase 2.6 v7 修订**集中追加在 REMEDIATION_DESIGN 正文尾部**（§四~§七），标题未更新到 v7，但正文已包含 Phase 2.6 v7 全部核心内容。其他 5 份文件只更新了 HEAD 元数据，无正文改动。

**Phase 2.9 结论**：6 份文件实际内容**全部可作为 Phase 2.6 v7 实施依据**（虽然标题编号不统一）。标题不统一是 Cosmetic issue（P3），不影响正文技术设计。

---

## Phase 2.8 交付完整性核查（Phase 2.9 补齐）

| # | Phase 2.8 任务书要求 | 实际交付 | Phase 2.9 处理 |
|---|---|---|---|
| 1 | BASELINE_AUDIT.md | ❌ 缺失 | ✅ **本文件** |
| 2 | AUTHORIZATION_GOVERNANCE_CORRECTION.md | ❌ 缺失 | ✅ **本轮新建** |
| 3 | IMPLEMENTATION_AUTHORIZATION_CHECKLIST.md | ✅ 733000c 初版 + b6e3bbd 重构（Phase 2.9 再次修订） | ✅ 已有 |
| 4 | DECISION_DEPENDENCY_MATRIX.md | ✅ b6e3bbd 已交付 | ✅ 已有（Phase 2.9 修正 D7/D10 依赖图）|
| 5 | DESIGN_VERSION_MATRIX.md | ✅ b6e3bbd 已交付 | ✅ 已有 |
| 6 | TEST_AUTHORIZATION_REVIEW.md | ❌ 缺失 | ✅ **本轮新建** |
| 7 | FINAL_REPORT.md | ✅ b6e3bbd 已交付 | ✅ 已有（Phase 2.9 重写）|

---

## 交叉审计 Phase 2.8→2.9 发现的 P0 级问题

| # | 问题 | Phase 2.9 修复 | 状态 |
|---|---|---|---|
| P0-1 | V-4 空白 permission_codes 数学证明不成立（未区分输入形式）| ✅ Phase 2.9 V4_REPROOF.md 重新证明 + 建议 V-3 修复扩展 | ✅ 已修复（证明已重建）|
| P0-2 | D7 是"最核心"但声明"前置 D2/D3" — 循环 | ✅ 修复：D7 最核心（阻塞 D1/D6 签署），但不被 D2/D3 前置；D2/D3 单独先行 | ✅ 已修复 |
| P0-3 | APIKEY-D1 → APIKEY-D10 → APIKEY-D1 循环 | ✅ 修复：二者**独立**，无真实依赖；共同签署或并行 | ✅ 已修复 |
| P0-4 | D1→D7→D1 循环 | ✅ 修复：D7 先签（最核心，不被 D1 前置）；D7 签署后 D1 的"最核心"降级为"被 D7 阻塞" | ✅ 已修复 |
| P0-5 | Phase 2.6 v7 版本标记不统一（标题 vs 正文）| ✅ Phase 2.9 版本矩阵重建，明确"可作为实施依据" | ✅ 已修复（声明）|
| P0-6 | Scope 分类数量不一致（5 vs 6）| ✅ Phase 2.9 统一为 6 类（SYSTEM/ORGANIZATION/BRAND/RESOURCE_BRAND/USER/PUBLIC）| ✅ 已修复 |
| P0-7 | Phase 2.8 交付文件缺失（3 份）| ✅ Phase 2.9 补齐 BASELINE_AUDIT + GOVERNANCE_CORRECTION + TEST_AUTHORIZATION_REVIEW | ✅ 已补齐 |
| P0-8 | 交叉审计结论过度乐观 | ✅ Phase 2.9 Final Report 重新分级（V-4 需重证明；依赖图需重画）| ✅ 已修正 |

---

**— 文档结束 —**
