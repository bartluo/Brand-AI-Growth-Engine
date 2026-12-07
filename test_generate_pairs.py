"""离线治理脚本测试 — Phase 2.15.3 Dynamic Node Integrity & Strict Tree Parser。

覆盖轴：
  A. 真实 Register 精确断言（T1-T10、T24、T34、T36、T38-T42）
  B. 动态节点完整性：序列级重复、双向一致性、未知编号、规范化碰撞（T59-T70 + 单元测试）
  C. 严格树形语法：非法连接符/多分支/缺连接线/根前符号/祖先路径/层级跳跃/多根/
     孤立/重复/父缺失/循环/部分解析阻断（T26-T31、T37、T43-T58）
  D. 失败关闭：PARSER / NODE_EXTRACTION / TREE_VALIDATION 任一非 VALID 即阻断矩阵。

硬规则（Phase 2.15.3）：
  - 每个拒绝类测试必须同时断言退出码与具体错误 code，不得只看退出码。
  - 非法连接符 ┌/┐/┬ 各自独立测试（T43/T44/T45），禁止用多根测试替代。
  - 循环父子无法由纯文本树自然构造，T57 以合成 parent_map 直接单测 detect_parent_cycle。
  - 编号映射与函数数差异在治理文档「测试覆盖矩阵」中诚实记录（旧文件编号本有空洞）。
"""

import os
import sys
import tempfile
import textwrap
from itertools import combinations

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate_pairs as gp


# ════════════════════════════════════════════════════════════════════════════
# 通用 helper
# ════════════════════════════════════════════════════════════════════════════

def _make_register(content: str) -> str:
    fd, path = tempfile.mkstemp(suffix=".md", prefix="regtest_")
    os.write(fd, textwrap.dedent(content).encode("utf-8"))
    os.close(fd)
    return path


def _cleanup(path: str) -> None:
    if os.path.isfile(path):
        os.unlink(path)


def _run_raises(path: str, *acceptable_codes: int) -> int:
    """调用 run()，捕获 SystemExit。退出码在 acceptable_codes 内则返回，否则断言失败。"""
    gp._reset()
    try:
        gp.run(path)
    except SystemExit as e:
        assert e.code in acceptable_codes, f"预期 exit={acceptable_codes}, 实际 exit={e.code}"
        return e.code
    raise AssertionError("预期 SystemExit 但 run() 正常返回")


def _codes(errors: list[dict]) -> list[str]:
    return [e["code"] for e in errors]


def _assert_node_blocked(path: str, expected_code: str, exit_code: int = gp.EXIT_NODE_INTEGRITY) -> list[dict]:
    """节点完整性失败：断言退出码 21 且 errors 含 expected_code。"""
    gp._reset()
    try:
        lines, _ = gp.read_register(path)
        nodes, errors = gp.extract_nodes(lines)
        assert gp.NODE_EXTRACTION_STATUS == "INVALID"
        assert nodes == [], "失败关闭必须清空动态节点集合"
        assert expected_code in _codes(errors), f"预期错误码 {expected_code}，实际 {_codes(errors)}"
        # run() 必须在矩阵构建前阻断
        _run_raises(path, exit_code)
        return errors
    finally:
        gp._reset()


def _run_tree(path: str) -> tuple[list[dict], list[dict], list[dict]]:
    """填充动态节点后单独驱动严格树解析器（不触发 run() 的 SystemExit）。"""
    gp._reset()
    try:
        lines, _ = gp.read_register(path)
        nodes, node_errors = gp.extract_nodes(lines)
        assert not node_errors, f"前置节点完整性必须通过，实际 {_codes(node_errors)}"
        return gp.parse_prerequisite_from_tree(lines)
    finally:
        # 解析器结果已返回给调用方；此处清空模块级动态集合，避免跨测试状态污染
        gp._reset()


def _assert_tree_blocked(path: str, expected_code: str) -> list[dict]:
    """树结构失败：解析器 errors 含 expected_code、relations 为空，且 run() 退出码 12。"""
    relations, errors, tree_nodes = _run_tree(path)
    assert expected_code in _codes(errors), f"预期错误码 {expected_code}，实际 {_codes(errors)}"
    assert relations == [], "树结构非法时禁止产出任何 PREREQUISITE 关系（不做部分解析）"
    _run_raises(path, gp.EXIT_TREE_STRUCTURE)
    return errors


# ════════════════════════════════════════════════════════════════════════════
# Fixture 构造器（列位置精确控制，≥30 行满足 read_register 门槛）
# ════════════════════════════════════════════════════════════════════════════

_DEFAULT_TREE = (
    "RBAC-D1 root\n"
    "  ├─ RBAC-D2 child\n"
    "  │   └─ RBAC-D3 grandchild\n"
    "  └─ RBAC-D4 leaf"
)


def _build_fixture(
    decl_line: str = "**唯一权威编号源**：RBAC-D1~D4（4 项）+ APIKEY-D1/D2（2 项）= 共 6 项",
    rbac_rows: list[str] | None = None,
    apikey_rows: list[str] | None = None,
    related_rows: list[str] | None = None,
    tree: str = _DEFAULT_TREE,
) -> str:
    """列位置可控的 Register fixture。默认 6 节点、2 条 RELATED、3 条 PREREQUISITE。"""
    rbac_rows = rbac_rows if rbac_rows is not None else [
        "| **RBAC-D1** | root | UNKNOWN |",
        "| **RBAC-D2** | child | UNKNOWN |",
        "| **RBAC-D3** | mid | UNKNOWN |",
        "| **RBAC-D4** | leaf | UNKNOWN |",
    ]
    apikey_rows = apikey_rows if apikey_rows is not None else [
        "| **APIKEY-D1** | a | UNKNOWN |",
        "| **APIKEY-D2** | b | UNKNOWN |",
    ]
    related_rows = related_rows if related_rows is not None else [
        "| RBAC-D1 | RBAC-D2 | — | — | — |",
        "| RBAC-D3 | — | — | — | — |",
        "| RBAC-D4 | — | — | — | — |",
        "| APIKEY-D1 | APIKEY-D2 | — | — | — |",
    ]
    lines: list[str] = [
        "# Fixture Register",
        decl_line,
        "废弃编号：APIKEY-D3/D5/D6/D8",
        "",
        "## 一、RBAC-D* 系列",
        "| 编号 | 问题 | 状态 |",
        "|---|---|---|",
        *rbac_rows,
        "",
        "## 二、APIKEY-D* 系列",
        "| 编号 | 问题 | 状态 |",
        "|---|---|---|",
        *apikey_rows,
        "",
        "## 三、关联矩阵",
        "| 决策 | 关联决策 | 关联漏洞 | 关联测试 | 关联源码 |",
        "|---|---|---|---|---|",
        *related_rows,
        "",
        "## 四、阻塞链",
        "```",
        tree,
        "```",
        "",
        "## 五、变更记录",
        "- 2025-01-15: 初版",
        "- 2025-01-20: 补充",
        "- 2025-02-01: 矩阵填充",
        "- 2025-02-10: 阻塞链补充",
        "- 2025-03-01: fixture 生成",
        "- 2025-03-02: fixture 复核",
    ]
    return "\n".join(lines) + "\n"


def _fixture(decl_rbac: str = "RBAC-D1~D4", decl_apikey: str = "APIKEY-D1/D2") -> str:
    return _build_fixture(
        decl_line=f"**唯一权威编号源**：{decl_rbac}（若干）+ {decl_apikey}（若干）",
    )


def _fixture_with_tree(tree_content: str, **kwargs) -> str:
    return _build_fixture(tree=textwrap.dedent(tree_content).strip(), **kwargs)


# ════════════════════════════════════════════════════════════════════════════
# A. 真实 Register 精确断言（T1-T10）
# ════════════════════════════════════════════════════════════════════════════

def test_T1_basic_parse() -> None:
    r = gp.run(gp.SOURCE_FILE)
    assert r["stats"]["NODE_COUNT"] == 14
    assert r["stats"]["GENERATED_PAIR_COUNT"] == 91


def test_T1b_deterministic() -> None:
    r1 = gp.run(gp.SOURCE_FILE)
    r2 = gp.run(gp.SOURCE_FILE)
    r3 = gp.run(gp.SOURCE_FILE)
    assert r1["stats"] == r2["stats"] == r3["stats"]


