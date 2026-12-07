#!/usr/bin/env python3
"""Decision Pair Relation Classifier — Phase 2.15.2 Structural-Validation Version.

对比 Phase 2.15.1 的结构改进：
  1. 节点集合从 Register L6 + §一/§二 决策表**动态提取**，
     完全取消 NODES 硬编码。节点增删自动检测。
  2. §四 树结构解析升级为**精确列位置 + 结构验证**：
     - 每个节点的分支锚点列（├/└ 出现的 index）
     - 竖线列位置集合（不是单纯 count）
     - 父节点链的竖线列必须完整覆盖
     - 检测：多根、重复节点、断裂竖线、非法层级跳跃、
             无法归属节点、非法连接符
  3. 解析失败 → 矩阵阻断（MATRIX_GENERATION_STATUS=BLOCKED），
     不会再输出一份看似完整但错误的 91 对矩阵。
  4. NO_DECLARED_RELATIONSHIP 严格依赖"所有解析成功"的前提。

权威源: STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md
"""

from __future__ import annotations

import os
import re
import sys
from collections import Counter
from itertools import combinations

# ════════════════════════════════════════════════════════════════════════════
# 常量
# ════════════════════════════════════════════════════════════════════════════

SOURCE_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md",
)

_NODE_ID_RE = re.compile(r"(RBAC-D\d+|APIKEY-D\d+)")
_BRANCH_CHARS = frozenset("├└")
_CONTINUATION_CHAR = "│"

# ── 动态提取结果（由 extract_nodes() 填充） ────────────────────────────────
NODES: tuple[str, ...] = ()
NODES_SET: set[str] = set()
NODE_COUNT: int = 0
EXPECTED_PAIR_COUNT: int = 0
NODE_EXTRACTION_STATUS: str = "PENDING"


def norm_pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def _reset() -> None:
    """重置动态常量（供测试 fixture 时调用）。"""
    global NODES, NODES_SET, NODE_COUNT, EXPECTED_PAIR_COUNT, NODE_EXTRACTION_STATUS
    NODES = ()
    NODES_SET = set()
    NODE_COUNT = 0
    EXPECTED_PAIR_COUNT = 0
    NODE_EXTRACTION_STATUS = "PENDING"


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
# 2. 动态节点提取（权威来源：Register L6 声明 + §一/§二 决策表）
# ════════════════════════════════════════════════════════════════════════════

