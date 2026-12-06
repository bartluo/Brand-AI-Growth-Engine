# Stage 17 / RBAC P1 / Phase 2.14 — Relation Source Evidence Register

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| PREVIOUS_HEAD | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| AUDIT_HEAD | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| REMOTE_MASTER_HEAD | `bba76ed` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |

---

## 权威源文件

`STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（85 行，Phase 2.6 创建后无变更）。关键结构定位：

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
L63  → "RBAC-D7 三层权限分类（所有决策的前提）"
L64  → "├─ RBAC-D6 api_key.manage 作用域明确"
L65  → "│     └─ APIKEY-D7 create_key 创建者权限校验（V-1/V-2/V-3 漏洞修复条件）"
L66  → "├─ RBAC-D1 org_admin 继承规则"
L67  → "└─ RBAC-D8 无 brand_id fail-closed（JWT+API Key 通用安全）"
L68  → ASCII 图结束
```

**关键事实**：关联矩阵**只有 7 行**数据。RBAC-D2, D3, D4, D5, APIKEY-D2, APIKEY-D10 在关联矩阵中**没有独立行** → 这些决策在 Register §三中**没有声明任何关联**。

---

## §一、PREREQUISITE 原始证据链（4 组，全部来自阻塞链）

### EVID-PR-01: RBAC-D7 → RBAC-D6
- **分类**: PREREQUISITE
- **证据位置**: Register L64（阻塞链第 1 条）
- **原文引用**: ASCII 图 "├─ RBAC-D6 api_key.manage 作用域明确"
- **方向证明**: 这是 RBAC-D7 的子节点，表示 D7 必须先于 D6 明确
- **补充**: 关联矩阵 L50 也声明 "RBAC-D7 \| RBAC-D6"，但阻塞链提供方向信息（D7 前置 D6）
- **证据分类**: SOURCE_FACT

### EVID-PR-02: RBAC-D6 → APIKEY-D7
- **分类**: PREREQUISITE
- **证据位置**: Register L65（阻塞链二级子节点）
- **原文引用**: ASCII 图 "│     └─ APIKEY-D7 create_key 创建者权限校验（V-1/V-2/V-3 漏洞修复条件）"
- **方向证明**: D6 的子节点，D6 前置 APIKEY-D7
- **补充**: 关联矩阵 L51 声明 "RBAC-D6 \| APIKEY-D7"，L54 反向声明 "APIKEY-D7 \| RBAC-D6"（对称）
- **证据分类**: SOURCE_FACT

### EVID-PR-03: RBAC-D7 → RBAC-D1
- **分类**: PREREQUISITE
- **证据位置**: Register L66（阻塞链第 2 条）
- **原文引用**: ASCII 图 "├─ RBAC-D1 org_admin 继承规则"
- **方向证明**: 这是 RBAC-D7 的子节点
- **补充**: 关联矩阵 L50 声明 D7 关联 D1，L52 声明 D1 关联 D7（对称）
- **证据分类**: SOURCE_FACT

### EVID-PR-04: RBAC-D7 → RBAC-D8
- **分类**: PREREQUISITE
- **证据位置**: Register L67（阻塞链第 3 条）
- **原文引用**: ASCII 图 "└─ RBAC-D8 无 brand_id fail-closed（JWT+API Key 通用安全）"
- **方向证明**: 这是 RBAC-D7 的子节点
- **补充**: 关联矩阵 L50 声明 D7 关联 D8
- **证据分类**: SOURCE_FACT

---

## §二、RELATED 原始证据链（2 组，来自关联矩阵）

### EVID-RL-01: APIKEY-D1 ↔ APIKEY-D10
- **分类**: RELATED（无方向）
- **证据位置**: Register L56（关联矩阵第 7 行数据）
- **原文引用**: "APIKEY-D1 \| APIKEY-D10 \| — \| TAK-8, TAK-9 \| ApiKey FK SET NULL"
- **说明**: 关联矩阵中 APIKEY-D1 的"关联决策"列直接声明 APIKEY-D10。关联矩阵是无方向声明，阻塞链也未覆盖这对（所以不被 PREREQUISITE 优先级覆盖）
- **证据分类**: SOURCE_FACT

### EVID-RL-02: RBAC-D8 ↔ APIKEY-D9
- **分类**: RELATED（无方向）
- **证据位置**: Register L53（关联矩阵第 4 行数据）
- **原文引用**: "RBAC-D8 \| APIKEY-D9 \| KP-2 \| T4, TAK-6 \| dependencies.py"
- **说明**: 关联矩阵中 RBAC-D8 的"关联决策"列直接声明 APIKEY-D9。阻塞链中只有 D8 是 D7 的前置（D7→D8），并没有 D8 与 APIKEY-D9 的方向声明 → 保持 RELATED
- **证据分类**: SOURCE_FACT

---

## §三、UNCLASSIFIED_PENDING_CONFIRMATION 证据链（9 组 — 全部 D7 歧义）

所有这 9 组都涉及 **RBAC-D7** 与一个"关联矩阵未声明、阻塞链未展开"的节点。歧义来自 Register 内部两处声明的冲突：

### 冲突源头