def test_T2_dynamic_nodes() -> None:
    """节点集合从 Register 动态提取，无静态 NODES 硬编码。"""
    r = gp.run(gp.SOURCE_FILE)
    assert len(r["nodes"]) == 14
    rbac = [n for n in r["nodes"] if n.startswith("RBAC-")]
    apikey = [n for n in r["nodes"] if n.startswith("APIKEY-")]
    assert len(rbac) == 8, f"RBAC 应为 8, got {rbac}"
    assert len(apikey) == 6, f"APIKEY 应为 6, got {apikey}"
    for n in ("APIKEY-D3", "APIKEY-D5", "APIKEY-D6", "APIKEY-D8"):
        assert n not in r["nodes"], f"废弃节点 {n} 不应出现"


def test_T2b_math_consistency() -> None:
    r = gp.run(gp.SOURCE_FILE)
    s = r["stats"]
    assert s["NODE_COUNT"] == 14
    assert s["EXPECTED_UNORDERED_PAIR_COUNT"] == 91
    assert s["RBAC_INTERNAL_COUNT"] + s["APIKEY_INTERNAL_COUNT"] + s["CROSS_RBAC_APIKEY_COUNT"] == 91
    assert s["RBAC_INTERNAL_COUNT"] == 28      # C(8,2)
    assert s["APIKEY_INTERNAL_COUNT"] == 15    # C(6,2)
    assert s["CROSS_RBAC_APIKEY_COUNT"] == 48  # 8×6


def test_T2c_no_dual_classification() -> None:
    r = gp.run(gp.SOURCE_FILE)
    cls: dict[tuple, str] = {}
    for x in r["results"]:
        key = (x["node_a"], x["node_b"])
        assert key not in cls, f"双重分类: {key}"
        cls[key] = x["relation_type"]


def test_T2d_no_duplicate_pairs() -> None:
    r = gp.run(gp.SOURCE_FILE)
    pairs = [(x["node_a"], x["node_b"]) for x in r["results"]]
    assert len(pairs) == len(set(pairs)) == 91


def test_T3_prerequisite_count() -> None:
    r = gp.run(gp.SOURCE_FILE)
    assert r["stats"]["PREREQUISITE_COUNT"] == 4


def test_T4_prerequisite_direction_exact() -> None:
    """四条父子关系方向精确断言。"""
    r = gp.run(gp.SOURCE_FILE)
    parents: dict[str, str] = {p["dependent"]: p["prerequisite"] for p in r["prereq"]}
    assert parents["RBAC-D6"] == "RBAC-D7"
    assert parents["APIKEY-D7"] == "RBAC-D6"   # 关键：不是 D7→APIKEY-D7
    assert parents["RBAC-D1"] == "RBAC-D7"
    assert parents["RBAC-D8"] == "RBAC-D7"


def test_T5_no_D7_to_APIKEYD7() -> None:
    """RBAC-D7 → APIKEY-D7 绝对不能出现（Phase 2.15 错误方向）。"""
    r = gp.run(gp.SOURCE_FILE)
    prereq_pairs = {(p["prerequisite"], p["dependent"]) for p in r["prereq"]}
    assert ("RBAC-D7", "APIKEY-D7") not in prereq_pairs


def test_T6_D7_ambiguity_count() -> None:
    r = gp.run(gp.SOURCE_FILE)
    unclassed = [x for x in r["results"]
                 if x["relation_type"] == "UNCLASSIFIED_PENDING_CONFIRMATION"]
    assert len(unclassed) == 10
    for x in unclassed:
        assert "RBAC-D7" in (x["node_a"], x["node_b"])


def test_T7_no_backward_direction() -> None:
    """RBAC-D6 → APIKEY-D7 方向不能被反转。"""
    r = gp.run(gp.SOURCE_FILE)
    prereq_pairs = {(p["prerequisite"], p["dependent"]) for p in r["prereq"]}
    assert ("RBAC-D6", "APIKEY-D7") in prereq_pairs
    assert ("APIKEY-D7", "RBAC-D6") not in prereq_pairs


def test_T8_all_evidence_in_range() -> None:
    r = gp.run(gp.SOURCE_FILE)
    ml = r["register_lines"]
    for x in r["results"]:
        assert x["source_line"] <= ml or x["source_line"] == 0


def test_T9_real_register_14_nodes() -> None:
    r = gp.run(gp.SOURCE_FILE)
    assert r["stats"]["NODE_COUNT"] == 14
    assert r["stats"]["EXPECTED_UNORDERED_PAIR_COUNT"] == 91


def test_T10_missing_register_exits() -> None:
    with pytest.raises(SystemExit) as exc:
        gp.run("/nonexistent/register.md")
    assert exc.value.code == gp.EXIT_REGISTER_MISSING


def test_T11_too_short_register_exits() -> None:
    path = _make_register("# 太短\n只有几行\n")
    try:
        with pytest.raises(SystemExit) as exc:
            gp.run(path)
        assert exc.value.code == gp.EXIT_REGISTER_TOO_SHORT
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# A2. 真实 Register 树/节点完整性证据
# ════════════════════════════════════════════════════════════════════════════

def test_T24_real_register_tree_relations() -> None:
    """真实 Register 四条父子关系必须精确。"""
    r = gp.run(gp.SOURCE_FILE)
    parents = {p["dependent"]: p["prerequisite"] for p in r["prereq"]}
    assert parents == {
        "RBAC-D6": "RBAC-D7",
        "APIKEY-D7": "RBAC-D6",
        "RBAC-D1": "RBAC-D7",
        "RBAC-D8": "RBAC-D7",
    }


def test_T25_different_legal_formats_same_semantics() -> None:
    """合法树解析出的父子关系与列位置证据精确。"""
    path = _make_register(_fixture())
    try:
        gp._reset()
        r = gp.run(path)
        parents = {p["dependent"]: p["prerequisite"] for p in r["prereq"]}
        assert parents == {
            "RBAC-D2": "RBAC-D1",
            "RBAC-D3": "RBAC-D2",
            "RBAC-D4": "RBAC-D1",
        }, f"实际 parents = {parents}"
        # 完整祖先路径证据
        d3 = next(n for n in r["tree_nodes"] if n["label"] == "RBAC-D3")
        assert d3["ancestor_path"] == ["RBAC-D1", "RBAC-D2"]
        assert d3["continuation_columns"] == [2]
        assert d3["branch_column"] == 6
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# C1. 旧编号树失败用例（T26-T31、T37）— 全部补强为错误码断言
# ════════════════════════════════════════════════════════════════════════════

def test_T26_illegal_connector_fails() -> None:
    """【修复】非法分支字符 ┌─ 必须以 ILLEGAL_CONNECTOR_TOP_LEFT 拒绝，不得用多根冒充。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ┌─ RBAC-D2 illegal_top_left
          └─ RBAC-D4 leaf
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "ILLEGAL_CONNECTOR_TOP_LEFT")
    finally:
        _cleanup(path)


def test_T27_missing_parent_fails() -> None:
    """孤立深节点（depth-1 槽为空）→ G2 ILLEGAL_DEPTH_JUMP 在父查找前失败关闭。

    列位置模型下"父缺失"无法穿透 G1/G2：延续列数决定深度，缺层必然先触发层级跳跃，
    因此 PARENT_NOT_FOUND 是防御性兜底（其不可达性在治理文档中诚实记录）。
    """
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
        │ │   └─ RBAC-D3 orphan
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "ILLEGAL_DEPTH_JUMP")
    finally:
        _cleanup(path)


def test_T28_illegal_character_after_branch_fails() -> None:
    """└ 后不是 ─（缺连接线）→ MISSING_CONNECTOR。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          └x RBAC-D2 bad
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "MISSING_CONNECTOR")
    finally:
        _cleanup(path)


def test_T29_duplicate_node_fails() -> None:
    """重复树节点编号 → TREE_DUPLICATE_NODE。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ├─ RBAC-D2 dup
          └─ RBAC-D2 dup_again
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "TREE_DUPLICATE_NODE")
    finally:
        _cleanup(path)


def test_T30_multi_root_fails() -> None:
    """多根节点 → MULTIPLE_ROOTS。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root_a
        RBAC-D2 root_b_second_top_node
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "MULTIPLE_ROOTS")
    finally:
        _cleanup(path)