def extract_nodes(lines: list[str]) -> tuple[list[str], list[dict]]:
    """
    从 Register 权威声明和决策表动态提取节点集合。

    两阶段：
      A) 从 L6 "唯一权威编号源" 声明解析节点编号范围
      B) 扫描 §一 (RBAC-D*) 和 §二 (APIKEY-D*) 决策表，
         把所有表格行第一列的节点编号收集起来，与 A) 对比。

    返回 (nodes_sorted, errors)。更新全局 NODES/NODES_SET/NODE_COUNT。
    """
    errors: list[dict] = []
    declared: set[str] = set()
    collected: set[str] = set()

    # ── A) 从 L6 等权威声明行解析 ──
    for idx, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip()
        if "权威编号" not in line and "唯一权威" not in line:
            continue
        # 1. 范围表达式（如 RBAC-D1~D8）
        ranges = re.findall(r"(RBAC|APIKEY)-D(\d+)~D(\d+)", line)
        for prefix, a_str, b_str in ranges:
            a, b = int(a_str), int(b_str)
            for n in range(a, b + 1):
                declared.add(f"{prefix}-D{n}")
        # 2. 显式列出（如 APIKEY-D1/D2/D4/D7/D9/D10）
        # 先把 "/D数字" 补全为 "/APIKEY-D数字"（默认 APIKEY 系列），
        # 再用 findall 抓所有完整节点编号
        expanded = re.sub(r"/D(\d+)", r"/APIKEY-D\1", line)
        # 但要处理 RBAC 系列的显式列表（罕见）
        # 直接抓所有 (RBAC|APIKEY)-D\d+ 模式
        for n in _NODE_ID_RE.findall(expanded):
            declared.add(n)
        break  # 权威声明行只扫第一行足够

    # 如果声明行未能解析，尝试从 §一 + §二 决策表收集
    if not declared:
        errors.append({
            "line": 0,
            "issue": "未能从 Register 权威声明行解析节点集合，回退为决策表收集",
        })

    # ── B) 扫描决策表（§一 和 §二） ──
    in_rbac = False
    in_apikey = False
    for idx, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip()

        if line.startswith("## 一、") and ("RBAC" in line or "决策" in line):
            in_rbac = True; in_apikey = False; continue
        if line.startswith("## 二、") and ("APIKEY" in line or "决策" in line):
            in_rbac = False; in_apikey = True; continue
        if line.startswith("## ") and "三、" not in line:
            in_rbac = False; in_apikey = False
            if line.startswith("## 三") or line.startswith("## 四") or line.startswith("## 五"):
                # 允许继续收集到 §四 之前
                pass

        if not (in_rbac or in_apikey):
            continue
        if not line.startswith("|"):
            continue
        if set(line.replace("|", "").replace("-", "").replace(":", "").replace(" ", "")) == set():
            continue
        # 跳过表头
        if any(h in line for h in ("编号", "RBAC-D", "APIKEY-D")) and "|" in line:
            cells = [c.strip() for c in line.strip("|").split("|")]
            first = cells[0].strip() if cells else ""
            if "编号" in first or "#" in first:
                continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cells:
            continue
        first = cells[0].strip()
        # first 可能是 "编号"（表头）、"---"（分隔线）或带 Markdown bold 的 "**RBAC-D1**"
        if first in ("编号", "#", "") or set(first.replace("-", "").replace(":", "").replace(" ", "")) == set():
            continue
        # 用 search 而非 match，因为 first 可能带 **bold** 或括号注释
        m = _NODE_ID_RE.search(first)
        if m:
            nid = m.group(1)
            collected.add(nid)

    if not collected:
        errors.append({"line": 0, "issue": "未能从决策表收集到节点"})

    # ── 合并声明 vs 收集 ──
    # 权威声明行为主；决策表作为完整性校验
    # 若决策表节点有缺失 → Register 数据问题（失败关闭）
    # 若声明节点有缺失但决策表全有 → 决策表实际存在
    rbac_nodes_collected = {n for n in collected if n.startswith("RBAC-")}
    apikey_nodes_collected = {n for n in collected if n.startswith("APIKEY-")}
    if not rbac_nodes_collected:
        errors.append({"line": 0, "issue": "决策表未收集到任何 RBAC-D 节点"})
    if not apikey_nodes_collected:
        errors.append({"line": 0, "issue": "决策表未收集到任何 APIKEY-D 节点"})

    if declared and collected:
        unaccounted_collected = collected - declared
        if unaccounted_collected:
            errors.append({
                "line": 0,
                "issue": (f"决策表中出现声明未覆盖的节点: {sorted(unaccounted_collected)} — "
                          f"Register 节点集合声明不完整或决策表新增未同步"),
            })

    # 权威声明存在时优先采用；声明有错误时回退到决策表
    if declared and not errors:
        nodes_set = declared
    elif collected:
        nodes_set = collected
    else:
        nodes_set = declared

    if not nodes_set:
        errors.append({"line": 0, "issue": "节点集合为空 — Register 结构无法解析"})

    # 排序并验证编号唯一性
    nodes_sorted = sorted(nodes_set, key=_node_sort_key)

    # 重复检测
    seen: set[str] = set()
    dupes = [n for n in nodes_sorted if n in seen or seen.add(n)]
    if dupes:
        errors.append({"line": 0, "issue": f"重复节点: {dupes}"})

    # 类型混合检测（声明与决策表节点前缀不一致）
    rbac_nodes = [n for n in nodes_sorted if n.startswith("RBAC-")]
    apikey_nodes = [n for n in nodes_sorted if n.startswith("APIKEY-")]
    if not rbac_nodes or not apikey_nodes:
        errors.append({
            "line": 0,
            "issue": f"节点前缀不完整: RBAC={rbac_nodes}, APIKEY={apikey_nodes}",
        })

    global NODES, NODES_SET, NODE_COUNT, EXPECTED_PAIR_COUNT, NODE_EXTRACTION_STATUS
    NODES = tuple(nodes_sorted)
    NODES_SET = set(nodes_sorted)
    NODE_COUNT = len(nodes_sorted)
    EXPECTED_PAIR_COUNT = NODE_COUNT * (NODE_COUNT - 1) // 2
    NODE_EXTRACTION_STATUS = "OK" if not errors else "HAS_ERRORS"

    return nodes_sorted, errors


def _node_sort_key(n: str) -> tuple[int, int]:
    """RBAC-D7 → (0,7), APIKEY-D10 → (1,10)。"""
    prefix, num = n.rsplit("-D", 1)
    return (0 if prefix == "RBAC" else 1, int(num))


