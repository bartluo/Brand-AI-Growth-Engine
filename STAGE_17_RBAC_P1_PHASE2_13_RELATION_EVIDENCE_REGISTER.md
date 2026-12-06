# Stage 17 / RBAC P1 / Phase 2.13 — Relation Evidence Register

**PREVIOUS_HEAD**：868b619
**权威源**：BUSINESS_DECISION_REGISTER.md（HEAD=b1bcaea）
**日期**：2026-12-06

---

## 每条关系的原始证据链

### PREREQUISITE（4 条 — Register 阻塞链 L64-68）

| # | 方向 | Register 证据位置 | 完整证据 |
|---|---|---|---|
| 1 | D7→D1 | L66 图示 | "RBAC-D7 三层权限分类（所有决策的前提）├─ RBAC-D1 org_admin 继承规则" 明确 → 箭头 |
| 2 | D7→D6 | L64 图示 | "├─ RBAC-D6 api_key.manage 作用域明确" 明确 → 箭头 |
| 3 | D7→D8 | L67 图示 | "└─ RBAC-D8 无 brand_id fail-closed" 明确 → 箭头 |
| 4 | D6→APIKEY-D7 | L65 图示 | "├─ RBAC-D6 api_key.manage 作用域明确 └─ APIKEY-D7 create_key 创建者权限校验（前置 D6）" |

### RELATED（7 条 — Register 关联矩阵 L46-59）

| # | 对 | Register 关联矩阵行 | Phase 2.12 是否正确 |
|---|---|---|---|
| 1 | RBAC-D1\|RBAC-D2 | L47："RBAC-D2 \| RBAC-D1, RBAC-D3" | ✅ |
| 2 | RBAC-D1\|RBAC-D3 | L48："RBAC-D3 \| RBAC-D1, RBAC-D2" | ✅ |
| 3 | RBAC-D2\|RBAC-D3 | L47/L48 互相声明 | ✅ |
| 4 | RBAC-D2\|RBAC-D4 | L49："RBAC-D4 \| RBAC-D2" | ✅ |
| 5 | **RBAC-D5\|RBAC-D7** | **L50："RBAC-D5 \| RBAC-D7"** | **❌ Phase 2.12 错误标记为 UNCLASSIFIED** |
| 6 | RBAC-D8\|APIKEY-D9 | L53："RBAC-D8 \| RBAC-D7, APIKEY-D9" | ✅ |
| 7 | APIKEY-D1\|APIKEY-D10 | L54："APIKEY-D1 \| APIKEY-D10" | ✅ |

### UNCLASSIFIED（8 条 — D7 歧义）

| # | 对 | 歧义说明 | 需要确认 |
|---|---|---|---|
| 1 | RBAC-D2\|RBAC-D7 | 关联矩阵 L52 未声明；L63 文字暗示 | 架构负责人 |
| 2 | RBAC-D3\|RBAC-D7 | 同上 | 架构负责人 |
| 3 | RBAC-D4\|RBAC-D7 | 同上 | 架构负责人 |
| 4 | APIKEY-D1\|RBAC-D7 | 关联矩阵未提及 | 架构负责人 |
| 5 | APIKEY-D2\|RBAC-D7 | 同上 | 架构负责人 |
| 6 | APIKEY-D4\|RBAC-D7 | 同上 | 架构负责人 |
| 7 | APIKEY-D9\|RBAC-D7 | 同上 | 架构负责人 |
| 8 | APIKEY-D10\|RBAC-D7 | 同上 | 架构负责人 |

### NO_DECLARED_RELATIONSHIP（72 条）

完整清单见 generate_pairs.py 输出。Register 完全未提及这些节点对。

---

## 冲突修复

| Phase 2.12 错误 | Phase 2.13 修复 | 修复证据 |
|---|---|---|
| D7-D5 = UNCLASSIFIED | D7-D5 = RELATED | Register 关联矩阵 L50 明确声明 `RBAC-D5 \| RBAC-D7` |
| 9 条 Register 未声明的关系被登记为 RELATED | 纠正为 NO_DECLARED_RELATIONSHIP | 关联矩阵 L46-59 只有 16 条 RELATED 声明 |
| PREREQUISITE 优先级被忽略（D7→D1 同时在 RELATED） | 4 条保留 PREREQUISITE | 阻塞链箭头比关联矩阵 RELATED 证据更强 |

---

**— 文档结束 —**