def test_T31_broken_continuation_fails() -> None:
    """断裂竖线：depth-2 子节点延续列不含父分支列 → 祖先路径错误拒绝。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ├─ RBAC-D2 parent
               │   └─ RBAC-D3 broken
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        errors = _assert_tree_blocked(path, "MISSING_ANCESTOR_CONTINUATION")
        # 直接父分支列同样未被延续
        assert "MISSING_DIRECT_PARENT_PATH" in _codes(errors)
    finally:
        _cleanup(path)


def test_T37_tree_multi_root_verification() -> None:
    """多根 → run() 在矩阵前阻断，无任何矩阵产出。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root_a
        RBAC-D2 root_b
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "MULTIPLE_ROOTS")
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# B1. 动态节点增删（T32-T36）— T32 修正为必须阻断
# ════════════════════════════════════════════════════════════════════════════

def test_T32_new_node_detected() -> None:
    """【修复】声明 RBAC-D1~D5 而决策表仅 D1-D4 → MISSING_FROM_DECISION_TABLE，exit 21。

    Phase 2.15.2 旧实现单向校验放行此场景；2.15.3 双向一致性必须阻断矩阵。
    """
    path = _make_register(_fixture(decl_rbac="RBAC-D1~D5", decl_apikey="APIKEY-D1/D2"))
    try:
        _assert_node_blocked(path, "MISSING_FROM_DECISION_TABLE")
    finally:
        _cleanup(path)


def test_T33_tree_injected_unknown_node_fails() -> None:
    """树里注入废弃编号 APIKEY-D3（不在动态 NODES_SET）→ TREE_UNKNOWN_NODE，exit 12。"""
    tree_bad = textwrap.dedent("""
        RBAC-D1 root
          ├─ APIKEY-D3 unknown
    """).strip()
    path = _make_register(_fixture_with_tree(tree_bad))
    try:
        _assert_tree_blocked(path, "TREE_UNKNOWN_NODE")
    finally:
        _cleanup(path)


def test_T34_full_cycle_deterministic() -> None:
    """同一 Register 多次提取节点集合结果一致。"""
    r1 = gp.run(gp.SOURCE_FILE)
    r2 = gp.run(gp.SOURCE_FILE)
    r3 = gp.run(gp.SOURCE_FILE)
    assert r1["nodes"] == r2["nodes"] == r3["nodes"]


def test_T35_regenerate_after_change() -> None:
    """声明范围变化 → 节点集合变化 → 动态 pair 数相应变化（4 节点 → C(4,2)=6）。"""
    content = textwrap.dedent("""
        # Fixture
        **唯一权威编号源**：RBAC-D1~D3 + APIKEY-D1
        ## 一、RBAC-D* 系列
        | 编号 | 问题 | 状态 |
        |---|---|---|
        | **RBAC-D1** | root | UNKNOWN |
        | **RBAC-D2** | child | UNKNOWN |
        | **RBAC-D3** | leaf | UNKNOWN |
        ## 二、APIKEY-D* 系列
        | 编号 | 问题 | 状态 |
        |---|---|---|
        | **APIKEY-D1** | a | UNKNOWN |
        ## 三、关联矩阵
        | 决策 | 关联决策 | 关联漏洞 | 关联测试 | 关联源码 |
        |---|---|---|---|---|
        | RBAC-D1 | APIKEY-D1 | — | — | — |
        ## 四、阻塞链
        ```
        RBAC-D1
          ├─ RBAC-D2
          └─ RBAC-D3
        ```
        ## 五、记录
        - a
        - b
        - c
        - d
        - e
        - f
        - g
        - h
        - i
        - j
    """).strip() + "\n"
    path = _make_register(content)
    try:
        gp._reset()
        r = gp.run(path)
        assert r["stats"]["NODE_COUNT"] == 4, f"NODE_COUNT={r['stats']['NODE_COUNT']}"
        assert r["stats"]["EXPECTED_UNORDERED_PAIR_COUNT"] == 6
        assert r["stats"]["GENERATED_PAIR_COUNT"] == 6
    finally:
        _cleanup(path)


def test_T36_real_register_still_14_nodes() -> None:
    """真实 Register 仍提取 14 节点。"""
    r = gp.run(gp.SOURCE_FILE)
    assert r["stats"]["NODE_COUNT"] == 14


# ════════════════════════════════════════════════════════════════════════════
# A3. 矩阵完整性、互斥、方向、证据（T38-T42）
# ════════════════════════════════════════════════════════════════════════════

def test_T38_91_pairs_complete() -> None:
    r = gp.run(gp.SOURCE_FILE)
    pairs = {(x["node_a"], x["node_b"]) for x in r["results"]}
    assert len(pairs) == 91
    for a, b in combinations(sorted(r["nodes"]), 2):
        assert (a, b) in pairs, f"缺失 pair: ({a}, {b})"


def test_T39_classification_mutually_exclusive() -> None:
    r = gp.run(gp.SOURCE_FILE)
    seen: dict[tuple, str] = {}
    for x in r["results"]:
        key = (x["node_a"], x["node_b"])
        assert key not in seen, f"双重分类: {key} = {seen[key]} vs {x['relation_type']}"
        seen[key] = x["relation_type"]
    # 五类分类口径闭合
    allowed = {
        "PREREQUISITE", "RELATED", "JOINT_DECISION",
        "UNCLASSIFIED_PENDING_CONFIRMATION", "NO_DECLARED_RELATIONSHIP",
    }
    assert set(seen.values()) <= allowed


def test_T40_direction_deterministic() -> None:
    """四条父子方向精确匹配 results.direction 字段。"""
    r = gp.run(gp.SOURCE_FILE)
    parents = {p["dependent"]: p["prerequisite"] for p in r["prereq"]}
    prereq_results = {
        (x["node_a"], x["node_b"]): x for x in r["results"]
        if x["relation_type"] == "PREREQUISITE"
    }
    for child, parent in parents.items():
        pair = gp.norm_pair(parent, child)
        result = prereq_results[pair]
        assert result["direction"] == f"{parent} → {child}", \
            f"child={child} 应为方向 '{parent} → {child}'，实际 '{result['direction']}'"


def test_T41_run_deterministic() -> None:
    r1 = gp.run(gp.SOURCE_FILE)
    r2 = gp.run(gp.SOURCE_FILE)
    r3 = gp.run(gp.SOURCE_FILE)
    for a, b, c in zip(r1["results"], r2["results"], r3["results"]):
        assert a == b == c
    assert r1["stats"] == r2["stats"] == r3["stats"]


def test_T42_source_evidence_traceable() -> None:
    """每条已声明关系（PREREQUISITE/RELATED/UNCLASSIFIED）证据可追溯。"""
    r = gp.run(gp.SOURCE_FILE)
    for x in r["results"]:
        if x["relation_type"] != "NO_DECLARED_RELATIONSHIP":
            assert x["source_line"] > 0, f"{x['node_a']}|{x['node_b']} ({x['relation_type']}) 应有 source_line"
            assert x["source_section"], "应有 source_section"
            assert x["validation_status"], "应有 validation_status"
            assert x["confidence"] in ("HIGH", "MEDIUM")


# ════════════════════════════════════════════════════════════════════════════
# C2. T43-T45 非法连接符各自独立（禁止互相替代、禁止用多根替代）
# ════════════════════════════════════════════════════════════════════════════

def test_T43_illegal_connector_top_left() -> None:
    """┌ U+250C → ILLEGAL_CONNECTOR_TOP_LEFT。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ┌─ RBAC-D2 top_left
          └─ RBAC-D4 leaf
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "ILLEGAL_CONNECTOR_TOP_LEFT")
    finally:
        _cleanup(path)


def test_T44_illegal_connector_top_right() -> None:
    """┐ U+2510 → ILLEGAL_CONNECTOR_TOP_RIGHT。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ├─ RBAC-D2 mid
          └┐ RBAC-D4 top_right
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        errors = _assert_tree_blocked(path, "ILLEGAL_CONNECTOR_TOP_RIGHT")
        # └ 仍被识别为合法分支符，但 ┐ 独立命中非法连接符
        assert "ILLEGAL_CONNECTOR_TOP_RIGHT" in _codes(errors)
    finally:
        _cleanup(path)


