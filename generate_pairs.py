#!/usr/bin/env python3
"""Decision Pair Relation Classifier — Phase 2.15.3 Dynamic Node Integrity & Strict Tree Parser.

本版本相对 Phase 2.15.2 的结构性修复（治理工具，不触碰 backend/ 业务源码）：

  1. 动态节点完整性（P0 修复）
     - 取消一切静态权威 NODES 集合；节点只从 Register 动态提取。
     - 声明侧（L6 唯一权威编号源）与决策表侧（§一/§二）均先保留**原始序列**，
       在序列级别检测重复（DUPLICATE_DECLARATIONS / DUPLICATE_DECISION_RECORDS），
       检测通过后才允许转换为集合。
     - **双向**集合一致性：
           declared - collected => MISSING_FROM_DECISION_TABLE
           collected - declared => UNDECLARED_DECISION_NODES
       任一方向不一致即 NODE_EXTRACTION_STATUS != VALID 并阻断矩阵。
     - 节点编号规范化（大小写/空白）后产生的碰撞同样按重复拒绝，不去重掩盖。
     - 未知编号（不符合 RBAC-Dn / APIKEY-Dn 语法）单独记录 UNKNOWN_NODE_IDS。
     - 节点数 N 与组合数 C(N,2) 全部动态计算，不存在 14 / 91 硬编码计算常量。

  2. 严格树形语法 + 列位置解析（P0 修复）
     - 先定义语法（见本文件「严格树形语法规范」注释块），再编写解析器。
     - 每个树节点建立完整结构记录：node_id/label/source_line/source_text/
       parent_id/depth/branch_type/branch_column/continuation_columns/ancestor_path。
     - 深度由分支符号列位置（branch_column）决定，禁止 text.count("│") 算深度。
     - 每个非根节点验证**完整祖先路径**：其 continuation_columns 必须恰好等于
       根→父路径上所有 MIDDLE 祖先的分支列集合（一个都不能缺、一个都不能多）。
     - 非法连接符（┌ ┐ ┬ 等）、多分支符号、缺连接线、根前结构符、层级跳跃、
       多根、孤立节点、重复节点、父缺失、循环父子全部以独立错误码拒绝。

  3. 失败关闭（fail-closed）
     - PARSER_STATUS / NODE_EXTRACTION_STATUS / TREE_VALIDATION_STATUS 任一非 VALID，
       立即在矩阵构建之前 SystemExit，绝不产出部分矩阵，也不把异常降级为 warning。

权威源: STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md

────────────────────────────────────────────────────────────────────────────────
严格树形语法规范（先语法、后解析；与真实 Register §四 L63-L68 逐一核对）
────────────────────────────────────────────────────────────────────────────────
合法结构字符（且仅允许这四个）：
    │  U+2502 BOX DRAWINGS LIGHT VERTICAL        祖先分支延续符
    ├  U+251C LIGHT VERTICAL AND RIGHT           非末位子节点分支符（MIDDLE）
    └  U+2514 LIGHT UP AND RIGHT                 末位子节点分支符（LAST）
    ─  U+2500 LIGHT HORIZONTAL                   分支连接线

合法产生式（col 为 0-based 字符列位置）：
    ROOT       := 行首即节点编号，分支符数量 = 0，延续符数量 = 0，depth = 0
    CHILD      := PREFIX BRANCH CONNECTOR NODE
    PREFIX     := { │ at col | col in continuation_columns }*   # 仅由延续符与空格组成
    BRANCH     := (├ | └) at branch_column                        # 每行恰好一个
    CONNECTOR  := ─+                                              # 分支符后至少一个 ─
    NODE       := 空白* (RBAC-D[0-9]+ | APIKEY-D[0-9]+) 标签...

层级规则：
    G1 深度 depth = len(continuation_columns) + 1（根 depth=0）；
       同一 branch_column 在全树中必须始终映射到同一 depth，否则列深度不一致。
    G2 depth 只能比当前已出现最大深度 +1（禁止层级跳跃，跳过的层级无父节点）。
    G3 设节点的 MIDDLE 祖先分支列集合为 M：
          continuation_columns 必须 == M（完整祖先路径，逐列精确相等）。
       即根→父路径上每个仍有后续兄弟的祖先，其分支列必须在本行以 │ 延续；
       LAST 祖先的分支列不得再出现 │；不得出现任何多余竖线列。
    G4 分支符后必须紧跟至少一个 ─（T47 缺连接线拒绝）。
    G5 全树恰好一个 ROOT；每个非根节点必须能在 depth-1 找到已解析父节点；
       父链不得成环；节点编号不得重复。
    G6 真实 Register 的列位置不是规整 4 列网格（APIKEY-D7 行为 "  │     └─"，
       branch_column=8、continuation_columns={2}），解析器只认实际列位置，
       不假设固定缩进宽度。

非法结构字符（出现即拒绝，各自独立错误码，不得互相替代测试）：
    ┌ U+250C、┐ U+2510、┬ U+252C，以及任何不在 {│,├,└,─} 内的盒绘字符。
────────────────────────────────────────────────────────────────────────────────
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

# 节点编号语法：只接受这两个前缀 + 正整数。规范化时统一大写、去空白。
# 尾部负向边界 (?!\w) 防止把 RBAC-D4X 这类非法 token 的合法前缀 RBAC-D4 吞掉（T68）。
_NODE_ID_RE = re.compile(r"(RBAC-D\d+|APIKEY-D\d+)(?!\w)")
# 声明行解析需兼容大小写差异（规范化碰撞场景 T70），单独使用大小写不敏感版本
_NODE_ID_RE_CI = re.compile(r"(RBAC-D\d+|APIKEY-D\d+)(?!\w)", re.IGNORECASE)
# 行内任何“疑似节点编号但语法非法”的 token（用于 UNKNOWN_NODE_IDS）
_NODE_TOKEN_RE = re.compile(r"[A-Z]{2,}-D\d+[A-Z0-9]*", re.IGNORECASE)

_BRANCH_CHARS = frozenset("├└")
_CONTINUATION_CHAR = "│"
_CONNECTOR_CHAR = "─"
_LEGAL_TREE_CHARS = frozenset("│├└─")
# 明确非法的盒绘连接符（T43/T44/T45 各自独立识别）
_ILLEGAL_CONNECTORS = {
    "┌": "ILLEGAL_CONNECTOR_TOP_LEFT",
    "┐": "ILLEGAL_CONNECTOR_TOP_RIGHT",
    "┬": "ILLEGAL_CONNECTOR_TEE_DOWN",
}
# Unicode 结构字符完整识别范围（Phase 2.15.4：不再依赖有限字符列表）：
#   Box Drawing      U+2500–U+257F
#   Block Elements   U+2580–U+259F
#   Geometric Shapes U+25A0–U+25FF
_STRUCTURE_RANGES = ((0x2500, 0x257F), (0x2580, 0x259F), (0x25A0, 0x25FF))


def _is_structure_char(ch: str) -> bool:
    """白名单 {│,├,└,─} 之外的任何盒绘/结构字符都判定为非法结构字符。"""
    if ch in _LEGAL_TREE_CHARS:
        return False
    code = ord(ch)
    return any(lo <= code <= hi for lo, hi in _STRUCTURE_RANGES)

# ── 退出码（失败关闭，每个失败域固定、可被测试精确断言） ─────────────────────
EXIT_REGISTER_MISSING = 1
EXIT_REGISTER_TOO_SHORT = 2
EXIT_NODE_INTEGRITY = 21
EXIT_RELATED_PARSE = 11
EXIT_TREE_STRUCTURE = 12
EXIT_RELATED_EMPTY = 13
EXIT_PREREQ_EMPTY = 14
EXIT_UNKNOWN_NODE = 15
EXIT_ASSERTION = 20

# ── 动态提取结果（由 extract_nodes() 填充；不存在静态权威集合） ───────────────
NODES: tuple[str, ...] = ()
NODES_SET: set[str] = set()
NODE_COUNT: int = 0
EXPECTED_PAIR_COUNT: int = 0
NODE_EXTRACTION_STATUS: str = "PENDING"
# 最近一次节点完整性证据（供报告/测试追溯，不参与权威判定）
LAST_NODE_INTEGRITY: dict = {}


def norm_pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def _canonical_node_id(raw: str) -> str:
    """规范化节点编号：去全部空白 + 大写。规范化后碰撞即视为重复。"""
    return re.sub(r"\s+", "", raw).upper()


def _reset() -> None:
    """重置动态常量（测试 fixture 隔离用）。"""
    global NODES, NODES_SET, NODE_COUNT, EXPECTED_PAIR_COUNT
    global NODE_EXTRACTION_STATUS, LAST_NODE_INTEGRITY
    NODES = ()
    NODES_SET = set()
    NODE_COUNT = 0
    EXPECTED_PAIR_COUNT = 0
    NODE_EXTRACTION_STATUS = "PENDING"
    LAST_NODE_INTEGRITY = {}


# ════════════════════════════════════════════════════════════════════════════
# 1. Register 读取
# ════════════════════════════════════════════════════════════════════════════

def read_register(path: str) -> tuple[list[str], str]:
    if not os.path.isfile(path):
        print(f"[FATAL-1] Register 不存在: {path}")
        sys.exit(EXIT_REGISTER_MISSING)
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    lines = text.splitlines()
    if len(lines) < 30:
        print(f"[FATAL-2] Register 过短: {len(lines)} 行")
        sys.exit(EXIT_REGISTER_TOO_SHORT)
    return lines, text


# ════════════════════════════════════════════════════════════════════════════
# 2. 动态节点完整性（序列级重复检测 + 双向一致性 + 未知编号）
# ════════════════════════════════════════════════════════════════════════════

def _parse_declaration_line(line: str) -> list[str]:
    """从 L6「唯一权威编号源」声明行解析节点编号（保留出现序列，含重复）。

    支持两种真实写法：
      - 范围表达式  RBAC-D1~D8
      - 显式列表    APIKEY-D1/D2/D4/D7/D9/D10（裸 /Dn 补全为同前缀 APIKEY-Dn）
    """
    found: list[str] = []
    # 1) 范围表达式
    for prefix, a_str, b_str in re.findall(r"(RBAC|APIKEY)-D(\d+)~D(\d+)", line):
        a, b = int(a_str), int(b_str)
        for n in range(a, b + 1):
            found.append(f"{prefix}-D{n}")
    # 剔除范围子串，避免范围首编号（如 RBAC-D1~D8 中的 RBAC-D1）被显式列表二次抓取
    line_no_range = re.sub(r"(?:RBAC|APIKEY)-D\d+~D\d+", "", line)
    # 2) 显式列表：把 "/D10" 这类裸编号补全为 "/APIKEY-D10" 后统一抓取
    #    声明侧兼容大小写（T70 规范化碰撞），抓取后由 _canonical_node_id 统一归一
    expanded = re.sub(r"/D(\d+)", r"/APIKEY-D\1", line_no_range)
    for nid in _NODE_ID_RE_CI.findall(expanded):
        found.append(nid)
    return found


def _sequence_duplicates(sequence: list[str]) -> list[str]:
    """返回序列中重复出现过的元素（按首次出现顺序，去重列出）。"""
    counter = Counter(sequence)
    seen: set[str] = set()
    dups: list[str] = []
    for item in sequence:
        if counter[item] > 1 and item not in seen:
            seen.add(item)
            dups.append(item)
    return dups


def extract_nodes(lines: list[str]) -> tuple[list[str], list[dict]]:
    """动态节点完整性校验。

    严格顺序（先序列、后集合）：
      A. 解析 L6 权威声明 → declared_raw（原始序列，规范化）
      B. 扫描 §一/§二 决策表首列 → decision_raw（原始序列，规范化）
      C. 序列级重复检测（声明重复 / 决策重复 / 规范化碰撞）
      D. 未知编号检测（疑似 token 但不符合权威语法）
      E. 通过后才转集合，执行双向一致性：
             declared == collected 才 VALID
      F. 动态计算 N 与 C(N,2)，写入全局动态常量。

    返回 (nodes_sorted, errors)。任何错误都使 NODE_EXTRACTION_STATUS=INVALID，
    调用方必须据此阻断矩阵生成。
    """
    errors: list[dict] = []
    unknown_node_ids: list[dict] = []

    # ── A) 权威声明序列 ──
    declared_raw: list[str] = []
    declaration_line_no = 0
    for idx, raw_line in enumerate(lines, start=1):
        if "权威编号" in raw_line or "唯一权威" in raw_line:
            declaration_line_no = idx
            for nid in _parse_declaration_line(raw_line):
                declared_raw.append(_canonical_node_id(nid))
            break
    if not declared_raw:
        errors.append({
            "line": declaration_line_no,
            "code": "DECLARATION_UNPARSEABLE",
            "issue": "未能从 Register 权威声明行解析任何节点编号",
        })

    # ── B) 决策表序列（§一 RBAC、§二 APIKEY），保留原始行记录 ──
    decision_raw: list[str] = []
    decision_records: list[dict] = []
    in_rbac = False
    in_apikey = False
    for idx, raw_line in enumerate(lines, start=1):
        line = raw_line.rstrip()
        if line.startswith("## 一、"):
            in_rbac, in_apikey = True, False
            continue
        if line.startswith("## 二、"):
            in_rbac, in_apikey = False, True
            continue
        if line.startswith("## ") and not (line.startswith("## 一、") or line.startswith("## 二、")):
            in_rbac = in_apikey = False
            continue
        if not (in_rbac or in_apikey) or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cells:
            continue
        first = cells[0].strip()
        # 表头 / 分隔线 / 空行
        if not first or "编号" in first or first.startswith("#"):
            continue
        if set(first.replace("-", "").replace(":", "").replace(" ", "")) == set():
            continue
        m = _NODE_ID_RE.search(first)
        if m:
            nid = _canonical_node_id(m.group(1))
            decision_raw.append(nid)
            decision_records.append({"line": idx, "node_id": nid, "raw": first})
        else:
            # 疑似节点 token 但语法非法（如 RBAC_D1、RBAC-X1、APIKEY-D）
            for tok in _NODE_TOKEN_RE.findall(first):
                if not _NODE_ID_RE.fullmatch(_canonical_node_id(tok)):
                    unknown_node_ids.append({"line": idx, "token": tok, "raw": first})

    if not decision_raw:
        errors.append({
            "line": 0,
            "code": "DECISION_TABLE_EMPTY",
            "issue": "未能从 §一/§二 决策表收集到任何节点记录",
        })

    # ── C) 序列级重复检测（在任何 set 转换之前） ──
    dup_declarations = _sequence_duplicates(declared_raw)
    dup_decisions = _sequence_duplicates(decision_raw)
    if dup_declarations:
        errors.append({
            "line": declaration_line_no,
            "code": "DUPLICATE_DECLARATIONS",
            "issue": f"权威声明存在重复编号: {dup_declarations}",
        })
    if dup_decisions:
        lines_for_dup = sorted({r["line"] for r in decision_records if r["node_id"] in dup_decisions})
        errors.append({
            "line": lines_for_dup[0] if lines_for_dup else 0,
            "code": "DUPLICATE_DECISION_RECORDS",
            "issue": f"决策表存在重复编号: {dup_decisions}（行 {lines_for_dup}）",
        })

    # ── D) 未知编号 ──
    for u in unknown_node_ids:
        errors.append({
            "line": u["line"],
            "code": "UNKNOWN_NODE_IDS",
            "issue": f"未知/非法节点编号 token: {u['token']!r}（原文 {u['raw']!r}）",
        })

    # ── E) 仅在重复检测完成后转换集合，执行双向一致性 ──
    declared_set = set(declared_raw)
    collected_set = set(decision_raw)
    missing_from_decision = sorted(declared_set - collected_set)   # 声明有、决策表无
    undeclared_decisions = sorted(collected_set - declared_set)    # 决策表有、声明无
    if missing_from_decision:
        errors.append({
            "line": 0,
            "code": "MISSING_FROM_DECISION_TABLE",
            "issue": f"权威声明节点缺少决策表记录: {missing_from_decision}",
        })
    if undeclared_decisions:
        errors.append({
            "line": 0,
            "code": "UNDECLARED_DECISION_NODES",
            "issue": f"决策表出现未声明节点: {undeclared_decisions}",
        })

    # 前缀完整性（两类节点都必须存在；仍基于动态集合，不硬编码编号）
    rbac_nodes = sorted(n for n in collected_set if n.startswith("RBAC-"))
    apikey_nodes = sorted(n for n in collected_set if n.startswith("APIKEY-"))
    if not rbac_nodes or not apikey_nodes:
        errors.append({
            "line": 0,
            "code": "INCOMPLETE_NODE_PREFIX",
            "issue": f"节点前缀不完整: RBAC={rbac_nodes}, APIKEY={apikey_nodes}",
        })

    global NODES, NODES_SET, NODE_COUNT, EXPECTED_PAIR_COUNT
    global NODE_EXTRACTION_STATUS, LAST_NODE_INTEGRITY

    integrity = {
        "DECLARED_NODES": sorted(declared_set),
        "COLLECTED_NODES": sorted(collected_set),
        "MISSING_FROM_DECISION_TABLE": missing_from_decision,
        "UNDECLARED_DECISION_NODES": undeclared_decisions,
        "DUPLICATE_DECLARATIONS": dup_declarations,
        "DUPLICATE_DECISION_RECORDS": dup_decisions,
        "UNKNOWN_NODE_IDS": unknown_node_ids,
        "DECLARED_RAW_SEQUENCE": declared_raw,
        "DECISION_RAW_SEQUENCE": decision_raw,
    }
    LAST_NODE_INTEGRITY = integrity

    if errors:
        # 失败关闭：不回退、不去重、不采用单侧集合
        NODE_EXTRACTION_STATUS = "INVALID"
        NODES, NODES_SET = (), set()
        NODE_COUNT, EXPECTED_PAIR_COUNT = 0, 0
        return [], errors

    # 双向一致且无重复/未知 → 权威集合即两侧交集（此时两侧相等）
    nodes_sorted = sorted(collected_set, key=_node_sort_key)
    NODES = tuple(nodes_sorted)
    NODES_SET = set(nodes_sorted)
    NODE_COUNT = len(nodes_sorted)
    EXPECTED_PAIR_COUNT = NODE_COUNT * (NODE_COUNT - 1) // 2  # 动态 C(N,2)
    NODE_EXTRACTION_STATUS = "VALID"
    integrity["NODE_EXTRACTION_STATUS"] = "VALID"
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

        if _NODE_ID_RE.match(primary) is None:
            continue  # 表头/分隔线
        if primary not in NODES_SET:
            errors.append({"line": idx, "code": "RELATED_UNKNOWN_PRIMARY",
                           "issue": f"关联矩阵主列非法节点: '{primary}'"})
            continue
        if related_cell in ("—", "", "-"):
            continue

        for part in re.split(r"[,，]\s*", related_cell):
            part = part.strip()
            if not part:
                continue
            m = re.match(r"(RBAC-D\d+|APIKEY-D\d+)", part)
            if not m:
                errors.append({"line": idx, "code": "RELATED_UNPARSEABLE_TARGET",
                               "issue": f"关联列无法提取节点: '{part}'"})
                continue
            target = m.group(1)
            if target not in NODES_SET:
                errors.append({"line": idx, "code": "RELATED_UNKNOWN_TARGET",
                               "issue": f"关联列非法节点: '{target}'"})
                continue
            pair = norm_pair(primary, target)
            if pair[0] == pair[1]:
                continue
            if primary not in line or target not in line:
                errors.append({"line": idx, "code": "RELATED_TEXT_MISMATCH",
                               "issue": f"RELATED 原文双节点验证失败: {primary} ↔ {target}"})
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
        errors.append({"line": 0, "code": "RELATED_SECTION_MISSING",
                       "issue": "未找到 §三 关联矩阵章节"})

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
# 4. §四 阻塞链 — 严格树形语法解析器（列位置 + 完整祖先路径）
# ════════════════════════════════════════════════════════════════════════════

def _normalize_tree_lines(lines: list[str]) -> tuple[list[tuple[int, str]], bool]:
    """提取 §四 代码块内的树行：[(1-based 行号, 原文), ...]，section_found。"""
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
    """基于实际字符列位置分析单行结构（绝不使用 count 推断深度）。

    返回字段：
      branch_columns            所有 ├/└ 的列（合法时恰好 1 个）
      branch_column             主分支列（第一个；多分支时仍记录以供报错）
      continuation_columns      所有 │ 的列集合
      connector_columns         所有 ─ 的列集合
      illegal_connector_hits    [(col, 字符, 错误码)] 明确非法连接符
      illegal_box_hits          [(col, 字符)] 其它非法盒绘字符
      node_match                节点编号正则 match（可能为 None）
      prefix_ok                 首个分支符之前仅出现 空格/│
    """
    branch_columns: list[int] = []
    continuation_cols: set[int] = set()
    connector_cols: set[int] = set()
    illegal_connector_hits: list[tuple[int, str, str]] = []
    illegal_box_hits: list[tuple[int, str]] = []

    for col, ch in enumerate(content):
        if ch in _BRANCH_CHARS:
            branch_columns.append(col)
        elif ch == _CONTINUATION_CHAR:
            continuation_cols.add(col)
        elif ch == _CONNECTOR_CHAR:
            connector_cols.add(col)
        elif ch in _ILLEGAL_CONNECTORS:
            illegal_connector_hits.append((col, ch, _ILLEGAL_CONNECTORS[ch]))
        elif _is_structure_char(ch):
            illegal_box_hits.append((col, ch))

    node_match = _NODE_ID_RE.search(content)
    first_branch = branch_columns[0] if branch_columns else None
    prefix_ok = True
    if first_branch is not None:
        for ch in content[:first_branch]:
            if ch not in (" ", _CONTINUATION_CHAR):
                prefix_ok = False
                break

    return {
        "branch_columns": branch_columns,
        "branch_column": first_branch,
        "continuation_columns": continuation_cols,
        "connector_columns": connector_cols,
        "illegal_connector_hits": illegal_connector_hits,
        "illegal_box_hits": illegal_box_hits,
        "node_match": node_match,
        "prefix_ok": prefix_ok,
    }


def _parse_label_tail(node_id: str, rest: str, start_col: int, errs: list[dict]) -> str:
    """解析 NODE_ID 之后的分隔符与标签（Phase 2.15.5）。

    语法要求 NODE_ID 与 LABEL 之间只能是一个或多个普通空格 U+0020。
    str.isspace() 会放行 \\t/\\v/\\f/\\u00a0/\\u3000 等 Unicode 空白，因此这里
    显式按 U+0020 判定；其他空白出现在分隔位置一律 NODE_ID_NOT_SEPARATED。
    """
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


def _parse_tree_line_strict(content: str) -> dict:
    """严格单行语法解析（Phase 2.15.4，实现服从 TREE_GRAMMAR_SPEC.md）。

    产生式：
      ROOT  := SP* NODE_ID ( SP+ LABEL )? SP*
      CHILD := PREFIX BRANCH CONNECTOR SP* NODE_ID ( SP+ LABEL )? SP*
               PREFIX := ( SP | │ )*      BRANCH := ├|└      CONNECTOR := ─+

    与 Phase 2.15.3 的关键差异：
      - NODE_ID 必须从语法指定列**锚定**匹配，禁止整行 search；
      - 连接线与 NODE_ID 之间只允许空格，插入任何其他字符即拒绝；
      - 结构字符用 Unicode 区间完整识别（不依赖有限列表）；
      - NODE_ID/LABEL 区残留白名单结构字符 → TRAILING_STRUCTURE（完整行消费）。

    返回字段：
      kind                 ROOT / CHILD / INVALID
      node_id, node_start_col, label
      branch_column, branch_char, branch_type, continuation_columns, connector_end
      errors               [{"code", "issue"}] 行内错误（失败关闭）
    """
    result: dict = {
        "kind": "INVALID",
        "node_id": None,
        "node_start_col": None,
        "label": "",
        "branch_column": None,
        "branch_char": None,
        "branch_type": None,
        "continuation_columns": set(),
        "connector_end": None,
        "errors": [],
    }
    errs: list[dict] = result["errors"]

    # ── 0) 结构字符完整扫描（白名单之外一律非法） ──
    for col, ch in enumerate(content):
        if ch in _ILLEGAL_CONNECTORS:
            errs.append({"code": _ILLEGAL_CONNECTORS[ch],
                         "issue": f"非法连接符 {ch!r} 出现在列 {col}: {content!r}"})
        elif _is_structure_char(ch):
            errs.append({"code": "ILLEGAL_BOX_CHAR",
                         "issue": f"非法盒绘字符 {ch!r} 出现在列 {col}: {content!r}"})

    branch_cols = [i for i, ch in enumerate(content) if ch in _BRANCH_CHARS]

    # ════════════════════════════════════════════════════════════════════════
    # ROOT 分支：整行不含 ├/└
    # ════════════════════════════════════════════════════════════════════════
    if not branch_cols:
        result["kind"] = "ROOT"
        lead_spaces = len(content) - len(content.lstrip(" "))
        # R2 根行出现祖先延续符
        cont_cols = {i for i, ch in enumerate(content) if ch == _CONTINUATION_CHAR}
        if cont_cols:
            result["continuation_columns"] = cont_cols
            errs.append({"code": "ROOT_WITH_STRUCTURE",
                         "issue": f"根节点行出现祖先延续符 │ 于列 {sorted(cont_cols)}: {content!r}"})

        # R1/R5 根节点编号必须锚定在首个非空格列（禁止 junk/prefix 等前置文本）
        m = _NODE_ID_RE.match(content, lead_spaces)
        if m is None:
            errs.append({"code": "ROOT_PREFIX_ILLEGAL",
                         "issue": f"根节点编号未从合法列位置开始: {content!r}"})
            return result
        result["node_id"] = m.group(1)
        result["node_start_col"] = lead_spaces
        rest = content[m.end():]
        result["label"] = _parse_label_tail(m.group(1), rest, lead_spaces, errs)
        # R4/R5 标签区不得残留结构字符（完整行消费）
        for col, ch in enumerate(rest):
            if ch in _LEGAL_TREE_CHARS:
                errs.append({"code": "TRAILING_STRUCTURE",
                             "issue": f"节点 {m.group(1)} 标签区残留结构字符 {ch!r}: {content!r}"})
                break
        return result

    # ════════════════════════════════════════════════════════════════════════
    # CHILD 分支：PREFIX BRANCH CONNECTOR SP* NODE_ID
    # ════════════════════════════════════════════════════════════════════════
    result["kind"] = "CHILD"
    branch_col = branch_cols[0]
    result["branch_column"] = branch_col
    result["branch_char"] = content[branch_col]
    result["branch_type"] = "LAST" if content[branch_col] == "└" else "MIDDLE"

    # C1 PREFIX 只允许空格与 │
    cont_cols: set[int] = set()
    for col, ch in enumerate(content[:branch_col]):
        if ch == " ":
            continue
        if ch == _CONTINUATION_CHAR:
            cont_cols.add(col)
            continue
        errs.append({"code": "ILLEGAL_PREFIX_CHAR",
                     "issue": f"分支符(列 {branch_col})之前存在非法字符 {ch!r} 于列 {col}: {content!r}"})
        break
    result["continuation_columns"] = cont_cols

    # C2 CONNECTOR 紧接 BRANCH
    pos = branch_col + 1
    if pos >= len(content) or content[pos] != _CONNECTOR_CHAR:
        actual = content[pos] if pos < len(content) else "<行尾>"
        errs.append({"code": "MISSING_CONNECTOR",
                     "issue": f"分支符 {content[branch_col]!r} 后缺少 ─，实际为 {actual!r}: {content!r}"})
    else:
        while pos < len(content) and content[pos] == _CONNECTOR_CHAR:
            pos += 1
    # C3 CONNECTOR 之后只允许空格，然后 NODE_ID 必须恰好从此列开始
    while pos < len(content) and content[pos] == " ":
        pos += 1
    result["connector_end"] = pos

    m = _NODE_ID_RE.match(content, pos)
    if m is None:
        errs.append({"code": "NODE_ID_NOT_ANCHORED",
                     "issue": (f"节点编号未出现在分支连接线后的合法位置（列 {pos}）: {content!r}")})
        return result
    result["node_id"] = m.group(1)
    result["node_start_col"] = pos
    rest = content[m.end():]
    result["label"] = _parse_label_tail(m.group(1), rest, pos, errs)
    # C5 标签区不得残留白名单结构字符（完整行消费）
    for ch in rest:
        if ch in _LEGAL_TREE_CHARS:
            errs.append({"code": "TRAILING_STRUCTURE",
                         "issue": f"节点 {m.group(1)} 标签区残留结构字符 {ch!r}: {content!r}"})
            break
    return result


def detect_parent_cycle(parent_map: dict[str, str | None]) -> list[str] | None:
    """检测 parent_map（label -> parent_label | None）中的循环父子关系（T57）。

    纯函数、可独立单测：树文本的父链由列位置栈决定，循环无法通过纯文本自然构造，
    因此 T57 以合成 parent_map 直接驱动本函数。
    返回首个检测到的环（节点访问序列，首尾节点相同以显式闭合），无环返回 None。
    父链指向 map 之外的节点时按链终止处理（父缺失由 PARENT_NOT_FOUND 校验负责）。
    """
    for start in parent_map:
        visited: list[str] = []
        seen: set[str] = set()
        cur: str | None = start
        while cur is not None and cur in parent_map:
            if cur in seen:
                return visited + [cur]
            seen.add(cur)
            visited.append(cur)
            cur = parent_map.get(cur)
    return None


def parse_prerequisite_from_tree(lines: list[str]) -> tuple[list[dict], list[dict], list[dict]]:
    """严格树形解析器。

    返回 (relations, errors, tree_nodes)。tree_nodes 每个节点完整记录：
      node_id, label, source_line, source_text, parent_id, depth, branch_type,
      branch_column, continuation_columns, ancestor_path。

    任何结构错误都写入 errors（带稳定 code），且不会产出 relations；
    调用方依据 errors 非空执行失败关闭。
    """
    relations: list[dict] = []
    errors: list[dict] = []
    tree_nodes: list[dict] = []

    tree_lines, section_found = _normalize_tree_lines(lines)
    if not section_found:
        errors.append({"line": 0, "code": "TREE_SECTION_MISSING",
                       "issue": "未找到 §四 阻塞链章节"})
        return relations, errors, tree_nodes
    if not tree_lines:
        errors.append({"line": 0, "code": "TREE_EMPTY",
                       "issue": "§四 阻塞链代码块为空"})
        return relations, errors, tree_nodes

    # ── 第一遍：逐行词法/语法分析，产出原始节点记录 ──
    raw_nodes: list[dict] = []
    seen_labels: dict[str, int] = {}
    branch_col_to_depth: dict[int, int] = {}
    max_depth = 0

    for seq, (line_no, content) in enumerate(tree_lines):
        st = _parse_tree_line_strict(content)

        # 行内结构错误（完整行消费 / 锚定 / 白名单）——失败关闭
        for e in st["errors"]:
            errors.append({"line": line_no, "code": e["code"], "issue": e["issue"]})

        # T46 一行多个分支符
        line_branch_cols = [i for i, ch in enumerate(content) if ch in _BRANCH_CHARS]
        if len(line_branch_cols) > 1:
            errors.append({"line": line_no, "code": "MULTIPLE_BRANCH_SYMBOLS",
                           "issue": f"节点行出现多个分支符号于列 {line_branch_cols}: {content!r}"})

        # 节点编号（严格锚定，禁止全行 search）
        label = st["node_id"]
        if label is None:
            errors.append({"line": line_no, "code": "NODE_UNRECOGNIZED",
                           "issue": f"无法在合法位置识别节点编号: {content[:60]!r}"})
            continue
        if label not in NODES_SET:
            errors.append({"line": line_no, "code": "TREE_UNKNOWN_NODE",
                           "issue": f"树节点不在动态节点集合中: {label}"})
            continue
        if label in seen_labels:
            errors.append({
                "line": line_no, "code": "TREE_DUPLICATE_NODE",
                "issue": f"重复树节点 {label} — 首次出现于 L{tree_lines[seen_labels[label]][0]}",
            })
            continue
        seen_labels[label] = seq

        continuation = st["continuation_columns"]

        # ── 根节点（无分支符） ──
        if st["kind"] == "ROOT":
            raw_nodes.append({
                "seq": seq, "line_no": line_no, "content": content, "label": label,
                "is_root": True, "branch_column": None, "continuation_columns": set(),
                "branch_type": "ROOT",
            })
            continue

        # ── 非根节点 ──
        branch_column = st["branch_column"]

        # 深度由延续列数量驱动（G1）：depth = |continuation_columns| + 1
        depth = len(continuation) + 1

        # 同一分支列在全树必须映射同一深度（列位置一致性）
        if branch_column in branch_col_to_depth:
            if branch_col_to_depth[branch_column] != depth:
                errors.append({
                    "line": line_no, "code": "INCONSISTENT_BRANCH_COLUMN_DEPTH",
                    "issue": (f"节点 {label} 分支列 {branch_column} 此前对应 depth "
                              f"{branch_col_to_depth[branch_column]}，本行却为 depth {depth}"),
                })
        else:
            branch_col_to_depth[branch_column] = depth

        # G2 层级跳跃：新深度只能 = 当前最大深度 + 1
        if depth > max_depth + 1:
            errors.append({"line": line_no, "code": "ILLEGAL_DEPTH_JUMP",
                           "issue": f"节点 {label} 非法层级跳跃至 depth {depth}（当前最大 {max_depth}）"})
        max_depth = max(max_depth, depth)

        raw_nodes.append({
            "seq": seq, "line_no": line_no, "content": content, "label": label,
            "is_root": False, "branch_column": branch_column,
            "continuation_columns": set(continuation),
            "branch_type": st["branch_type"], "depth": depth,
        })

    # ── 第二遍：多根 / 无根（T53） ──
    roots = [n for n in raw_nodes if n["is_root"]]
    if len(roots) == 0:
        errors.append({"line": tree_lines[0][0], "code": "NO_ROOT",
                       "issue": "没有根节点 — 所有节点行都带有分支符号"})
        return relations, errors, tree_nodes
    if len(roots) > 1:
        errors.append({"line": roots[1]["line_no"], "code": "MULTIPLE_ROOTS",
                       "issue": f"多根节点: {[r['label'] for r in roots]}"})
        return relations, errors, tree_nodes

    # 词法阶段已出错则失败关闭，不再建立父子关系（T58 不做部分解析）
    if errors:
        return relations, errors, tree_nodes

    # ── 第三遍：建立父子关系 + 完整祖先路径验证（G3） ──
    root = roots[0]
    root_node = {
        "node_id": root["label"],
        "label": root["label"],
        "source_line": root["line_no"],
        "source_text": root["content"],
        "parent_id": None,
        "depth": 0,
        "branch_type": "ROOT",
        "branch_column": None,
        "continuation_columns": [],
        "ancestor_path": [],
    }
    tree_nodes.append(root_node)
    by_label: dict[str, dict] = {root["label"]: root_node}
    last_at_depth: dict[int, dict] = {0: root_node}

    for node in raw_nodes:
        if node["is_root"]:
            continue
        depth = node["depth"]
        parent = last_at_depth.get(depth - 1)

        # T56 父节点不存在 / T54 孤立节点
        if parent is None:
            errors.append({
                "line": node["line_no"], "code": "PARENT_NOT_FOUND",
                "issue": (f"节点 {node['label']} (depth {depth}) 找不到 depth {depth - 1} 的父节点 — "
                          f"continuation_columns={sorted(node['continuation_columns'])}"),
            })
            continue

        # 完整祖先路径：沿父链收集所有 MIDDLE 祖先的分支列
        ancestor_path: list[str] = []
        expected_cont: set[int] = set()
        cur = parent
        while cur is not None:
            ancestor_path.append(cur["label"])
            if cur["branch_type"] == "MIDDLE" and cur["branch_column"] is not None:
                expected_cont.add(cur["branch_column"])
            cur = by_label.get(cur["parent_id"]) if cur["parent_id"] else None
        ancestor_path.reverse()  # 根 → 直接父

        actual_cont = node["continuation_columns"]

        # T50 缺少高层祖先延续路径（缺列）
        missing_cols = expected_cont - actual_cont
        if missing_cols:
            errors.append({
                "line": node["line_no"], "code": "MISSING_ANCESTOR_CONTINUATION",
                "issue": (f"节点 {node['label']} 缺少高层祖先延续列 {sorted(missing_cols)}；"
                          f"期望 {sorted(expected_cont)}，实际 {sorted(actual_cont)}，"
                          f"祖先路径={ancestor_path}"),
            })
        # T51 多余竖线列（多列）
        extra_cols = actual_cont - expected_cont
        if extra_cols:
            errors.append({
                "line": node["line_no"], "code": "SURPLUS_CONTINUATION_COLUMN",
                "issue": (f"节点 {node['label']} 出现多余竖线列 {sorted(extra_cols)}；"
                          f"期望 {sorted(expected_cont)}，实际 {sorted(actual_cont)}"),
            })
        # T49 缺少直接父节点路径（直接父分支列必须被延续）
        if parent["branch_column"] is not None and parent["branch_column"] not in actual_cont:
            errors.append({
                "line": node["line_no"], "code": "MISSING_DIRECT_PARENT_PATH",
                "issue": (f"节点 {node['label']} 未延续直接父 {parent['label']} 的分支列 "
                          f"{parent['branch_column']}；实际 continuation_columns={sorted(actual_cont)}"),
            })

        record = {
            "node_id": node["label"],
            "label": node["label"],
            "source_line": node["line_no"],
            "source_text": node["content"],
            "parent_id": parent["label"],
            "depth": depth,
            "branch_type": node["branch_type"],
            "branch_column": node["branch_column"],
            "continuation_columns": sorted(actual_cont),
            "ancestor_path": ancestor_path,
        }
        tree_nodes.append(record)
        by_label[node["label"]] = record
        last_at_depth[depth] = record
        # 清除更深层过时节点
        for d in [d for d in last_at_depth if d > depth]:
            del last_at_depth[d]

    # ── 第四遍：循环父子关系（T57，复用可独立单测的纯函数） ──
    parent_map = {n["label"]: n["parent_id"] for n in tree_nodes}
    cycle = detect_parent_cycle(parent_map)
    if cycle is not None:
        errors.append({"line": 0, "code": "CYCLIC_PARENT_RELATION",
                       "issue": f"循环父子关系: {' -> '.join(cycle)}"})

    # 任何结构错误 → 不输出关系（T58 部分解析禁止生成）
    if errors:
        return relations, errors, tree_nodes

    # ── 第五遍：输出 PREREQUISITE 关系（带完整列证据） ──
    for node in tree_nodes:
        if node["parent_id"] is None:
            continue
        parent = by_label[node["parent_id"]]
        relations.append({
            "prerequisite": node["parent_id"],
            "dependent": node["label"],
            "source_line_parent": parent["source_line"],
            "source_line_child": node["source_line"],
            "source_excerpt_parent": parent["source_text"],
            "source_excerpt_child": node["source_text"],
            "depth_parent": parent["depth"],
            "depth_child": node["depth"],
            "parent_branch_col": parent["branch_column"],
            "child_branch_col": node["branch_column"],
            "continuation_cols_child": node["continuation_columns"],
            "ancestor_path": node["ancestor_path"],
            "validation_status": "VERIFIED",
        })

    return relations, errors, tree_nodes


# ════════════════════════════════════════════════════════════════════════════
# 5. D7 歧义检测（只读事实，不替业务决策）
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
# 6. 构建完整 pair 矩阵（仅在全部校验 VALID 后才允许调用）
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

    prereq_lookup = {(r["prerequisite"], r["dependent"]): r for r in prereq_rels}
    related_lookup = {(r["node_a"], r["node_b"]): r for r in related_rels}

    d7_declared_direct = {dep for (pr, dep) in prereq_lookup if pr == "RBAC-D7"}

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

        if (a, b) in prereq_lookup or (b, a) in prereq_lookup:
            forward = (a, b) in prereq_lookup
            ev = prereq_lookup[(a, b)] if forward else prereq_lookup[(b, a)]
            rel_type = "PREREQUISITE"
            direction = f"{ev['prerequisite']} → {ev['dependent']}"
            src_section = "§四 阻塞链"
            src_line = ev["source_line_child"]
            src_excerpt = (f"parent@{ev['source_line_parent']}: {ev['source_excerpt_parent']} | "
                           f"child@{ev['source_line_child']}: {ev['source_excerpt_child']}")
            evidence_type = "SOURCE_FACT — 阻塞链父子方向（列位置+完整祖先路径验证通过）"
        elif (a, b) in related_lookup:
            ev = related_lookup[(a, b)]
            rel_type = "RELATED"
            src_section = "§三 关联矩阵"
            src_line = ev["source_line"]
            src_excerpt = ev["source_excerpt"]
            evidence_type = "SOURCE_FACT — 关联矩阵双节点"
            notes = "PREREQUISITE 优先级更高；此处 RELATED 表示方向未在阻塞链声明"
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
                notes = "L63 泛化声明 vs 阻塞链仅展开部分 → 保留歧义，不替业务签署"
        else:
            # 仅当所有来源完整解析成功（调用前置保证）才允许此分类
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
# 7. 主程序（严格门禁：节点 → 关联 → 树 → 失败关闭 → 矩阵）
# ════════════════════════════════════════════════════════════════════════════

def run(register_path: str = SOURCE_FILE) -> dict:
    print("=" * 90)
    print("Decision Pair Relation Classifier — Phase 2.15.3 Strict Tree Parser & Node Integrity")
    print("=" * 90)
    print(f"权威源: {register_path}")
    print()

    # S1 读取
    print("── S1: 读取 Register ──")
    lines, text = read_register(register_path)
    print(f"  ✓ {len(lines)} 行")

    # S2 动态节点完整性
    print("\n── S2: 动态节点完整性（序列级重复 + 双向一致性）──")
    _reset()
    nodes_extracted, node_err = extract_nodes(lines)
    integ = LAST_NODE_INTEGRITY
    if integ:
        print(f"  DECLARED_NODES({len(integ.get('DECLARED_NODES', []))}): "
              f"{integ.get('DECLARED_NODES')}")
        print(f"  COLLECTED_NODES({len(integ.get('COLLECTED_NODES', []))}): "
              f"{integ.get('COLLECTED_NODES')}")
        print(f"  MISSING_FROM_DECISION_TABLE: {integ.get('MISSING_FROM_DECISION_TABLE')}")
        print(f"  UNDECLARED_DECISION_NODES : {integ.get('UNDECLARED_DECISION_NODES')}")
        print(f"  DUPLICATE_DECLARATIONS    : {integ.get('DUPLICATE_DECLARATIONS')}")
        print(f"  DUPLICATE_DECISION_RECORDS: {integ.get('DUPLICATE_DECISION_RECORDS')}")
        print(f"  UNKNOWN_NODE_IDS          : {integ.get('UNKNOWN_NODE_IDS')}")
    for e in node_err:
        print(f"  [NODE-ERR {e['code']} L{e['line']}] {e['issue']}")
    print(f"  NODE_EXTRACTION_STATUS = {NODE_EXTRACTION_STATUS}")

    if node_err or NODE_EXTRACTION_STATUS != "VALID":
        print("\n[FAIL] 节点完整性校验失败 → MATRIX_GENERATION_BLOCKED, exit 21")
        sys.exit(EXIT_NODE_INTEGRITY)

    print(f"  ✓ {NODE_COUNT} 个节点（动态提取，无硬编码）")
    print(f"    RBAC ({sum(1 for n in NODES if n.startswith('RBAC-'))}): "
          f"{' '.join(n for n in NODES if n.startswith('RBAC-'))}")
    print(f"    APIKEY ({sum(1 for n in NODES if n.startswith('APIKEY-'))}): "
          f"{' '.join(n for n in NODES if n.startswith('APIKEY-'))}")
    print(f"  ✓ 动态 C({NODE_COUNT},2) = {EXPECTED_PAIR_COUNT}")

    # S3 RELATED
    print("\n── S3: 解析 §三 关联矩阵 ──")
    related_rels, related_err = parse_related_from_matrix(lines)
    for e in related_err:
        print(f"  [RELATED-ERR {e['code']} L{e['line']}] {e['issue']}")
    print(f"  ✓ {len(related_rels)} 条 RELATED")

    # S4 严格树解析
    print("\n── S4: 解析 §四 阻塞链（严格语法 + 列位置 + 完整祖先路径）──")
    prereq_rels, prereq_err, tree_nodes = parse_prerequisite_from_tree(lines)
    for e in prereq_err:
        print(f"  [TREE-ERR {e['code']} L{e['line']}] {e['issue']}")
    print(f"  TREE_VALIDATION_STATUS = {'VALID' if not prereq_err else 'INVALID'}")
    print(f"  ✓ {len(tree_nodes)} 个树节点, {len(prereq_rels)} 条 PREREQUISITE")
    for n in tree_nodes:
        bc = "-" if n["branch_column"] is None else n["branch_column"]
        print(f"    L{n['source_line']} d{n['depth']} {n['branch_type']:<6} "
              f"bc={bc:<3} cont={n['continuation_columns']} "
              f"parent={n['parent_id']} path={n['ancestor_path']} {n['label']}")

    # S5 D7 歧义
    print("\n── S5: D7 歧义检测 ──")
    d7_amb, d7_excerpt, d7_line = detect_d7_ambiguity(lines)
    if d7_amb:
        print(f"  ✓ L{d7_line}: {d7_excerpt[:70]}")

    # S6 失败关闭门禁（矩阵构建前最后一道）
    print("\n── S6: 失败关闭检查 ──")
    if related_err:
        print(f"  [FATAL] §三 解析错误 {len(related_err)} 条 → exit 11")
        sys.exit(EXIT_RELATED_PARSE)
    if prereq_err:
        print(f"  [FATAL] §四 树结构错误 {len(prereq_err)} 条 → exit 12")
        sys.exit(EXIT_TREE_STRUCTURE)
    if len(related_rels) < 1:
        print(f"  [FATAL] RELATED 过低 {len(related_rels)} → exit 13")
        sys.exit(EXIT_RELATED_EMPTY)
    if len(prereq_rels) < 1:
        print(f"  [FATAL] PREREQUISITE 过低 {len(prereq_rels)} → exit 14")
        sys.exit(EXIT_PREREQ_EMPTY)

    extracted_set: set[str] = set()
    for r in related_rels:
        extracted_set.add(r["node_a"]); extracted_set.add(r["node_b"])
    for r in prereq_rels:
        extracted_set.add(r["prerequisite"]); extracted_set.add(r["dependent"])
    unknown = extracted_set - NODES_SET
    if unknown:
        print(f"  [FATAL] 未知节点: {unknown} → exit 15")
        sys.exit(EXIT_UNKNOWN_NODE)
    print("  ✓ PARSER_STATUS=VALID / TREE_VALIDATION_STATUS=VALID / 无未知节点")

    # S7 构建矩阵（只有走到这里才允许）
    print(f"\n── S7: 构建动态 {EXPECTED_PAIR_COUNT}-pair 分类 ──")
    results = build_all_pairs(related_rels, prereq_rels, d7_amb,
                              d7_line=d7_line, d7_excerpt=d7_excerpt)
    print(f"  ✓ {len(results)} 对")

    # S8 分类统计
    type_counts = Counter(r["relation_type"] for r in results)
    total = sum(type_counts.values())
    print("\n── S8: 分类统计（互斥）──")
    for t in ["PREREQUISITE", "RELATED", "JOINT_DECISION",
              "UNCLASSIFIED_PENDING_CONFIRMATION", "NO_DECLARED_RELATIONSHIP"]:
        print(f"  {t:<45} {type_counts.get(t, 0):>4}")
    print(f"  {'─' * 50}\n  {'TOTAL':<45} {total:>4}")

    rbac_nodes = {n for n in NODES if n.startswith("RBAC-")}
    apikey_nodes = {n for n in NODES if n.startswith("APIKEY-")}
    rbac_internal = len(list(combinations(sorted(rbac_nodes), 2)))
    apikey_internal = len(list(combinations(sorted(apikey_nodes), 2)))
    cross = EXPECTED_PAIR_COUNT - rbac_internal - apikey_internal
    print("\n  [分组统计（动态）]")
    print(f"    RBAC 内部     = {rbac_internal} (C({len(rbac_nodes)},2))")
    print(f"    APIKEY 内部   = {apikey_internal} (C({len(apikey_nodes)},2))")
    print(f"    RBAC × APIKEY = {cross} ({len(rbac_nodes)}×{len(apikey_nodes)})")
    print(f"    合计          = {rbac_internal + apikey_internal + cross}")

    # S9 结构断言
    print("\n── S9: 结构断言 ──")
    all_ok = True

    def _assert(cond: bool, name: str) -> None:
        nonlocal all_ok
        if cond:
            print(f"  ✅ {name}")
        else:
            print(f"  ❌ {name}"); all_ok = False

    _assert(NODE_COUNT >= 4, f"A1 节点数 >= 4（动态={NODE_COUNT}）")
    _assert(EXPECTED_PAIR_COUNT == NODE_COUNT * (NODE_COUNT - 1) // 2,
            f"A2 C(N,2) 数学自洽（N={NODE_COUNT}, C={EXPECTED_PAIR_COUNT}）")
    _assert(len(results) == EXPECTED_PAIR_COUNT, f"A3 生成 {EXPECTED_PAIR_COUNT} 对")

    unique = {(r["node_a"], r["node_b"]) for r in results}
    _assert(len(unique) == EXPECTED_PAIR_COUNT, "A4 唯一对 == 预期")
    _assert(len(unique) == len(results), "A5 无重复对")
    _assert(total == EXPECTED_PAIR_COUNT, f"A6 分类和 == 预期（实际 {total}）")

    prereq_count = type_counts.get("PREREQUISITE", 0)
    related_count = type_counts.get("RELATED", 0)
    _assert(prereq_count >= 1, f"A7 PREREQUISITE >= 1（实际 {prereq_count}）")
    _assert(related_count >= 1, f"A8 RELATED >= 1（实际 {related_count}）")

    _assert(all(r["node_a"] in r["source_excerpt"] and r["node_b"] in r["source_excerpt"]
                for r in related_rels), "A9 RELATED 双节点原文验证")
    _assert(all("→" in r["direction"]
                for r in results if r["relation_type"] == "PREREQUISITE"),
            "A10 PREREQUISITE 每条方向非空")
    _assert(sorted(results, key=lambda r: (r["node_a"], r["node_b"])) == results,
            "A11 字典序确定性排序")

    max_line = len(lines)
    _assert(all(r["source_line"] <= max_line or r["source_line"] == 0 for r in results),
            f"A12 证据行号 ≤ {max_line}")
    _assert({x for r in results for x in (r["node_a"], r["node_b"])} <= NODES_SET,
            "A13 无未知节点")
    _assert(all("RBAC-D7" in (r["node_a"], r["node_b"])
                for r in results if r["relation_type"] == "UNCLASSIFIED_PENDING_CONFIRMATION"),
            "A14 所有 UNCLASSIFIED 含 RBAC-D7")

    expected_nd = (EXPECTED_PAIR_COUNT - prereq_count - related_count
                   - type_counts.get("UNCLASSIFIED_PENDING_CONFIRMATION", 0)
                   - type_counts.get("JOINT_DECISION", 0))
    _assert(type_counts.get("NO_DECLARED_RELATIONSHIP", 0) == expected_nd,
            f"A15 互斥分类闭合 NO_DECLARED == {expected_nd}")

    # 真实 Register 的精确结构断言（基于动态提取到的实际节点，不写死计算常量）
    if {n for n in NODES} == {f"RBAC-D{i}" for i in range(1, 9)} | \
            {f"APIKEY-D{i}" for i in (1, 2, 4, 7, 9, 10)}:
        _assert(NODE_COUNT == 14 and EXPECTED_PAIR_COUNT == 91, "A16 真实 Register 14 节点/91 对（动态复核）")
        _assert(len(tree_nodes) == 5, f"A17 树节点数 == 5（实际 {len(tree_nodes)}）")
        _assert(len(prereq_rels) == 4, "A18 树 PREREQUISITE == 4")
        _assert(any(r["prerequisite"] == "RBAC-D6" and r["dependent"] == "APIKEY-D7"
                    for r in prereq_rels),
                "A19 RBAC-D6 → APIKEY-D7 必须是直接父子")
        _assert(not any(r["prerequisite"] == "RBAC-D7" and r["dependent"] == "APIKEY-D7"
                        for r in prereq_rels),
                "A20 RBAC-D7 → APIKEY-D7 绝不能出现")
        # 完整祖先路径证据：APIKEY-D7 的祖先路径必须是 [RBAC-D7, RBAC-D6]
        d7key = next((n for n in tree_nodes if n["label"] == "APIKEY-D7"), None)
        _assert(d7key is not None and d7key["ancestor_path"] == ["RBAC-D7", "RBAC-D6"],
                "A21 APIKEY-D7 完整祖先路径 == [RBAC-D7, RBAC-D6]")

    if not all_ok:
        print("\n[FAIL] 断言失败 → exit 20")
        sys.exit(EXIT_ASSERTION)

    stats = {
        "NODE_COUNT": NODE_COUNT,
        "EXPECTED_UNORDERED_PAIR_COUNT": EXPECTED_PAIR_COUNT,
        "GENERATED_PAIR_COUNT": len(results),
        "UNIQUE_PAIR_COUNT": len(unique),
        "DUPLICATE_PAIR_COUNT": len(results) - len(unique),
        "MISSING_PAIR_COUNT": EXPECTED_PAIR_COUNT - len(unique),
        "ILLEGAL_PAIR_COUNT": 0,
        "PREREQUISITE_COUNT": prereq_count,
        "RELATED_COUNT": related_count,
        "JOINT_DECISION_COUNT": type_counts.get("JOINT_DECISION", 0),
        "UNCLASSIFIED_PENDING_CONFIRMATION_COUNT":
            type_counts.get("UNCLASSIFIED_PENDING_CONFIRMATION", 0),
        "NO_DECLARED_RELATIONSHIP_COUNT":
            type_counts.get("NO_DECLARED_RELATIONSHIP", 0),
        "RBAC_INTERNAL_COUNT": rbac_internal,
        "APIKEY_INTERNAL_COUNT": apikey_internal,
        "CROSS_RBAC_APIKEY_COUNT": cross,
        "TREE_NODE_COUNT": len(tree_nodes),
        "TREE_PREREQUISITE_COUNT": len(prereq_rels),
        "PARSER_ERROR_COUNT": len(related_err) + len(prereq_err) + len(node_err),
        "NODE_EXTRACTION_STATUS": NODE_EXTRACTION_STATUS,
        "PARSER_STATUS": "VALID",
        "TREE_VALIDATION_STATUS": "VALID",
        "CLASSIFICATION_COVERAGE": f"{total}/{EXPECTED_PAIR_COUNT}",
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
        "node_integrity": LAST_NODE_INTEGRITY,
        "rbac_nodes": sorted(rbac_nodes),
        "apikey_nodes": sorted(apikey_nodes),
    }


def main() -> int:
    result = run()
    print("\n\n── COMPLETE {}-PAIR MATRIX ──".format(
        result["stats"]["EXPECTED_UNORDERED_PAIR_COUNT"]))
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
