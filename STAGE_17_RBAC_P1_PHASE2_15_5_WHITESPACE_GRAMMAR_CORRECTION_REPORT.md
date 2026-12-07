# Phase 2.15.5 — Whitespace Grammar Correction Report

**文件路径**：`STAGE_17_RBAC_P1_PHASE2_15_5_WHITESPACE_GRAMMAR_CORRECTION_REPORT.md`
**文档版本**：v1
**生成时间**：2026-12-07 12:3x +08:00
**Git 基线**：`7624cafc3897656832720ae9ff5eb46dc7c255bf`
**源码位置**：`generate_pairs.py::_parse_label_tail()`（新增）、`_parse_tree_line_strict()`（ROOT/CHILD 分支）
**证据来源**：源码 diff + T96-T101 真实执行

---

## 1. 缺陷

Phase 2.15.4 实现中，NODE_ID 与 LABEL 之间的分隔符判断为：

```python
if not rest[0].isspace():
```

`str.isspace()` 接受 U+0009（制表符）、U+000B、U+000C、U+00A0（不间断空格）、U+3000（全角空格）等。而语法规范 §1.3/§2.1/§2.2 规定分隔符只能是 `SP+`，SP 仅指 U+0020。实现比规范宽松 → 语法漏洞。

## 2. 修复

新增纯函数 `_parse_label_tail(node_id, rest, start_col, errs)`：

```python
if rest.strip(" ") == "":
    return ""
if rest[0] != " ":
    bad = rest[0]
    errs.append({
        "code": "NODE_ID_NOT_SEPARATED",
        "issue": (f"节点 {node_id} 在列 {start_col + len(node_id)} 处的分隔符必须为普通空格 "
                  f"U+0020，实际为 U+{ord(bad):04X} {bad!r}: {rest!r}"),
    })
    return rest.strip(" ")
return rest.strip(" ")
```

ROOT 与 CHILD 两个分支统一调用该函数，替换原有的两处 `isspace()` 判断。

### 2.1 满足的约束

| 要求 | 落实 |
|---|---|
| 仅 U+0020 合法 | `rest[0] != " "` 显式判定 |
| 不用 `str.isspace()` | 已移除两处调用 |
| 不把 `\t`/`\v`/`\f`/`\u00a0`/`\u3000` 当合法 SP | 全部落入 `!= " "` 分支 |
| 错误码 | `NODE_ID_NOT_SEPARATED` |
| 错误信息含行号 | 由 `parse_prerequisite_from_tree` 附加 `line` |
| 错误信息含码点 | `U+{ord(bad):04X}` |
| 含节点编号 | `节点 {node_id}` |
| 含位置 | `在列 {start_col + len(node_id)} 处` |
| 可读说明 | 明确指出必须是普通空格 U+0020 |
| 失败关闭 | errors 非空 → relations=[] → run() exit 12 |
| 不静默替换/清洗 | 非法字符原样记录，未做 replace/strip 掩盖（`strip(" ")` 只去普通空格） |

## 3. 行为矩阵（真实执行结果）

| 输入 | 结果 |
|---|---|
| `RBAC-D1\troot` | NODE_ID_NOT_SEPARATED（U+0009） |
| `└─ RBAC-D4\tleaf` | NODE_ID_NOT_SEPARATED（U+0009） |
| `RBAC-D1\u3000root` | NODE_ID_NOT_SEPARATED（U+3000） |
| `└─ RBAC-D4\u00a0leaf` | NODE_ID_NOT_SEPARATED（U+00A0） |
| `RBAC-D1    root` | ACCEPTED |
| `└─ RBAC-D4    leaf` | ACCEPTED |

## 4. 影响面

- 仅影响 NODE_ID→LABEL 分隔位置；
- 不影响 PREFIX 空格消费、CONNECTOR 消费、标签内容；
- 真实 Register 全部使用 U+0020，回归结果不变（见 REGRESSION_DATA_INTEGRITY_REPORT）。

```
WHITESPACE_GRAMMAR_CORRECTION_STATUS = CLOSED
```