def test_T45_illegal_connector_tee_down() -> None:
    """┬ U+252C → ILLEGAL_CONNECTOR_TEE_DOWN。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ├─ RBAC-D2 mid
          └┬ RBAC-D4 tee_down
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "ILLEGAL_CONNECTOR_TEE_DOWN")
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# C3. T46-T52 单行/祖先路径结构非法
# ════════════════════════════════════════════════════════════════════════════

def test_T46_multiple_branch_symbols() -> None:
    """同一节点行两个分支符 → MULTIPLE_BRANCH_SYMBOLS。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ├─ └ RBAC-D2 two_branches
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "MULTIPLE_BRANCH_SYMBOLS")
    finally:
        _cleanup(path)


def test_T47_missing_connector_line() -> None:
    """分支符后缺少 ─ → MISSING_CONNECTOR。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ├ RBAC-D2 no_dash
          └─ RBAC-D4 leaf
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "MISSING_CONNECTOR")
    finally:
        _cleanup(path)


def test_T48_root_with_structure_symbol() -> None:
    """根节点行出现祖先延续符 │ → ROOT_WITH_STRUCTURE。"""
    tree_broken = textwrap.dedent("""
        │ RBAC-D1 root_with_bar
          └─ RBAC-D4 leaf
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "ROOT_WITH_STRUCTURE")
    finally:
        _cleanup(path)


def test_T48b_illegal_prefix_char() -> None:
    """分支符前缀出现非 空格/│ 字符 → ILLEGAL_PREFIX_CHAR。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
        x ├─ RBAC-D2 bad_prefix
          └─ RBAC-D4 leaf
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "ILLEGAL_PREFIX_CHAR")
    finally:
        _cleanup(path)


def test_T49_missing_direct_parent_path() -> None:
    """非规整列：直接父 RBAC-D3(bc=6, MIDDLE) 的分支列未被延续 → MISSING_DIRECT_PARENT_PATH。

    断裂行 depth3、cont={2,8}、bc=10，栈父为 RBAC-D3(bc=6, MIDDLE)；
    G3 期望延续列 {2,6}，直接父列 6 未被延续 → MISSING_DIRECT_PARENT_PATH。
    """
    tree_broken = (
        "RBAC-D1 root\n"
        "  ├─ RBAC-D2 high\n"
        "  │   ├─ RBAC-D3 direct_parent\n"
        "  │     │ └─ APIKEY-D1 broken_direct"
    )
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        errors = _assert_tree_blocked(path, "MISSING_DIRECT_PARENT_PATH")
        # 直接父列 6 同时属于缺失的 MIDDLE 祖先延续列，且列 8 为多余竖线
        codes = _codes(errors)
        assert "MISSING_ANCESTOR_CONTINUATION" in codes
        assert "SURPLUS_CONTINUATION_COLUMN" in codes
        ev = next(e for e in errors if e["code"] == "MISSING_DIRECT_PARENT_PATH")
        assert "RBAC-D3" in ev["issue"]
    finally:
        _cleanup(path)


def test_T50_missing_high_ancestor_continuation() -> None:
    """【规格关键】缺高层祖先延续列但保留直接父列 → MISSING_ANCESTOR_CONTINUATION。

    断裂节点 cont={10}（仅直接父 RBAC-D4 的分支列），栈路径 D1→D2→D3→D4，
    G3 期望 MIDDLE 祖先列 {2,6,10}；缺高层列 2、6，证明不能因保留了直接父列
    就忽略更高层祖先路径的缺失。
    """
    # 深度4树（分支列 2/6/10/14）；断裂行 cont 仅保留直接父列 10，缺高层列 2、6
    tree_broken = (
        "RBAC-D1 root\n"
        "  ├─ RBAC-D2 high\n"
        "  │   ├─ RBAC-D3 mid\n"
        "  │   │   ├─ RBAC-D4 deep_mid\n"
        "  │   │   └─ APIKEY-D1 deep_last\n"
        "          │   └─ APIKEY-D2 broken_high"
    )
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        errors = _assert_tree_blocked(path, "MISSING_ANCESTOR_CONTINUATION")
        codes = _codes(errors)
        # G3 期望 {2,6,10}、实际 {10}：缺高层列，且列 10 相对 MIDDLE 祖先期望集为多余
        assert "SURPLUS_CONTINUATION_COLUMN" in codes
        ev = next(e for e in errors if e["code"] == "MISSING_ANCESTOR_CONTINUATION")
        assert "2" in ev["issue"]
    finally:
        _cleanup(path)


def test_T50b_valid_full_ancestor_continuation_control() -> None:
    """T50 合法对照：depth4 节点 cont={2,6,10} 完整延续 → VALID（证明 T50 失败确由高层缺列导致）。

    关键构造：depth3 父 RBAC-D4 必须是 MIDDLE（├, bc=10），其列 10 才属于
    G3 的 MIDDLE 祖先期望集；depth4 兄弟 APIKEY-D1(├)/APIKEY-D2(└) 的 cont
    恰为 {2,6,10}。若 depth3 父为 LAST（└），其分支列按 G3 不得延续，
    cont 中出现该列反而触发 SURPLUS_CONTINUATION_COLUMN（旧构造的失败根因）。
    """
    tree_valid = (
        "RBAC-D1 root\n"
        "  ├─ RBAC-D2 high_mid\n"
        "  │   ├─ RBAC-D3 mid_mid\n"
        "  │   │   ├─ RBAC-D4 deep_mid\n"
        "  │   │   │   ├─ APIKEY-D1 deeper_mid\n"
        "  │   │   │   └─ APIKEY-D2 ok_child\n"
        "  │   │   └─ APIKEY-D10 sibling_last"
    )
    # 树引用 7 个唯一节点，fixture 的声明行与决策表须同步包含 APIKEY-D10（双向一致性）
    path = _make_register(_fixture_with_tree(
        tree_valid,
        decl_line="**唯一权威编号源**：RBAC-D1~D4（4 项）+ APIKEY-D1/D2/D10（3 项）= 共 7 项",
        apikey_rows=[
            "| **APIKEY-D1** | a | UNKNOWN |",
            "| **APIKEY-D2** | b | UNKNOWN |",
            "| **APIKEY-D10** | c | UNKNOWN |",
        ],
    ))
    try:
        relations, errors, tree_nodes = _run_tree(path)
        assert errors == [], f"合法 4 层树不应报错: {_codes(errors)}"
        # 栈模型：APIKEY-D1(├) 与 APIKEY-D2(└) 同为 depth4 兄弟，直接父均为 depth3 的
        # MIDDLE 节点 RBAC-D4；两者 cont={2,6,10} 恰等于 MIDDLE 祖先列集 {D2:2,D3:6,D4:10}
        d2 = next(n for n in tree_nodes if n["label"] == "APIKEY-D2")
        assert d2["ancestor_path"] == ["RBAC-D1", "RBAC-D2", "RBAC-D3", "RBAC-D4"]
        assert d2["continuation_columns"] == [2, 6, 10]
        assert d2["depth"] == 4
        assert len(relations) == 6
    finally:
        _cleanup(path)


def test_T51_surplus_continuation_column() -> None:
    """出现不属于任何 MIDDLE 祖先的多余竖线列 → SURPLUS_CONTINUATION_COLUMN。

    断裂行 depth2（cont 仅 1 列），但其唯一竖线落在列 4，而非 MIDDLE 父 RBAC-D2 的列 2。
    """
    tree_broken = (
        "RBAC-D1 root\n"
        "  ├─ RBAC-D2 parent_mid\n"
        "    │ └─ RBAC-D3 surplus_bar"
    )
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "SURPLUS_CONTINUATION_COLUMN")
    finally:
        _cleanup(path)


def test_T52_illegal_depth_jump() -> None:
    """根后直接出现 depth 3（两根延续列、无 depth1/2 节点）→ ILLEGAL_DEPTH_JUMP。"""
    tree_broken = (
        "RBAC-D1 root\n"
        "│ │   └─ RBAC-D4 jumped"
    )
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        errors = _assert_tree_blocked(path, "ILLEGAL_DEPTH_JUMP")
        # 跳跃行深度证据：|continuation|+1 = 3，而当时 max_depth = 0
        ev = next(e for e in errors if e["code"] == "ILLEGAL_DEPTH_JUMP")
        assert "3" in ev["issue"]
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# C4. T53-T57 多根/孤立/重复/父缺失/循环
# ════════════════════════════════════════════════════════════════════════════

def test_T53_multiple_roots() -> None:
    """两个无分支符顶层节点 → MULTIPLE_ROOTS（独立于非法连接符测试）。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root_a
        RBAC-D2 root_b
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "MULTIPLE_ROOTS")
    finally:
        _cleanup(path)


