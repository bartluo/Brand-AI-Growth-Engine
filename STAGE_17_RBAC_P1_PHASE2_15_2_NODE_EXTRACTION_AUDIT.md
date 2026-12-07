# Phase 2.15.2 — 节点动态提取审计

## 1. 问题背景

Phase 2.15.1 使用静态 `NODES = ("RBAC-D1", ...)` 硬编码节点集合。Register 新增节点时，脚本仍报告 14 节点 / 91 对，不反映实际权威来源。

## 2. Phase 2.15.2 解决方案

`extract_nodes(lines)` 动态提取，两阶段：

### Phase A：权威编号声明行（L6）

```text
**唯一权威编号源**：RBAC-D1~D8（8 项）+ APIKEY-D1/D2/D4/D7/D9/D10（6 项）= **共 14 项**
```

处理逻辑：
1. `re.findall(r"(RBAC|APIKEY)-D(\d+)~D(\d+)", line)` → 范围展开 `RBAC-D1~D8` → D1..D8
2. `re.sub(r"/D(\d+)", r"/APIKEY-D\1", line)` → `/D1/D2/D4` → `/APIKEY-D1/APIKEY-D2/APIKEY-D4`
3. `_NODE_ID_RE.findall(line)` → 所有显式列出节点
4. 合并：declared = 范围展开 ∪ 显式列表

### Phase B：决策表收集（§一 + §二）

扫描 §一 markdown 表（`**RBAC-D*` bold cells）+ §二 markdown 表（`**APIKEY-D*` bold cells）→ collected 集合

### Phase C：一致性检查

```python
unaccounted_collected = collected - declared   # 声明未覆盖的收集节点
unaccounted_declared  = declared - collected   # 声明但决策表缺失的节点
duplicates = 检查重复编号
unknowns  = 检查未知编号前缀
```

任一检查失败 → `NODE_EXTRACTION_STATUS=FAILED` → exit 21 → **矩阵阻断**。

## 3. 真实 Register 提取结果

```
权威声明行 L6:
  Range: RBAC-D1~D8 → RBAC-D1, D2, D3, D4, D5, D6, D7, D8 (8)
  Slash: /D1/D2/D4/D7/D9/D10 → APIKEY-D1, D2, D4, D7, D9, D10 (6)
  declared = {RBAC-D1..D8, APIKEY-D1,D2,D4,D7,D9,D10} = 14

§一 决策表: **RBAC-D1** ... **RBAC-D8** (8 bold cells)
§二 决策表: **APIKEY-D1** ... **APIKEY-D10** (6 bold cells)
  collected = 同上 14 个

unaccounted_collected = ∅
unaccounted_declared  = ∅
duplicates = 0
unknowns  = 0
```

**最终提取**：14 节点 ✅

```
RBAC (8): RBAC-D1 RBAC-D2 RBAC-D3 RBAC-D4 RBAC-D5 RBAC-D6 RBAC-D7 RBAC-D8
APIKEY (6): APIKEY-D1 APIKEY-D2 APIKEY-D4 APIKEY-D7 APIKEY-D9 APIKEY-D10
```

## 4. 节点增删检测

| 场景 | 检测方式 | 结果 |
|---|---|---|
| 声明新增 D99 | `unaccounted_collected = {RBAC-D99}` | exit 21 |
| 决策表新增但声明未更新 | 同上 | exit 21 |
| 声明范围缩减（D1~D7 但 §一 仍列 D8） | `collected - declared = {RBAC-D8}` | exit 21 |
| 重复编号（声明两次 RBAC-D5） | `duplicates` 检查 | exit 21 |
| 未知前缀（SYS-D1） | `_NODE_ID_RE` 不匹配 | exit 21 |

## 5. 失败关闭

```
NODE_EXTRACTION_STATUS=FAILED
MATRIX_GENERATION_STATUS=BLOCKED
```

禁止：硬编码集合补足 / 覆盖缺失节点 / 仅部分节点解析后仍报告 VERIFIED。

## 6. 数学验证

```
NODE_COUNT = 14
PAIR_COUNT = C(14, 2) = 14 × 13 / 2 = 91 ✅

RBAC 内部   = C(8, 2) = 28
APIKEY 内部 = C(6, 2) = 15
RBAC × APIKEY = 8 × 6 = 48
合计        = 28 + 15 + 48 = 91 ✅
```