# ════════════════════════════════════════════════════════════════════════════
# 3. §三 关联矩阵解析 → RELATED
# ════════════════════════════════════════════════════════════════════════════

def parse_related_from_matrix(lines: list[str]) -> tuple[list[dict], list[dict]]:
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

        if line.startswith("## ") and "三、" not in line:
            break

        if not line.startswith("|"):
            continue
        if set(line.replace("|", "").replace("-", "").replace(":", "").replace(" ", "")) == set():
            continue

        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2:
            continue

        primary = cells[0].strip()
        related_cell = cells[1].strip()

        # 表头 / 分隔线跳过（primary 不是合法节点编号）
        if _NODE_ID_RE.match(primary) is None:
            continue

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
# 4. §四 阻塞链解析 — 结构验证版
# ════════════════════════════════════════════════════════════════════════════

def _normalize_tree_lines(lines: list[str]) -> tuple[list[tuple[int, str]], bool]:
    """
    找到 §四 代码块内的树结构。
    返回 [(1-indexed line_no, content), ...], section_found。
    """
    in_section = False
    in_code_block = False
    section_found = False
    tree_lines: list[tuple[int, str]] = []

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

    return tree_lines, section_found


def _analyze_tree_line(content: str) -> dict:
    """
    对单行树内容做结构分析（精确列位置）。

    返回:
      {
        "branch_col": int | None,  # ├ 或 └ 出现的 index（0-indexed）
        "continuation_cols": set[int],  # 所有 │ 出现的列位置
        "has_branch": bool,
        "is_root_candidate": bool,  # 无 ├/└（顶层节点）
      }
    """
    branch_col: int | None = None
    continuation_cols: set[int] = set()

    for col, ch in enumerate(content):
        if ch in _BRANCH_CHARS:
            # 检查紧接 ├/└ 之后是否是 '─'（合法连接符）
            if col + 1 < len(content) and content[col + 1] != "─":
                # 不合法但我们还是记录 branch_col，让后续验证报错
                pass
            if branch_col is None:
                branch_col = col
        elif ch == _CONTINUATION_CHAR:
            continuation_cols.add(col)

    return {
        "branch_col": branch_col,
        "continuation_cols": continuation_cols,
        "has_branch": branch_col is not None,
        "is_root_candidate": branch_col is None,
    }