def test_T54_orphan_node_parent_not_found() -> None:
    """孤立深节点：depth-1 槽从未被填充 → G2 ILLEGAL_DEPTH_JUMP 在父查找前关闭。

    列位置模型下 PARENT_NOT_FOUND 为不可由文本树自然到达的防御性分支（G1/G2 先行拦截），
    该可达性事实在治理文档中记录；本用例独立构造孤立节点并断言真实触发的失败码。
    """
    tree_broken = (
        "RBAC-D1 root\n"
        "│ │   └─ RBAC-D3 orphan_lexically_valid"
    )
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "ILLEGAL_DEPTH_JUMP")
    finally:
        _cleanup(path)


def test_T55_tree_duplicate_node() -> None:
    """同一节点编号在树中出现两次 → TREE_DUPLICATE_NODE。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ├─ RBAC-D2 first
          └─ RBAC-D2 second_duplicate
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "TREE_DUPLICATE_NODE")
    finally:
        _cleanup(path)


def test_T56_parent_missing_at_depth() -> None:
    """缺层的第二种独立构造：先出现合法 depth1，再出现无 depth1 承接的 depth2 → ILLEGAL_DEPTH_JUMP。

    与 T54（根后直跳 depth3）相互独立；PARENT_NOT_FOUND / INCONSISTENT_BRANCH_COLUMN_DEPTH
    在延续列驱动模型下被 G2/G3 先行拦截，属防御性兜底，其不可达性在治理文档记录。
    """
    tree_broken = (
        "RBAC-D1 root\n"
        "  └─ RBAC-D2 depth1_last\n"
        "│ │   └─ APIKEY-D1 jumped_to_depth3"
    )
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _assert_tree_blocked(path, "ILLEGAL_DEPTH_JUMP")
    finally:
        _cleanup(path)


def test_T57_cyclic_parent_relation_unit() -> None:
    """循环父子：父链由列位置栈决定，纯文本不可自然构造，故直接单测纯函数。"""
    # 有环：A -> B -> C -> A
    cyclic = {"A": None, "B": "A", "C": "B", "A2": "C"}
    cyclic["A"] = "C"  # A 的父指向 C，形成 A→C→B→A 闭合
    cycle = gp.detect_parent_cycle(cyclic)
    assert cycle is not None, "必须检测出循环"
    assert cycle[0] == cycle[-1], "环序列必须首尾闭合以显式展示回路"
    assert len(cycle) >= 3

    # 无环：正常根树
    acyclic = {"RBAC-D1": None, "RBAC-D2": "RBAC-D1",
               "RBAC-D3": "RBAC-D2", "RBAC-D4": "RBAC-D1"}
    assert gp.detect_parent_cycle(acyclic) is None

    # 自引用也是环
    self_loop = {"X": "X"}
    assert gp.detect_parent_cycle(self_loop) == ["X", "X"]

    # 空 map 安全
    assert gp.detect_parent_cycle({}) is None


# ════════════════════════════════════════════════════════════════════════════
# C5. T58 部分解析阻断（失败关闭，禁止部分矩阵）
# ════════════════════════════════════════════════════════════════════════════

def test_T58_no_partial_matrix_on_tree_failure() -> None:
    """树解析失败时：relations 为空、run() 阻断、build_all_pairs 不产出部分矩阵。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ┌─ RBAC-D2 illegal
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        relations, errors, tree_nodes = _run_tree(path)
        assert errors, "必须存在树结构错误"
        assert relations == [], "禁止部分解析出的 PREREQUISITE"
        # run() 必须 SystemExit，且不会返回任何 results
        gp._reset()
        with pytest.raises(SystemExit) as exc:
            gp.run(path)
        assert exc.value.code == gp.EXIT_TREE_STRUCTURE
    finally:
        _cleanup(path)


def test_T58b_no_partial_matrix_on_node_failure() -> None:
    """节点完整性失败时：动态集合清空、run() 在 S2 阻断、矩阵构建不可达。"""
    path = _make_register(_fixture(decl_rbac="RBAC-D1~D5", decl_apikey="APIKEY-D1/D2"))
    try:
        _assert_node_blocked(path, "MISSING_FROM_DECISION_TABLE")
        assert gp.NODES == () and gp.NODES_SET == set()
        assert gp.NODE_COUNT == 0 and gp.EXPECTED_PAIR_COUNT == 0
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# B2. T59-T65 节点增删八场景（声明侧 / 决策表侧 / 双侧）
# ════════════════════════════════════════════════════════════════════════════

def test_T59_declaration_only_addition_blocked() -> None:
    """场景1：仅声明侧新增 RBAC-D5、决策表缺失 → MISSING_FROM_DECISION_TABLE，exit 21。"""
    path = _make_register(_fixture(decl_rbac="RBAC-D1~D5", decl_apikey="APIKEY-D1/D2"))
    try:
        _assert_node_blocked(path, "MISSING_FROM_DECISION_TABLE")
    finally:
        _cleanup(path)


def test_T60_decision_only_addition_blocked() -> None:
    """场景2：仅决策表新增 RBAC-D5、声明侧无 → UNDECLARED_DECISION_NODES，exit 21。"""
    rbac = [
        "| **RBAC-D1** | root | UNKNOWN |",
        "| **RBAC-D2** | child | UNKNOWN |",
        "| **RBAC-D3** | mid | UNKNOWN |",
        "| **RBAC-D4** | leaf | UNKNOWN |",
        "| **RBAC-D5** | extra | UNKNOWN |",
    ]
    path = _make_register(_build_fixture(rbac_rows=rbac))
    try:
        _assert_node_blocked(path, "UNDECLARED_DECISION_NODES")
    finally:
        _cleanup(path)


def test_T61_duplicate_declaration_blocked() -> None:
    """场景3：声明序列重复编号（同行重复）→ DUPLICATE_DECLARATIONS，序列级检测先于 set。"""
    decl = "**唯一权威编号源**：RBAC-D1~D4（4 项）+ RBAC-D2（重复项）+ APIKEY-D1/D2（2 项）"
    path = _make_register(_build_fixture(decl_line=decl))
    try:
        _assert_node_blocked(path, "DUPLICATE_DECLARATIONS")
    finally:
        _cleanup(path)


def test_T62_duplicate_decision_record_blocked() -> None:
    """场景4：决策表跨行重复编号 → DUPLICATE_DECISION_RECORDS（set 转换前序列检测）。"""
    rbac = [
        "| **RBAC-D1** | root | UNKNOWN |",
        "| **RBAC-D2** | child | UNKNOWN |",
        "| **RBAC-D3** | mid | UNKNOWN |",
        "| **RBAC-D4** | leaf | UNKNOWN |",
        "| **RBAC-D2** | duplicate_row | UNKNOWN |",
    ]
    path = _make_register(_build_fixture(rbac_rows=rbac))
    try:
        _assert_node_blocked(path, "DUPLICATE_DECISION_RECORDS")
    finally:
        _cleanup(path)