| 位置 | 声明内容 | 权威类型 |
|---|---|---|
| L63 文字标题 | "RBAC-D7 三层权限分类（**所有决策的前提**）" | 泛化性文字 |
| L64~L67 ASCII 图 | 只展开 D7→D6, D7→D1, D7→D8 | 具体阻塞声明 |
| L50 关联矩阵 | D7 关联 D1, D6, D8 | 具体关联声明 |

L63 "所有决策"如果按字面理解应覆盖全部 14 项。但具体关联矩阵只列出 3 项，阻塞链只展开 3 条边。这三处之间存在权威层次歧义。

### 9 组歧义对（均为 RBAC-D7 ↔ X）

| Pair | 具体冲突 |
|---|---|
| D7↔D2 | 关联矩阵无 D2 行，阻塞链未展开 D2，但 L63 说 "所有决策" |
| D7↔D3 | 关联矩阵无 D3 行，阻塞链未展开 D3 |
| D7↔D4 | 关联矩阵无 D4 行，阻塞链未展开 D4 |
| D7↔D5 | 关联矩阵无 D5 行，阻塞链未展开 D5 |
| D7↔APIKEY-D1 | 关联矩阵无 APIKEY-D1→D7 行（只有 APIKEY-D1→APIKEY-D10） |
| D7↔APIKEY-D2 | 关联矩阵无 APIKEY-D2 行 |
| D7↔APIKEY-D4 | 关联矩阵 L55 APIKEY-D4 "关联决策"列明确写 **"—"**（显式无关联），但 L63 泛化文字矛盾 |
| D7↔APIKEY-D9 | 关联矩阵无 APIKEY-D9 行 |
| D7↔APIKEY-D10 | 关联矩阵无 APIKEY-D10 行 |

所有 9 组当前分类为 **UNCLASSIFIED_PENDING_CONFIRMATION**（业务负责人确认 D7 真实范围后才能定类）。

---

## §四、Phase 2.13 证据失效清单

Phase 2.13 的 `generate_pairs.py` 硬编码了 5 组 RELATED，Register 中**没有对应行**：

| Phase 2.13 声称的 RELATED | 失效原因 | 正确分类 |
|---|---|---|
| **RBAC-D1 ↔ RBAC-D2** | Register 关联矩阵**没有 D2 的独立行**（只有 D7 关联 D1/D6/D8，D6 关联 APIKEY-D7/D7，D1 只关联 D7）。D1 和 D2 在 Register §三没有任何直接关联声明 | NO_DECLARED_RELATIONSHIP |
| **RBAC-D1 ↔ RBAC-D3** | 同上——Register 没有 D3 的独立行，D1 的关联决策列只有 RBAC-D7（L52） | NO_DECLARED_RELATIONSHIP |
| **RBAC-D2 ↔ RBAC-D3** | Register **既没有 D2 也没有 D3 的独立关联矩阵行**。两个决策在 §三中被完全跳过 | NO_DECLARED_RELATIONSHIP |
| **RBAC-D2 ↔ RBAC-D4** | Register **没有 D2 和 D4 的独立关联矩阵行** | NO_DECLARED_RELATIONSHIP |
| **RBAC-D5 ↔ RBAC-D7** | Register **没有 D5 的独立关联矩阵行**。Phase 2.13 RELATION_EVIDENCE_REGISTER.md 声称 "L47: RBAC-D2 \| RBAC-D1, RBAC-D3" — 但 Register 只有 85 行，表格从 L46 开始只有 7 行数据（L47 实际是表头/分隔线）。D5 在 Register §三完全未提及 | **UNCLASSIFIED_PENDING_CONFIRMATION**（D7 歧义链的一部分，不是 RELATED） |

### Phase 2.13 RELATION_EVIDENCE_REGISTER.md 的行号虚构问题

Phase 2.13 文档引用了 Register 不存在的行号。Register §三的表格结构是：
```
L46: ## 三、关联矩阵
L47: 表头行
L48: | 决策 | 关联决策 | ... |  ← 分隔线之一
L49: |---|---|...|            ← 分隔线之二
L50: RBAC-D7 行（数据第 1 行）
L51: RBAC-D6 行（数据第 2 行）
L52: RBAC-D1 行（数据第 3 行）
L53: RBAC-D8 行（数据第 4 行）
L54: APIKEY-D7 行（数据第 5 行）
L55: APIKEY-D4 行（数据第 6 行）
L56: APIKEY-D1 行（数据第 7 行）
```
**只有 7 行数据**。Phase 2.13 文档声称的 "L47: RBAC-D2 \| RBAC-D1, RBAC-D3" 在 Register 中根本不存在。

### Phase 2.13 ORGANIZATION_ALL_SOURCE_SECURITY_AUDIT.md 的事实错误

| Phase 2.13 声明 | 实际情况 |
|---|---|
| "Service 层无 creator 参数" | `backend/app/auth/api_key_service.py` L52 有 `created_by: uuid.UUID \| None` 字段（SOURCE_FACT）；但确实**没有** AuthContext 参数和逐品牌权限校验 |

---

## 执行声明

- **Git HEAD**: `bba76ed7b8d9943100b54a83efa0ef31fcdba397`
- **源码变更数**: 0（未修改 backend/ 下任何 Python 源码）
- **测试执行**: NOT_RUN
- **业务签署**: 不执行（D7 歧义链 9 组待业务负责人确认）
- **文档生成时间戳**: 2026-12-06
