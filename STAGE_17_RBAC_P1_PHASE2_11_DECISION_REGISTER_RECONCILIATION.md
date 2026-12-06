# Stage 17 / RBAC P1 / Phase 2.11 — Decision Register Reconciliation

**PREVIOUS_HEAD**：1a75f3e
**权威源**：BUSINESS_DECISION_REGISTER.md（HEAD=b1bcaea，L1-85 全部原文）
**日期**：2026-12-06
**核心问题**：D7 L63 "所有决策的前提" 歧义 + RELATED → PREREQUISITE 误转换

---

## 一、D7 歧义原文引用（Register L63）

```text
RBAC-D7 三层权限分类（所有决策的前提）
  ├─ RBAC-D6 api_key.manage 作用域明确
  │     └─ APIKEY-D7 create_key 创建者权限校验
  ├─ RBAC-D1 org_admin 继承规则
  └─ RBAC-D8 无 brand_id fail-closed
```

### 歧义点

1. **"所有决策的前提"** 文字上暗示 D7 前置全部 13 项其他决策。
2. 但**图示只展开 D1/D6/D8 三条**，未展开 D2/D3/D4/D5/APIKEY-D1/D2/D4/D9/D10。
3. 关联矩阵（L46-56）也只写了 D7 关联 D1/D6/D8。
4. D7 与 D2/D3/D4/D5/APIKEY-D1/D2/D4/D9/D10 是否有前置关系 **Register 未明确**。

### Phase 2.11 结论

```
RBAC-D7_SCOPE = AMBIGUOUS_PENDING_CONFIRMATION
```

保守处理（不自行扩展）：
- **PREREQUISITE**（阻塞链图示明确）：D7 → D1, D7 → D6, D7 → D8
- **RELATED**（关联矩阵，不构成前置）：D7 ↔ D2, D7 ↔ D3, D7 ↔ D4, D7 ↔ D5, D7 ↔ APIKEY-D1/D2/D4/D9/D10（**如果业务确认"所有决策的前提"为真**，这些都转为 PREREQUISITE）

需要业务负责人确认：
1. "所有决策的前提" 的业务意图是什么？
2. D7 未签署时，D2/D3/D4/D5/APIKEY-D1/D2/D4/D9/D10 是否可以独立审议？

---

## 二、14 项决策完整节点清单（Phase 2.11）

| Decision ID | 原始标题 | 业务含义 | 决策责任人 | 原始来源 | 当前状态 |
|---|---|---|---|---|---|
| RBAC-D1 | org_admin 天然继承组织下全部品牌权限？ | org_admin 能否绕过品牌级角色直接操作品牌资源 | 产品+安全 | Register L26 | **UNKNOWN** |
| RBAC-D2 | TeamMember 自动传递到 team 下全部品牌？ | Team 成员授权传播范围 | 产品 | Register L27 | **UNKNOWN** |
| RBAC-D3 | UBP vs TeamMember 冲突时角色优先级 | 混合授权场景取哪个 | 产品 | Register L28 | **UNKNOWN** |
| RBAC-D4 | Team 跨组织关联品牌 | Team.org_id 边界 | 产品 | Register L29 | **UNKNOWN** |
| RBAC-D5 | 多组织用户默认 org 选择 | middleware.py L81 next(iter) bug 修复方向 | 产品+安全 | Register L30 | **UNKNOWN** |
| RBAC-D6 | api_key.manage 权限作用域 | SYSTEM/ORGANIZATION/BRAND 三选一 | 产品+安全+架构 | Register L31 | **UNKNOWN（核心）** |
| RBAC-D7 | 权限码三层最终分类 | SYSTEM/ORG/BRAND 各一份权限注册表 | 架构+安全 | Register L32 | **UNKNOWN（核心）** |
| RBAC-D8 | 无 brand_id 品牌级请求 fail-closed | A 拒绝/B 默认品牌/C 推断 | 安全 | Register L33 | **UNKNOWN** |
| APIKEY-D1 | 创建者降级后 Key 权限跟随收缩 | A 是/B 否/C 可选模式 | 产品+安全 | Register L39 | **UNKNOWN** |
| APIKEY-D2 | super_admin System API Key | A 需要/B 不需要 | 安全 | Register L40 | **UNKNOWN** |
| APIKEY-D4 | 空白 permission_codes 语义 | A 当前/B None=基线[]=空/C []=默认 | 产品 | Register L41 | **UNKNOWN（不是安全漏洞）** |
| APIKEY-D7 | 独立委托授权机制 | A 不允许/B 允许+审计 | 安全+产品 | Register L42 | **UNKNOWN** |
| APIKEY-D9 | organization_all Key 无 brand_id 请求 | A fail-closed/B 仅组织级/C 允许 | 安全 | Register L43 | **UNKNOWN** |
| APIKEY-D10 | 创建者删除后 Key 行为 | A 自动 revoke/B 保留 SET NULL/C 不变 | 产品+安全 | Register L44 | **UNKNOWN** |