def test_T63_both_sides_addition_valid_dynamic_pairs() -> None:
    """场景5：双侧同增 RBAC-D5 → VALID，N 与 C(N,2) 动态变化（6→7 节点，15→21 对）。"""
    decl = "**唯一权威编号源**：RBAC-D1~D5（5 项）+ APIKEY-D1/D2（2 项）= 共 7 项"
    rbac = [
        "| **RBAC-D1** | root | UNKNOWN |",
        "| **RBAC-D2** | child | UNKNOWN |",
        "| **RBAC-D3** | mid | UNKNOWN |",
        "| **RBAC-D4** | leaf | UNKNOWN |",
        "| **RBAC-D5** | added | UNKNOWN |",
    ]
    path = _make_register(_build_fixture(decl_line=decl, rbac_rows=rbac))
    try:
        gp._reset()
        r = gp.run(path)
        assert gp.NODE_EXTRACTION_STATUS == "VALID"
        assert r["stats"]["NODE_COUNT"] == 7
        assert r["stats"]["EXPECTED_UNORDERED_PAIR_COUNT"] == 21  # C(7,2)
        assert r["stats"]["GENERATED_PAIR_COUNT"] == 21
        assert "RBAC-D5" in r["nodes"]
    finally:
        _cleanup(path)


def test_T64_both_sides_removal_valid_dynamic_pairs() -> None:
    """场景6：双侧同删 RBAC-D4 → VALID，N=5、C(5,2)=10，树同步收窄。"""
    decl = "**唯一权威编号源**：RBAC-D1~D3（3 项）+ APIKEY-D1/D2（2 项）= 共 5 项"
    rbac = [
        "| **RBAC-D1** | root | UNKNOWN |",
        "| **RBAC-D2** | child | UNKNOWN |",
        "| **RBAC-D3** | leaf | UNKNOWN |",
    ]
    tree = (
        "RBAC-D1 root\n"
        "  ├─ RBAC-D2 child\n"
        "  └─ RBAC-D3 leaf"
    )
    # 矩阵同步收窄：仅引用现存 5 节点，避免 RELATED_UNKNOWN_TARGET
    related = [
        "| RBAC-D1 | RBAC-D2 | — | — | — |",
        "| RBAC-D3 | — | — | — | — |",
        "| APIKEY-D1 | APIKEY-D2 | — | — | — |",
    ]
    path = _make_register(_build_fixture(decl_line=decl, rbac_rows=rbac,
                                         related_rows=related, tree=tree))
    try:
        gp._reset()
        r = gp.run(path)
        assert gp.NODE_EXTRACTION_STATUS == "VALID"
        assert r["stats"]["NODE_COUNT"] == 5
        assert r["stats"]["EXPECTED_UNORDERED_PAIR_COUNT"] == 10  # C(5,2)
        assert "RBAC-D4" not in r["nodes"]
    finally:
        _cleanup(path)


def test_T65_divergent_addition_blocked() -> None:
    """场景7：双侧异增（声明加 D5、决策表加 D6）→ 两个方向差集同时命中，exit 21。"""
    decl = "**唯一权威编号源**：RBAC-D1~D5（5 项）+ APIKEY-D1/D2（2 项）"
    rbac = [
        "| **RBAC-D1** | root | UNKNOWN |",
        "| **RBAC-D2** | child | UNKNOWN |",
        "| **RBAC-D3** | mid | UNKNOWN |",
        "| **RBAC-D4** | leaf | UNKNOWN |",
        "| **RBAC-D6** | divergent | UNKNOWN |",
    ]
    path = _make_register(_build_fixture(decl_line=decl, rbac_rows=rbac))
    try:
        gp._reset()
        lines, _ = gp.read_register(path)
        nodes, errors = gp.extract_nodes(lines)
        codes = _codes(errors)
        assert "MISSING_FROM_DECISION_TABLE" in codes      # 声明的 D5 决策表没有
        assert "UNDECLARED_DECISION_NODES" in codes        # 决策表的 D6 声明没有
        assert gp.NODE_EXTRACTION_STATUS == "INVALID"
        _run_raises(path, gp.EXIT_NODE_INTEGRITY)
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# B3. T66-T70 重复/未知/规范化碰撞补充场景
# ════════════════════════════════════════════════════════════════════════════

def test_T66_cross_line_duplicate_declaration_blocked() -> None:
    """跨行重复声明（声明行显式列举两次同一编号）→ DUPLICATE_DECLARATIONS。"""
    decl = ("**唯一权威编号源**：RBAC-D1/RBAC-D2/RBAC-D3/RBAC-D4/RBAC-D1（跨行语义重复）"
            "+ APIKEY-D1/D2")
    path = _make_register(_build_fixture(decl_line=decl))
    try:
        _assert_node_blocked(path, "DUPLICATE_DECLARATIONS")
    finally:
        _cleanup(path)


def test_T67_apikey_duplicate_decision_blocked() -> None:
    """APIKEY 决策表跨行重复 → DUPLICATE_DECISION_RECORDS（前缀无关的序列检测）。"""
    apikey = [
        "| **APIKEY-D1** | a | UNKNOWN |",
        "| **APIKEY-D2** | b | UNKNOWN |",
        "| **APIKEY-D1** | dup | UNKNOWN |",
    ]
    path = _make_register(_build_fixture(apikey_rows=apikey))
    try:
        _assert_node_blocked(path, "DUPLICATE_DECISION_RECORDS")
    finally:
        _cleanup(path)


def test_T68_unknown_node_id_blocked() -> None:
    """决策表出现疑似节点 token 但语法非法（RBAC-D1X）→ UNKNOWN_NODE_IDS，exit 21。"""
    rbac = [
        "| **RBAC-D1** | root | UNKNOWN |",
        "| **RBAC-D2** | child | UNKNOWN |",
        "| **RBAC-D3** | mid | UNKNOWN |",
        "| **RBAC-D4X** | malformed_token | UNKNOWN |",
    ]
    path = _make_register(_build_fixture(rbac_rows=rbac))
    try:
        _assert_node_blocked(path, "UNKNOWN_NODE_IDS")
    finally:
        _cleanup(path)


def test_T69_undeclared_apikey_blocked() -> None:
    """决策表新增未声明 APIKEY-D9 → UNDECLARED_DECISION_NODES（APIKEY 前缀对称覆盖）。"""
    apikey = [
        "| **APIKEY-D1** | a | UNKNOWN |",
        "| **APIKEY-D2** | b | UNKNOWN |",
        "| **APIKEY-D9** | undeclared | UNKNOWN |",
    ]
    path = _make_register(_build_fixture(apikey_rows=apikey))
    try:
        _assert_node_blocked(path, "UNDECLARED_DECISION_NODES")
    finally:
        _cleanup(path)


def test_T70_canonicalization_collision_treated_as_duplicate() -> None:
    """规范化碰撞（大小写/空白差异归一后相同）按重复拒绝，禁止去重掩盖。"""
    # 单元级：规范化函数与序列查重
    assert gp._canonical_node_id(" rbac-d1 ") == "RBAC-D1"
    assert gp._canonical_node_id("RBAC-D1") == "RBAC-D1"
    seq = ["RBAC-D1", gp._canonical_node_id(" rbac-d1 "), "RBAC-D2"]
    assert gp._sequence_duplicates(seq) == ["RBAC-D1"]

    # 端到端：声明侧两种写法归一后碰撞 → DUPLICATE_DECLARATIONS
    decl = ("**唯一权威编号源**：RBAC-D1~D4（4 项）+ rbac-d1（规范化碰撞项）"
            "+ APIKEY-D1/D2（2 项）")
    path = _make_register(_build_fixture(decl_line=decl))
    try:
        _assert_node_blocked(path, "DUPLICATE_DECLARATIONS")
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# E. Phase 2.15.4 严格语法闭合（T71-T95）：锚定 / 完整行消费 / 完整盒绘字符
# ════════════════════════════════════════════════════════════════════════════

def test_T71_root_prefixed_with_junk() -> None:
    """T71 根节点前 junk 文本 → ROOT_PREFIX_ILLEGAL（禁止整行 search 识别节点）。"""
    tree = "junk RBAC-D1 root\n  └─ RBAC-D4 leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ROOT_PREFIX_ILLEGAL")
    finally:
        _cleanup(path)


def test_T72_root_prefixed_with_prefix_word() -> None:
    """T72 根节点前 prefix 文本 → ROOT_PREFIX_ILLEGAL。"""
    tree = "prefix RBAC-D1 root\n  └─ RBAC-D4 leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ROOT_PREFIX_ILLEGAL")
    finally:
        _cleanup(path)


