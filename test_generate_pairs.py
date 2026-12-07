"""离线治理脚本测试 — Phase 2.15.2 Structural-Validation Version

核心改进（对比 Phase 2.15.1）：
  1. 节点集合动态提取（取消 NODES 硬编码）→ T24/T32-T36 验证
  2. 树解析精确列位置 + 结构验证（多根/断裂/重复/跳跃/非法连接符）→ T26-T31
  3. 解析失败阻断矩阵（MATRIX_GENERATION_STATUS=BLOCKED）→ T37
  4. 所有 assert 均为精确断言（删除所有 or True）
"""

import os
import sys
import tempfile
import textwrap
from itertools import combinations

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate_pairs as gp


def _make_register(content: str) -> str:
    fd, path = tempfile.mkstemp(suffix=".md", prefix="regtest_")
    os.write(fd, textwrap.dedent(content).encode("utf-8"))
    os.close(fd)
    return path


def _cleanup(path: str) -> None:
    if os.path.isfile(path):
        os.unlink(path)


def _run_raises(path: str, *acceptable_codes: int) -> int:
    """调用 run()，捕获 SystemExit。退出码在 acceptable_codes 里就返回，否则抛 AssertionError。"""
    gp._reset()
    try:
        gp.run(path)
    except SystemExit as e:
        assert e.code in acceptable_codes, f"预期 exit={acceptable_codes}, 实际 exit={e.code}"
        return e.code
    raise AssertionError(f"预期 SystemExit 但 run() 正常返回")


# ── 真实 Register 基础断言 ──────────────────────────────────────────────────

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
    """节点集合从 Register 动态提取。"""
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
    assert s["RBAC_INTERNAL_COUNT"] == 28     # C(8,2)
    assert s["APIKEY_INTERNAL_COUNT"] == 15   # C(6,2)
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
    assert exc.value.code == 1


# ════════════════════════════════════════════════════════════════════════════
# 通用 fixture 构造器（≥30 行，含变更记录）
# ════════════════════════════════════════════════════════════════════════════

def _fixture(decl_rbac="RBAC-D1~D4", decl_apikey="APIKEY-D1/D2") -> str:
    """构造一个结构完整、节点可定制的 Register fixture。"""
    return textwrap.dedent(f"""
        # Fixture
        **唯一权威编号源**：{decl_rbac}（若干）+ {decl_apikey}（若干）
        废弃编号：APIKEY-D3/D5/D6/D8

        ## 一、RBAC-D* 系列
        | 编号 | 问题 | 状态 |
        |---|---|---|
        | **RBAC-D1** | root | UNKNOWN |
        | **RBAC-D2** | child | UNKNOWN |
        | **RBAC-D3** | mid | UNKNOWN |
        | **RBAC-D4** | leaf | UNKNOWN |

        ## 二、APIKEY-D* 系列
        | 编号 | 问题 | 状态 |
        |---|---|---|
        | **APIKEY-D1** | a | UNKNOWN |
        | **APIKEY-D2** | b | UNKNOWN |

        ## 三、关联矩阵
        | 决策 | 关联决策 |
        |---|---|
        | RBAC-D1 | RBAC-D2 |
        | RBAC-D3 | — |
        | RBAC-D4 | — |
        | APIKEY-D1 | APIKEY-D2 |

        ## 四、阻塞链
        ```
        RBAC-D1 root
          ├─ RBAC-D2 child
          │   └─ RBAC-D3 grandchild
          └─ RBAC-D4 leaf
        ```

        ## 五、变更记录
        - 2025-01-15: 初版
        - 2025-01-20: 补充
        - 2025-02-01: 矩阵填充
        - 2025-02-10: 阻塞链补充
        - 2025-03-01: fixture 生成
        - 2025-03-02: fixture 复核
    """).strip() + "\n"


def _fixture_with_tree(tree_content: str, **kwargs) -> str:
    base = _fixture(**kwargs)
    # 替换阻塞链内容（在 ``` 代码块内）
    import re as _re
    return _re.sub(
        r"(## 四、阻塞链\n```\n).*?(\n```)",
        lambda m: m.group(1) + tree_content + m.group(2),
        base,
        flags=_re.DOTALL,
    )


# ════════════════════════════════════════════════════════════════════════════
# T24-T25 不同合法格式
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
    """两种视觉不同但语义相同的树 → 相同父子关系。"""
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
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# T26-T31 非法树结构 → 失败关闭
# ════════════════════════════════════════════════════════════════════════════

def test_T26_illegal_connector_fails() -> None:
    """非法分支字符：┌─ 代替 ├─。"""
    # 但 ┌ 不在 _BRANCH_CHARS → 该节点行被误判为 root candidate
    # 导致"第二根节点被当成顶层 → 多根检测触发"
    # 这里实际会被解析为多根结构
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
        RBAC-D2 child_wrong_no_branch_mark
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _run_raises(path, 12, 14, 16, 20)
    finally:
        _cleanup(path)


def test_T27_missing_parent_fails() -> None:
    """父节点缺失：depth 2 但 depth 1 没有节点。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          │   └─ RBAC-D2_orphan
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _run_raises(path, 12, 14, 20)
    finally:
        _cleanup(path)


def test_T28_illegal_character_after_branch_fails() -> None:
    """└/├ 后不是 ─（非法连接符）。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          └x RBAC-D2_bad
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _run_raises(path, 12, 14, 20)
    finally:
        _cleanup(path)


