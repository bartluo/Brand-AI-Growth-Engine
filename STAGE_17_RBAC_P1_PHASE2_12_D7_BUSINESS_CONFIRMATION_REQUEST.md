# Stage 17 / RBAC P1 / Phase 2.12 — D7 Business Confirmation Request

**PREVIOUS_HEAD**：524c3f7
**歧义来源**：BUSINESS_DECISION_REGISTER.md L63 原文
**日期**：2026-12-06
**性质**：必须由业务负责人确认的歧义，不得由开发人员自行决定

---

## 歧义原文

```
RBAC-D7 三层权限分类（所有决策的前提）
  ├─ RBAC-D6 api_key.manage 作用域明确
  │     └─ APIKEY-D7 create_key 创建者权限校验（前置 D6）
  ├─ RBAC-D1 org_admin 继承规则
  └─ RBAC-D8 无 brand_id fail-closed
```

**歧义点**：
- **文字声明**：L63 "所有决策的前提" — 暗示 D7 前置全部 13 项其他决策
- **阻塞链图示**：只展开 D1/D6/D8 三条 — 未展开 D2/D3/D4/D5 + APIKEY-D1/D2/D4/D9/D10
- **关联矩阵 L52**："RBAC-D7 \| RBAC-D1, D6, D8" — 也只列这三项

三者不一致。

---

## 选项 A：D7 前置全部 13 项其他决策

### 业务含义

RBAC-D7 决定 SYSTEM/ORG/BRAND 三层权限分类。没有明确的三层权限定义：
- TeamMember 传递到品牌后，权限码应该在哪个层级生效？（D2 无法回答）
- UBP 与 TeamMember 冲突时，权限码优先级是 SYSTEM > ORG > BRAND 还是按角色？（D3 无法回答）
- API Key 创建者权限校验，需要区分 SYSTEM/ORG/BRAND 三层吗？（APIKEY-D7 无法回答）
- 空白 permission_codes 是默认 SYSTEM 默认层权限还是 ORG 层？（APIKEY-D4 无法回答）

### 影响

- DAG 结构：D7 是唯一 Level 0 节点（其他 13 项全部前置 D7）
- 签署进度：必须先完成 D7 才能启动其他所有决策
- org_all V-4 证明：取决于 D7 是否签署"等级包含"（即 SYSTEM-level 角色权限集合包含 ORG-level，ORG-level 包含 BRAND-level）

### 代码影响

如果 D7 确认选项 A + "等级包含"：
- org_all 模式 V-3 自动满足（role_rank 比较足够）
- api_key_service.py L122-125 交集操作 + role_rank 比较 → 安全不变量自然成立
- 无需要额外显式子集检查

---

## 选项 B：D7 仅前置 D1/D6/D8（阻塞链明确展开的三项）

### 业务含义

文字声明是**草稿性表达**，实际阻塞链只展开了 D1/D6/D8 三项。其他 9 项决策不依赖三层权限分类。

### 影响

- DAG 结构：Level 0 有 10 项（D2/D3/D4/D5 + D7 + APIKEY-D1/D2/D4/D9/D10）
- 签署进度：D2/D3/D4/D5/APIKEY-D1/D2/D4/D9/D10 可先行签署（8 项，Phase 2.11 DAG Level 0 原本也是这么设计的）
- org_all V-4 证明：**仍取决于 D7**（即便是 B 选项，D7 仍然前置 D1 — 而 org_all 模式的 org_admin 权限范围取决于 D1 org_admin 继承规则）

### 代码影响

与选项 A 的代码影响相同 — D7 无论如何都会影响权限包含关系。

---

## 两种选项的核心差异

| 维度 | 选项 A | 选项 B |
|---|---|---|
| DAG Level 0 节点数 | 1（只有 D7）| 10（D7 + 9 项独立）|
| 签署阻塞程度 | **全部阻塞**（D7 签署是所有决策前提）| **部分阻塞**（D1/D6/D8 阻塞，其他不阻塞）|
| 关联矩阵一致性 | 关联矩阵 L52 需业务负责人补充 D2/D3/D4/D5/APIKEY-D1/D2/D4/D9/D10 到 RELATED | 关联矩阵 L52 保持现状 |
| 文字与图示一致性 | 阻塞链需业务负责人补充 9 条箭头 | 文字 L63 需业务负责人澄清为"核心决策的前提" |

---

## Phase 2.12 业务确认请求（正式）

| 待确认项 | 选项 | 需要业务负责人签署 |
|---|---|---|
| RBAC-D7 依赖范围 | □ A. 全部决策前置 □ B. 仅 D1/D6/D8 | 产品负责人 + 架构负责人 |
| 文字 L63 "所有决策的前提" 意图 | □ 是 A 选项的体现 □ 是草稿性表达 □ 其他 ____ | 同上 |
| 关联矩阵 L52 是否需补充 | □ 需补充 D2/D3/D4/D5 等 9 项 □ 保持现状 | 架构负责人 |
| RBAC-D1（org_admin 继承）| 同时是 **RBAC-D1 的独立业务确认**（org_all V-4 证明前提） | 产品负责人 + 安全负责人 |

---

**— 文档结束 —**