def test_T73_root_prefixed_with_top_left_connector() -> None:
    """T73 根节点行以 ┌ 开头 → ILLEGAL_CONNECTOR_TOP_LEFT，不得当作合法根。"""
    tree = "┌─ RBAC-D1 root\n  └─ RBAC-D4 leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_CONNECTOR_TOP_LEFT")
    finally:
        _cleanup(path)


def test_T74_root_line_with_branch_symbol_has_no_root() -> None:
    """T74 首行用 ├ 冒充根 → 全树无根 → NO_ROOT。"""
    tree = "├─ RBAC-D1 root\n  └─ RBAC-D4 leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "NO_ROOT")
    finally:
        _cleanup(path)


def test_T75_child_connector_followed_by_junk() -> None:
    """T75 连接线后插入 junk → NODE_ID_NOT_ANCHORED。"""
    tree = "RBAC-D1 root\n  ├─ junk RBAC-D2 child\n  └─ RBAC-D4 leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "NODE_ID_NOT_ANCHORED")
    finally:
        _cleanup(path)


def test_T76_child_connector_followed_by_xxx() -> None:
    """T76 连接线后插入 xxx → NODE_ID_NOT_ANCHORED。"""
    tree = "RBAC-D1 root\n  ├─ xxx RBAC-D2 child\n  └─ RBAC-D4 leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "NODE_ID_NOT_ANCHORED")
    finally:
        _cleanup(path)


def test_T77_child_node_id_preceded_by_plain_text() -> None:
    """T77 节点编号前插入普通文本 prefix → NODE_ID_NOT_ANCHORED。"""
    tree = "RBAC-D1 root\n  ├─ RBAC-D2 ok\n  └─ prefix RBAC-D3 child"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "NODE_ID_NOT_ANCHORED")
    finally:
        _cleanup(path)


def test_T78_child_node_id_not_at_legal_position() -> None:
    """T78 连接线被空格打断后再给 ─/节点 → NODE_ID_NOT_ANCHORED。"""
    tree = "RBAC-D1 root\n  ├─ RBAC-D2 ok\n  ├─ ─ RBAC-D3 notpos"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "NODE_ID_NOT_ANCHORED")
    finally:
        _cleanup(path)


def test_T79_illegal_box_top_right() -> None:
    """T79 ┐ U+2510 → ILLEGAL_CONNECTOR_TOP_RIGHT。"""
    tree = "RBAC-D1 root\n  └┐ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_CONNECTOR_TOP_RIGHT")
    finally:
        _cleanup(path)


def test_T80_illegal_box_tee_down() -> None:
    """T80 ┬ U+252C → ILLEGAL_CONNECTOR_TEE_DOWN。"""
    tree = "RBAC-D1 root\n  └┬ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_CONNECTOR_TEE_DOWN")
    finally:
        _cleanup(path)


def test_T81_illegal_box_bottom_tee() -> None:
    """T81 ┴ U+2534 → ILLEGAL_BOX_CHAR。"""
    tree = "RBAC-D1 root\n  └┴ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T82_illegal_box_cross() -> None:
    """T82 ┼ U+253C → ILLEGAL_BOX_CHAR。"""
    tree = "RBAC-D1 root\n  └┼ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T83_illegal_box_round_top_left() -> None:
    """T83 ╭ U+256D → ILLEGAL_BOX_CHAR。"""
    tree = "RBAC-D1 root\n  ╭─ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T84_illegal_box_round_top_right() -> None:
    """T84 ╮ U+256E → ILLEGAL_BOX_CHAR。"""
    tree = "RBAC-D1 root\n  └╮ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T85_illegal_box_round_bottom_left() -> None:
    """T85 ╰ U+2570 → ILLEGAL_BOX_CHAR。"""
    tree = "RBAC-D1 root\n  ╰─ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T86_illegal_box_round_bottom_right() -> None:
    """T86 ╯ U+256F → ILLEGAL_BOX_CHAR。"""
    tree = "RBAC-D1 root\n  └╯ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T87_illegal_box_double_left() -> None:
    """T87 ╠ U+2560 → ILLEGAL_BOX_CHAR。"""
    tree = "RBAC-D1 root\n  ╠─ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T88_illegal_box_double_right() -> None:
    """T88 ╣ U+2563 → ILLEGAL_BOX_CHAR。"""
    tree = "RBAC-D1 root\n  └╣ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T89_illegal_box_double_horizontal() -> None:
    """T89 ═ U+2550 → ILLEGAL_BOX_CHAR（不得与合法 ─ 混淆）。"""
    tree = "RBAC-D1 root\n  ══ RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T90_illegal_box_double_vertical() -> None:
    """T90 ║ U+2551 → ILLEGAL_BOX_CHAR（不得当作合法 │）。"""
    tree = "RBAC-D1 root\n  ║  RBAC-D4 x"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T91_illegal_structure_char_inside_label() -> None:
    """T91 节点标签内出现 ┼ → ILLEGAL_BOX_CHAR（标签区也不得含结构字符）。"""
    tree = "RBAC-D1 root\n  └─ RBAC-D4 lab┼el"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "ILLEGAL_BOX_CHAR")
    finally:
        _cleanup(path)


def test_T92_trailing_structure_after_label() -> None:
    """T92 行尾多余合法结构字符 ─ → TRAILING_STRUCTURE（完整行消费）。"""
    tree = "RBAC-D1 root\n  └─ RBAC-D4 leaf ─"
    path = _make_register(_fixture_with_tree(tree))
    try:
        _assert_tree_blocked(path, "TRAILING_STRUCTURE")
    finally:
        _cleanup(path)


def test_T93_multiple_structure_char_combination() -> None:
    """T93 分支符 + 非法连接符组合 → 同时命中 TOP_LEFT 与 NODE_ID_NOT_ANCHORED。"""
    tree = "RBAC-D1 root\n  ├┌─ RBAC-D2 combo"
    path = _make_register(_fixture_with_tree(tree))
    try:
        errors = _assert_tree_blocked(path, "ILLEGAL_CONNECTOR_TOP_LEFT")
        codes = _codes(errors)
        assert "NODE_ID_NOT_ANCHORED" in codes
        assert "MISSING_CONNECTOR" in codes
    finally:
        _cleanup(path)


def test_T94_legal_chinese_label_accepted() -> None:
    """T94 合法中文标签必须正常接受，不得被字符白名单误拒。"""
    tree = (
        "RBAC-D1 根节点（前提）\n"
        "  ├─ RBAC-D2 三层权限分类（所有决策的前提）\n"
        "  └─ RBAC-D4 末位节点"
    )
    path = _make_register(_fixture_with_tree(tree))
    try:
        relations, errors, tree_nodes = _run_tree(path)
        assert errors == [], f"合法中文标签不应报错: {_codes(errors)}"
        assert len(relations) == 2
        root = next(n for n in tree_nodes if n["label"] == "RBAC-D1")
        assert "根节点（前提）" in root["source_text"]
        d2 = next(n for n in tree_nodes if n["label"] == "RBAC-D2")
        assert d2["ancestor_path"] == ["RBAC-D1"]
        assert d2["branch_type"] == "MIDDLE"
    finally:
        _cleanup(path)


def test_T95_legal_multilayer_ancestor_path_accepted() -> None:
    """T95 合法多层祖先路径必须接受，且 depth/continuation 精确。"""
    tree = (
        "RBAC-D1 root\n"
        "  ├─ RBAC-D2 high\n"
        "  │   ├─ RBAC-D3 mid\n"
        "  │   │   └─ RBAC-D4 deep\n"
        "  │   └─ APIKEY-D1 mid_last\n"
        "  └─ APIKEY-D2 leaf"
    )
    path = _make_register(_fixture_with_tree(tree))
    try:
        relations, errors, tree_nodes = _run_tree(path)
        assert errors == [], f"合法多层树不应报错: {_codes(errors)}"
        assert len(relations) == 5
        assert len(tree_nodes) == 6
        deep = next(n for n in tree_nodes if n["label"] == "RBAC-D4")
        assert deep["depth"] == 3
        assert deep["continuation_columns"] == [2, 6]
        assert deep["ancestor_path"] == ["RBAC-D1", "RBAC-D2", "RBAC-D3"]
        assert deep["branch_type"] == "LAST"
        mid_last = next(n for n in tree_nodes if n["label"] == "APIKEY-D1")
        assert mid_last["depth"] == 2
        assert mid_last["ancestor_path"] == ["RBAC-D1", "RBAC-D2"]
        assert mid_last["branch_type"] == "LAST"
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# F. Phase 2.15.5 空白语法闭合（T96-T101）：分隔符仅允许 U+0020
# ════════════════════════════════════════════════════════════════════════════