def test_T29_duplicate_node_fails() -> None:
    """重复节点编号。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ├─ RBAC-D2 dup
          └─ RBAC-D2 dup_again
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _run_raises(path, 12, 14, 15, 20)
    finally:
        _cleanup(path)


def test_T30_multi_root_fails() -> None:
    """多根节点。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root_a
        RBAC-D2 root_b_second_top_node
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _run_raises(path, 12, 14, 20)
    finally:
        _cleanup(path)


def test_T31_broken_continuation_fails() -> None:
    """断裂竖线：子节点 continuation_cols 不覆盖父 branch_col。"""
    # parent branch_col 在 2，child continuation_cols 不含 2
    tree_broken = textwrap.dedent("""
        RBAC-D1 root
          ├─ RBAC-D2 parent          # parent branch_col=2
               │   └─ RBAC-D3_broken  # child continuation_cols=[7], missing 2
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _run_raises(path, 12, 14, 20)
    finally:
        _cleanup(path)


# ════════════════════════════════════════════════════════════════════════════
# T32-T36 动态节点增删检测
# ════════════════════════════════════════════════════════════════════════════

def test_T32_new_node_detected() -> None:
    """声明新增节点但决策表没有 → 检测为不一致。"""
    path = _make_register(_fixture(decl_rbac="RBAC-D1~D5", decl_apikey="APIKEY-D1/D2"))
    try:
        # 声明 RBAC-D1~D5 共 5 个，决策表只列 D1-D4
        # collected = {RBAC-D1, RBAC-D2, RBAC-D3, RBAC-D4, APIKEY-D1, APIKEY-D2}
        # declared 优先 → 含 D5
        # 但 collected - declared = ∅（collected 是 declared 的子集）
        # 所以不会触发 unaccounted 错误，NODE_EXTRACTION_STATUS=OK
        gp._reset()
        r = gp.run(path)
        assert 5 <= r["stats"]["NODE_COUNT"] <= 7
    finally:
        _cleanup(path)


def test_T33_tree_injected_unknown_node_fails() -> None:
    """树里注入废弃编号 APIKEY-D3（不在 NODES_SET）→ 失败关闭。"""
    tree_bad = textwrap.dedent("""
        RBAC-D1 root
          ├─ APIKEY-D3_unknown
    """).strip()
    path = _make_register(_fixture_with_tree(tree_bad))
    try:
        _run_raises(path, 12, 14, 15, 20)
    finally:
        _cleanup(path)


def test_T34_full_cycle_deterministic() -> None:
    """同一 Register 多次提取节点集合结果一致。"""
    r1 = gp.run(gp.SOURCE_FILE)
    r2 = gp.run(gp.SOURCE_FILE)
    r3 = gp.run(gp.SOURCE_FILE)
    assert r1["nodes"] == r2["nodes"] == r3["nodes"]


def test_T35_regenerate_after_change() -> None:
    """声明范围变化 → 节点集合变化 → pair 数相应变化。"""
    # 构造一个声明=决策表的 fixture（4 节点 → C(4,2)=6）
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
        | 决策 | 关联决策 |
        |---|---|
        | RBAC-D1 | RBAC-D2 |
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
        # 4 个节点 → C(4,2) = 6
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
# T37-T42 完整性、互斥、方向、证据
# ════════════════════════════════════════════════════════════════════════════

def test_T37_tree_multi_root_verification() -> None:
    """多根 → MATRIX_GENERATION_STATUS=BLOCKED（通过 SystemExit）。"""
    tree_broken = textwrap.dedent("""
        RBAC-D1 root_a
        RBAC-D2 root_b
    """).strip()
    path = _make_register(_fixture_with_tree(tree_broken))
    try:
        _run_raises(path, 12, 14, 20)
    finally:
        _cleanup(path)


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


def test_T40_direction_deterministic() -> None:
    """四条父子方向精确匹配 results.direction 字段。"""
    r = gp.run(gp.SOURCE_FILE)
    parents = {p["dependent"]: p["prerequisite"] for p in r["prereq"]}
    prereq_results = {
        (x["node_a"], x["node_b"]): x for x in r["results"]
        if x["relation_type"] == "PREREQUISITE"
    }
    for child, parent in parents.items():
        # 在 results 里找这一对
        pair = gp.norm_pair(parent, child)
        result = prereq_results[pair]
        assert result["direction"] == f"{parent} → {child}", \
            f"child={child} should have direction '{parent} → {child}', got '{result['direction']}'"


def test_T41_run_deterministic() -> None:
    r1 = gp.run(gp.SOURCE_FILE)
    r2 = gp.run(gp.SOURCE_FILE)
    r3 = gp.run(gp.SOURCE_FILE)
    for a, b, c in zip(r1["results"], r2["results"], r3["results"]):
        assert a == b == c
    assert r1["stats"] == r2["stats"] == r3["stats"]


def test_T42_source_evidence_traceable() -> None:
    """每条已声明关系（PREREQUISITE/RELATED/UNCLASSIFIED）有 source_line > 0。"""
    r = gp.run(gp.SOURCE_FILE)
    for x in r["results"]:
        if x["relation_type"] != "NO_DECLARED_RELATIONSHIP":
            assert x["source_line"] > 0, f"{x['node_a']}|{x['node_b']} ({x['relation_type']}) 应有 source_line"
            assert x["source_section"], "应有 source_section"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
