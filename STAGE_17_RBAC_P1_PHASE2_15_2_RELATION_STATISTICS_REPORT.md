# Phase 2.15.2 — Relation Statistics Report

## 1. 输入参数

| 参数 | 值 | 来源 |
|---|---|---|
| Register 总行数 | 85 | Phase 2 权威文档 |
| 动态提取节点 | 14 | Register L6 + §一 + §二 |
| RBAC 节点 | 8 | RBAC-D1~D8 |
| APIKEY 节点 | 6 | APIKEY-D1, D2, D4, D7, D9, D10 |

## 2. 数学验证

### C(N,2) 计算
$$C(14, 2) = \frac{14 \times 13}{2} = 91$$

### 分组公式
| 分组 | 公式 | 结果 |
|---|---|---:|
| RBAC 内部 | C(8, 2) | 28 |
| APIKEY 内部 | C(6, 2) | 15 |
| RBAC × APIKEY | 8 × 6 | 48 |
| **合计** | — | **91** |

### Phase 2.15.1 错误修正
Phase 2.15.1 错误输出：28 + 15 + **56** = **99**（多 8 对）  
Phase 2.15.2 正确输出：28 + 15 + **48** = **91** ✅

## 3. 分类统计（互斥）

| 分类 | 数量 | 百分比 | 互斥验证 |
|---|---:|---:|---|
| PREREQUISITE | 4 | 4.4% | 有向 |
| RELATED | 2 | 2.2% | 双向 |
| JOINT_DECISION | 0 | 0% | — |
| UNCLASSIFIED_PENDING_CONFIRMATION | 10 | 11.0% | 仅 RBAC-D7 歧义对子 |
| NO_DECLARED_RELATIONSHIP | 75 | 82.4% | — |
| **合计** | **91** | **100%** | ✅ |

$$4 + 2 + 0 + 10 + 75 = 91 \quad \text{✅}$$

## 4. 分类分布热力图

### RBAC 内部（28 对）
| RBAC | D1 | D2 | D3 | D4 | D5 | D6 | D7 | D8 |
|---|---|---|---|---|---|---|---|---|
| D1 | — | — | — | — | — | — | **P** | — |
| D2 | | — | — | — | — | — | **U** | — |
| D3 | | | — | — | — | — | **U** | — |
| D4 | | | | — | — | — | **U** | — |
| D5 | | | | | — | — | **U** | — |
| D6 | | | | | | — | **P** | — |
| D7 | | | | | | | — | **P** |
| D8 | | | | | | | | — |

> P = PREREQUISITE, U = UNCLASSIFIED, — = NO_DECLARED（20 对）

### APIKEY 内部（15 对）
| APIKEY | D1 | D2 | D4 | D7 | D9 | D10 |
|---|---|---|---|---|---|---|
| D1 | — | — | — | — | — | **R** |
| D2 | | — | — | — | — | — |
| D4 | | | — | — | — | — |
| D7 | | | | — | — | — |
| D9 | | | | | — | — |
| D10 | | | | | | — |

> R = RELATED（1 条 APIKEY 内部 RELATED），— = NO_DECLARED（14 对）

### RBAC × APIKEY 交叉（48 对）
关键条目：
- RBAC-D7 → APIKEY-D7（孙节点直接父子，PREREQUISITE 归为 RBAC-D6 → APIKEY-D7）
- RBAC-D8 ↔ APIKEY-D9（RELATED）
- RBAC-D7 ↔ APIKEY-D* × 5（UNCLASSIFIED）
- RBAC-D6 ↔ APIKEY-D7（§三 L51 RELATED 存在，但 PREREQUISITE RBAC-D6 → APIKEY-D7 优先级更高）

## 5. 来源分布

| 来源章节 | 提取类型 | 条数 |
|---|---|---:|
| §三 关联矩阵 | RELATED | 6 行数据 → 2 条有效（其余与 PREREQUISITE 重复或 §三 只作辅助信息） |
| §四 阻塞链 | PREREQUISITE | 4 条（5 树节点，根节点 D7 无前置） |
| L63 "所有决策的前提" | UNCLASSIFIED | 10 条（D7 歧义） |
| §三+§四 均无 | NO_DECLARED | 75 条 |

## 6. 断言验证（19 条全部通过）

| 断言 | 值 |
|---|---|
| NODE_COUNT | 14 ✅ |
| EXPECTED_PAIR_COUNT | 91 ✅ |
| PREREQUISITE == 4 | ✅ |
| RELATED >= 1 | 2 ✅ |
| 树节点 == 5 | ✅ |
| D6→APIKEY-D7 存在 | ✅ |
| D7→APIKEY-D7 不存在 | ✅ |

## 7. 状态

```
PARSER_STATUS                    = VERIFIED
MATRIX_GENERATION_STATUS         = OK
NODE_EXTRACTION_STATUS           = OK
CLASSIFICATION_COVERAGE          = 91/91
GROUP_MATH_VERIFICATION          = PASS (28+15+48=91)
CROSS_DOCUMENT_CONSISTENCY       = PENDING (见 CROSS_DOCUMENT_CONSISTENCY_AUDIT.md)
```