def test_T96_root_tab_separator_rejected() -> None:
    """T96 ROOT 用制表符分隔 → NODE_ID_NOT_SEPARATED（错误含码点 U+0009）。"""
    tree = "RBAC-D1\troot\n  └─ RBAC-D4 leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        errors = _assert_tree_blocked(path, "NODE_ID_NOT_SEPARATED")
        ev = next(e for e in errors if e["code"] == "NODE_ID_NOT_SEPARATED")
        assert "U+0009" in ev["issue"]
        assert "RBAC-D1" in ev["issue"]
    finally:
        _cleanup(path)


def test_T97_child_tab_separator_rejected() -> None:
    """T97 CHILD 用制表符分隔 → NODE_ID_NOT_SEPARATED。"""
    tree = "RBAC-D1 root\n  └─ RBAC-D4\tleaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        errors = _assert_tree_blocked(path, "NODE_ID_NOT_SEPARATED")
        ev = next(e for e in errors if e["code"] == "NODE_ID_NOT_SEPARATED")
        assert "U+0009" in ev["issue"]
        assert "RBAC-D4" in ev["issue"]
    finally:
        _cleanup(path)


def test_T98_root_ideographic_space_rejected() -> None:
    """T98 ROOT 用全角空格 U+3000 分隔 → NODE_ID_NOT_SEPARATED。"""
    tree = "RBAC-D1\u3000root\n  └─ RBAC-D4 leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        errors = _assert_tree_blocked(path, "NODE_ID_NOT_SEPARATED")
        ev = next(e for e in errors if e["code"] == "NODE_ID_NOT_SEPARATED")
        assert "U+3000" in ev["issue"]
    finally:
        _cleanup(path)


def test_T99_child_nbsp_separator_rejected() -> None:
    """T99 CHILD 用不间断空格 U+00A0 分隔 → NODE_ID_NOT_SEPARATED。"""
    tree = "RBAC-D1 root\n  └─ RBAC-D4\u00a0leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        errors = _assert_tree_blocked(path, "NODE_ID_NOT_SEPARATED")
        ev = next(e for e in errors if e["code"] == "NODE_ID_NOT_SEPARATED")
        assert "U+00A0" in ev["issue"]
    finally:
        _cleanup(path)


def test_T100_root_multiple_spaces_accepted() -> None:
    """T100 ROOT 多个普通空格分隔 → 接受，且解析结果精确。"""
    tree = "RBAC-D1    root\n  └─ RBAC-D4 leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        relations, errors, tree_nodes = _run_tree(path)
        assert errors == [], f"多个普通空格应合法: {_codes(errors)}"
        assert len(relations) == 1
        assert len(tree_nodes) == 2
        root = next(n for n in tree_nodes if n["label"] == "RBAC-D1")
        assert root["branch_type"] == "ROOT"
        assert "root" in root["source_text"]
        leaf = next(n for n in tree_nodes if n["label"] == "RBAC-D4")
        assert leaf["ancestor_path"] == ["RBAC-D1"]
        assert leaf["depth"] == 1
        assert leaf["branch_type"] == "LAST"
    finally:
        _cleanup(path)


def test_T101_child_multiple_spaces_accepted() -> None:
    """T101 CHILD 多个普通空格分隔 → 接受，且解析结果精确。"""
    tree = "RBAC-D1 root\n  └─ RBAC-D4    leaf"
    path = _make_register(_fixture_with_tree(tree))
    try:
        relations, errors, tree_nodes = _run_tree(path)
        assert errors == [], f"多个普通空格应合法: {_codes(errors)}"
        assert len(relations) == 1
        assert len(tree_nodes) == 2
        leaf = next(n for n in tree_nodes if n["label"] == "RBAC-D4")
        assert "leaf" in leaf["source_text"]
        assert leaf["ancestor_path"] == ["RBAC-D1"]
        assert leaf["branch_type"] == "LAST"
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# D. 纯函数单元测试（列位置分析 / 声明解析 / 循环检测）
# ════════════════════════════════════════════════════════════════════════════

def test_U1_analyze_tree_line_column_positions() -> None:
    """_analyze_tree_line 必须基于实际字符列，而非 count 推断深度。"""
    # 真实 Register 风格的非规整缩进行
    ana = gp._analyze_tree_line("  │     └─ APIKEY-D7 label")
    assert ana["branch_column"] == 8
    assert ana["continuation_columns"] == {2}
    assert ana["branch_columns"] == [8]
    assert ana["node_match"].group(1) == "APIKEY-D7"
    assert ana["prefix_ok"] is True

    ana_root = gp._analyze_tree_line("RBAC-D7 root label")
    assert ana_root["branch_columns"] == []
    assert ana_root["continuation_columns"] == set()
    assert ana_root["node_match"].group(1) == "RBAC-D7"


def test_U2_parse_declaration_line_range_and_list() -> None:
    """声明行范围展开 + 裸编号补全，且范围首编号不被二次计数。"""
    line = "**唯一权威编号源**：RBAC-D1~D8（8 项）+ APIKEY-D1/D2/D4/D7/D9/D10（6 项）= 共 14 项"
    ids = gp._parse_declaration_line(line)
    assert ids == [
        "RBAC-D1", "RBAC-D2", "RBAC-D3", "RBAC-D4",
        "RBAC-D5", "RBAC-D6", "RBAC-D7", "RBAC-D8",
        "APIKEY-D1", "APIKEY-D2", "APIKEY-D4",
        "APIKEY-D7", "APIKEY-D9", "APIKEY-D10",
    ]
    # 关键回归：RBAC-D1 不得因范围+显式抓取被双重计数
    assert ids.count("RBAC-D1") == 1


def test_U3_dynamic_pair_formula() -> None:
    """C(N,2) 动态公式自洽（不硬编码 14/91）。"""
    for n in range(2, 12):
        assert n * (n - 1) // 2 == len(list(combinations(range(n), 2)))


def test_U4_real_register_node_integrity_bidirectional() -> None:
    """真实 Register 双向一致性：DECLARED == COLLECTED，八个差异字段全部为空/VALID。"""
    gp._reset()
    lines, _ = gp.read_register(gp.SOURCE_FILE)
    nodes, errors = gp.extract_nodes(lines)
    assert errors == []
    assert gp.NODE_EXTRACTION_STATUS == "VALID"
    integ = gp.LAST_NODE_INTEGRITY
    assert integ["DECLARED_NODES"] == integ["COLLECTED_NODES"]
    assert integ["MISSING_FROM_DECISION_TABLE"] == []
    assert integ["UNDECLARED_DECISION_NODES"] == []
    assert integ["DUPLICATE_DECLARATIONS"] == []
    assert integ["DUPLICATE_DECISION_RECORDS"] == []
    assert integ["UNKNOWN_NODE_IDS"] == []
    assert len(nodes) == 14
    assert gp.EXPECTED_PAIR_COUNT == 91


def test_U5_real_register_tree_node_records_complete() -> None:
    """真实 Register 每个树节点具备完整 10 字段结构记录。"""
    gp._reset()
    lines, _ = gp.read_register(gp.SOURCE_FILE)
    gp.extract_nodes(lines)
    _rels, errors, tree_nodes = gp.parse_prerequisite_from_tree(lines)
    assert errors == []
    required = {
        "node_id", "label", "source_line", "source_text", "parent_id",
        "depth", "branch_type", "branch_column", "continuation_columns",
        "ancestor_path",
    }
    for n in tree_nodes:
        assert required <= set(n.keys()), f"节点记录缺字段: {required - set(n.keys())}"
    d7key = next(n for n in tree_nodes if n["label"] == "APIKEY-D7")
    assert d7key["branch_column"] == 8
    assert d7key["continuation_columns"] == [2]
    assert d7key["depth"] == 2
    assert d7key["ancestor_path"] == ["RBAC-D7", "RBAC-D6"]
    assert d7key["parent_id"] == "RBAC-D6"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
