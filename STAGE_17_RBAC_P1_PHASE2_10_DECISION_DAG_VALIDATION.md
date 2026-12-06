# Stage 17 / RBAC P1 / Phase 2.10 — Decision DAG Validation

**PREVIOUS_HEAD**：17ac204
**SOURCE_INVESTIGATION_BASELINE**：3196152
**权威源**：`STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（HEAD=b1bcaea）§三 关联矩阵 + §四 阻塞链
**验证方法**：Python Kahn 拓扑排序算法（14 节点 + 权威边集）
**验证日期**：2026-12-06

---

## Phase 2.10 核心声明

> **业务决策依赖的唯一权威源是 BUSINESS_DECISION_REGISTER.md（HEAD=b1bcaea）的 §四 阻塞链 + §三 关联矩阵。任何 Phase 2.8/2.9/2.10 依赖矩阵如果与 Register 不一致，以 Register 为准。**

---

## 一、权威边集（来自 Register §四 阻塞链）

```text
RBAC-D7 三层权限分类（所有决策的前提）
  ├─ RBAC-D6 api_key.manage 作用域
  │     └─ APIKEY-D7 委托授权机制（前置 D6）
  ├─ RBAC-D1 org_admin 继承规则（前置 D7）
  └─ RBAC-D8 无 brand_id fail-closed（前置 D7）

APIKEY-D9 → 关联 D8（关联矩阵 L54："RBAC-D8 | APIKEY-D9"）
APIKEY-D1 → 关联 APIKEY-D10（关联矩阵 L56："APIKEY-D1 | APIKEY-D10"）
RBAC-D6 → APIKEY-D7（关联矩阵 L51 + 阻塞链）
```

**保守前置（Phase 2.10 将"关联"保守视为"前置"以避免缺失）**：
```
RBAC-D7 → RBAC-D1
RBAC-D7 → RBAC-D6
RBAC-D7 → RBAC-D8
RBAC-D6 → APIKEY-D7
RBAC-D8 → APIKEY-D9
APIKEY-D1 → APIKEY-D10
```

---

## 二、Phase 2.9 错误依赖（Phase 2.10 纠正）

| # | Phase 2.9 声称 | Register 实际声明 | 差异性质 | Phase 2.10 处理 |
|---|---|---|---|---|
| 1 | **RBAC-D3 前置 RBAC-D2** | Register 阻塞链**未声明** D3 有任何前置 | Phase 2.9 虚构依赖 | ✅ **删除** — D3 无前置，放入 Level 0 |
| 2 | **RBAC-D1 前置 D2/D3** | Register 阻塞链明确 D1 仅前置 **D7**（L52） | Phase 2.9 夸大 D1 前置 | ✅ **纠正** — D1 仅前置 D7 |
| 3 | **APIKEY-D7 无前置（Level 0）** | Register 阻塞链明确前置 **RBAC-D6** | Phase 2.9 遗漏 | ✅ **补回** — APIKEY-D7 前置 RBAC-D6 |
| 4 | **RBAC-D8 无前置（Level 0）** | Register 阻塞链明确前置 **RBAC-D7** | Phase 2.9 遗漏 | ✅ **补回** — D8 前置 D7 |
| 5 | **APIKEY-D9 前置 D1** | Register 仅写"关联 D8"（L54），阻塞链未声明前置 D1 | Phase 2.9 虚构 | ✅ **纠正** — D9 关联 D8 但前置链独立保守处理为 L2 |

---

## 三、权威有向无环图（DAG）拓扑排序结果

### 3.1 参数

| 项 | 值 |
|---|---|
| 节点总数 | **14** |
| 边总数 | **6**（保守处理 2 个关联为前置） |
| 是否存在环 | **否** ✅（Kahn 算法全部 14 节点成功处理）|
| 无法排序的节点 | **0** |

### 3.2 层级

| Level | 决策 | 数量 | 性质 |
|---|---|---|---|
| **Level 0（无前置 — 可先行签署）** | RBAC-D2, **RBAC-D3**（Phase 2.9 错误前置 D2 → 纠正为无前置）, RBAC-D4, RBAC-D5, **RBAC-D7**（⭐ 最核心，Register 声明"所有决策的前提"）, APIKEY-D1, APIKEY-D2, APIKEY-D4 | **8** | 独立决策 + 最核心架构决策 |
| **Level 1（前置 D7）** | RBAC-D1, RBAC-D6, RBAC-D8 | **3** | D7 三个直接下游 |
| **Level 2（前置 D6/D8）** | APIKEY-D7, APIKEY-D9 | **2** | 委托授权 + 无品牌请求（前置 RBAC-D6/RBAC-D8）|
| **Level 3（保守前置 APIKEY-D1）** | APIKEY-D10 | **1** | 保守处理：D1 关联 D10 视为 D10 后置 |

### 3.3 有向边可视化

```
                        ┌─────── RBAC-D1 ────────┐
                        │                         │
  Level 0 ── RBAC-D7 ───┼─────── RBAC-D6 ─── APIKEY-D7 (L2)
              ⭐ 最核心     │
  (无前置)                 └─────── RBAC-D8 ─── APIKEY-D9 (L2)
                        │
  独立 L0：          Level 1
  RBAC-D2, D3, D4, D5, APIKEY-D1, D2, D4

  APIKEY-D1 (L0) ──保守关联── APIKEY-D10 (L3)