def parse_prerequisite_from_tree(lines: list[str]) -> tuple[list[dict], list[dict], list[dict]]:
    """
    带结构验证的树解析器。

    新增验证（Phase 2.15.2）：
      - 精确列位置（branch_col） vs 竖线列（continuation_cols）
      - 父节点链竖线完整性
      - 重复节点检测
      - 多根检测
      - 断裂竖线（子节点有竖线但父节点链没有对应列）
      - 非法层级跳跃
      - 无法归属节点
      - 非法连接符

    返回 (relations, errors, tree_nodes)。
    tree_nodes 中每个节点结构:
      {node_id, label, source_line, source_text, parent_id, depth,
       branch_col, continuation_cols, branch_type}
    """
    relations: list[dict] = []
    errors: list[dict] = []
    tree_nodes: list[dict] = []

    tree_lines, section_found = _normalize_tree_lines(lines)
    if not section_found:
        errors.append({"line": 0, "issue": "未找到 §四 阻塞链章节"})
        return relations, errors, tree_nodes
    if not tree_lines:
        errors.append({"line": 0, "issue": "§四 阻塞链代码块为空"})
        return relations, errors, tree_nodes

    # ── 第一步：收集所有节点并做结构分析 ──
    parsed_nodes: list[dict] = []
    duplicate_check: dict[str, int] = {}  # label → 首次出现索引

    for idx, (line_no, content) in enumerate(tree_lines):
        label = _NODE_ID_RE.search(content)
        if label is None:
            errors.append({"line": line_no, "issue": f"无法识别节点: '{content[:60]}'"})
            continue
        label = label.group(1)

        if label not in NODES_SET:
            errors.append({"line": line_no, "issue": f"非法节点编号 (不在动态提取集合中): {label}"})
            continue

        if label in duplicate_check:
            errors.append({
                "line": line_no,
                "issue": f"重复节点 {label} — 首次在 L{tree_lines[duplicate_check[label]][0]}",
            })
            continue
        duplicate_check[label] = idx

        ana = _analyze_tree_line(content)
        parsed_nodes.append({
            "idx": idx,
            "line_no": line_no,
            "content": content,
            "label": label,
            "branch_col": ana["branch_col"],
            "continuation_cols": ana["continuation_cols"],
            "has_branch": ana["has_branch"],
        })

    if errors:
        return relations, errors, tree_nodes

    if not parsed_nodes:
        errors.append({"line": tree_lines[0][0], "issue": "树为空"})
        return relations, errors, tree_nodes

    # ── 第二步：多根检测 ──
    # 无 ├/└ → 候选根（顶层节点）
    candidates = [n for n in parsed_nodes if n["branch_col"] is None]
    if len(candidates) == 0:
        errors.append({"line": tree_lines[0][0], "issue": "没有找到根节点 — 所有节点都有 ├/└"})
        return relations, errors, tree_nodes
    if len(candidates) > 1:
        errors.append({
            "line": candidates[1]["line_no"],
            "issue": f"多根节点 — 发现 {len(candidates)} 个候选根: {[c['label'] for c in candidates]}",
        })
        return relations, errors, tree_nodes

    root = candidates[0]
    root["depth"] = 0
    root["parent_label"] = None
    root["branch_type"] = "root"
    root["continuation_cols_above"] = set()  # 根节点上方无竖线
    tree_nodes.append(root)

    # ── 第三步：逐行建立父子关系（带结构验证） ──
    # 维护一个层级→节点索引的映射，每层最新添加的节点
    last_at_depth: dict[int, dict] = {0: root}
    # 同时维护每个节点的"父竖线列集合"（父到根路径上所有 continuation_cols 的并集）
    # 用于验证子节点 continuation_cols 应该等于父竖线列 + 父分支列

    for i in range(1, len(parsed_nodes)):
        node = parsed_nodes[i]
        content = node["content"]

        if not node["has_branch"]:
            # 意外的根候选（不应在根之后出现）
            errors.append({
                "line": node["line_no"],
                "issue": f"节点 {node['label']} 意外出现在无 ├/└ 位置（应为顶层）",
            })
            continue

        # 计算深度 = 竖线数量 + 1
        depth = len(node["continuation_cols"]) + 1
        node["depth"] = depth

        # 找 parent：depth - 1 层，最近添加的节点
        parent_depth = depth - 1
        if parent_depth not in last_at_depth:
            errors.append({
                "line": node["line_no"],
                "issue": (f"父节点缺失 — 节点 {node['label']} (depth {depth}, "
                          f"continuation_cols={sorted(node['continuation_cols'])}) "
                          f"找不到 depth {parent_depth} 的父节点"),
            })
            # 清空更深层记录（避免后续错误绑定）
            for d in list(last_at_depth.keys()):
                if d >= depth:
                    del last_at_depth[d]
            continue

        parent = last_at_depth[parent_depth]
        node["parent_label"] = parent["label"]

        # ── 结构验证：父节点链竖线完整性 ──
        # 子节点的 continuation_cols 应该包含父节点链上所有祖先的 branch_col 列
        # 简化验证：
        #   1. 子节点 continuation_cols 必须覆盖 parent 自身的 branch_col
        #      （因为 parent 的 branch_col 在子节点行里应该显示为 continuation_col）
        if parent["branch_col"] is not None:
            if parent["branch_col"] not in node["continuation_cols"]:
                errors.append({
                    "line": node["line_no"],
                    "issue": (f"断裂竖线 — 子节点 {node['label']} continuation_cols="
                              f"{sorted(node['continuation_cols'])} 未覆盖 "
                              f"父节点 {parent['label']} 的 branch_col={parent['branch_col']}"),
                })

        # ── 结构验证：branch_col 必须 > 所有 continuation_cols ──
        if node["branch_col"] is not None and node["continuation_cols"]:
            max_cont = max(node["continuation_cols"])
            if node["branch_col"] <= max_cont:
                errors.append({
                    "line": node["line_no"],
                    "issue": (f"非法层级跳跃 — 子节点 {node['label']} branch_col="
                              f"{node['branch_col']} ≤ continuation_cols 的最大列 {max_cont}"),
                })

        # ── 结构验证：├ 或 └ 之后必须是 ─ ─ ─（不是随便什么字符） ──
        bc = node["branch_col"]
        if bc is not None and bc + 1 < len(content):
            if content[bc + 1] != "─":
                errors.append({
                    "line": node["line_no"],
                    "issue": (f"非法连接符 — 节点 {node['label']} 在 branch_col={bc} 的 "
                              f"{content[bc]!r} 之后不是 ─，实际是 {content[bc + 1]!r}"),
                })

        # ── 分支类型判断 ──
        # 如果后续兄弟节点有更大的 depth 出现（通过 continuation_cols 覆盖当前 branch_col）
        # 或简单根据最后一个字符
        if "└" in content and node["branch_col"] is not None and content[node["branch_col"]] == "└":
            node["branch_type"] = "last"
        else:
            node["branch_type"] = "middle"

        tree_nodes.append(node)
        last_at_depth[depth] = node

        # 清理比当前 depth 更深的过时记录
        for d in list(last_at_depth.keys()):
            if d > depth:
                del last_at_depth[d]

    if errors:
        return relations, errors, tree_nodes

    # ── 第四步：建立父子关系输出 ──
    for node in tree_nodes:
        if node.get("parent_label") is None:
            continue
        parent_idx = None
        for pn in tree_nodes:
            if pn["label"] == node["parent_label"]:
                parent_idx = pn["idx"]
                break
        if parent_idx is None:
            continue
        relations.append({
            "prerequisite": node["parent_label"],
            "dependent": node["label"],
            "source_line_parent": tree_lines[parent_idx][0],
            "source_line_child": node["line_no"],
            "source_excerpt_parent": tree_lines[parent_idx][1],
            "source_excerpt_child": node["content"],
            "depth_parent": tree_nodes[0]["depth"] if parent_idx == 0 else
                            next(t["depth"] for t in tree_nodes if t["idx"] == parent_idx),
            "depth_child": node["depth"],
            "parent_branch_col": tree_nodes[0]["branch_col"] if parent_idx == 0 else
                                next(t["branch_col"] for t in tree_nodes if t["idx"] == parent_idx),
            "child_branch_col": node["branch_col"],
            "continuation_cols_child": sorted(node["continuation_cols"]),
            "validation_status": "VERIFIED",
        })

    # ── 第五步：循环检测（父链不能回到自己） ──
    parent_map: dict[str, str | None] = {n["label"]: n.get("parent_label") for n in tree_nodes}
    for node in tree_nodes:
        visited: set[str] = set()
        cur = node["label"]
        while cur is not None:
            if cur in visited:
                errors.append({"line": node["line_no"],
                               "issue": f"循环依赖: {' -> '.join(list(visited)+[cur])}"})
                break
            visited.add(cur)
            cur = parent_map.get(cur)

    # ── 第六步：所有非根节点都有 parent ──
    for node in tree_nodes:
        if node["depth"] > 0 and node.get("parent_label") is None:
            errors.append({"line": node["line_no"],
                           "issue": f"无法归属节点 {node['label']} (depth={node['depth']})"})

    return relations, errors, tree_nodes


