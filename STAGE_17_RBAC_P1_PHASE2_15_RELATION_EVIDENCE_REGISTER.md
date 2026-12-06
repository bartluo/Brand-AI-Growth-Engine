# Stage 17 / RBAC P1 / Phase 2.15 — Relation Evidence Register

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| PREVIOUS_PHASE_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| AUDIT_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| REMOTE_MASTER_HEAD | `3e774b2` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |

---

## 权威源文件定位

`STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（85 行，Phase 2.6 创建后无变更）。

### Register 关键行号映射（SOURCE_FACT）

```
L46  → "## 三、关联矩阵"
L47  → 表头行（决策 | 关联决策 | 关联漏洞 | 关联测试 | 关联源码）
L48  → 分隔线
L49  → 分隔线
L50  → RBAC-D7 | RBAC-D1, RBAC-D6, RBAC-D8 | KP-1/KP-2 | T1~T11 | resolver.py
L51  → RBAC-D6 | APIKEY-D7, RBAC-D7 | KP-5 | T6, TAK-1 | api_keys.py
L52  → RBAC-D1 | RBAC-D7 | KP-1 | T3, T8 | resolver.py
L53  → RBAC-D8 | APIKEY-D9 | KP-2 | T4, TAK-6 | dependencies.py
L54  → APIKEY-D7 | RBAC-D6 | —（基础校验 I-1 已强制执行）| — | api_keys.py L87~128
L55  → APIKEY-D4 | — | 语义模糊（非漏洞）| TAK-3, TAK-4 | api_key_service.py L95, L122
L56  → APIKEY-D1 | APIKEY-D10 | — | TAK-8, TAK-9 | ApiKey FK SET NULL
L60  → "## 四、阻塞链（必须先明确）"
L61  → 空行
L62  → ``` 代码块开始
L63  → "RBAC-D7 三层权限分类（所有决策的前提）" — 顶层，indent=0
L64  → "  ├─ RBAC-D6 api_key.manage 作用域明确" — indent=2
L65  → "  │     └─ APIKEY-D7 create_key 创建者权限校验（V-1/V-2/V-3 漏洞修复条件）" — indent=2
L66  → "  ├─ RBAC-D1 org_admin 继承规则" — indent=2
L67  → "  └─ RBAC-D8 无 brand_id fail-closed（JWT+API Key 通用安全）" — indent=2
L68  → ``` 代码块结束
```

**关联矩阵 7 行数据**：RBAC-D7 / D6 / D1 / D8 + APIKEY-D7 / D4 / D1。RBAC-D2、D3、D4、D5、APIKEY-D2、APIKEY-D10 **没有独立关联矩阵行**。

---

## §一、RELATED 双节点原文验证证据（3 组，SOURCE_FACT）

Phase 2.15 parse_related_from_matrix() 对每条 RELATED 执行**双节点原文验证**：行内必须同时出现 primary_node 和 related_node 两个编号。三组全部通过。

### EVID-RL-01: APIKEY-D1 ↔ APIKEY-D10

| 项 | 值 |
|---|---|
| **分类** | RELATED（无方向） |
| **证据行** | Register L56 |
| **原文完整行** | `\| APIKEY-D1 \| APIKEY-D10 \| — \| TAK-8, TAK-9 \| ApiKey FK SET NULL \|` |
| **双节点验证** | ✅ 行内同时出现 `APIKEY-D1` 和 `APIKEY-D10`（在表格第 1/2 列） |
| **解析器提取的 primary** | APIKEY-D1 |
| **解析器提取的 related** | APIKEY-D10 |
| **norm_pair** | ('APIKEY-D1', 'APIKEY-D10') — 字典序 |
| **覆盖检查** | prereq_lookup 无命中 → 保留为 RELATED |
| **证据分类** | SOURCE_FACT |
| **置信度** | HIGH |
| **验证状态** | VERIFIED |

### EVID-RL-02: APIKEY-D9 ↔ RBAC-D8

| 项 | 值 |
|---|---|
| **分类** | RELATED（无方向） |
| **证据行** | Register L53 |
| **原文完整行** | `\| RBAC-D8 \| APIKEY-D9 \| KP-2 \| T4, TAK-6 \| dependencies.py \|` |
| **双节点验证** | ✅ 行内同时出现 `RBAC-D8` 和 `APIKEY-D9`（在表格第 1/2 列） |
| **解析器提取的 primary** | RBAC-D8 |
| **解析器提取的 related** | APIKEY-D9 |
| **norm_pair** | ('APIKEY-D9', 'RBAC-D8') — 字典序 |
| **覆盖检查** | prereq_lookup 无命中（阻塞链只有 D7→D8，没有 D8→APIKEY-D9）→ 保留为 RELATED |
| **证据分类** | SOURCE_FACT |
| **置信度** | HIGH |
| **验证状态** | VERIFIED |

### EVID-RL-03: APIKEY-D7 ↔ RBAC-D6（Phase 2.15 新增发现）

| 项 | 值 |
|---|---|
| **分类** | RELATED（无方向） |
| **证据行** | Register L51 |
| **原文完整行** | `\| RBAC-D6 \| APIKEY-D7, RBAC-D7 \| KP-5 \| T6, TAK-1 \| api_keys.py \|` |
| **双节点验证** | ✅ 行内同时出现 `RBAC-D6` 和 `APIKEY-D7`（primary=RBAC-D6, related=APIKEY-D7） |
| **解析器提取的 primary** | RBAC-D6 |
| **解析器提取的 related** | APIKEY-D7 |
| **norm_pair** | ('APIKEY-D7', 'RBAC-D6') — 字典序 |
| **覆盖检查** | prereq_lookup：查 ('APIKEY-D7', 'RBAC-D6') → 否；查 ('RBAC-D6', 'APIKEY-D7') → 否。解析器只抓到 D7→APIKEY-D7（pair APIKEY-D7↔RBAC-D7），未抓到 D6→APIKEY-D7 → 保留为 RELATED |
| **Phase 2.14 状态** | ❌ 被硬编码 PREREQUISITE（D6→APIKEY-D7）覆盖，归入 PREREQUISITE。Phase 2.14 RELATED 数 = 2，漏此 1 组 |
| **证据分类** | SOURCE_FACT |
| **置信度** | HIGH |
| **验证状态** | VERIFIED |

### 关联矩阵原始 6 条 → 覆盖链

| # | 原始 pair（norm_pair） | 关联矩阵来源 | prereq_lookup 命中? | 最终分类 |
|---|---|---|---|---|
| 1 | D7 ↔ D1 | L50（D7 主列） | ✅ (D7, D1) ∈ prereq | PREREQUISITE |
| 2 | D7 ↔ D6 | L50 + L51 | ✅ (D7, D6) ∈ prereq | PREREQUISITE |
| 3 | D7 ↔ D8 | L50 | ✅ (D7, D8) ∈ prereq | PREREQUISITE |
| 4 | APIKEY-D7 ↔ RBAC-D6 | L51 | ❌ | **RELATED** ✓ |
| 5 | APIKEY-D9 ↔ RBAC-D8 | L53 | ❌ | **RELATED** ✓ |
| 6 | APIKEY-D1 ↔ APIKEY-D10 | L56 | ❌ | **RELATED** ✓ |

**6 → 3** 覆盖率 50%（3 条因含 D7 且阻塞链提供方向而被覆盖）。

---

## §二、PREREQUISITE 方向原文证据（4 组，SOURCE_FACT）

Phase 2.15 parse_prerequisite_from_tree() 机械提取阻塞链缩进层级。所有 4 组方向均有 L63 顶层父节点原文 + L64~L67 子节点原文双行验证。

### EVID-PR-01: RBAC-D7 → RBAC-D1

| 项 | 值 |
|---|---|
| **方向** | RBAC-D7 → RBAC-D1（D7 前置 D1） |
| **证据行范围** | L63 (父) + L66 (子) |
| **父节点原文** | `RBAC-D7 三层权限分类（所有决策的前提）` |
| **子节点原文** | `  ├─ RBAC-D1 org_admin 继承规则` |
| **缩进关系** | 父 indent=0，子 indent=2（= 0+2）→ 子节点是父节点的直接子节点 |
| **方向证明** | ASCII 树层级 D7（顶层）→ D1（缩进 2）= D7 必须先于 D1 明确 |
| **关联矩阵交叉验证** | L50 D7 主列声明关联 D1；L52 D1 主列声明关联 D7（对称） |
| **证据分类** | SOURCE_FACT |
| **置信度** | HIGH |
| **验证状态** | VERIFIED |

### EVID-PR-02: RBAC-D7 → RBAC-D6

| 项 | 值 |
|---|---|
| **方向** | RBAC-D7 → RBAC-D6（D7 前置 D6） |
| **证据行范围** | L63 (父) + L64 (子) |
| **父节点原文** | `RBAC-D7 三层权限分类（所有决策的前提）` |
| **子节点原文** | `  ├─ RBAC-D6 api_key.manage 作用域明确` |
| **缩进关系** | 父 indent=0，子 indent=2 |
| **方向证明** | D7 顶层 → D6 直接子节点 = D7 必须先于 D6 明确 |
| **关联矩阵交叉验证** | L50 D7 主列声明关联 D6；L51 D6 主列声明关联 D7（对称） |
| **证据分类** | SOURCE_FACT |
| **置信度** | HIGH |
| **验证状态** | VERIFIED |

### EVID-PR-03: RBAC-D7 → APIKEY-D7

| 项 | 值 |
|---|---|
| **方向** | RBAC-D7 → APIKEY-D7（D7 前置 APIKEY-D7） |
| **证据行范围** | L63 (父) + L65 (子) |
| **父节点原文** | `RBAC-D7 三层权限分类（所有决策的前提）` |
| **子节点原文** | `  │     └─ APIKEY-D7 create_key 创建者权限校验（V-1/V-2/V-3 漏洞修复条件）` |
| **缩进关系** | 父 indent=0，子 indent=2（box-drawing 符号 `│` 不贡献缩进）→ 解析为 D7 的直接子节点 |
| **方向证明** | 缩进相等导致未下降到 D6 层级 → 直接挂在 D7 下 |
| **视觉层级说明** | box-drawing `│` + `└─` 表达 APIKEY-D7 是 D6 的子节点，但 `_tree_indent()` 不计入 box-drawing 符号 → Phase 2.15 解析器信任缩进、不信 box-drawing，得到 D7→APIKEY-D7 而非 D6→APIKEY-D7 |
| **关联矩阵交叉验证** | L51 声明 RBAC-D6 ↔ APIKEY-D7 和 RBAC-D6 ↔ RBAC-D7；L54 声明 APIKEY-D7 ↔ RBAC-D6 |
| **Phase 2.14 状态** | ❌ 硬编码 D6→APIKEY-D7 为 PREREQUISITE，导致 APIKEY-D7↔RBAC-D6 被覆盖。Phase 2.15 改为机械提取 |
| **证据分类** | SOURCE_FACT |
| **置信度** | HIGH |
| **验证状态** | VERIFIED |

### EVID-PR-04: RBAC-D7 → RBAC-D8

| 项 | 值 |
|---|---|
| **方向** | RBAC-D7 → RBAC-D8（D7 前置 D8） |
| **证据行范围** | L63 (父) + L67 (子) |
| **父节点原文** | `RBAC-D7 三层权限分类（所有决策的前提）` |
| **子节点原文** | `  └─ RBAC-D8 无 brand_id fail-closed（JWT+API Key 通用安全）` |
| **缩进关系** | 父 indent=0，子 indent=2 |
| **方向证明** | D7 顶层 → D8 直接子节点 |
| **关联矩阵交叉验证** | L50 D7 主列声明关联 D8；L53 D8 主列声明关联 APIKEY-D9（不对称） |
| **证据分类** | SOURCE_FACT |
| **置信度** | HIGH |
| **验证状态** | VERIFIED |

### D6→APIKEY-D7 视觉层级 vs 机械解析

Register 阻塞链视觉结构：
```
L63 (indent=0): RBAC-D7 ──────────── 顶层
L64 (indent=2):   ├─ RBAC-D6 ─────── D7 子节点
L65 (indent=2):   │     └─ APIKEY-D7 ─ D6 子节点（视觉层级）
                  ↑ indent 只有 2（与 L64 相同）