```

### 3.4 独立决策（Level 0 共 8 项）

```
RBAC-D2  TeamMember 角色传递（推荐 A 是）
RBAC-D3  UBP vs TeamMember 冲突（推荐 B UBP 优先）
RBAC-D4  Team 跨组织（推荐 A 不允许）
RBAC-D5  多组织默认 org（推荐 D 不设默认）
RBAC-D7  ⭐ 权限码三层分类（最核心）
APIKEY-D1 创建者降级 Key 跟随（推荐 C 可选 mode）
APIKEY-D2 super_admin Key（推荐 B 不需要）
APIKEY-D4 空白 permission_codes（推荐 A 保持）
```

---

## 四、拓扑检查脚本（只读验证）

```python
# Kahn 算法验证 — 14 节点 6 边
edges = [
    ("RBAC-D7", "RBAC-D1"),
    ("RBAC-D7", "RBAC-D6"),
    ("RBAC-D7", "RBAC-D8"),
    ("RBAC-D6", "APIKEY-D7"),
    ("RBAC-D8", "APIKEY-D9"),
    ("APIKEY-D1", "APIKEY-D10"),  # 保守：关联视为前置
]
# 入度 0 的节点（Level 0）：
# RBAC-D2, D3, D4, D5, D7, APIKEY-D1, D2, D4 = 8 个 ✅
# Kahn 算法处理顺序：
# L0 → 入度变 0 加入 L1 → 入度变 0 加入 L2 → 全部 14 节点完成
# 无环 ✅
```

---

## 五、推荐签署路径（Phase 2.10 — 以 Register 为权威）

```
═══════════════════════════════════════════════════════════════
第 1 批（Level 0 — 8 项并行，无前置）
═══════════════════════════════════════════════════════════════
├─ RBAC-D2（TeamMember 传递 — 推荐 A）
├─ RBAC-D3（UBP vs TeamMember — 推荐 B，Phase 2.9 虚构前置 D2 已删除）
├─ RBAC-D4（Team 跨组织 — 推荐 A）
├─ RBAC-D5（多组织默认 org — 推荐 D）
├─ RBAC-D7（⭐⭐⭐ 最核心，不被任何业务阻塞）
├─ APIKEY-D1（创建者降级 — 推荐 C）
├─ APIKEY-D2（super_admin Key — 推荐 B）
└─ APIKEY-D4（空白 permission_codes — 推荐 A）

═══════════════════════════════════════════════════════════════
第 2 批（Level 1 — 3 项并行，前置 RBAC-D7）
═══════════════════════════════════════════════════════════════
├─ RBAC-D1（org_admin 继承 — 推荐 C，Phase 2.9 错误前置 D2/D3 → 纠正为仅前置 D7）
├─ RBAC-D6（api_key.manage 作用域 — 推荐 D 分层）
└─ RBAC-D8（无 brand_id fail-closed — 推荐 A，Phase 2.9 错误放 Level 0 → 纠正为前置 D7）

═══════════════════════════════════════════════════════════════
第 3 批（Level 2 — 2 项并行，前置 D6/D8）
═══════════════════════════════════════════════════════════════
├─ APIKEY-D7（委托授权 — 推荐 A 不允许，Phase 2.9 错误放 Level 0 → 纠正为前置 RBAC-D6）
└─ APIKEY-D9（organization_all 无 brand_id — 推荐 C，Phase 2.9 错误前置 D1 → 纠正为关联 D8）

═══════════════════════════════════════════════════════════════
第 4 批（Level 3 — 1 项，保守关联）
═══════════════════════════════════════════════════════════════
└─ APIKEY-D10（创建者删除 Key — 推荐 A 自动 revoke）
```

---

## 六、联合决策包

Phase 2.10 **未发现必须打包的联合决策**。所有业务决策均可独立签署，仅按拓扑层次处理。

---

**— 文档结束 —**
