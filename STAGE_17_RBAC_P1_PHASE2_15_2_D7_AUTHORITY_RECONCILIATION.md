# Phase 2.15.2 — D7 权威边界协调

## 1. Register L63 原文

```
RBAC-D7 三层权限分类（所有决策的前提）
```

## 2. 歧义来源

"所有决策的前提" 这个描述可以有两种理解：

| 解读 | 含义 | 树展开 |
|---|---|---|
| **解读 A（泛化）** | D7 是所有 14 节点的直接前置 | D7 → {全部 13 节点} |
| **解读 B（直接父子）** | D7 只有 4 个直接子节点 | D7 → {D1, D6, D8} + D6 → {APIKEY-D7} |

Phase 2.15.2 树解析器按**精确列位置**只提取解读 B。解读 A 会导致：

- D7→APIKEY-D7（**禁止** — 必须是 RBAC-D6 直接父）
- D7→{D2, D3, D4, D5, APIKEY-D1, APIKEY-D2, APIKEY-D4, APIKEY-D9, APIKEY-D10}（扩大 9 对）

## 3. 业务方未决策

业务方尚未签署："所有决策的前提" 到底指**直接前置**还是**泛化基础**。

Phase 2.15.2 保持歧义状态：

```
RBAC_D7_SCOPE      = AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION = NOT_SIGNED
```

## 4. 处理方式

| 条件 | 动作 |
|---|---|
| §四 树直接父子 | ✅ PREREQUISITE（4 条） |
| L63 提到但树未展开 | ⚠️ UNCLASSIFIED_PENDING_CONFIRMATION（10 条） |
| §三 RELATED 存在 | ✅ RELATED（2 条，无 D7 歧义） |
| §三 + §四 均无 | ✅ NO_DECLARED_RELATIONSHIP（75 条） |

## 5. 关键安全保证

以下保证不受 D7 歧义影响：

| 保证 | 机制 | 状态 |
|---|---|---|
| D6→APIKEY-D7 是直接父子 | Phase 2.15.2 精确列位置解析 + A18 断言 | ✅ 已确认 |
| D7→APIKEY-D7 永远不出现 | A19 断言 + continuation_cols 覆盖校验 | ✅ 已确认 |
| §四 树完整性 | 14 条结构验证 | ✅ 已确认 |

## 6. 禁止操作

- ❌ 不得将 10 条 UNCLASSIFIED 自动升级为 PREREQUISITE
- ❌ 不得将 D7 作用域扩大到全部 14 节点
- ❌ 不得代替业务方签署决策
- ❌ 不得修改 generate_pairs.py 来迎合解读 A
