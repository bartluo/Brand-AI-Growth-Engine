# Stage 17 / RBAC P1 / Phase 2.10 — Baseline Audit

**PREVIOUS_HEAD**：17ac204c36c590d780b07eb737223770ce364673（Phase 2.9 HEAD cleanup）
**AUDIT_HEAD**：待定（本轮结束时的 Git HEAD）
**DOCUMENT_REVISION_BASELINE**：17ac204（Phase 2.10 修订所依据的 Git 基线）
**SOURCE_INVESTIGATION_BASELINE**：319615241cb33f961905653af0ec831e7060aab1（auth 模块最后一次源码变化）
**已知远程基线**：23f88e865b8694b11e47426a6e6da4b4c521ea79（任务书声明的基线；实际 HEAD=17ac204 更前进 2 个 commit）
**分支**：master
**工作树状态**：干净（Phase 2.10 开始时）
**审计日期**：2026-12-06

---

## Git 提交链（当前 HEAD=17ac204）

```
17ac204  Phase 2.9 — final HEAD cleanup + Phase 2.8 report historical notice
23f88e8  Phase 2.9 — governance defect correction（8 P0/P1 修复）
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
3196152  文档起点 — Post-Commit Audit + 漏洞报告
```

---

## Phase 2.9→2.10 差异（实际发生）

| 项 | Phase 2.9 | Phase 2.10 | 差异 |
|---|---|---|---|
| Git HEAD | 23f88e8（任务书声明）/ 17ac204（实际） | 17ac204（实际基线）| Phase 2.9 HEAD cleanup 多了一次提交 |
| V-4 安全证明 | 声称 PROVEN | Phase 2.10 重新核实源码 — 运行时逻辑正确但**源码未实施 + 未测试** → DESIGN_ONLY / IMPLEMENTATION_NOT_VERIFIED | Phase 2.9 过度宣称 |
| 测试编号映射 | Phase 2.9 自制映射 | Phase 2.10 直接从原始 TEST_DESIGN.md 逐项核实 | Phase 2.9 引入错误映射 |
| 14 项 DAG | 4 处错误依赖（D3→D2 虚构、APIKEY-D7 遗漏 RBAC-D6 前置、D8 遗漏 D7 前置、D9 错误前置 D1）| Phase 2.10 以 BUSINESS_DECISION_REGISTER 阻塞链为唯一权威源 → 拓扑脚本验证 | Phase 2.9 未对照 Register |
| Scope 分类 | Phase 2.9 声称统一 6 类 | Phase 2.10 待交叉审计确认 | 需核实 |
| 历史 HEAD 覆盖 | Phase 2.9 将 733000c 引用标记为"历史证据"保留 | Phase 2.10 继续保留历史状态 | 无变化 |

---

## 权威源确认（Phase 2.10 重新声明）

| 事实领域 | 权威源 | 不可被覆盖 |
|---|---|---|
| 14 项业务决策编号 + 前置依赖 | `STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（HEAD=b1bcaea）| 任何 Phase 2.x 依赖矩阵 |
| 42 项测试编号 + 描述 | `STAGE_17_RBAC_P1_PHASE2_TEST_DESIGN.md`（HEAD=b1bcaea）| 任何 Phase 2.x 测试审查文件 |
| 源码事实 | `backend/app/auth/*.py` + `backend/app/routers/api_keys.py`（HEAD=3196152 源码后无变化）| 任何设计文档 |
| Phase 2.6 v7 技术设计 | `STAGE_17_RBAC_P1_PHASE2_REMEDIATION_DESIGN.md`（HEAD=b1bcaea）| Phase 2.8/2.9/2.10 治理修订 |

---

**— 文档结束 —**