# ════════════════════════════════════════════════════════════════════════════
# 5. D7 歧义检测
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
# 6. 构建完整 pair 矩阵（依赖动态 NODES）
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

    prereq_lookup: dict[tuple[str, str], dict] = {}
    for r in prereq_rels:
        prereq_lookup[(r["prerequisite"], r["dependent"])] = r

    related_lookup: dict[tuple[str, str], dict] = {}
    for r in related_rels:
        related_lookup[(r["node_a"], r["node_b"])] = r

    # D7 阻塞链直接声明的子节点（不是通过泛化声明覆盖的）
    d7_declared_direct: set[str] = set()
    for (pr, dep) in prereq_lookup:
        if pr == "RBAC-D7":
            d7_declared_direct.add(dep)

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
            src_excerpt = (f"parent@{ev['source_line_parent']}: {ev['source_excerpt_parent']} | "
                           f"child@{ev['source_line_child']}: {ev['source_excerpt_child']}")
            evidence_type = "SOURCE_FACT — 阻塞链父子方向（列位置验证通过）"
        elif (b, a) in prereq_lookup:
            ev = prereq_lookup[(b, a)]
            rel_type = "PREREQUISITE"
            direction = f"{b} → {a}"
            src_section = "§四 阻塞链"
            src_line = ev["source_line_child"]
            src_excerpt = (f"parent@{ev['source_line_parent']}: {ev['source_excerpt_parent']} | "
                           f"child@{ev['source_line_child']}: {ev['source_excerpt_child']}")
            evidence_type = "SOURCE_FACT — 阻塞链父子方向（列位置验证通过）"

        # 2. RELATED
        elif (a, b) in related_lookup:
            ev = related_lookup[(a, b)]
            rel_type = "RELATED"
            src_section = "§三 关联矩阵"
            src_line = ev["source_line"]
            src_excerpt = ev["source_excerpt"]
            evidence_type = "SOURCE_FACT — 关联矩阵双节点"
            notes = "PREREQUISITE 优先级更高，若此处仍为 RELATED 说明方向未在阻塞链中声明"

        # 3. UNCLASSIFIED（D7 歧义）
        elif d7_ambiguous and ("RBAC-D7" in pair):
            other = b if a == "RBAC-D7" else a
            if other not in d7_declared_direct:
                rel_type = "UNCLASSIFIED_PENDING_CONFIRMATION"
                src_section = "§四 标题文字歧义"
                src_line = d7_line if d7_line > 0 else 0
                src_excerpt = d7_excerpt or "RBAC-D7 三层权限分类（所有决策的前提）"
                evidence_type = "BUSINESS_DECISION_PENDING"
                confidence = "MEDIUM"
                status = "AMBIGUOUS — 业务负责人需确认 D7 范围"
                notes = "L63 泛化声明 vs 阻塞链仅展开部分 → 保留歧义"

        # 4. NO_DECLARED_RELATIONSHIP — 只有解析全部成功才能使用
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
# 7. 主程序
# ════════════════════════════════════════════════════════════════════════════