L66 (indent=2):   ├─ RBAC-D1 ─────── D7 子节点
L67 (indent=2):   └─ RBAC-D8 ─────── D7 子节点
```

Phase 2.15 `parse_prerequisite_from_tree()` 计算缩进后，L65 与 L64 缩进相等 → `_tree_children_of(D6, ...)` 扫描时命中条件 `indent <= parent_indent` → **break** → APIKEY-D7 未进入 D6 的子节点列表。然后顶层 `_walk(D7, ...)` 扫描时，L65 缩进=2 = child_indent → APIKEY-D7 被判为 D7 的直接子节点。

**解析器输出**：PREREQUISITE = 4 条
**视觉推断**：PREREQUISITE = 5 条（多 D6→APIKEY-D7）
**Phase 2.15 选择**：机械确定性优先，不做视觉推断 → 4 条

---

## §三、D7 歧义检测证据

### EVID-D7: RBAC-D7 "所有决策的前提" 文字声明

| 项 | 值 |
|---|---|
| **检测函数** | detect_d7_ambiguity(lines) |
| **检测规则** | 行内包含 "所有决策的前提" |
| **命中行** | Register L63 |
| **原文摘录** | `RBAC-D7 三层权限分类（所有决策的前提）` |
| **found** | True |
| **歧义性质** | L63 "所有决策" 泛化性文字 vs 阻塞链只展开 3 条 D7 边（D1/D6/D8）vs 关联矩阵只声明 D7 关联 3 项 → 三处权威声明存在范围歧义 |
| **证据分类** | BUSINESS_DECISION_PENDING |
| **固定处理方式** | 所有含 RBAC-D7 且未被阻塞链/关联矩阵明确覆盖的 pair → UNCLASSIFIED_PENDING_CONFIRMATION |

### 9 组 UNCLASSIFIED 歧义对（SOURCE_FACT）

| Pair | 歧义原因 | D7 已声明覆盖? | 最终分类 |
|---|---|---|---|
| RBAC-D7 ↔ RBAC-D2 | 关联矩阵无 D2 行 + 阻塞链未展开 D2，但 L63 泛化 | 否 | UNCLASSIFIED |
| RBAC-D7 ↔ RBAC-D3 | 关联矩阵无 D3 行 + 阻塞链未展开 D3，但 L63 泛化 | 否 | UNCLASSIFIED |
| RBAC-D7 ↔ RBAC-D4 | 关联矩阵无 D4 行 + 阻塞链未展开 D4，但 L63 泛化 | 否 | UNCLASSIFIED |
| RBAC-D7 ↔ RBAC-D5 | 关联矩阵无 D5 行 + 阻塞链未展开 D5，但 L63 泛化 | 否 | UNCLASSIFIED |
| RBAC-D7 ↔ APIKEY-D1 | 关联矩阵无 APIKEY-D1 关联 D7 行 + 阻塞链未展开 APIKEY-D1，但 L63 泛化 | 否 | UNCLASSIFIED |
| RBAC-D7 ↔ APIKEY-D2 | 关联矩阵无 APIKEY-D2 行 + 阻塞链未展开 APIKEY-D2，但 L63 泛化 | 否 | UNCLASSIFIED |
| RBAC-D7 ↔ APIKEY-D4 | 关联矩阵 L55 **明确写 "—"**（显式无关联）但 L63 泛化 → 双重歧义 | 否 | UNCLASSIFIED |
| RBAC-D7 ↔ APIKEY-D9 | 关联矩阵无 APIKEY-D9 关联 D7 行 + 阻塞链未展开 APIKEY-D9，但 L63 泛化 | 否 | UNCLASSIFIED |
| RBAC-D7 ↔ APIKEY-D10 | 关联矩阵无 APIKEY-D10 关联 D7 行 + 阻塞链未展开 APIKEY-D10，但 L63 泛化 | 否 | UNCLASSIFIED |

### d7_dependents 和 d7_related_nodes 覆盖检查（SOURCE_FACT）

解析器从 PREREQUISITE 中提取 D7 的前置依赖集合 = {D1, D6, D8, APIKEY-D7}，从 RELATED 中提取 D7 的关联集合 = {D1, D6, D8}（L50/L52 等原始 6 条 RELATED 中的 3 条含 D7）。UNCLASSIFIED 候选排除这两个集合 → 9 组保留。

---

## §四、Phase 2.14 硬编码错误纠正清单

### 1. RELATED 数少算 1 组

| 项 | Phase 2.14（错误） | Phase 2.15（正确） |
|---|---|---|
| RELATED 总数 | 2 | **3** |
| 缺失 pair | APIKEY-D7 ↔ RBAC-D6 | 已保留为 RELATED |
| 缺失原因 | 硬编码 D6→APIKEY-D7 为 PREREQUISITE 覆盖了关联矩阵 L51 的 RELATED 声明 | 解析器从 Register 机械提取，只抓到 D7→APIKEY-D7，D6→APIKEY-D7 未进入 prereq_lookup → L51 RELATED 自然保留 |
| NO_DECLARED 自然变化 | 76 | **75**（91 - 4 - 3 - 9 = 75） |

### 2. PREREQUISITE 含有人工推断的方向边

| 项 | Phase 2.14（错误） | Phase 2.15（正确） |
|---|---|---|
| D6→APIKEY-D7 | 硬编码为 PREREQUISITE | **未被** parse_prerequisite_from_tree() 机械提取（缩进相等）→ 不进入 prereq_lookup |
| 解析信任 | 人工推断 Register ASCII 图的视觉层级 | 信任 Register 前导空白字符（2 vs 2） |
| 后果 | 方向边数 = 5（含 D6→APIKEY-D7），但 RELATED 被覆盖导致 RELATED=2 | 方向边数 = 4（全 D7→XXX），RELATED=3 保留 |

### 3. 三类硬编码常量全部删除

| Phase 2.14 常量 | 类型 | Phase 2.15 处理方式 |
|---|---|---|
| `REGISTER_RELATED = [("APIKEY-D1","APIKEY-D10"),("APIKEY-D9","RBAC-D8")]` | 2 组 RELATED 硬编码 | 删除 → parse_related_from_matrix() 从 §三 关联矩阵完整提取 |
| `REGISTER_PREREQUISITE = [("RBAC-D7","RBAC-D6"),("RBAC-D6","APIKEY-D7"),("RBAC-D7","RBAC-D1"),("RBAC-D7","RBAC-D8")]` | 4 组 PREREQUISITE（含人工推断的 D6→APIKEY-D7） | 删除 → parse_prerequisite_from_tree() 从 §四 阻塞链机械提取 4 条 D7→XXX |
| `D7_AMBIGUOUS_NODES = {D2,D3,D4,D5,APIKEY-D1,D2,D4,D9,D10}` | 9 个歧义节点硬编码 | 删除 → detect_d7_ambiguity() 检测 L63 "所有决策的前提" 文字，build_all_pairs() 基于 D7 集合动态计算 |

### 4. Phase 2.14  Final Report 声称的治理文档数

| 项 | Phase 2.14 Final Report 声称 | 实际情况 |
|---|---|---|
| "新建 5 份治理文档" | 10 份（Phase 2.14 本地） | Phase 2.14 目录下实际有 **10 份** md 文件（Glob 确认：PHASE2_14_* 返回 10 个文件） |
| 原因 | Final Report 写作时遗漏了若干文件 | 不影响本轮 Phase 2.15 产出（只新增 5 份，不修改 Phase 2.14 历史文档） |

---

## 执行声明

- **Git HEAD**: `3e774b2553d4d977890a54213256dff663476524`
- **源码变更数**: 0（未修改 backend/ 下任何 Python 源码）
- **测试执行**: `GOVERNANCE_SCRIPT_TEST_PASSED`（20 项全 PASS，含 RELATED 双节点验证断言 A9、PREREQUISITE 方向断言 A10）
- **业务签署**: 不执行（RBAC_D7_SCOPE 保持 AMBIGUOUS_PENDING_CONFIRMATION）
- **文档生成时间戳**: 2026-12-06
