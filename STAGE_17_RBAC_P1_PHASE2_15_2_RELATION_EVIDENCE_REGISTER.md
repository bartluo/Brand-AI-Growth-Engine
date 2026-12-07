# Phase 2.15.2 — Relation Evidence Register

每对关系保留完整来源证据。**无来源不伪造**。

---

## PREREQUISITE（4 条）

### P-01: RBAC-D7 → RBAC-D6
```
pair_id:          PREREQ-RBAC-D7-D6
node_a:           RBAC-D7（前置）
node_b:           RBAC-D6（依赖）
direction:        有向 RBAC-D7 → RBAC-D6
classification:   PREREQUISITE
source_file:      STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md
source_section:   §四 阻塞链
source_line:      L63（父）→ L64（子）
source_text:      L63: "RBAC-D7 三层权限分类（所有决策的前提）"
                  L64: "  ├─ RBAC-D6 api_key.manage 作用域明确"
evidence_reason:  §四 ASCII 树精确解析：branch_col=2, continuation_cols=()
                  子节点 continuation_cols ∪ parent branch_col = ∪ None → 覆盖校验通过
                  父节点 RBAC-D7（depth 0）→ RBAC-D6（depth 1）
parser_status:    VERIFIED
```

### P-02: RBAC-D6 → APIKEY-D7
```
pair_id:          PREREQ-RBAC-D6-APIKEY-D7
node_a:           RBAC-D6（前置）
node_b:           APIKEY-D7（依赖）
direction:        有向 RBAC-D6 → APIKEY-D7（必须是直接父子）
classification:   PREREQUISITE
source_file:      STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md
source_section:   §四 阻塞链
source_line:      L64（父）→ L65（子）
source_text:      L64: "  ├─ RBAC-D6 api_key.manage 作用域明确"
                  L65: "  │     └─ APIKEY-D7 create_key 创建者权限校验"
evidence_reason:  §四 ASCII 树精确解析：
                  父节点 continuation_cols=() branch_col=2（depth 1）
                  子节点 continuation_cols={2} branch_col=8（depth 2）
                  子 continuation_cols 覆盖父 branch_col=2 → 覆盖校验通过
                  父节点栈顶 = depth 1 的 RBAC-D6
                  关键：不是 RBAC-D7 → APIKEY-D7！
parser_status:    VERIFIED
```

### P-03: RBAC-D7 → RBAC-D1
```
pair_id:          PREREQ-RBAC-D7-RBAC-D1
node_a:           RBAC-D7（前置）
node_b:           RBAC-D1（依赖）
direction:        有向 RBAC-D7 → RBAC-D1
classification:   PREREQUISITE
source_file:      STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md
source_section:   §四 阻塞链
source_line:      L63（父）→ L66（子）
source_text:      L63: "RBAC-D7 三层权限分类（所有决策的前提）"
                  L66: "  ├─ RBAC-D1 org_admin 继承规则"
parser_status:    VERIFIED
```

### P-04: RBAC-D7 → RBAC-D8
```
pair_id:          PREREQ-RBAC-D7-RBAC-D8
node_a:           RBAC-D7（前置）
node_b:           RBAC-D8（依赖）
direction:        有向 RBAC-D7 → RBAC-D8
classification:   PREREQUISITE
source_file:      STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md
source_section:   §四 阻塞链
source_line:      L63（父）→ L67（子）
source_text:      L63: "RBAC-D7 三层权限分类（所有决策的前提）"
                  L67: "  └─ RBAC-D8 无 brand_id fail-closed"
parser_status:    VERIFIED
```

---

## RELATED（2 条）

### R-01: APIKEY-D1 ↔ APIKEY-D10
```
pair_id:          RELATED-APIKEY-D1-APIKEY-D10
node_a:           APIKEY-D1
node_b:           APIKEY-D10
direction:        双向
classification:   RELATED
source_file:      STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md
source_section:   §三 关联矩阵
source_line:      L56
source_text:      "| APIKEY-D1 | APIKEY-D10 | — | TAK-8, TAK-9 | ApiKey FK SET |"
evidence_reason:  §三 Markdown 表非空 cell → RELATED 关系
                  §四 树中不出现 → 无 PREREQUISITE 冲突
parser_status:    VERIFIED
```

### R-02: APIKEY-D9 ↔ RBAC-D8
```
pair_id:          RELATED-APIKEY-D9-RBAC-D8
node_a:           APIKEY-D9
node_b:           RBAC-D8
direction:        双向
classification:   RELATED
source_file:      STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md
source_section:   §三 关联矩阵
source_line:      L53
source_text:      "| RBAC-D8 | APIKEY-D9 | KP-2 | T4, TAK-6 | dependencies.py |"
evidence_reason:  §三 Markdown 表非空 cell → RELATED 关系
parser_status:    VERIFIED
```

---

## UNCLASSIFIED_PENDING_CONFIRMATION（10 条 — RBAC-D7 的 10 个歧义对子）

全部来自 Register L63: "RBAC-D7 三层权限分类（所有决策的前提）" 但 §四 树只展开 4 子节点。

| pair_id | node_a | node_b | 原因 | 来源行 |
|---|---|---|---|---|
| U-01 | RBAC-D7 | RBAC-D2 | "所有决策的前提" vs 树仅展开 D1/D6/D8 | L63 |
| U-02 | RBAC-D7 | RBAC-D3 | 同上 | L63 |
| U-03 | RBAC-D7 | RBAC-D4 | 同上 | L63 |
| U-04 | RBAC-D7 | RBAC-D5 | 同上 | L63 |
| U-05 | RBAC-D7 | APIKEY-D1 | 同上 | L63 |
| U-06 | RBAC-D7 | APIKEY-D2 | 同上 | L63 |
| U-07 | RBAC-D7 | APIKEY-D4 | 同上 | L63 |
| U-08 | RBAC-D7 | APIKEY-D7 | 同上（§三 L51 有 APIKEY-D7↔RBAC-D6 RELATED，但未自动升级为 D7→APIKEY-D7） | L63 |
| U-09 | RBAC-D7 | APIKEY-D9 | 同上 | L63 |
| U-10 | RBAC-D7 | APIKEY-D10 | 同上 | L63 |

**业务方尚未签署 D7 作用域决策 → 不得自行归为 PREREQUISITE。**

---

## NO_DECLARED_RELATIONSHIP（75 条）

Register §三 关联矩阵 + §四 阻塞链全文检查，无明确声明。分类条件全部满足：

1. ✅ 权威节点集合完整（14 节点）
2. ✅ Register 全部相关来源成功解析
3. ✅ 关系提取无失败（PARSER_ERROR_COUNT=0）
4. ✅ 相关证据范围完整检查
5. ✅ 未发现对应关系声明

详细清单见脚本输出 `generate_pairs.py` 生成的 91-pair matrix（L97-190）。
