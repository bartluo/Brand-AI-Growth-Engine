# Phase 2.15.3 — D7 权威边界协调（RBAC-D7 Scope Reconciliation）

**复核日期**：2026-12-07
**前置阶段**：Phase 2.15.2 同名文档（结论延续，未被业务签署改变）
**固定状态**：`RBAC_D7_SCOPE = AMBIGUOUS_PENDING_CONFIRMATION`、`D7_BUSINESS_DECISION = NOT_SIGNED`

---

## 1. 歧义事实（Register L63 原文）

```
RBAC-D7 三层权限分类（所有决策的前提）
```

| 解读 | 含义 | 树展开后果 |
|---|---|---|
| A（泛化） | D7 是全部 13 个其他节点的直接前置 | 产生 D7→APIKEY-D7（错误方向）并扩大 9 条前置 |
| B（直接父子） | D7 仅 4 个直接子节点，D6 是 APIKEY-D7 的直接父 | 与 §四 树实际列位置一致 |

## 2. 本阶段解析器如何确保不越界

严格语法 G3「完整祖先路径」使解读 B 成为唯一可被接受的结构：
- APIKEY-D7（L65）的 continuation_columns=[2] 精确延续 MIDDLE 父 RBAC-D6（bc=2），其 ancestor_path=[RBAC-D7, RBAC-D6]，直接父唯一确定为 RBAC-D6；
- 任何试图把 D7 泛化为 13 节点直接前置的树，都会因祖先路径列集合不匹配触发 MISSING/SURPLUS 类错误并被拒绝（T49-T51 守护）；
- T5 断言 `(RBAC-D7, APIKEY-D7)` 永不出现；T7 断言 `(RBAC-D6, APIKEY-D7)` 方向不被反转。

## 3. 处理方式（与 2.15.2 完全一致，本阶段未改变语义）

| 条件 | 分类 | 数量 |
|---|---|---:|
| §四 树直接父子 | PREREQUISITE | 4 |
| L63 叙事涉及但树未展开 | UNCLASSIFIED_PENDING_CONFIRMATION | 10（全部含 RBAC-D7，T6 守护） |
| §三 RELATED 且无 D7 歧义 | RELATED | 2 |
| 两章均无声明 | NO_DECLARED_RELATIONSHIP | 75 |

## 4. 禁止操作（本阶段严格遵守）

- 不把 10 条 UNCLASSIFIED 自动升级为 PREREQUISITE；
- 不把 D7 作用域扩大到全部 14 节点；
- 不代替业务方签署；
- 不修改解析器去迎合解读 A（相反，G3 让迎合 A 的非法结构无法通过校验）。

## 5. 协调结论

```
RBAC_D7_SCOPE        = AMBIGUOUS_PENDING_CONFIRMATION（维持）
D7_BUSINESS_DECISION = NOT_SIGNED（维持）
D7_AUTHORITY_RECONCILIATION = PASS（歧义被正确隔离，未污染 91 对矩阵）
```
治理工具只能如实保留歧义并阻断结构非法的解释，最终分类必须由业务决策签署，脚本无权代为决定。
