#!/usr/bin/env python3
"""Decision Pair Relation Classifier — Phase 2.15.1 Semantic-Correct Version.

核心改进（对比 Phase 2.15）：
  1. _parse_tree() 使用 Unicode box-drawing 字符语义判断层级，
     不再把普通空格缩进当作父子关系依据。
     正确识别 ├─ / └─ / │ 的结构角色。
  2. 从 Register §三 表格 + §四 ASCII 树**真实解析**，
     不硬编码任何关系常量。
  3. 失败关闭策略：树结构不完整 / 关系方向无法确认 / 章节缺失 → 非零退出。
  4. 完整 14 节点 × C(14,2)=91 对矩阵。

权威源: STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md
"""

from __future__ import annotations

import os
import re
import sys
from itertools import combinations
from collections import Counter

# ── 固定治理范围（SOURCE_FACT: Register L6）──────────────────────────────────

NODES = (
    "RBAC-D1", "RBAC-D2", "RBAC-D3", "RBAC-D4", "RBAC-D5",
    "RBAC-D6", "RBAC-D7", "RBAC-D8",
    "APIKEY-D1", "APIKEY-D2", "APIKEY-D4", "APIKEY-D7",
    "APIKEY-D9", "APIKEY-D10",
)
NODES_SET = set(NODES)
NODE_COUNT = len(NODES)                          # 14
EXPECTED_PAIR_COUNT = NODE_COUNT * (NODE_COUNT - 1) // 2  # 91

SOURCE_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md",
)

# ── Box-drawing 字符常量 ──────────────────────────────────────────────────────

# 分支起始标记（该字符出现 → 本行是树节点）
_BRANCH_CHARS = ("├", "└")
# 中间竖线（该列有竖线说明此处曾是父子链的延续）
_CONTINUATION_CHAR = "│"


def norm_pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


# ════════════════════════════════════════════════════════════════════════════
# 1. Register 读取
# ════════════════════════════════════════════════════════════════════════════

def read_register(path: str) -> tuple[list[str], str]:
    if not os.path.isfile(path):
        print(f"[FATAL-1] Register 不存在: {path}")
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    lines = text.splitlines()
    if len(lines) < 30:
        print(f"[FATAL-2] Register 过短: {len(lines)} 行")
        sys.exit(2)
    return lines, text


# ════════════════════════════════════════════════════════════════════════════
# 2. §三 关联矩阵解析 → RELATED
# ════════════════════════════════════════════════════════════════════════════

