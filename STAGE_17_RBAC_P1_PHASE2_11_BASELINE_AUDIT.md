# Stage 17 / RBAC P1 / Phase 2.11 — Baseline Audit

**PREVIOUS_HEAD**：1a75f3e6b5d14863bee93b51c627d1687cb2b4f0
**AUDIT_HEAD**：待定
**DOCUMENT_REVISION_BASELINE**：1a75f3e（Phase 2.11 修订所依据的 Git 提交）
**SOURCE_INVESTIGATION_BASELINE**：3196152（auth 模块最后一次源码变化后无变更）
**LOCAL_WORKTREE_STATUS**：干净（Phase 2.11 开始时 `git status --short` 无输出）
**REMOTE_REPOSITORY_STATUS**：Phase 2.10 已推送到 origin/master（`17ac204..1a75f3e`）
**审计日期**：2026-12-06

---

## Git 提交链（PREVIOUS_HEAD=1a75f3e 及以上）

```
1a75f3e  Phase 2.10 — final governance consistency correction（7 files +940）
17ac204  Phase 2.9 — final HEAD cleanup + Phase 2.8 report historical notice
23f88e8  Phase 2.9 — governance defect correction（8 P0/P1 修复 + V-4 reproof）
b6e3bbd  Phase 2.8 — authorization governance correction（5 部分重构）
733000c  Authorization Checklist 初版
b1bcaea  Phase 2.6 v7 — declare_scope Depends + require_permission 回退删除
9dcafe8  Phase 2.6 — Scope + Resource Guard + Session + 权限子集
e7c78d9  Phase 2.5 — 清除 6 项虚构设计
01057a3  Phase 2.4 — 逐品牌创建者授权
6249fc9  Phase 2.3 — 最终 Remediation Design + 漏洞审计
8a984fd  Phase 2.2 — 双通道修复 + API Key 审计
2885896  Phase 2.1 — 六份交叉一致性修复
5dbe791  Phase 2 — 跨品牌隔离设计
3196152  文档起点 — Post-Commit Audit + 漏洞报告（auth 模块最后一次源码变化）
```

---

## Phase 2.11 与 Phase 2.10 的核心差异

| 维度 | Phase 2.10 | Phase 2.11 |
|---|---|---|
| DAG 权威源 | BUSINESS_DECISION_REGISTER 阻塞链 | **Register 阻塞链 + 关联矩阵 + 原始歧义声明**（L63 "所有决策的前提" 歧义 → AMBIGUOUS_PENDING_CONFIRMATION）|
| D7 范围 | Phase 2.10 扩展为前置 D1/D6/D8（阻塞链）| **Phase 2.11 保守处理**：阻塞链明确展开的只有 D1/D6/D8；L63 "所有决策的前提" 未展开的保留为 **PREREQUISITE_PENDING_CONFIRMATION** |
| APIKEY-D9 前置 | Phase 2.10 保守前置 RBAC-D8 | **Phase 2.11 纠正**：Register 关联矩阵 L53 只写 RELATED，阻塞链未声明前置 → **RELATED，不构成前置** |
| APIKEY-D10 前置 | Phase 2.10 保守前置 APIKEY-D1 | **Phase 2.11 纠正**：关联矩阵 L56 写 RELATED → **RELATED，不构成前置** |
| V-4 证明 | 条件性设计证明 | **Phase 2.11 双模式源码追踪**：restricted 模式逐调用链 + organization_all 模式独立追踪 + 运行时 per-brand 权限不成立证明 |
| Scope 审计 | Phase 2.10 引用设计一致 | **Phase 2.11 源码现状审计**：AuthContext 无 per-brand 字段 + require_permission 用全局并集 + middleware L81 next(iter) bug |

---

## 权威源（Phase 2.11 再次确认）

| 事实领域 | 权威源 | HEAD | 不可被覆盖 |
|---|---|---|---|
| 14 项业务决策 + 前置/关联 | BUSINESS_DECISION_REGISTER.md（L1-85）| b1bcaea | 任何 Phase 2.x DAG |
| TAK-12 原始描述 | TEST_DESIGN.md | b1bcaea | Phase 2.x 测试审查 |
| auth 模块源码 | backend/app/auth/*.py | 3196152（后无变更）| Phase 2.x 设计推断 |
| api_keys.py 创建路由 | backend/app/routers/api_keys.py | 同上 | Phase 2.x 设计推断 |
| api_key_service.py | backend/app/auth/api_key_service.py | 同上 | 同上 |

---

**— 文档结束 —**