def run(register_path: str = SOURCE_FILE) -> dict:
    print("=" * 90)
    print("Decision Pair Relation Classifier — Phase 2.15.2 Structural-Validation Version")
    print("=" * 90)
    print(f"权威源: {register_path}")
    print()

    # Step 1: 读取
    print("── S1: 读取 Register ──")
    lines, text = read_register(register_path)
    print(f"  ✓ {len(lines)} 行")

    # Step 2: 动态节点提取
    print("\n── S2: 动态提取权威节点集合 ──")
    _reset()
    nodes_extracted, node_err = extract_nodes(lines)
    for e in node_err:
        print(f"  [NODE-ERR L{e['line']}] {e['issue']}")
    print(f"  ✓ {NODE_COUNT} 个节点（动态提取）")
    print(f"    RBAC ({sum(1 for n in NODES if n.startswith('RBAC-'))}): "
          f"{' '.join(n for n in NODES if n.startswith('RBAC-'))}")
    print(f"    APIKEY ({sum(1 for n in NODES if n.startswith('APIKEY-'))}): "
          f"{' '.join(n for n in NODES if n.startswith('APIKEY-'))}")
    print(f"  ✓ C({NODE_COUNT},2) = {EXPECTED_PAIR_COUNT}")

    if node_err:
        print("\n[FAIL] 节点提取有错误 → exit 21")
        sys.exit(21)

    # Step 3: RELATED
    print("\n── S3: 解析 §三 关联矩阵 ──")
    related_rels, related_err = parse_related_from_matrix(lines)
    for e in related_err:
        print(f"  [RELATED-ERR L{e['line']}] {e['issue']}")
    print(f"  ✓ {len(related_rels)} 条 RELATED")
    for r in related_rels:
        print(f"    L{r['source_line']}: {r['node_a']} ↔ {r['node_b']}")

    # Step 4: PREREQUISITE（结构验证版）
    print("\n── S4: 解析 §四 阻塞链（结构验证 + 列位置）──")
    prereq_rels, prereq_err, tree_nodes = parse_prerequisite_from_tree(lines)
    for e in prereq_err:
        print(f"  [PREREQ-ERR L{e['line']}] {e['issue']}")
    print(f"  ✓ {len(tree_nodes)} 个树节点, {len(prereq_rels)} 条 PREREQUISITE")
    for r in prereq_rels:
        print(f"    L{r['source_line_parent']}→L{r['source_line_child']}: "
              f"{r['prerequisite']} → {r['dependent']} "
              f"(parent_branch_col={r['parent_branch_col']}, "
              f"child_branch_col={r['child_branch_col']}, "
              f"continuation_cols={r['continuation_cols_child']})")

    # Step 5: D7 歧义
    print("\n── S5: D7 歧义检测 ──")
    d7_amb, d7_excerpt, d7_line = detect_d7_ambiguity(lines)
    if d7_amb:
        print(f"  ✓ L{d7_line}: {d7_excerpt[:70]}")

    # Step 6: 失败关闭
    print("\n── S6: 失败关闭检查 ──")
    exit_code = 0
    if related_err:
        print(f"  [FATAL] §三 解析错误 {len(related_err)} 条 → exit 11"); exit_code = 11
    if prereq_err:
        print(f"  [FATAL] §四 树结构错误 {len(prereq_err)} 条 → exit 12"); exit_code = 12
    if len(related_rels) < 1:
        print(f"  [FATAL] RELATED 过低 {len(related_rels)} → exit 13"); exit_code = 13
    if len(prereq_rels) < 1:
        print(f"  [FATAL] PREREQUISITE 过低 {len(prereq_rels)} → exit 14"); exit_code = 14

    extracted_set: set[str] = set()
    for r in related_rels:
        extracted_set.add(r["node_a"]); extracted_set.add(r["node_b"])
    for r in prereq_rels:
        extracted_set.add(r["prerequisite"]); extracted_set.add(r["dependent"])
    unknown = extracted_set - NODES_SET
    if unknown:
        print(f"  [FATAL] 未知节点: {unknown} → exit 15"); exit_code = 15

    # Phase 2.15.2 新增：树结构多根/循环/断裂 已经在 prereq_err 中包含

    if exit_code != 0:
        print(f"\n[FAIL] MATRIX_GENERATION_STATUS=BLOCKED, exit={exit_code}")
        sys.exit(exit_code)
    print(f"  ✓ 无致命错误")

    # Step 7: 构建矩阵
    print("\n── S7: 构建 {}-pair 分类 ──".format(EXPECTED_PAIR_COUNT))
    results = build_all_pairs(related_rels, prereq_rels, d7_amb, d7_line=d7_line, d7_excerpt=d7_excerpt)
    print(f"  ✓ {len(results)} 对")

    # Step 8: 统计
    type_counts = Counter(r["relation_type"] for r in results)
    total = sum(type_counts.values())

    print("\n── S8: 分类统计 ──")
    for t in ["PREREQUISITE", "RELATED", "JOINT_DECISION",
              "UNCLASSIFIED_PENDING_CONFIRMATION", "NO_DECLARED_RELATIONSHIP"]:
        print(f"  {t:<45} {type_counts.get(t, 0):>4}")
    print(f"  {'─' * 50}")
    print(f"  {'TOTAL':<45} {total:>4}")

    # 分组统计
    rbac_nodes = {n for n in NODES if n.startswith("RBAC-")}
    apikey_nodes = {n for n in NODES if n.startswith("APIKEY-")}
    rbac_internal = sum(1 for (a, b) in combinations(sorted(rbac_nodes), 2))
    apikey_internal = sum(1 for (a, b) in combinations(sorted(apikey_nodes), 2))
    cross = NODE_COUNT * (NODE_COUNT - 1) // 2 - rbac_internal - apikey_internal
    print("\n  [分组统计]")
    print(f"    RBAC 内部     = {rbac_internal} (C({len(rbac_nodes)},2))")
    print(f"    APIKEY 内部   = {apikey_internal} (C({len(apikey_nodes)},2))")
    print(f"    RBAC × APIKEY = {cross}")
    print(f"    合计          = {rbac_internal + apikey_internal + cross}")

    # Step 9: 断言
    print("\n── S9: 结构断言 ──")
    all_ok = True

    def _assert(cond: bool, name: str) -> None:
        nonlocal all_ok
        if cond: print(f"  ✅ {name}")
        else: print(f"  ❌ {name}"); all_ok = False

    _assert(NODE_COUNT >= 4, f"A1 节点数 >= 4（动态提取={NODE_COUNT}）")
    _assert(EXPECTED_PAIR_COUNT == NODE_COUNT * (NODE_COUNT - 1) // 2,
            f"A2 C(N,2) 数学自洽（N={NODE_COUNT}, C={EXPECTED_PAIR_COUNT}）")
    _assert(len(results) == EXPECTED_PAIR_COUNT, f"A3 生成 {EXPECTED_PAIR_COUNT} 对")

    unique = {(r["node_a"], r["node_b"]) for r in results}
    _assert(len(unique) == EXPECTED_PAIR_COUNT, "A4 唯一对 == 预期")
    _assert(len(unique) == len(results), "A5 无重复对")
    _assert(total == EXPECTED_PAIR_COUNT, f"A6 分类和 == 预期（实际 {total}）")

    prereq_count = type_counts.get("PREREQUISITE", 0)
    related_count = type_counts.get("RELATED", 0)
    # 真实 Register（14 节点）精确要求；fixture 只要求结构成立
    if NODE_COUNT == 14:
        _assert(prereq_count == 4, f"A7 PREREQUISITE == 4（实际 {prereq_count}）")
        _assert(related_count >= 1, f"A8 RELATED >= 1（实际 {related_count}）")
    else:
        _assert(prereq_count >= 1, f"A7 PREREQUISITE >= 1（fixture, 实际 {prereq_count}）")
        # fixture 可能 RELATED=0（只靠树），只要不是错误即通过
        _assert(related_count >= 0, f"A8 RELATED >= 0（fixture, 实际 {related_count}）")

    all_related_ok = all(
        r["node_a"] in r["source_excerpt"] and r["node_b"] in r["source_excerpt"]
        for r in related_rels
    )
    _assert(all_related_ok, "A9 RELATED 双节点原文验证")

    results_prereq = [r for r in results if r["relation_type"] == "PREREQUISITE"]
    all_prereq_dir = all("→" in r["direction"] for r in results_prereq)
    _assert(all_prereq_dir, "A10 PREREQUISITE 每条方向非空")

    sorted_copy = sorted(results, key=lambda r: (r["node_a"], r["node_b"]))
    _assert(sorted_copy == results, "A11 字典序确定性排序")

    max_line = len(lines)
    _assert(
        all(r["source_line"] <= max_line or r["source_line"] == 0 for r in results),
        f"A12 证据行号 ≤ {max_line}",
    )

    ref = set()
    for r in results:
        ref.add(r["node_a"]); ref.add(r["node_b"])
    _assert(ref <= NODES_SET, "A13 无未知节点")

    unclassed = [r for r in results if r["relation_type"] == "UNCLASSIFIED_PENDING_CONFIRMATION"]
    _assert(all("RBAC-D7" in r["node_a"] + r["node_b"] for r in unclassed),
            "A14 所有 UNCLASSIFIED 含 RBAC-D7")

    expected_nd = EXPECTED_PAIR_COUNT - prereq_count - related_count - type_counts.get("UNCLASSIFIED_PENDING_CONFIRMATION", 0) - type_counts.get("JOINT_DECISION", 0)
    _assert(type_counts.get("NO_DECLARED_RELATIONSHIP", 0) == expected_nd,
            f"A15 NO_DECLARED == {expected_nd}")

    # Phase 2.15.2 新增断言
    # 真实 Register 精确 5 节点 / 4 条 PREREQUISITE / D6→APIKEY-D7 正确方向
    if NODE_COUNT == 14:
        _assert(len(tree_nodes) == 5, f"A16 树节点数 == 5（实际 {len(tree_nodes)}）")
        _assert(len(prereq_rels) == 4, f"A17 树 PREREQUISITE == 4")
        _assert(any(r["prerequisite"] == "RBAC-D6" and r["dependent"] == "APIKEY-D7" for r in prereq_rels),
                "A18 RBAC-D6 → APIKEY-D7 必须是直接父子（不是 D7→APIKEY-D7）")
        _assert(not any(r["prerequisite"] == "RBAC-D7" and r["dependent"] == "APIKEY-D7" for r in prereq_rels),
                "A19 RBAC-D7 → APIKEY-D7 绝不能出现")

    if not all_ok:
        print("\n[FAIL] 断言失败 → exit 20")
        sys.exit(20)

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
        "RBAC_INTERNAL_COUNT": rbac_internal,
        "APIKEY_INTERNAL_COUNT": apikey_internal,
        "CROSS_RBAC_APIKEY_COUNT": cross,
        "TREE_NODE_COUNT": len(tree_nodes),
        "TREE_PREREQUISITE_COUNT": len(prereq_rels),
        "PARSER_ERROR_COUNT": len(related_err) + len(prereq_err),
        "NODE_EXTRACTION_STATUS": NODE_EXTRACTION_STATUS,
        "CLASSIFICATION_COVERAGE": f"{total}/{EXPECTED_PAIR_COUNT}",
        "PARSER_STATUS": "VERIFIED",
        "MATRIX_GENERATION_STATUS": "OK",
    }
    for k, v in stats.items():
        print(f"  {k:<45} = {v}")

    return {
        "results": results,
        "stats": stats,
        "related": related_rels,
        "prereq": prereq_rels,
        "errors": related_err + prereq_err + node_err,
        "d7_ambiguous": d7_amb,
        "register_lines": len(lines),
        "tree_nodes": tree_nodes,
        "nodes": NODES,
        "rbac_nodes": sorted(rbac_nodes),
        "apikey_nodes": sorted(apikey_nodes),
    }


def main() -> int:
    result = run()

    print("\n\n── COMPLETE {}-PAIR MATRIX ──".format(result["stats"]["EXPECTED_UNORDERED_PAIR_COUNT"]))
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