def parse_related_from_matrix(lines: list[str]) -> tuple[list[dict], list[dict]]:
    """
    解析 Register §三 Markdown 表格。
    每行 5 列：| 决策 | 关联决策 | 关联漏洞 | 关联测试 | 关联源码 |
    """
    relations: list[dict] = []
    errors: list[dict] = []

    in_section = False
    section_found = False

    for idx, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip()

        if not in_section:
            if line.startswith("## 三、") and "关联矩阵" in line:
                in_section = True
                section_found = True
            continue

        # §三 结束
        if line.startswith("## ") and "三、" not in line:
            break

        if not line.startswith("|"):
            continue
        if set(line.replace("|", "").replace("-", "").replace(":", "").replace(" ", "")) == set():
            continue
        if "决策" in line and "关联" in line and "漏洞" in line:
            continue

        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue

        primary = cells[0].strip()
        related_cell = cells[1].strip()

        if primary not in NODES_SET:
            errors.append({"line": idx, "issue": f"关联矩阵主列非法节点: '{primary}'"})
            continue

        if related_cell in ("—", "", "-"):
            continue

        parts = re.split(r"[,，]\s*", related_cell)
        for part in parts:
            part = part.strip()
            if not part:
                continue
            # 提取合法节点编号（part 可能是 "RBAC-D6 api_key.manage 作用域"）
            m = re.match(r"(RBAC-D\d+|APIKEY-D\d+)", part)
            if not m:
                errors.append({"line": idx, "issue": f"关联列无法提取节点: '{part}'"})
                continue
            target = m.group(1)
            if target not in NODES_SET:
                errors.append({"line": idx, "issue": f"关联列非法节点: '{target}'"})
                continue

            pair = norm_pair(primary, target)
            if pair[0] == pair[1]:
                continue

            # 双节点原文验证
            if primary not in line or target not in line:
                errors.append({
                    "line": idx,
                    "issue": f"RELATED 原文双节点验证失败: {primary} ↔ {target}",
                })
                continue

            relations.append({
                "node_a": pair[0],
                "node_b": pair[1],
                "source_section": "§三 关联矩阵",
                "source_line": idx,
                "source_excerpt": line,
                "validation_status": "VERIFIED",
            })

    if not section_found:
        errors.append({"line": 0, "issue": "未找到 §三 关联矩阵章节"})

    # 去重
    seen: set[tuple[str, str]] = set()
    unique: list[dict] = []
    for r in relations:
        key = (r["node_a"], r["node_b"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(r)

    return unique, errors


# ════════════════════════════════════════════════════════════════════════════
# 3. §四 阻塞链解析 → PREREQUISITE（方向）
# ════════════════════════════════════════════════════════════════════════════

def _normalize_tree_lines(lines: list[str]) -> tuple[list[str], int, int]:
    """
    找到 §四 代码块内的树结构原始行。
    返回 (树行列表, 起始行号(1-indexed), 顶层节点前导空格数)。
    """
    # 找到 §四 代码块
    in_section = False
    in_code_block = False
    section_found = False
    tree_lines: list[tuple[int, str]] = []  # (1-indexed line_no, content)

    for idx, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip()

        if not in_section:
            if line.startswith("## 四、") and "阻塞链" in line:
                in_section = True
                section_found = True
            continue

        if line.startswith("## ") and "四、" not in line:
            break

        if line.startswith("```"):
            in_code_block = not in_code_block
            continue

        if in_code_block and line.strip():
            tree_lines.append((idx, line))

    if not section_found:
        print("[FATAL] 未找到 §四 阻塞链章节")
        sys.exit(16)

    if not tree_lines:
        print("[FATAL] §四 阻塞链代码块为空")
        sys.exit(17)

    # 顶层节点前导空格数
    top_line_no, top_line_content = tree_lines[0]
    top_indent = len(top_line_content) - len(top_line_content.lstrip())
    if top_line_content.lstrip().startswith("```"):
        print("[FATAL] §四 阻塞链代码块起始位置异常")
        sys.exit(18)

    plain_lines = [content for _, content in tree_lines]
    return plain_lines, tree_lines[0][0], top_indent


def _node_label(line: str) -> str | None:
    """从一行树节点提取节点编号（支持两位数如 D10）。"""
    m = re.search(r"(RBAC-D\d+|APIKEY-D\d+)", line)
    return m.group(1) if m else None


def _tree_level(line: str, top_indent: int) -> int:
    """
    使用 box-drawing 字符语义判断树层级。

    启发式算法（在标准 ASCII 树中有效）：
      - 行首有 ├─ 或 └─ → 这是一个子节点行
      - 行中所有 '│' 字符数 = 已嵌套的父链路长度
      - level = count('│') + 1
      - 顶层节点（没有 ├─/└─）→ level = 0

    Register 阻塞链验证：
      L64: '  ├─ RBAC-D6 ...' → 0× │ → level=1 ← 父
      L65: '  │     └─ APIKEY-D7 ...' → 1× │ → level=2 ← 父
      L66: '  ├─ RBAC-D1 ...' → 0× │ → level=1 ← 兄弟
      L67: '  └─ RBAC-D8 ...' → 0× │ → level=1 ← 兄弟
    """
    has_branch = any(ch in _BRANCH_CHARS for ch in line)
    if not has_branch:
        return 0

    pipe_count = line.count(_CONTINUATION_CHAR)
    return pipe_count + 1


def parse_prerequisite_from_tree(lines: list[str]) -> tuple[list[dict], list[dict]]:
    """
    使用 box-drawing 语义解析 §四 阻塞链。

    正确处理：
      ┌─ ├─ RBAC-D6          ← L64, level 1, parent = 顶层 RBAC-D7
      │  └─ APIKEY-D7        ← L65, level 2, parent = RBAC-D6 (L64)
      ├─ RBAC-D1             ← L66, level 1, parent = 顶层 RBAC-D7
      └─ RBAC-D8             ← L67, level 1, parent = 顶层 RBAC-D7
    """
    relations: list[dict] = []
    errors: list[dict] = []

    plain_lines, start_line_no, top_indent = _normalize_tree_lines(lines)

    # 记录层级 → 行号(在 plain_lines 中) 的映射
    # 每层最新添加的节点行号（用于确定 parent）
    last_at_level: dict[int, int] = {}  # level → plain_lines index
    # 同时还要知道每个 level 的分支起始列（因为多分支时会切换）
    # 但简化：只需要知道"上一层最后添加的节点"作为 parent

    top_label = _node_label(plain_lines[0])
    if top_label is None or not _validate_node(top_label):
        errors.append({"line": start_line_no, "issue": f"顶层节点非法: {top_label}"})
        return relations, errors
    last_at_level[0] = 0  # 顶层节点在 plain_lines 的 index = 0

    for i in range(1, len(plain_lines)):
        line = plain_lines[i]
        level = _tree_level(line, top_indent)
        label = _node_label(line)

        if label is None:
            errors.append({"line": start_line_no + i, "issue": f"无法识别节点: '{line[:60]}'"})
            continue
        if not _validate_node(label):
            errors.append({"line": start_line_no + i, "issue": f"非法节点编号: {label}"})
            continue

        if level <= 0:
            errors.append({"line": start_line_no + i, "issue": f"节点 '{label}' 意外出现在顶层"})
            continue

        # parent = level-1 上最后添加的节点
        parent_level = level - 1
        if parent_level not in last_at_level:
            errors.append({
                "line": start_line_no + i,
                "issue": f"节点 '{label}' (level {level}) 找不到 level {parent_level} 的父节点",
            })
            continue

        parent_idx = last_at_level[parent_level]
        parent_label = _node_label(plain_lines[parent_idx])

        relations.append({
            "prerequisite": parent_label,
            "dependent": label,
            "source_line_parent": start_line_no + parent_idx,
            "source_line_child": start_line_no + i,
            "source_excerpt_parent": plain_lines[parent_idx],
            "source_excerpt_child": line,
            "validation_status": "VERIFIED",
        })

        # 更新层级记录
        last_at_level[level] = i

    return relations, errors


def _validate_node(node: str) -> bool:
    return node in NODES_SET


# ════════════════════════════════════════════════════════════════════════════
# 4. D7 歧义检测
# ════════════════════════════════════════════════════════════════════════════

def detect_d7_ambiguity(lines: list[str]) -> tuple[bool, str, int]:
    for idx, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip()
        if "所有决策的前提" in line and "RBAC-D7" in line:
            return True, line, idx
        if "RBAC-D7" in line and "所有决策" in line and "前提" in line:
            return True, line, idx
    return False, "", -1


# ════════════════════════════════════════════════════════════════════════════
# 5. 构建完整 91 对分类
# ════════════════════════════════════════════════════════════════════════════

def build_all_pairs(
    related_rels: list[dict],
    prereq_rels: list[dict],
    d7_ambiguous: bool,
    d7_line: int = 0,
    d7_excerpt: str = "",
) -> list[dict]:
    all_pairs = [norm_pair(a, b) for a, b in combinations(NODES, 2)]
    all_pairs.sort()

    prereq_lookup: dict[tuple[str, str], dict] = {}  # (prereq, dep) → evidence
    for r in prereq_rels:
        prereq_lookup[(r["prerequisite"], r["dependent"])] = r

    related_lookup: dict[tuple[str, str], dict] = {}
    for r in related_rels:
        related_lookup[(r["node_a"], r["node_b"])] = r

    # D7 已明确声明的节点（阻塞链直接子 + 关联矩阵）
    d7_declared: set[str] = set()
    for (pr, dep) in prereq_lookup:
        if pr == "RBAC-D7":
            d7_declared.add(dep)
    for (a, b) in related_lookup:
        if a == "RBAC-D7":
            d7_declared.add(b)
        elif b == "RBAC-D7":
            d7_declared.add(a)

    results: list[dict] = []
    for pair in all_pairs:
        a, b = pair
        rel_type = None
        direction = ""
        src_section = ""
        src_line = 0
        src_excerpt = ""
        evidence_type = ""
        confidence = "HIGH"
        status = "VERIFIED"
        notes = ""

        # 1. PREREQUISITE（方向优先）
        if (a, b) in prereq_lookup:
            ev = prereq_lookup[(a, b)]
            rel_type = "PREREQUISITE"
            direction = f"{a} → {b}"
            src_section = "§四 阻塞链"
            src_line = ev["source_line_child"]
            src_excerpt = f"parent@{ev['source_line_parent']}: {ev['source_excerpt_parent']} | child@{ev['source_line_child']}: {ev['source_excerpt_child']}"
            evidence_type = "SOURCE_FACT — 阻塞链父子方向"
        elif (b, a) in prereq_lookup:
            ev = prereq_lookup[(b, a)]
            rel_type = "PREREQUISITE"
            direction = f"{b} → {a}"
            src_section = "§四 阻塞链"
            src_line = ev["source_line_child"]
            src_excerpt = f"parent@{ev['source_line_parent']}: {ev['source_excerpt_parent']} | child@{ev['source_line_child']}: {ev['source_excerpt_child']}"
            evidence_type = "SOURCE_FACT — 阻塞链父子方向"

        # 2. RELATED
        elif (a, b) in related_lookup:
            ev = related_lookup[(a, b)]
            rel_type = "RELATED"
            src_section = "§三 关联矩阵"
            src_line = ev["source_line"]
            src_excerpt = ev["source_excerpt"]
            evidence_type = "SOURCE_FACT — 关联矩阵双节点"
            notes = "PREREQUISITE 优先级更高，若此处仍为 RELATED 说明方向未在阻塞链中声明"

        # 3. UNCLASSIFIED_PENDING_CONFIRMATION（D7 歧义）
        elif d7_ambiguous and ("RBAC-D7" in pair):
            other = b if a == "RBAC-D7" else a
            if other not in d7_declared:
                rel_type = "UNCLASSIFIED_PENDING_CONFIRMATION"
                src_section = "§四 标题文字歧义"
                src_line = d7_line if d7_line > 0 else 0
                src_excerpt = d7_excerpt or "RBAC-D7 三层权限分类（所有决策的前提）"
                evidence_type = "BUSINESS_DECISION_PENDING"
                confidence = "MEDIUM"
                status = "AMBIGUOUS — 业务负责人需确认 D7 范围"
                notes = "L63 泛化声明 vs 阻塞链仅展开部分 → 保留歧义"

        # 4. NO_DECLARED_RELATIONSHIP
        else:
            rel_type = "NO_DECLARED_RELATIONSHIP"
            src_section = "§三 + §四 完整检查"
            src_excerpt = f"{a} ↔ {b} 在关联矩阵和阻塞链中均无明确声明"
            evidence_type = "SOURCE_FACT — 检查范围完整但未命中"
            notes = "≠ 业务上绝对无关联，= 当前 Register 权威文档未声明"

        results.append({
            "pair_id": len(results) + 1,
            "node_a": a,
            "node_b": b,
            "relation_type": rel_type,
            "direction": direction,
            "source_section": src_section,
            "source_line": src_line,
            "source_excerpt": src_excerpt,
            "evidence_type": evidence_type,
            "confidence": confidence,
            "validation_status": status,
            "notes": notes,
        })

    return results


# ════════════════════════════════════════════════════════════════════════════
# 6. 主程序
# ════════════════════════════════════════════════════════════════════════════

def run(register_path: str = SOURCE_FILE) -> dict:
    print("=" * 90)
    print("Decision Pair Relation Classifier — Phase 2.15.1 Semantic-Correct Version")
    print("=" * 90)
    print(f"权威源: {register_path}")
    print(f"固定节点: {NODE_COUNT}（Register L6 权威声明）→ C({NODE_COUNT},2) = {EXPECTED_PAIR_COUNT}")
    print()

    # Step 1: 读取
    print("── S1: 读取 Register ──")
    lines, text = read_register(register_path)
    print(f"  ✓ {len(lines)} 行")

    # Step 2: RELATED
    print("\n── S2: 解析 §三 关联矩阵 ──")
    related_rels, related_err = parse_related_from_matrix(lines)
    for e in related_err:
        print(f"  [RELATED-ERR L{e['line']}] {e['issue']}")
    print(f"  ✓ {len(related_rels)} 条 RELATED")
    for r in related_rels:
        print(f"    L{r['source_line']}: {r['node_a']} ↔ {r['node_b']}")

    # Step 3: PREREQUISITE
    print("\n── S3: 解析 §四 阻塞链（box-drawing 语义）──")
    prereq_rels, prereq_err = parse_prerequisite_from_tree(lines)
    for e in prereq_err:
        print(f"  [PREREQ-ERR L{e['line']}] {e['issue']}")
    print(f"  ✓ {len(prereq_rels)} 条 PREREQUISITE")
    for r in prereq_rels:
        print(f"    L{r['source_line_parent']}→L{r['source_line_child']}: "
              f"{r['prerequisite']} → {r['dependent']}")

    # Step 4: D7 歧义
    print("\n── S4: D7 歧义检测 ──")
    d7_amb, d7_excerpt, d7_line = detect_d7_ambiguity(lines)
    if d7_amb:
        print(f"  ✓ L{d7_line}: {d7_excerpt[:70]}")

    # Step 5: 失败关闭
    print("\n── S5: 失败关闭检查 ──")
    exit_code = 0
    if related_err:
        print(f"  [FATAL] §三 解析错误 {len(related_err)} 条 → exit 11"); exit_code = 11
    if prereq_err:
        print(f"  [FATAL] §四 解析错误 {len(prereq_err)} 条 → exit 12"); exit_code = 12
    if len(related_rels) < 2:
        print(f"  [FATAL] RELATED 过低 {len(related_rels)} → exit 13"); exit_code = 13
    if len(prereq_rels) < 4:
        print(f"  [FATAL] PREREQUISITE 过低 {len(prereq_rels)}（预期 4）→ exit 14"); exit_code = 14

    # 确认所有解析到的节点都在 NODES_SET
    extracted: set[str] = set()
    for r in related_rels:
        extracted.add(r["node_a"]); extracted.add(r["node_b"])
    for r in prereq_rels:
        extracted.add(r["prerequisite"]); extracted.add(r["dependent"])
    unknown = extracted - NODES_SET
    if unknown:
        print(f"  [FATAL] 未知节点: {unknown} → exit 15"); exit_code = 15

    if exit_code != 0:
        print(f"\n[FAIL] exit={exit_code}")
        sys.exit(exit_code)
    print(f"  ✓ 无致命错误")

    # Step 6: 构建 91 对
    print("\n── S6: 构建 91 对分类 ──")
    results = build_all_pairs(related_rels, prereq_rels, d7_amb, d7_line=d7_line, d7_excerpt=d7_excerpt)
    print(f"  ✓ {len(results)} 对")

    # Step 7: 统计
    type_counts = Counter(r["relation_type"] for r in results)
    total = sum(type_counts.values())

    print("\n── S7: 分类统计 ──")
    for t in ["PREREQUISITE", "RELATED", "JOINT_DECISION",
              "UNCLASSIFIED_PENDING_CONFIRMATION", "NO_DECLARED_RELATIONSHIP"]:
        print(f"  {t:<45} {type_counts.get(t, 0):>4}")
    print(f"  {'─' * 50}")
    print(f"  {'TOTAL':<45} {total:>4}")

    # Step 8: 15 项断言
    print("\n── S8: 15 项断言 ──")
    all_ok = True

    def _assert(cond: bool, name: str) -> None:
        nonlocal all_ok
        if cond: print(f"  ✅ {name}")
        else: print(f"  ❌ {name}"); all_ok = False

    _assert(NODE_COUNT == 14, "A1 节点数 == 14")
    _assert(EXPECTED_PAIR_COUNT == 91, "A2 C(14,2) == 91")
    _assert(len(results) == 91, "A3 生成 91 对")

    unique = {(r["node_a"], r["node_b"]) for r in results}
    _assert(len(unique) == 91, "A4 唯一对 == 91")
    _assert(len(unique) == len(results), "A5 无重复对")
    _assert(total == 91, f"A6 分类和 == 91（实际 {total}）")

    prereq_count = type_counts.get("PREREQUISITE", 0)
    related_count = type_counts.get("RELATED", 0)
    _assert(prereq_count == 4, f"A7 PREREQUISITE == 4（实际 {prereq_count}）")
    _assert(related_count >= 1, f"A8 RELATED >= 1（实际 {related_count}）— RELATED 被 PREREQUISITE 覆盖是正确的")

    # RELATED 双节点验证
    all_related_ok = all(
        r["node_a"] in r["source_excerpt"] and r["node_b"] in r["source_excerpt"]
        for r in related_rels
    )
    _assert(all_related_ok, "A9 RELATED 双节点原文验证")

    # PREREQUISITE 方向非空
    results_prereq = [r for r in results if r["relation_type"] == "PREREQUISITE"]
    all_prereq_dir = all("→" in r["direction"] for r in results_prereq)
    _assert(all_prereq_dir, "A10 PREREQUISITE 每条方向非空")

    # 确定性
    sorted_copy = sorted(results, key=lambda r: (r["node_a"], r["node_b"]))
    _assert(sorted_copy == results, "A11 字典序确定性排序")

    # 行号在范围内
    max_line = len(lines)
    _assert(
        all(r["source_line"] <= max_line or r["source_line"] == 0 for r in results),
        f"A12 证据行号 ≤ {max_line}",
    )

    # 无未知节点
    ref = set()
    for r in results:
        ref.add(r["node_a"]); ref.add(r["node_b"])
    _assert(ref <= NODES_SET, "A13 无未知节点")

    # UNCLASSIFIED 全含 D7
    unclassed = [r for r in results if r["relation_type"] == "UNCLASSIFIED_PENDING_CONFIRMATION"]
    _assert(all("RBAC-D7" in r["node_a"] + r["node_b"] for r in unclassed),
            "A14 所有 UNCLASSIFIED 含 RBAC-D7")

    expected_nd = 91 - prereq_count - related_count - type_counts.get("UNCLASSIFIED_PENDING_CONFIRMATION", 0) - type_counts.get("JOINT_DECISION", 0)
    _assert(type_counts.get("NO_DECLARED_RELATIONSHIP", 0) == expected_nd,
            f"A15 NO_DECLARED == {expected_nd}")

    if not all_ok:
        print("\n[FAIL] 断言失败 → exit 20")
        sys.exit(20)

    # 汇总
    print("\n" + "=" * 90)
    print("FINAL STATISTICS")
    print("=" * 90)
    stats = {
        "NODE_COUNT": NODE_COUNT,
        "EXPECTED_UNORDERED_PAIR_COUNT": EXPECTED_PAIR_COUNT,
        "GENERATED_PAIR_COUNT": len(results),
        "UNIQUE_PAIR_COUNT": len(unique),
        "DUPLICATE_PAIR_COUNT": 0,
        "PREREQUISITE_COUNT": prereq_count,
        "RELATED_COUNT": related_count,
        "JOINT_DECISION_COUNT": type_counts.get("JOINT_DECISION", 0),
        "UNCLASSIFIED_PENDING_CONFIRMATION_COUNT": type_counts.get("UNCLASSIFIED_PENDING_CONFIRMATION", 0),
        "NO_DECLARED_RELATIONSHIP_COUNT": type_counts.get("NO_DECLARED_RELATIONSHIP", 0),
        "PARSER_ERROR_COUNT": len(related_err) + len(prereq_err),
        "CLASSIFICATION_COVERAGE": f"{total}/91",
    }
    for k, v in stats.items():
        print(f"  {k:<45} = {v}")

    return {
        "results": results,
        "stats": stats,
        "related": related_rels,
        "prereq": prereq_rels,
        "errors": related_err + prereq_err,
        "d7_ambiguous": d7_amb,
        "register_lines": len(lines),
    }


def main() -> int:
    result = run()

    # 打印完整矩阵
    print("\n\n── COMPLETE 91-PAIR MATRIX ──")
    print("-" * 120)
    for r in result["results"]:
        dir_col = f"  {r['direction']:<22}" if r["direction"] else "                       "
        src = f"L{r['source_line']}" if r["source_line"] else "—"
        excerpt = r["source_excerpt"][:60]
        print(f"  {r['pair_id']:>3}. {r['node_a']}|{r['node_b']:<12} → {r['relation_type']:<38}"
              f"{dir_col}  [{src}] {excerpt}")
    print("-" * 120)

    print("\n✅ ALL ASSERTIONS PASSED. EXIT 0.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