---

## 三、关系类型定义（Phase 2.11 强制区分）

| 关系类型 | 含义 | 构成 DAG 边？ | 证据来源 |
|---|---|---|---|
| **PREREQUISITE** | 没有先完成前置决策，后续决策无法成立 | ✅ 是 | Register **阻塞链**（L60-68 明确的 → 箭头）|
| **RELATED** | 存在业务关联但可独立签署 | ❌ 否（保留清单，不构成 DAG）| Register **关联矩阵**（L46-56）|
| **JOINT_DECISION** | 必须共同审议，但不自动产生先后 | ❌ 否（特殊标记）| 无（Phase 2.11 未发现）|

**严禁 RELATED → PREREQUISITE**：Phase 2.10 曾保守将 APIKEY-D9 前置 RBAC-D8、APIKEY-D10 前置 APIKEY-D1 → Phase 2.11 纠正为 RELATED。

---

## 四、正式 PREREQUISITE 边清单（Phase 2.11 — 仅阻塞链证据）

```text
1. RBAC-D7 → RBAC-D1          （Register L66 阻塞链图示）
2. RBAC-D7 → RBAC-D6          （Register L64 阻塞链图示）
3. RBAC-D7 → RBAC-D8          （Register L67 阻塞链图示）
4. RBAC-D6 → APIKEY-D7        （Register L65 + L54 关联矩阵）
```

---

## 五、RELATED 边清单（Phase 2.11 — 仅关联矩阵证据）

```text
1. RBAC-D7 ↔ RBAC-D2          （关联矩阵 L50 — "关联 D1, D6, D8" 是否隐含 D2/D3/D4/D5？歧义）
2. RBAC-D7 ↔ RBAC-D3          （同上）
3. RBAC-D7 ↔ RBAC-D4          （同上）
4. RBAC-D7 ↔ RBAC-D5          （同上）
5. RBAC-D7 ↔ APIKEY-D1        （同上）
6. RBAC-D7 ↔ APIKEY-D2        （同上）
7. RBAC-D7 ↔ APIKEY-D4        （同上）
8. RBAC-D7 ↔ APIKEY-D9        （同上）
9. RBAC-D7 ↔ APIKEY-D10       （同上）
10. RBAC-D1 ↔ RBAC-D7         （关联矩阵 L52）
11. RBAC-D6 ↔ APIKEY-D7       （关联矩阵 L51 — 已转为 PREREQUISITE，保留 RELATED 信息）
12. RBAC-D8 ↔ APIKEY-D9       （关联矩阵 L53 — 阻塞链未声明前置，保守 RELATED）
13. APIKEY-D1 ↔ APIKEY-D10    （关联矩阵 L56 — 保守 RELATED，无真实依赖证据）
```

---

## 六、D7 歧义解决方案待定

| 问题 | 两种解释 | 业务确认需求 |
|---|---|---|
| "所有决策的前提" 是否为真？ | **解释 A**：D7 前置全部 13 项 → D7 Level 0，其他 Level 1 | **解释 B**：图示只展开核心 3 项 → D7 前置 D1/D6/D8，其他独立 | 产品+架构负责人 |
| D2/D3/D4/D5 是否需要 D7？ | A：需要（权限码未分类就无法定义 Team 跨组织边界）| B：不需要（Team 跨组织不依赖权限码）| 架构负责人 |
| APIKEY-D1/D2/D4/D9/D10 是否需要 D7？ | A：需要（Key 权限码语义依赖三层分类）| B：不需要（Key 只是角色+白名单，不关心三层分类）| 架构负责人 + 产品负责人 |

**未确认前的保守处理**：Phase 2.11 DAG 只保留阻塞链明确展开的 4 条 PREREQUISITE 边。

---

**— 文档结束 —**
